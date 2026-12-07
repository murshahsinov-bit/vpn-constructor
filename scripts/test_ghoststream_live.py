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
        }
    except Exception:
        return None


def parse_hysteria2(link):
    try:
        u = urlsplit(link.strip())
        if u.scheme.lower() not in ('hysteria2', 'hy2'):
            return None
        auth = unquote(u.username or '')
        if u.password:
            auth = auth + ':' + unquote(u.password)
        host = u.hostname or ''
        port = u.port or 443
        q = dict(parse_qsl(u.query, keep_blank_values=True))
        name = unquote(u.fragment or '')
        alpn = [x for x in (q.get('alpn', 'h3').split(',')) if x]
        return {
            'protocol': 'hysteria2',
            'auth': auth,
            'host': host,
            'port': port,
            'name': name,
            'sni': q.get('sni') or q.get('peer') or host,
            'insecure': str(q.get('insecure', '0')).lower() in ('1', 'true', 'yes'),
            'obfs': q.get('obfs', ''),
            'obfs_password': q.get('obfs-password') or q.get('obfs_password') or '',
            'alpn': alpn,
        }
    except Exception:
        return None

def make_config_hy2(node):
    tls = {"serverName": node.get("sni") or node.get("host", ""), "alpn": node.get("alpn") or ["h3"]}
    stream = {
        "network": "hysteria2",
        "security": "tls",
        "tlsSettings": tls,
    }
    proxy = {
        "protocol": "hysteria2",
        "tag": "proxy",
        "settings": {
            "servers": [{
                "address": node["host"],
                "port": int(node["port"]),
                "password": node.get("auth", ""),
            }]
        },
        "streamSettings": stream,
    }
    return {
        "log": {"loglevel": "warning"},
        "inbounds": [{"listen": "127.0.0.1", "port": 10818, "protocol": "socks", "settings": {"udp": True}, "tag": "socks-in"}],
        "outbounds": [proxy, {"protocol": "freedom", "tag": "direct"}],
        "routing": {"domainStrategy": "AsIs", "rules": [{"type": "field", "inboundTag": ["socks-in"], "outboundTag": "proxy"}]},
    }


def make_config_any(node, mode="mobile_aggressive"):
    proto = node.get('protocol')
    if proto == 'vless':
        return make_config(node, mode)
    if proto == 'hysteria2':
        return make_config_hy2(node)
            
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
        "tlsSettings": {"serverName": node.get("sni", node.get("host","")), "fingerprint": node.get("fp") or fp},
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

def test_hy2_with_knife(link, node, timeout=20):
    knife = os.getenv("XRAY_KNIFE_BIN") or shutil.which("xray-knife") or shutil.which("xray-knife.exe")
    if not knife:
        return None
    tmp = Path(tempfile.mkdtemp(prefix="knifehy2_"))
    try:
        links_path = tmp / "links.txt"
        results_path = tmp / "results.json"
        links_path.write_text(link.strip() + "\n", encoding="utf-8")
        cmd = [knife, "http", "-f", str(links_path), "-t", "1", "-o", str(results_path), "-x", "json", "--sort",
               "--timeout", str(max(5000, timeout * 1000)), "--mdelay", "1200", "--check-preset", "google"]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=max(30, timeout + 20))
        if results_path.exists():
            raw = json.loads(results_path.read_text(encoding="utf-8"))
            items = raw.get("results", []) if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
            for item in items:
                status = str(item.get("status", "")).strip().lower()
                if status in {"passed", "semi-passed"}:
                    lat = item.get("latency_ms") or item.get("latency") or item.get("delay_ms")
                    return {"ok": True, "code": 204, "latency_ms": lat, "exit_ip": "", "foreign": "knife_google_ok",
                            "name": node.get("name"), "host": node.get("host"), "proto": node.get("protocol")}
            return {"ok": False, "error": "knife_not_passed", "name": node.get("name"), "host": node.get("host"), "proto": node.get("protocol"),
                    "detail": (proc.stdout or proc.stderr or "")[-300:]}
        return {"ok": False, "error": "knife_no_result", "name": node.get("name"), "host": node.get("host"), "proto": node.get("protocol"),
                "detail": (proc.stdout or proc.stderr or "")[-300:]}
    except Exception as e:
        return {"ok": False, "error": "knife_error", "name": node.get("name"), "host": node.get("host"), "proto": node.get("protocol"), "detail": str(e)[:300]}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_once(link, mode="mobile_aggressive", timeout=20):
    v = parse_vless(link, require_secure=True)
    node = v
    if not node:
        node = parse_trojan(link)
    if not node:
        node = parse_hysteria2(link)
    if not node:
        return {"ok":False,"error":"parse_failed","link_prefix":link[:60]}

                                                                          
    if node.get('protocol') == 'hysteria2':
        knife_res = test_hy2_with_knife(link, node, timeout=timeout)
                                                                                            
        if knife_res is not None:
            return knife_res

    if node.get('protocol') == 'vless':
        cfg = make_config(node, mode)
    else:
        cfg = make_config_any(node, mode)
    xray_bin = XRAY if os.path.exists(XRAY) else (shutil.which("xray") or shutil.which("xray.exe"))
    if not xray_bin:
        return {"ok":False,"error":"xray_not_found","name":node.get("name"),"host":node.get("host"),"proto":node.get("protocol")}
    tmp = Path(tempfile.mkdtemp(prefix="xraytest_"))
    cfg_path = tmp/"config.json"
    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    log_path = tmp/"xray.log"
    logf = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen([xray_bin, "run", "-c", str(cfg_path)], stdout=logf, stderr=subprocess.STDOUT, text=True)
    try:
        time.sleep(3)
        if proc.poll() is not None:
            logf.close()
            detail = log_path.read_text(encoding="utf-8", errors="ignore")[-500:]
                                                                 
            if node.get('protocol') == 'hysteria2':
                knife_res = test_hy2_with_knife(link, node, timeout=timeout)
                if knife_res is not None:
                    return knife_res
            return {"ok":False,"error":"xray_exit","detail":detail, "name":node.get("name"), "host":node.get("host"), "proto":node.get("protocol")}
        t0=time.time()
        rc, code, body = curl_via_socks("https://www.gstatic.com/generate_204", timeout=timeout)
        latency = round((time.time()-t0)*1000)
        if rc != 0 and code not in (200,204):
            logf.flush()
            detail = (body or "")[:200]
            return {"ok":False,"error":"generate_204_failed","detail":detail,"name":node.get("name"),"host":node.get("host"),"proto":node.get("protocol")}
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
