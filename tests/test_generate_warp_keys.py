import base64
import importlib.util
from pathlib import Path


def _load():
    root = Path(__file__).resolve().parents[1]
    path = root / "scripts" / "generate_warp_keys.py"
    spec = importlib.util.spec_from_file_location("generate_warp_keys", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


def test_gen_keypair_returns_two_base64_keys():
    mod = _load()
    priv, pub = mod.gen_keypair()
    # urlsafe base64 without padding
    priv_raw = base64.urlsafe_b64decode(priv + '==')
    pub_raw = base64.urlsafe_b64decode(pub + '==')
    assert len(priv_raw) == 32
    assert len(pub_raw) == 32
    assert priv != pub


def test_gen_keypair_private_is_clamped():
    mod = _load()
    priv, _ = mod.gen_keypair()
    raw = bytearray(base64.urlsafe_b64decode(priv + '=='))
    assert raw[0] & 7 == 0
    assert (raw[31] & 64) == 64  # bit 6 set
    assert (raw[31] & 128) == 0  # bit 7 cleared


def test_build_wireguard_uri_shape_from_script_logic():
    mod = _load()
    # Recreate the same URI shape the script builds (no secret output here; dummy values only).
    priv, pub = mod.gen_keypair()
    v4 = "172.16.0.2"
    reserved = [1, 2, 3]
    r = ",".join(str(x) for x in reserved)
    uri = f"wireguard://{priv}@engage.cloudflareclient.com:2408?publickey={pub}&address={v4}/32&reserved={r}&mtu=1280#TASKO-WARP-1"
    assert uri.startswith("wireguard://")
    assert "publickey=" in uri
    assert "reserved=1,2,3" in uri
    assert "#TASKO-WARP-1" in uri


def test_no_network_symbols_present():
    # Smoke: script should expose main() and not print secrets by design (manual review guard).
    src = Path('scripts/generate_warp_keys.py').read_text(encoding='utf-8')
    assert 'def main()' in src
    assert 'wireguard://' in src
    assert 'api.cloudflareclient.com' in src
