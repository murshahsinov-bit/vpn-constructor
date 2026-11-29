# -*- coding: utf-8 -*-
"""HTTP-клиент к воркеру подписок.

Бот не подписывает лицензии сам: единственный владелец `LICENSE_SECRET` — воркер.
Бот лишь просит у него тарифы, триал и платные лицензии, поэтому секрет не нужно
копировать в ещё один сервис, а сроки и лимиты всегда совпадают с тем, что видит
приложение.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

try:  # запуск как пакет
    from .logging_safety import safe_text
except ImportError:  # запуск как скрипт
    from logging_safety import safe_text  # type: ignore[no-redef]


class WorkerError(RuntimeError):
    def __init__(self, message: str, status: int = 0, payload: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.payload = payload or {}


class WorkerClient:
    def __init__(
        self,
        base_url: str,
        admin_token: str = "",
        bot_token: str = "",
        timeout: float = 12.0,
        fallback_base_urls: tuple[str, ...] = (),
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.fallback_base_urls = tuple(
            str(url).strip().rstrip("/")
            for url in fallback_base_urls
            if str(url).strip()
        )
        self.admin_token = admin_token
        self.bot_token = bot_token
        self.timeout = timeout

    def _request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
        endpoints: list[str] = []
        for endpoint in (self.base_url, *self.fallback_base_urls):
            if endpoint and endpoint not in endpoints:
                endpoints.append(endpoint)
        last_exc: Exception | None = None
        for endpoint in endpoints:
            request = urllib.request.Request(
                f"{endpoint}{path}",
                data=data,
                method=method,
                headers={
                    "Accept": "application/json",
                    "User-Agent": "shieldvpn-billing-bot/1.0",
                    **({"Content-Type": "application/json"} if data else {}),
                    **(headers or {}),
                },
            )
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    return json.loads(response.read().decode("utf-8") or "{}")
            except urllib.error.HTTPError as exc:
                raw = exc.read().decode("utf-8", "replace")
                try:
                    payload = json.loads(raw or "{}")
                except ValueError:
                    payload = {"error": raw.strip()[:200]}
                raise WorkerError(
                    str(payload.get("error") or payload.get("message") or f"HTTP {exc.code}"),
                    status=exc.code,
                    payload=payload,
                ) from exc
            except (urllib.error.URLError, TimeoutError, ValueError) as exc:
                last_exc = exc
                continue
        raise WorkerError(
            f"worker is unreachable on {len(endpoints)} endpoints: {safe_text(last_exc)}"
        ) from last_exc

    def plans(self) -> dict[str, Any]:
        return self._request("GET", "/api/plans")

    def trial(self, device: str, device_id: str) -> dict[str, Any]:
        return self._request("POST", "/api/trial", {"device": device, "device_id": device_id})

    def issue(
        self, plan_id: str, device: str, extra_days: int = 0
    ) -> dict[str, Any]:
        # Воркер принимает либо админский секрет, либо токен самого бота:
        # на хостингах Free нет переменных окружения, а BOT_TOKEN
        # платформа подставляет сама — отдельный секрет хранить негде.
        if self.admin_token:
            headers = {"X-Admin-Token": self.admin_token}
        else:
            headers = {"X-Bot-Token": self.bot_token}
        body: dict[str, Any] = {"plan": plan_id, "device": device}
        if extra_days:
            body["extra_days"] = int(extra_days)
        return self._request(
            "POST",
            "/api/bot/issue" if not self.admin_token else "/api/admin/issue",
            body,
            headers,
        )

    def revoke(self, token: str) -> dict[str, Any]:
        """Отзывает выданную лицензию после возврата средств."""
        headers = (
            {"X-Admin-Token": self.admin_token}
            if self.admin_token
            else {"X-Bot-Token": self.bot_token}
        )
        return self._request(
            "POST",
            "/api/admin/revoke" if self.admin_token else "/api/bot/revoke",
            {"token": token},
            headers,
        )

    def license_info(self, token: str) -> dict[str, Any]:
        return self._request("GET", f"/api/license?token={token}")
