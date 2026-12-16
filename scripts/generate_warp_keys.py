import base64,datetime,json,os,subprocess,sys
from urllib.parse import quote

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from cryptography.hazmat.primitives import serialization

API='https://api.cloudflareclient.com/v0a2158/reg'
UA='okhttp/3.12.1'

def gen_keypair():
    priv=X25519PrivateKey.generate()
    priv_bytes=priv.private_bytes(encoding=serialization.Encoding.Raw,format=serialization.PrivateFormat.Raw,encryption_algorithm=serialization.NoEncryption())
    pub_bytes=priv.public_key().public_bytes(encoding=serialization.Encoding.Raw,format=serialization.PublicFormat.Raw)
    return base64.b64encode(priv_bytes).decode(), base64.b64encode(pub_bytes).decode()

def _post_json(payload:dict, proxy:str|None)->dict:
    data=json.dumps(payload)
    if proxy and proxy.lower().startswith('socks5'):
                                                
        cmd=['curl.exe','-sS','--max-time','25','-X','POST',API,
             '-H',f'User-Agent: {UA}','-H','Content-Type: application/json',
             '--proxy',proxy,'--data-binary',data]
        p=subprocess.run(cmd,capture_output=True,text=True)
        if p.returncode!=0:
            raise RuntimeError(f'curl_failed:{p.returncode}')
        return json.loads(p.stdout)
                              
    import urllib.request
    req=urllib.request.Request(API,data=data.encode(),headers={'User-Agent':UA,'Content-Type':'application/json'})
    opener=urllib.request.build_opener()
    if proxy:
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({'https':proxy,'http':proxy}))
    with opener.open(req,timeout=25) as resp:
        return json.loads(resp.read().decode('utf-8','ignore'))

def register_one(proxy_url:str|None):
    priv_b64,pub_b64=gen_keypair()
    payload={
        'install_id':'',
        'tos':datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z'),
        'key':pub_b64,
        'fcm_token':'',
        'type':'Android',
        'locale':'en_US'
    }
    obj=_post_json(payload, proxy_url)
    cfg=obj.get('config') or {}
    peers=(cfg.get('peers') or [])
    peer_pub=''
    endpoint_host='engage.cloudflareclient.com'
    endpoint_port=2408
    if peers:
        p0=peers[0]
        peer_pub=p0.get('public_key') or ''
        ep=str(p0.get('endpoint') or '')
        if ep:
            hostport=ep.rsplit(':',1)
            endpoint_host=hostport[0]
            if len(hostport)>1 and hostport[1].isdigit():
                endpoint_port=int(hostport[1])
    addrs=((cfg.get('interface') or {}).get('addresses') or {})
    v4=str(addrs.get('v4') or '').strip()
    client_id=str(obj.get('config',{}).get('client_id') or obj.get('client_id') or '')
    reserved=''
    if client_id:
        try:
            raw=base64.b64decode(client_id + '==')
            if len(raw)>=3:
                reserved=f"{raw[0]},{raw[1]},{raw[2]}"
        except Exception:
            reserved=''
    if not (peer_pub and v4 and reserved):
        raise RuntimeError('missing_fields')
    pk_enc=quote(priv_b64,safe='')
    peer_enc=quote(peer_pub,safe='')
    uri=f"wireguard://{pk_enc}@{endpoint_host}:{endpoint_port}?publickey={peer_enc}&address={quote(v4+'/32',safe='')}&mtu=1280&reserved={quote(reserved,safe='')}#WARP"
    return uri

def main():
    # Minimal arg parsing (no secrets in args). Env vars take precedence where set.
    args = sys.argv[1:]
    proxy = os.environ.get('WARP_PROXY') or ''
    count = int(os.environ.get('WARP_COUNT', '12'))
    out_path = os.environ.get('WARP_OUT', '')
    i = 0
    while i < len(args):
        a = args[i]
        if a == '--count' and i + 1 < len(args):
            count = int(args[i + 1]); i += 2; continue
        if a == '--output' and i + 1 < len(args):
            out_path = args[i + 1]; i += 2; continue
        if a == '--proxy' and i + 1 < len(args):
            proxy = args[i + 1]; i += 2; continue
        if not a.startswith('-') and not proxy:
            proxy = a
        i += 1
    proxy = (proxy or '').strip() or None
    if count < 1:
        count = 1

    uris = []
    errors = 0
    for i in range(count):
        try:
            uri = register_one(proxy)
            uris.append(uri)
            print(f'generated={i+1}/{count}')
        except Exception as e:
            errors += 1
            name = type(e).__name__
            print(f'warn=key_failed index={i+1} err={name}')
    if not uris:
        print(f'generated=0/{count} errors={errors}')
        sys.exit(1)
    payload = '\n'.join(uris)
    if out_path:
        with open(out_path, 'w', encoding='utf-8') as f:
            f.write(payload)
        print(f'written_count={len(uris)}')
    if os.environ.get('WARP_UPLOAD') == '1':
        cmd = ['npx', '--yes', 'wrangler', 'secret', 'put', 'CF_WARP_WIREGUARD_LINKS', '--config', 'cloudflare/wrangler.toml']
        p = subprocess.run(cmd, input=payload.encode('utf-8'), capture_output=True)
        print('wrangler_exit=' + str(p.returncode))
        if p.returncode != 0:
            err = (p.stderr or b'').decode('utf-8', 'ignore')
            safe = ''.join(ch for ch in err if ord(ch) < 128)
            import re
            safe = re.sub(r'wireguard://\S+', 'REDACTED', safe)
            print('wrangler_err_tail=' + safe[-400:])
            sys.exit(2)
    else:
        print(f'ready_count={len(uris)}')

if __name__=='__main__':
    main()
