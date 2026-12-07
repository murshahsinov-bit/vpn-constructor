package main

// Free-nodes collector for TASKO VPN (Go).
// Fetches allowlisted sources, extracts vless/trojan/ss/hy2 links, performs
// 3 stable TLS handshakes (spread < 50ms), filters spammy ASNs, and writes
// generated/free_snapshot.json + free.txt.
//
// Usage:
//   go run ./scripts/free_nodes_go --out generated --limit 150

import (
	"bufio"
	"context"
	"crypto/tls"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"math"
	"net"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"sync"
	"time"
)

type Source struct{ Name, URL string }

type Snapshot struct {
	UpdatedAt     string   `json:"updated_at"`
	Count         int      `json:"count"`
	SourceCount   int      `json:"source_count"`
	CandidateCount int     `json:"candidate_count"`
	LatencyMS     int      `json:"latency_ms,omitempty"`
	Links         []string `json:"links"`
}

type scored struct {
	link    string
	latency float64
	tier    int
}

var (
	linkRe      = regexp.MustCompile(`(?i)(?:vless|trojan|ss|hysteria2|hy2)://[^\s"'<>]+`)
	protoRe     = regexp.MustCompile(`(?i)^(vless|trojan|ss|hysteria2|hy2)://`)
	denyASN     = []string{"digitalocean", "ovh", "hetzner", "contabo", "amazon", "google", "microsoft", "oracle", "akamai", "fastly", "m247", "datacamp", "hostinger", "scaleway", "leaseweb", "choopa", "vultr", "linode", "cloudflare"}
	asnCacheMu  sync.Mutex
	asnCache    = map[string]string{}
)

func main() {
	root := findRoot()
	outDir := flag.String("out", filepath.Join(root, "generated"), "output dir")
	limit := flag.Int("limit", envInt("FREE_NODES_TOP_LIMIT", 60), "max nodes")
	probeLimit := flag.Int("probe-limit", envInt("FREE_NODES_PROBE_LIMIT", 1200), "max candidates to probe")
	workers := flag.Int("workers", 16, "probe workers")
	flag.Parse()

	sources := loadSources(root)
	if len(sources) == 0 {
		fatal(errors.New("no sources found"))
	}
	fmt.Printf("sources: %d\n", len(sources))

	candidates := collectCandidates(sources, *probeLimit)
	if len(candidates) == 0 {
		fatal(errors.New("no candidates after fetch/filter"))
	}
	fmt.Printf("candidates: %d\n", len(candidates))

	selected, avg := selectStable(candidates, *limit, *workers)
	if len(selected) < 20 {
		fatal(fmt.Errorf("too few stable nodes: %d", len(selected)))
	}

	if err := os.MkdirAll(*outDir, 0o755); err != nil { fatal(err) }
	snap := Snapshot{
		UpdatedAt:      time.Now().UTC().Format(time.RFC3339),
		Count:          len(selected),
		SourceCount:    len(sources),
		CandidateCount: len(candidates),
		LatencyMS:      int(math.Round(avg)),
		Links:          selected,
	}
	b, _ := json.MarshalIndent(snap, "", "  ")
	if err := os.WriteFile(filepath.Join(*outDir, "free_snapshot.json"), append(b, '\n'), 0o644); err != nil { fatal(err) }
	if err := os.WriteFile(filepath.Join(*outDir, "free.txt"), []byte(strings.Join(selected, "\n")+"\n"), 0o644); err != nil { fatal(err) }
	fmt.Printf("snapshot updated: %d nodes, avg %d ms\n", len(selected), snap.LatencyMS)
}

func fatal(err error) { fmt.Fprintln(os.Stderr, "error:", err); os.Exit(1) }

func envInt(name string, def int) int {
	v := strings.TrimSpace(os.Getenv(name)); if v == "" { return def }
	var n int; _, err := fmt.Sscanf(v, "%d", &n); if err != nil || n <= 0 { return def }; return n
}

func findRoot() string {
	wd, _ := os.Getwd()
	for d := wd; d != "" && d != filepath.Dir(d); d = filepath.Dir(d) {
		if _, err := os.Stat(filepath.Join(d, "shared", "free_sources.txt")); err == nil { return d }
	}
	return wd
}

