# -*- coding: utf-8 -*-
"""Собирает `netrun_worker/countries.py`: ISO-код страны -> русское название.

Данные берутся из публичного списка umpirsky/country-list (MIT). Скрипт нужен,
чтобы названия стран не приходилось править вручную: воркер и приложение
показывают одно и то же имя для одного и того же кода.

Запуск: C:\\Python315\\python.exe scripts\\build_country_names.py
"""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path

SOURCE = "https://raw.githubusercontent.com/umpirsky/country-list/master/data/ru/country.json"
TARGET = Path(__file__).resolve().parent.parent / "netrun_worker" / "countries.py"

HEADER = '''# -*- coding: utf-8 -*-
"""ISO 3166-1 alpha-2 -> русское название страны.

Сгенерировано `scripts/build_country_names.py` из umpirsky/country-list (MIT).
Править вручную не нужно: перезапустите скрипт, если нужен свежий список.
"""

from __future__ import annotations

COUNTRY_BY_CODE: dict[str, str] = {
'''


def main() -> None:
    with urllib.request.urlopen(SOURCE, timeout=60) as response:
        data = json.loads(response.read().decode("utf-8"))
    lines = [f'    "{code}": "{name}",\n' for code, name in sorted(data.items())]
    TARGET.write_text(HEADER + "".join(lines) + "}\n", encoding="utf-8")
    print(f"{TARGET}: {len(data)} стран")


if __name__ == "__main__":
    main()
