# Аварийный VLESS Worker (только ручной резерв)

Этот каталог описывает отдельный Cloudflare Worker для аварийного доступа
к текстовым сайтам и Telegram. Он **не смешивается** с публичным reverse-proxy
`taskovpn-edge` (`cloudflare/`): у того whitelist публичных роутов и закрытые
`api/admin`/webhook.

## Важные ограничения

- Бесплатный план Cloudflare Workers: **100 000 запросов в сутки**. Аварийный
  узел предназначен только для текста/Telegram и ручного переключения.
- **Никогда** не ставить этот узел на `Auto 1`. Его ссылка добавляется
  строго последним: `Auto 5` в `/sub/incy.txt` и конец `/sub/auto_happ.txt`
  с пометкой «Резерв · Текст/Telegram».
- Для iOS INCY общий фильтр разрешает только `vless + tcp + reality + vision`;
  emergency-узел добавляется отдельным кодом в обход фильтра.
- Никаких AmneziaWG, VPS, Oracle Cloud и `install_amneziawg.sh`.

## Развёртывание

1. В Cloudflare Dashboard создайте отдельный Worker, например
   `taskovpn-emergency-vless` (или `wrangler deploy` из
   `cloudflare-emergency-vless/`).
2. Используйте открытый шаблон VLESS-over-WebSocket, например
   <https://github.com/cmliu/edgetunnel> (`_worker.js`) или
   <https://github.com/Cloudflare_vless_trojan>. Проверьте лицензию и код
   перед использованием.
3. Сгенерируйте свой UUIDv4 и секретный путь. Храните их только в
   Cloudflare Secrets / переменных (`UUID`, `ADMIN`, `PATH`), **не** в репозитории.
4. Привяжите Worker к домену (`workers.dev` или свой домен). Получите
   HTTPS-хост, например `taskovpn-emergency-vless.<account>.workers.dev`.
5. Соберите итоговую ссылку вида:
   `vless://<UUID>@<host>:443?encryption=none&security=tls&type=ws&host=<host>&path=%2F<secret>#Резерв%20·%20Текст%2FTelegram`.
6. Запишите эту ссылку в переменную окружения Netrun `CF_VLESS_EMERGENCY_LINK`
   (Secrets панели `5849`). После деплоя воркера подписки автоматически
   получат узел `Auto 5`.
7. Проверьте: `GET /sub/incy.txt?token=<валидная лицензия>` — 5 профилей,
   последний с именем `Auto 5` и вашим VLESS WS; `Auto 1` остаётся обычным
   TCP+Reality+Vision узлом.

## Откат

Удалите или очистите `CF_VLESS_EMERGENCY_LINK` в Netrun. Подписки вернутся
к обычным 4–5 узлам без Cloudflare-резерва.

## Опциональный WARP fallback (Android)

Переменная `CF_WARP_WIREGUARD_LINK` принимает только стандартный `wireguard://`
URI, совместимый с Xray-core. Он добавляется в конец общего Android-пула
`/sub/auto_happ.txt`, но **не** попадает в `/sub/incy.txt`. Никаких `.conf`
и AmneziaWG. Генератор ключей на `cloudflareclient.com` в эту итерацию не
встраивался: ключ предоставляется пользователем и хранится только в Secrets Netrun.