func loadSources(root string) []Source {
	f, err := os.Open(filepath.Join(root, "shared", "free_sources.txt"))
	if err != nil { return nil }
	defer f.Close()
	seen := map[string]bool{}
	var out []Source
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		line := strings.TrimSpace(sc.Text())
		if line == "" || strings.HasPrefix(line, "#") { continue }
		parts := strings.SplitN(line, "\t", 2)
		name, u := "source", ""
		if len(parts) == 2 { name, u = strings.TrimSpace(parts[0]), strings.TrimSpace(parts[1]) } else { u = line }
		pu, err := url.Parse(u); if err != nil || (pu.Scheme != "http" && pu.Scheme != "https") || pu.Host == "" { continue }
		if seen[u] { continue }; seen[u] = true
		out = append(out, Source{Name: name, URL: u})
	}
	return out
}

func linkTier(link string) int {
	u, err := url.Parse(link)
	if err != nil { return 3 }
	scheme := strings.ToLower(u.Scheme)
	if scheme == "hysteria2" || scheme == "hy2" { return 1 }
	if scheme == "vless" {
		q := u.Query()
		sec := strings.ToLower(q.Get("security"))
		pbk := strings.TrimSpace(q.Get("pbk")); if pbk == "" { pbk = strings.TrimSpace(q.Get("publicKey")) }
		if sec == "reality" && pbk != "" { return 0 }
		return 3 // old/plain vless+tls - do not waste probe budget
	}
	if scheme == "trojan" || scheme == "ss" { return 2 }
	return 3
}

func collectCandidates(sources []Source, probeLimit int) []string {
	type res struct{ links []string }
	ch := make(chan res, len(sources))
	sem := make(chan struct{}, 16)
	var wg sync.WaitGroup
	client := &http.Client{Timeout: 8 * time.Second}
	for _, src := range sources {
		wg.Add(1)
		go func(s Source) {
			defer wg.Done(); sem <- struct{}{}; defer func(){ <-sem }()
			ch <- res{links: fetchSource(client, s)}
		}(src)
	}
	go func(){ wg.Wait(); close(ch) }()
	seenKey := map[string]bool{}
	var out []string
	for r := range ch {
		for _, link := range r.links {
			link = strings.TrimSpace(link)
			if !protoRe.MatchString(link) { continue }
			if linkTier(link) >= 3 && strings.ToLower(strings.SplitN(link, ":", 2)[0]) == "vless" { continue }
			host, port, _, ok := parseHostPortSNI(link)
			if !ok { continue }
			key := strings.ToLower(host) + ":" + port
			if seenKey[key] { continue }
			if isDeniedASN(host) { continue }
			seenKey[key] = true
			out = append(out, link)
		}
	}
	sort.Slice(out, func(i, j int) bool { ti, tj := linkTier(out[i]), linkTier(out[j]); if ti != tj { return ti < tj }; return out[i] < out[j] })
	if len(out) > probeLimit {
		priority := make([]string, 0, len(out))
		rest := make([]string, 0, len(out))
		for _, l := range out { if linkTier(l) <= 1 { priority = append(priority, l) } else { rest = append(rest, l) } }
		out = append(priority, rest...)
		if len(out) > probeLimit { out = out[:probeLimit] }
	}
	return out
}

func fetchSource(client *http.Client, s Source) []string {
	req, _ := http.NewRequest("GET", s.URL, nil)
	req.Header.Set("User-Agent", "taskovpn-node-builder-go/1.0")
	resp, err := client.Do(req)
	if err != nil { return nil }
	defer resp.Body.Close()
	body, err := io.ReadAll(io.LimitReader(resp.Body, 16*1024*1024))
	if err != nil { return nil }
	return linkRe.FindAllString(string(body), -1)
}

func parseHostPortSNI(link string) (host, port, sni string, ok bool) {
	u, err := url.Parse(link)
	if err != nil || u.Host == "" { return "", "", "", false }
	host = u.Hostname(); port = u.Port()
	if host == "" || port == "" { return "", "", "", false }
	q := u.Query()
	for _, k := range []string{"sni", "serverName", "peer", "host"} {
		if v := q.Get(k); v != "" { sni = v; break }
	}
	if sni == "" { sni = host }
	return host, port, sni, true
}

func isDeniedASN(host string) bool {
	ip := resolveIP(host)
	if ip == "" { return false }
	org := asnOrg(ip)
	if org == "" { return false }
	low := strings.ToLower(org)
	for _, k := range denyASN { if strings.Contains(low, k) { return true } }
	return false
}

func resolveIP(host string) string {
	if net.ParseIP(host) != nil { return host }
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second); defer cancel()
	addrs, err := net.DefaultResolver.LookupIPAddr(ctx, host)
	if err != nil || len(addrs) == 0 { return "" }
	return addrs[0].IP.String()
}

