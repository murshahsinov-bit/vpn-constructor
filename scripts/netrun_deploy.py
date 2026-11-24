#!/usr/bin/env python3
"""Публикация netrun_worker на Netrun через публичный API.

Повторяет то, что делает `netrun-mcp` (пакет MCP для Cursor/Codex/Claude),
но без MCP-клиента: обмен ключа `nru_…` на access-токен, загрузка архива,
переменные окружения и ожидание сборки.

    $env:NETRUN_API_KEY = "nru_…"          # ключ со страницы netrun.io/mcp
    C:\\Python315\\python.exe scripts\\netrun_deploy.py --status
    C:\\Python315\\python.exe scripts\\netrun_deploy.py --zip netrun-worker.zip \\
        --env-file .secrets/netrun.env --comment "licensing + naming"

Ключ и значения секретов в репозиторий не попадают: ключ читается только из
окружения, значения — только из локального `.env`-файла (он в .gitignore).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import requests

API_URL = os.getenv("NETRUN_API_URL", "https://api.netrun.io/v1").rstrip("/")
CLIENT = "netrun-deploy/1.0"
TIMEOUT = 120


class NetrunError(RuntimeError):
    pass


class Netrun:
    def __init__(self, api_key: str) -> None:
        self.session = requests.Session()
        self.session.headers.update(
            {"Accept": "application/json", "X-Netrun-Client": CLIENT, "X-Lang": "ru"}
        )
        self._api_key = api_key
        self._token = ""

    def _exchange(self) -> str:
        response = self.session.post(
            f"{API_URL}/api-keys/exchange",
            headers={"Authorization": f"Bearer {self._api_key}"},
            timeout=TIMEOUT,
        )
        if response.status_code != 200:
            raise NetrunError(f"ключ не принят: {response.status_code} {response.text[:200]}")
        self._token = response.json()["access_token"]
        return self._token

    def request(self, method: str, path: str, **kwargs):
        if not self._token:
            self._exchange()
        extra = kwargs.pop("headers", {}) or {}
        response = self.session.request(
            method,
            f"{API_URL}{path}",
            headers={"Authorization": f"Bearer {self._token}", **extra},
            timeout=TIMEOUT,
            **kwargs,
        )
        if response.status_code == 401:  # токен протух — меняем ключ ещё раз
            self._exchange()
            response = self.session.request(
                method,
                f"{API_URL}{path}",
                headers={"Authorization": f"Bearer {self._token}", **extra},
                timeout=TIMEOUT,
                **kwargs,
            )
        if response.status_code >= 400:
            raise NetrunError(f"{method} {path}: {response.status_code} {response.text[:400]}")
        if response.status_code == 204 or not response.content:
            return {}
        if "json" in (response.headers.get("content-type") or ""):
            return response.json()
        return response.text

    def projects(self) -> list[dict]:
        return self.request("GET", "/projects")

    def project(self, project_id: int) -> dict:
        return self.request("GET", f"/projects/{project_id}")

    def env_files(self, project_id: int) -> dict:
        return self.request("GET", f"/projects/{project_id}/env-files")

    def upload(self, project_id: int, zip_path: Path, comment: str | None) -> dict:
        with zip_path.open("rb") as handle:
            files = {"files": ("project.zip", handle, "application/zip")}
            data = {"source_kind": "archive"}
            if comment:
                data["comment"] = comment[:200]
            return self.request("POST", f"/projects/{project_id}/code", data=data, files=files)

    def set_env(self, project_id: int, values: dict[str, str], redeploy: bool) -> dict:
        return self.request(
            "PUT",
            f"/projects/{project_id}/env-files",
            json={"set_keys": {".env": values}, "redeploy": redeploy},
        )

    def logs(self, project_id: int, tail: int = 80) -> str:
        response = self.request(
            "GET",
            f"/projects/{project_id}/logs",
            params={"follow": "false", "tail": str(tail)},
            headers={"Accept": "text/event-stream, text/plain, */*"},
        )
        return response if isinstance(response, str) else json.dumps(response)


def read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip()
    return values


def describe(project: dict) -> str:
    parts = [
        f"status={project.get('status')}",
        f"kind={project.get('app_kind')}",
        f"url={project.get('host_url') or '-'}",
    ]
    if project.get("last_error"):
        parts.append(f"error={project['last_error']}")
    return " ".join(parts)


def wait_for(api: Netrun, project_id: int, seconds: int) -> dict:
    deadline = time.time() + seconds
    project = api.project(project_id)
    while project.get("status") in {"queued", "building", "deploying", "pending"} and time.time() < deadline:
        time.sleep(5)
        project = api.project(project_id)
    return project


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip", default="netrun-worker.zip", help="архив с содержимым netrun_worker/")
    parser.add_argument("--project-id", type=int, help="id проекта в Netrun")
    parser.add_argument("--project-name", default="vpn-auth", help="имя проекта, если id не задан")
    parser.add_argument("--env-file", help="локальный файл KEY=VALUE с переменными окружения")
    parser.add_argument("--comment", help="комментарий к версии")
    parser.add_argument("--no-redeploy", action="store_true", help="сохранить env без перезапуска")
    parser.add_argument("--wait", type=int, default=300, help="сколько секунд ждать сборку")
    parser.add_argument("--status", action="store_true", help="только показать состояние")
    parser.add_argument("--logs", type=int, default=0, help="показать N последних строк логов")
    args = parser.parse_args()

    api_key = os.getenv("NETRUN_API_KEY", "").strip()
    if not api_key:
        print("NETRUN_API_KEY не задан (ключ создаётся на netrun.io/mcp)", file=sys.stderr)
        return 2

    api = Netrun(api_key)
    projects = api.projects()
    project = None
    if args.project_id:
        project = api.project(args.project_id)
    else:
        for item in projects:
            if item.get("name") == args.project_name:
                project = item
                break
    if project is None:
        print("проект не найден:", ", ".join(p.get("name", "?") for p in projects), file=sys.stderr)
        return 3

    project_id = int(project["id"])
    print(f"проект: {project.get('name')} id={project_id} {describe(project)}")
    if args.status:
        if args.logs:
            print(api.logs(project_id, args.logs))
        return 0

    if args.env_file:
        values = read_env_file(Path(args.env_file))
        if not values:
            print("в env-файле нет значений", file=sys.stderr)
            return 4
        api.set_env(project_id, values, redeploy=False)
        print("переменные сохранены:", ", ".join(sorted(values)))

    zip_path = Path(args.zip)
    if not zip_path.exists():
        print(f"нет архива {zip_path}", file=sys.stderr)
        return 5
    api.upload(project_id, zip_path, args.comment)
    print(f"загружено: {zip_path} ({zip_path.stat().st_size} байт)")

    if args.env_file and not args.no_redeploy:
        api.set_env(project_id, read_env_file(Path(args.env_file)), redeploy=True)
        print("проект перезапускается с новыми переменными")

    final = wait_for(api, project_id, args.wait)
    print("итог:", describe(final))
    if final.get("status") == "failed":
        print(api.logs(project_id, 80))
        return 6
    if args.logs:
        print(api.logs(project_id, args.logs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
