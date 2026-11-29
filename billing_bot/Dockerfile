# docker build -f billing_bot/Dockerfile .
# docker run --env-file billing_bot/.env shieldvpn-bot
FROM python:3.12-slim

WORKDIR /app
COPY billing_bot/ /app/

# Боту хватает стандартной библиотеки: pip install не нужен, образ собирается
# за секунды и не тянет уязвимые зависимости.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DATA_DIR=/app/data

RUN addgroup --system bot && adduser --system --ingroup bot bot \
    && mkdir -p /app/data && chown -R bot:bot /app

USER bot

CMD ["python", "handler.py"]
