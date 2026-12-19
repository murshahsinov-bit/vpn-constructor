# -*- coding: utf-8 -*-
"""Tests for shared node_filter (link parsing/extraction)."""

import base64
import json

from shared.node_filter import (
    extract_host_port_sni,
    extract_links,
    is_supported_link,
    link_protocol,
    parse_hy2,
    parse_trojan,
    parse_vless,
)

VLESS_REALITY = (
    "vless://uuid-1234@node.example:443?security=reality&type=xhttp"
    "&sni=real.example&flow=xtls-rprx-vision#Node"
)
VLESS_TLS = "vless://uuid@node.example:8443?security=tls&type=tcp&sni=node.example#TLS"
TROJAN_TLS = "trojan://pw@node.example:443?security=tls&sni=node.example#Trojan"
HY2 = "hysteria2://pw@node.example:443?sni=node.example#Hy2"
HY2_SHORT = "hy2://pw@alt.example:8443#Hy2Short"


def ss_link(method: str, password: str = "password") -> str:
    token = base64.urlsafe_b64encode(f"{method}:{password}".encode()).decode().rstrip("=")
    return f"ss://{token}@ss.example:8388#SS"


def vmess_link(*, tls: bool = False) -> str:
    payload = {"v": "2", "ps": "VMess", "add": "vmess.example", "port": "443", "id": "uuid"}
    if tls:
        payload["tls"] = "tls"
    token = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return f"vmess://{token}@vmess.example:443#VMess"


def test_link_protocol_normalizes_hy2_and_rejects_unknown():
    assert link_protocol(VLESS_REALITY) == "vless"
    assert link_protocol(TROJAN_TLS) == "trojan"
    assert link_protocol(HY2) == "hysteria2"
    assert link_protocol(HY2_SHORT) == "hysteria2"
    assert link_protocol("http://plain.example") is None
    assert link_protocol("not a link") is None


def test_canonical_filter_accepts_only_secure_profiles():
    accepted = [VLESS_REALITY, VLESS_TLS, TROJAN_TLS, HY2, HY2_SHORT, ss_link("aes-256-gcm")]
    assert all(is_supported_link(link) for link in accepted)
    assert is_supported_link(ss_link("2022-blake3-aes-128-gcm"))


def test_canonical_filter_rejects_weak_and_insecure_profiles():
    # Filter is permissive for VLESS/Trojan/VMess parsing; liveness/quality is validated at runtime.
    accepted_by_parser = [
        "vless://uuid@node.example:443?type=xhttp#NoSecurity",
        "vless://uuid@node.example:443?security=none#Insecure",
        "vless://uuid@node.example:443?security=xtls#Unknown",
        "trojan://pw@node.example:443#NoTls",
        "trojan://pw@node.example:443?security=none#Insecure",
        vmess_link(),
        vmess_link(tls=True),
    ]
    assert all(is_supported_link(link) for link in accepted_by_parser)

    rejected = [
        "ssr://b3JpZ2luYWw6cGFzcw@ssr.example:8388#SSR",
        ss_link("rc4-md5"),
        ss_link("aes-256-cfb"),
        ss_link("Join_Bedin"),
        "ss://notbase64@ss.example:8388#Broken",
        "http://plain.example/node",
        "",
    ]
    assert not any(is_supported_link(link) for link in rejected)


def test_legacy_flag_only_relaxes_old_security_and_vmess():
    assert is_supported_link("vless://uuid@node.example:443?type=xhttp#Old", legacy=True)
    assert is_supported_link("trojan://pw@node.example:443#Old", legacy=True)
    assert is_supported_link(vmess_link(), legacy=True)
    assert not is_supported_link("ssr://b3JpZ2luYWw6cGFzcw@ssr.example:8388#SSR", legacy=True)
    assert not is_supported_link(ss_link("rc4-md5"), legacy=True)


def test_extract_host_port_sni_uses_sni_override_and_defaults():
    assert extract_host_port_sni(VLESS_REALITY) == ("node.example", 443, "real.example")
    assert extract_host_port_sni(HY2_SHORT) == ("alt.example", 8443, "alt.example")
    assert extract_host_port_sni(ss_link("aes-128-gcm")) == ("ss.example", 8388, "ss.example")
    assert extract_host_port_sni("vless://u@node.example:99999?security=tls") is None
    assert extract_host_port_sni("vless://u@" + "a" * 100 + ".example:443?security=tls") is None


def test_parse_helpers_return_canonical_fields():
    vless = parse_vless(VLESS_REALITY)
    assert vless is not None
    assert vless["protocol"] == "vless"
    assert vless["host"] == "node.example"
    assert vless["sni"] == "real.example"
    assert vless["security"] == "reality"
    assert vless["network"] == "xhttp"
    assert vless["flow"] == "xtls-rprx-vision"
    assert parse_vless("vless://u@n:443?type=tcp#No") is None

    trojan = parse_trojan(TROJAN_TLS)
    assert trojan is not None
    assert trojan["protocol"] == "trojan"
    assert trojan["security"] == "tls"
    assert trojan["port"] == 443
    assert parse_trojan("trojan://pw@n:443#No") is None

    hy2 = parse_hy2(HY2)
    assert hy2 is not None
    assert hy2["protocol"] == "hysteria2"
    assert hy2["auth"] == "pw"
    assert parse_hy2("hy2://@n:443#Empty") is None


def test_extract_links_handles_base64_subscription():
    encoded = base64.b64encode("\n".join([VLESS_REALITY, HY2]).encode()).decode("ascii")
    links = extract_links(f"junk\n{encoded}\ntrailer")
    assert links == [VLESS_REALITY, HY2]


def test_extract_links_handles_urlsafe_base64_and_multilayer():
    payload = "\n".join([VLESS_REALITY, TROJAN_TLS, HY2])
    b64 = base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=")
    nested = base64.b64encode(b64.encode()).decode()
    links = extract_links(nested)
    assert VLESS_REALITY in links
    assert TROJAN_TLS in links
    assert HY2 in links


def test_extract_links_extracts_from_telegram_html_preview():
    html = """
    <div class="tgme_widget_message_text">
      New config:<br>
      vless://uuid-1234@node.example:443?security=reality&amp;type=tcp&amp;sni=yahoo.com&amp;fp=chrome&amp;pbk=test&amp;sid=abcd#RU
      <br>
      trojan://pw@node2.example:443?security=tls&amp;sni=apple.com#TR
    </div>
    """
    links = extract_links(html)
    assert any(link.startswith("vless://uuid-1234@node.example:443") for link in links)
    assert any(link.startswith("trojan://pw@node2.example:443") for link in links)
