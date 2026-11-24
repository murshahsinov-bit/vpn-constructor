#!/usr/bin/env python3
"""Точка входа для Bothost: `python main.py`.

Bothost ищет `main.py` в корне архива/репозитория. Вся логика остаётся в
`handler.py`, чтобы тот же код можно было запускать как `python -m billing_bot.handler`
локально и в Netrun. Зависимостей нет — только стандартная библиотека Python,
поэтому лимита Free-тарифа (256 МБ) хватает с запасом.
"""

from __future__ import annotations

import logging

from handler import build_bot_from_env


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    build_bot_from_env().run()


if __name__ == "__main__":
    main()
