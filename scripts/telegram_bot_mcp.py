# -*- coding: utf-8 -*-
"""Локальный MCP-сервер Telegram через воркер TASKO VPN.

Прямые запросы к api.telegram.org с рабочего компьютера недоступны, поэтому
все вызовы Bot API уходят на `/api/admin/telegram` воркера Netrun. Токен бота
и админский токен остаются в окружении воркера и в `.secrets/netrun.env`,
в логи и ответы MCP не попадают.

Запуск: `python scripts/telegram_bot_mcp.py` (stdio, без сетевого порта).
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import requests
from mcp.server import MCPServer

ROOT = Path(__file__).resolve().parents[1]
SECRET_FILE = ROOT / ".secrets" / "netrun.env"


def _setting(name: str, default: str = "") -> str:
    """Значение из окружения или локального env-файла (без печати секретов)."""
    value = os.getenv(name, "").strip()
    if value:
        return value
    try:
        lines = SECRET_FILE.read_text(encoding="utf-8").splitlines()
    except OSError:
        return default
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, raw = line.split("=", 1)
        if key.strip() == name:
            return raw.strip().strip('"').strip("'")
    return default


BASE_URL = _setting(
    "PUBLIC_BASE_URL", "https://taskovpn-edge.tabasaranbusinessman.workers.dev"
).rstrip("/")
ADMIN_TOKEN = _setting("ADMIN_TOKEN") or _setting("BOT_TOKEN")
DEFAULT_CHAT = _setting("REQUIRED_CHANNEL_ID", "@taskovpn_official")

mcp = MCPServer("telegram")


def _call(method: str, params: dict[str, Any] | None = None) -> str:
    """Вызов Bot API со стороны воркера; возвращает короткий JSON-результат."""
    if not ADMIN_TOKEN:
        return "ошибка: ADMIN_TOKEN/BOT_TOKEN не найден в .secrets/netrun.env"
    payload = {"method": method, "params": params or {}}
    try:
        response = requests.post(
            f"{BASE_URL}/api/admin/telegram",
            json=payload,
            headers={"X-Admin-Token": ADMIN_TOKEN},
            timeout=45,
        )
        body = response.json()
    except (requests.RequestException, ValueError) as exc:
        return f"ошибка запроса к воркеру: {type(exc).__name__}"
    if response.status_code != 200 or not body.get("ok"):
        return f"ошибка Bot API ({response.status_code}): {body.get('error', 'unknown')}"
    return json.dumps(body.get("result"), ensure_ascii=False)[:8000]


def _chat(chat_id: str) -> dict[str, str]:
    return {"chat_id": (chat_id or "").strip() or DEFAULT_CHAT}


@mcp.tool()
def tg_get_chat(chat_id: str = "") -> str:
    """Информация о канале/чате: название, описание, число подписчиков."""
    return _call("getChat", _chat(chat_id))


@mcp.tool()
def tg_chat_stats(chat_id: str = "") -> str:
    """Количество подписчиков канала."""
    return _call("getChatMemberCount", _chat(chat_id))


@mcp.tool()
def tg_chat_admins(chat_id: str = "") -> str:
    """Список администраторов канала."""
    return _call("getChatAdministrators", _chat(chat_id))


@mcp.tool()
def tg_send_message(text: str, chat_id: str = "", html: bool = True) -> str:
    """Отправить текстовое сообщение в канал или чат."""
    params = _chat(chat_id)
    params["text"] = text
    if html:
        params["parse_mode"] = "HTML"
    return _call("sendMessage", params)


@mcp.tool()
def tg_send_photo(photo_url: str, caption: str = "", chat_id: str = "") -> str:
    """Отправить фото по публичной ссылке с подписью."""
    params = _chat(chat_id)
    params["photo"] = photo_url
    if caption:
        params["caption"] = caption
        params["parse_mode"] = "HTML"
    return _call("sendPhoto", params)


@mcp.tool()
def tg_edit_message(message_id: int, text: str, chat_id: str = "") -> str:
    """Изменить текст уже отправленного сообщения."""
    params = _chat(chat_id)
    params.update({"message_id": int(message_id), "text": text, "parse_mode": "HTML"})
    return _call("editMessageText", params)


@mcp.tool()
def tg_pin_message(message_id: int, chat_id: str = "") -> str:
    """Закрепить сообщение в канале."""
    params = _chat(chat_id)
    params.update({"message_id": int(message_id), "disable_notification": True})
    return _call("pinChatMessage", params)


@mcp.tool()
def tg_delete_message(message_id: int, chat_id: str = "") -> str:
    """Удалить сообщение."""
    params = _chat(chat_id)
    params["message_id"] = int(message_id)
    return _call("deleteMessage", params)


@mcp.tool()
def tg_set_title(title: str, chat_id: str = "") -> str:
    """Переименовать канал."""
    params = _chat(chat_id)
    params["title"] = title
    return _call("setChatTitle", params)


@mcp.tool()
def tg_set_description(description: str, chat_id: str = "") -> str:
    """Изменить описание канала."""
    params = _chat(chat_id)
    params["description"] = description
    return _call("setChatDescription", params)


@mcp.tool()
def tg_channel_post(text: str, photo_url: str = "", pin: bool = False) -> str:
    """Опубликовать пост в канале (опционально с фото и закрепом)."""
    if photo_url:
        raw = tg_send_photo(photo_url, text)
    else:
        raw = tg_send_message(text)
    if not pin:
        return raw
    try:
        result = json.loads(raw)
    except (TypeError, ValueError):
        return raw
    message_id = result.get("message_id") if isinstance(result, dict) else None
    if not message_id:
        return raw + " (не удалось закрепить: нет message_id)"
    return raw + "\n" + tg_pin_message(int(message_id))


if __name__ == "__main__":
    mcp.run()
