import json, os, subprocess, sys, time, tempfile, shutil
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from shared.node_filter import parse_vless
from urllib.parse import urlsplit, parse_qsl, unquote

XRAY = r"C:\Program Files\INCY\app\resources\bin\xray.exe"
SNAP = ROOT / "generated" / "free_snapshot.json"
CURL = r"C:\Windows\System32\curl.exe"

def make_config(vless, mode="mobile_aggressive"):
    if mode == "mobile_aggressive":
        frag = {"packets":"1-3","length":"10-30","interval":"5-15"}
        noise_delay, noise_pkt = "5-20", "10-30"
        fp = "chrome"
    else:
        frag = {"packets":"1-3","length":"20-50","interval":"10-30"}
        noise_delay, noise_pkt = "10-20", "10-20"
        fp = "chrome"
    sec = vless.get("security","tls")
    stream = {
        "network": vless.get("network","tcp"),
        "security": sec,
        "sockopt": {"dialerProxy": "fragment"}
    }
    if sec == "reality":
        frag["packets"] = "1-3"
        stream["realitySettings"] = {
            "serverName": vless.get("sni",""),
            "fingerprint": vless.get("fp") or fp,
            "publicKey": vless.get("pbk",""),
            "shortId": vless.get("sid",""),
            "spiderX": vless.get("spx") or "/",
        }
    else:
        frag["packets"] = "tlshello"
        stream["tlsSettings"] = {
            "serverName": vless.get("sni") or vless.get("host",""),
            "fingerprint": vless.get("fp") or fp,
            "allowInsecure": False,
            "alpn": [x for x in (vless.get("alpn","").split(",") if vless.get("alpn") else []) if x]
        }
    net = vless.get("network","tcp")
    if net == "xhttp":
        stream["xhttpSettings"] = {"path": vless.get("path","/") or "/", "host": vless.get("host_header","") or vless.get("sni",""), "mode": vless.get("mode","auto")}
    elif net == "ws":
        stream["wsSettings"] = {"path": vless.get("path","/") or "/", "headers": {"Host": vless.get("host_header","") or vless.get("sni","")}}
    elif net == "grpc":
        stream["grpcSettings"] = {"serviceName": vless.get("path","")}
    else:
        stream["tcpSettings"] = {"header": {"type":"none"}}
    proxy = {
        "protocol":"vless",
        "tag":"proxy",
        "settings":{"vnext":[{
            "address": vless["host"], "port": int(vless["port"]),
            "users":[{"id":vless["uuid"],"encryption":"none","flow":vless.get("flow","")}]}
        ]},
        "streamSettings": stream,
    }
    fragment_out = {
        "protocol":"freedom","tag":"fragment",
        "settings":{
            "fragment":{"packets":frag["packets"],"length":frag["length"],"interval":frag["interval"],"maxSplit":"100"},
            "noises":[{"type":"rand","packet":noise_pkt,"delay":noise_delay}]
        }
    }
    return {
        "log":{"loglevel":"warning"},
        "inbounds":[{"listen":"127.0.0.1","port":10818,"protocol":"socks","settings":{"udp":True},"tag":"socks-in"}],
        "outbounds":[proxy, fragment_out, {"protocol":"freedom","tag":"direct"}],
        "routing":{"domainStrategy":"AsIs","rules":[{"type":"field","inboundTag":["socks-in"],"outboundTag":"proxy"}]}
    }

def curl_via_socks(url, timeout=20):
    cmd = [CURL, "-sS", "-m", str(timeout), "--socks5-hostname", "127.0.0.1:10818", "-o", "-", "-w", "\n__CODE__:%{http_code}", url]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout+5)
    out = (p.stdout or "") + (p.stderr or "")
    code = None
    if "__CODE__:" in p.stdout:
        body, _, tail = p.stdout.rpartition("__CODE__:")
        try: code = int(tail.strip())
        except: pass
        out = body.strip()
    else:
        out = (p.stdout or p.stderr or "").strip()
    return p.returncode, code, out[:500]

def parse_trojan(link):
    try:
        u = urlsplit(link.strip())
        if u.scheme.lower() != 'trojan': return None
        uuid = unquote(u.username or '')
        host = u.hostname or ''
        port = u.port or 443
        q = dict(parse_qsl(u.query, keep_blank_values=True))
        name = unquote(u.fragment or '')
        return {
            'protocol':'trojan','uuid':uuid,'host':host,'port':port,'name':name,
            'sni': q.get('sni') or q.get('peer') or host,
            'fp': q.get('fp','chrome'),
            'security': q.get('security','tls'),
            'network': q.get('type') or q.get('net') or 'tcp',
            'path': q.get('path','/'),
            'host_header': q.get('host',''),
            'alpn': q.get('alpn',''),
            'allowInsecure': q.get('allowInsecure','0'),
        }
    except Exception:
        return None