func asnOrg(ip string) string {
	asnCacheMu.Lock(); v, ok := asnCache[ip]; asnCacheMu.Unlock(); if ok { return v }
	org := ""
	conn, err := net.DialTimeout("tcp", "whois.cymru.com:43", 2500*time.Millisecond)
	if err == nil {
		_ = conn.SetDeadline(time.Now().Add(2500 * time.Millisecond))
		_, _ = conn.Write([]byte(" -v " + ip + "\r\n"))
		b, _ := io.ReadAll(io.LimitReader(conn, 65536))
		_ = conn.Close()
		for _, line := range strings.Split(string(b), "\n") {
			line = strings.TrimSpace(line)
			if line == "" || (strings.HasPrefix(strings.ToLower(line), "as") && strings.Contains(strings.ToLower(line), "as name")) { continue }
			parts := strings.Split(line, "|")
			if len(parts) >= 7 { org = strings.TrimSpace(parts[len(parts)-1]); break }
		}
	}
	asnCacheMu.Lock(); asnCache[ip] = org; asnCacheMu.Unlock()
	return org
}

func selectStable(candidates []string, limit, workers int) ([]string, float64) {
	sem := make(chan struct{}, workers)
	ch := make(chan scored, len(candidates))
	var wg sync.WaitGroup
	for _, link := range candidates {
		wg.Add(1)
		go func(l string) {
			defer wg.Done(); sem <- struct{}{}; defer func(){ <-sem }()
			lat, ok := stableProbe(l)
			if ok { ch <- scored{link: l, latency: lat, tier: linkTier(l)} }
		}(link)
	}
	go func(){ wg.Wait(); close(ch) }()
	var got []scored
	for s := range ch { got = append(got, s) }
	sort.Slice(got, func(i, j int) bool {
		if got[i].tier != got[j].tier { return got[i].tier < got[j].tier }
		if got[i].latency == got[j].latency { return got[i].link < got[j].link }
		return got[i].latency < got[j].latency
	})
	if len(got) > limit { got = got[:limit] }
	out := make([]string, 0, len(got)); sum := 0.0
	for _, g := range got { out = append(out, g.link); sum += g.latency }
	avg := 0.0; if len(got) > 0 { avg = sum / float64(len(got)) }
	return out, avg
}

func stableProbe(link string) (float64, bool) {
	host, port, sni, ok := parseHostPortSNI(link)
	if !ok { return 0, false }
	scheme := strings.ToLower(strings.SplitN(link, ":", 2)[0])
	// Hysteria2 is QUIC/UDP; TLS-over-TCP probe is not representative.
	// Use a lightweight TCP connect liveness check so hy2 candidates are not discarded before validation.
	if scheme == "hysteria2" || scheme == "hy2" {
		lat, err := tcpProbe(host, port)
		if err != nil { return 0, false }
		return lat, true
	}
	var samples []float64
	for i := 0; i < 3; i++ {
		lat, err := tlsProbe(host, port, sni)
		if err != nil { return 0, false }
		samples = append(samples, lat)
		if i < 2 { time.Sleep(150 * time.Millisecond) }
	}
	minv, maxv := samples[0], samples[0]; sum := 0.0
	for _, v := range samples { if v < minv { minv = v }; if v > maxv { maxv = v }; sum += v }
	if (maxv - minv) >= 50 { return 0, false }
	return sum / float64(len(samples)), true
}

func tlsProbe(host, port, sni string) (float64, error) {
	addr := net.JoinHostPort(host, port)
	dialer := &net.Dialer{Timeout: 3 * time.Second}
	start := time.Now()
	conn, err := tls.DialWithDialer(dialer, "tcp", addr, &tls.Config{ServerName: sni, InsecureSkipVerify: true, NextProtos: []string{"h2", "http/1.1"}})
	if err != nil { return 0, err }
	_ = conn.Handshake()
	_ = conn.Close()
	lat := float64(time.Since(start).Milliseconds())
	if lat > 700 { return 0, fmt.Errorf("slow") }
	return lat, nil
}

func tcpProbe(host, port string) (float64, error) {
	addr := net.JoinHostPort(host, port)
	dialer := &net.Dialer{Timeout: 3 * time.Second}
	start := time.Now()
	conn, err := dialer.Dial("tcp", addr)
	if err != nil { return 0, err }
	_ = conn.Close()
	lat := float64(time.Since(start).Milliseconds())
	if lat > 900 { return 0, fmt.Errorf("slow") }
	return lat, nil
}
