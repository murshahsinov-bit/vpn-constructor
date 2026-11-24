"""Человеческие имена серверов для подписок.

Публичные подписки, из которых собирается `auto_all*.txt`, приходят с
рекламными названиями вида

    🇩🇪 Бесплатный VPN tg:VLESSFORU 🇩🇪 t.me/rjsxrd
    🌐 🔥Join+Telegram:@Farah_VPN🟣 12

В приложении и в Happ такие строки обрезаются до «Join+Telegram:@Farah_V…» и
выглядят как мусор. Поэтому воркер переписывает fragment каждой ссылки перед
выдачей: страна из флага, протокол и порядковый номер для одинаковых имён.

Модуль сознательно не трогает параметры подключения — только имя профиля.
"""

from __future__ import annotations

import re
from typing import Callable
from urllib.parse import quote, unquote, urlsplit, urlunsplit

try:  # запуск как пакет: python -m netrun_worker.app
    from .countries import COUNTRY_BY_CODE
except ImportError:  # запуск как скрипт из netrun_worker/
    from countries import COUNTRY_BY_CODE  # type: ignore[no-redef]

# Флаг -> страна. Полный список ISO 3166-1 alpha-2 с русскими названиями.
COUNTRY_BY_FLAG = COUNTRY_BY_CODE

# Короткие имена для частых направлений: в списке серверов «США» читается
# лучше, чем «Соединенные Штаты», а «Гонконг (САР)» — чем канцелярит.
COUNTRY_NAME_ALIASES = {
    "US": "США",
    "HK": "Гонконг",
    "MO": "Макао",
    "TW": "Тайвань",
    "KR": "Южная Корея",
    "KP": "Северная Корея",
    "MD": "Молдова",
    "CD": "Конго",
    "CG": "Конго",
    "TZ": "Танзания",
    "VG": "Британские Виргинские о-ва",
    "VI": "Виргинские о-ва США",
}


def country_name(code: str) -> str | None:
    """Русское название страны по коду (с короткими алиасами)."""
    return COUNTRY_NAME_ALIASES.get(code) or COUNTRY_BY_FLAG.get(code)

CountryLookup = Callable[[str], "str | None"]


PROTOCOL_BY_NETWORK = {
    "tcp": "TCP",
    "raw": "TCP",
    "xhttp": "XHTTP",
    "ws": "WS",
    "grpc": "gRPC",
    "h2": "HTTP/2",
    "http": "HTTP/2",
    "quic": "QUIC",
    "kcp": "mKCP",
}

_FLAG_RE = re.compile("[\U0001F1E6-\U0001F1FF]{2}")
_LINK_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://\S+$")
# Реклама, ссылки на каналы и служебные пометки в названиях.
_NOISE_RE = re.compile(
    r"(?:t\.me/\S+|@[A-Za-z0-9_]+|join\+?telegram|telegram|tg:|"
    r"бесплатн\w*\s*vpn|free\s*vpn|vpn|\[[^\]]*\]|cidr)",
    re.IGNORECASE,
)
# Оставляем буквы, цифры, пробелы и минимальную пунктуацию.
_KEEP_RE = re.compile(r"[^\w\s,.\-]")
_SPACES_RE = re.compile(r"\s+")

MAX_NAME = 26


def flag_code(text: str) -> str | None:
    """Двухбуквенный код страны из первого флага-эмодзи в строке."""
    match = _FLAG_RE.search(text or "")
    if not match:
        return None
    return "".join(chr(ord(char) - 0x1F1E6 + ord("A")) for char in match.group(0))


def flag_emoji(code: str) -> str:
    """«DE» -> 🇩🇪 (региональные индикаторы)."""
    if len(code) != 2 or not code.isalpha():
        return "🌐"
    return "".join(chr(0x1F1E6 + ord(char.upper()) - ord("A")) for char in code)



def _query_value(pairs: list[str], key: str) -> str:
    for item in pairs:
        name, _, value = item.partition("=")
        if name.strip().lower() == key:
            return unquote(value)
    return ""


def _protocol(pairs: list[str]) -> str:
    network = (_query_value(pairs, "type") or _query_value(pairs, "network")).strip().lower()
    if not network:
        network = "tcp"
    label = PROTOCOL_BY_NETWORK.get(network)
    if label:
        return label
    return network.upper()


def _clean(text: str) -> str:
    without_noise = _NOISE_RE.sub(" ", text or "")
    letters = _KEEP_RE.sub(" ", without_noise)
    collapsed = _SPACES_RE.sub(" ", letters).strip(" .,-")
    if not re.search(r"[^\W\d_]", collapsed):
        # Остались только цифры и знаки («🟣 12» из рекламного названия).
        return ""
    if len(collapsed) > MAX_NAME:
        cut = collapsed[:MAX_NAME]
        if " " in cut:
            cut = cut[: cut.rfind(" ")]
        collapsed = cut.strip(" .,-")
    return collapsed


def _host_label(netloc: str) -> str:
    host = netloc.rsplit("@", 1)[-1].split(":", 1)[0].strip().lower()
    if not host:
        return ""
    if re.fullmatch(r"[\d.]+", host) or ":" in host:
        return host  # IP-адрес: показываем как есть, он короче домена
    labels = [part for part in host.split(".") if part]
    if len(labels) >= 2:
        return ".".join(labels[-2:])
    return host


def pretty_name(link: str, country_lookup: CountryLookup | None = None) -> str | None:
    """Возвращает читаемое имя для ссылки или None, если это не share-ссылка.

    `country_lookup` (обычно `geoip.country_code`) определяет страну по IP,
    когда в названии источника нет флага: так «Сервер · 95.85.232.83»
    превращается в «🇳🇱 Нидерланды · XHTTP» и попадает в свою страну в списке.
    """
    parsed = urlsplit(link.strip())
    if not parsed.scheme or not parsed.netloc:
        return None
    pairs = [item for item in parsed.query.split("&") if item]
    remark = unquote(parsed.fragment or "")
    code = flag_code(remark)

    if code and code in COUNTRY_BY_FLAG:
        base = f"{_FLAG_RE.search(remark).group(0)} {country_name(code)}"
    else:
        base = ""
        if country_lookup is not None:
            host = (parsed.hostname or "").strip()
            country = country_lookup(host) if host else None
            if country and country in COUNTRY_BY_FLAG:
                base = f"{flag_emoji(country)} {country_name(country)}"
        if not base:
            base = _clean(_FLAG_RE.sub(" ", remark)) or _clean(remark)
            if not base:
                base = f"Сервер · {_host_label(parsed.netloc)}" if _host_label(parsed.netloc) else "Сервер"

    return f"{base} · {_protocol(pairs)}"


def prettify_subscription(
    text: bytes | str,
    country_lookup: CountryLookup | None = None,
) -> str:
    """Переписывает имена всех share-ссылок в подписке, сохраняя порядок."""
    raw = text.decode("utf-8", errors="replace") if isinstance(text, bytes) else text
    used: dict[str, int] = {}
    output: list[str] = []

    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or not _LINK_RE.match(stripped):
            output.append(line)
            continue
        name = pretty_name(stripped, country_lookup) or stripped
        count = used.get(name, 0) + 1
        used[name] = count
        unique = name if count == 1 else f"{name} {count}"
        parsed = urlsplit(stripped)
        rebuilt = urlunsplit(
            (parsed.scheme, parsed.netloc, parsed.path, parsed.query, quote(unique, safe=""))
        )
        output.append(rebuilt)

    return "\n".join(output) + ("\n" if output else "")