def make_config_any(node, mode="mobile_aggressive"):
    if node['protocol'] == 'vless':
        return make_config(node, mode)
    # trojan
    if mode == "mobile_aggressive":
        frag = {"packets":"tlshello","length":"10-30","interval":"5-15"}
        noise_delay, noise_pkt = "5-20", "10-30"
        fp = "chrome"
    else:
        frag = {"packets":"tlshello","length":"20-50","interval":"10-30"}
        noise_delay, noise_pkt = "10-20", "10-20"
        fp = "chrome"
    stream = {
        "network": node.get("network","tcp"),
        "security": "tls",
        "tlsSettings": {"serverName": node.get("sni", node.get("host","")), "fingerprint": node.get("fp") or fp, "allowInsecure": str(node.get("allowInsecure","0")) in ("1","true","True")},
        "sockopt": {"dialerProxy": "fragment"}
    }
    net = node.get('network','tcp')
    if net == 'ws':
        stream["wsSettings"] = {"path": node.get('path','/'), "headers": {"Host": node.get('host_header') or node.get('sni','')}}
    elif net == 'grpc':
        stream["grpcSettings"] = {"serviceName": node.get('path','')}
    elif net == 'tcp':
        stream["tcpSettings"] = {"header": {"type":"none"}}
    proxy = {
        "protocol":"trojan","tag":"proxy",
        "settings":{"servers":[{"address":node["host"],"port":int(node["port"]),"password":node["uuid"]}]},
        "streamSettings": stream,
    }
    fragment_out = {"protocol":"freedom","tag":"fragment","settings":{"fragment":{"packets":frag["packets"],"length":frag["length"],"interval":frag["interval"],"maxSplit":"100"},"noises":[{"type":"rand","packet":noise_pkt,"delay":noise_delay}]}}
    return {"log":{"loglevel":"warning"},"inbounds":[{"listen":"127.0.0.1","port":10818,"protocol":"socks","settings":{"udp":True},"tag":"socks-in"}],"outbounds":[proxy, fragment_out, {"protocol":"freedom","tag":"direct"}],"routing":{"domainStrategy":"AsIs","rules":[{"type":"field","inboundTag":["socks-in"],"outboundTag":"proxy"}]}}

def test_once(link, mode="mobile_aggressive", timeout=20):
    v = parse_vless(link, require_secure=True)
    node = v
    if not node:
        node = parse_trojan(link)
    if not node:
        return {"ok":False,"error":"parse_failed","link_prefix":link[:60]}
    if node.get('protocol') == 'vless':
        cfg = make_config(node, mode)
    else:
        cfg = make_config_any(node, mode)
    tmp = Path(tempfile.mkdtemp(prefix="xraytest_"))
    cfg_path = tmp/"config.json"
    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    log_path = tmp/"xray.log"
    logf = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen([XRAY, "run", "-c", str(cfg_path)], stdout=logf, stderr=subprocess.STDOUT, text=True)
    try:
        time.sleep(3)
        if proc.poll() is not None:
            logf.close()
            detail = log_path.read_text(encoding="utf-8", errors="ignore")[-500:]
            return {"ok":False,"error":"xray_exit","detail":detail, "name":node.get("name"), "host":node.get("host"), "proto":node.get("protocol")}
        t0=time.time()
        rc, code, body = curl_via_socks("https://www.gstatic.com/generate_204", timeout=timeout)
        latency = round((time.time()-t0)*1000)
        if rc != 0 and code not in (200,204):
            logf.flush()
            detail = (body or "")[:200]
            return {"ok":False,"error":"generate_204_failed","detail":detail,"name":node.get("name"),"host":node.get("host")}
        rc2, code2, ip = curl_via_socks("https://api.ipify.org", timeout=timeout)
        exit_ip = ip.strip() if rc2 == 0 else ""
        foreign = ""
        rc3, code3, body3 = curl_via_socks("https://www.google.com/robots.txt", timeout=timeout)
        if rc3 == 0 and code3 == 200 and "User-agent" in body3:
            foreign = "google_ok"
        return {"ok": code in (200,204), "code":code, "latency_ms":latency, "exit_ip":exit_ip, "foreign":foreign, "name":node.get("name"), "host":node.get("host"), "proto": node.get("protocol")}
    finally:
        proc.terminate()
        try: proc.wait(timeout=5)
        except: proc.kill()
        try: logf.close()
        except: pass
        shutil.rmtree(tmp, ignore_errors=True)

if __name__ == "__main__":
    snap = json.loads(SNAP.read_text(encoding="utf-8"))
    links_all = snap.get("links", [])
    proto_filter = sys.argv[2] if len(sys.argv) > 2 else ""
    if proto_filter:
        links = [l for l in links_all if l.lower().startswith(proto_filter.lower()+"://")][:5]
    else:
        links = links_all[:5]
    mode = sys.argv[1] if len(sys.argv) > 1 else "mobile_aggressive"
    results = []
    for i,link in enumerate(links,1):
        print(f"=== {i}/{len(links)} mode={mode} ===")
        r = test_once(link, mode)
        r["link_prefix"] = link[:80]
        print(json.dumps(r, ensure_ascii=False))
        results.append(r)
    out = ROOT/"generated"/f"live_test_{mode}.json"
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    ok = sum(1 for r in results if r.get("ok"))
    print(f"SUMMARY {ok}/{len(results)} ok -> {out}")
