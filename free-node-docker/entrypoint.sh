#!/usr/bin/env bash
set -euo pipefail

UUID="${UUID:-}"
WS_PATH="${WS_PATH:-/ws}"
PORT="${PORT:-8080}"
TUNNEL_MODE="${TUNNEL_MODE:-direct}" # direct | argo
PUBLIC_HOST="${PUBLIC_HOST:-}"
EDGE_REGISTER_URL="${EDGE_REGISTER_URL:-}"
ADMIN_TOKEN="${ADMIN_TOKEN:-}"
NODE_NAME="${NODE_NAME:-TASKO-Free}"

if [[ -z "$UUID" ]]; then
  echo "[error] UUID env var is required" >&2
  exit 1
fi
if [[ "$WS_PATH" != /* ]]; then
  WS_PATH="/$WS_PATH"
fi

CONFIG_PATH="/tmp/xray-config.json"
cat > "$CONFIG_PATH" <<JSON
{
  "log": {"loglevel": "warning"},
  "inbounds": [
    {
      "listen": "127.0.0.1",
      "port": ${PORT},
      "protocol": "vless",
      "settings": {
        "clients": [{"id": "${UUID}"}],
        "decryption": "none"
      },
      "streamSettings": {
        "network": "ws",
        "wsSettings": {"path": "${WS_PATH}"}
      }
    }
  ],
  "outbounds": [{"protocol": "freedom"}]
}
JSON

echo "[info] starting xray on 127.0.0.1:${PORT}, path=${WS_PATH}, mode=${TUNNEL_MODE}"
/usr/local/bin/xray run -config "$CONFIG_PATH" &
XRAY_PID=$!

cleanup() {
  kill "$XRAY_PID" 2>/dev/null || true
  if [[ -n "${CF_PID:-}" ]]; then kill "$CF_PID" 2>/dev/null || true; fi
}
trap cleanup EXIT INT TERM

urlencode_path() {
  local s="$1" out="" c hex
  local i
  for ((i=0; i<${#s}; i++)); do
    c="${s:i:1}"
    case "$c" in
      [a-zA-Z0-9.~_/-]) out+="$c" ;;
      *) printf -v hex '%%%02X' "'$c"; out+="$hex" ;;
    esac
  done
  echo "$out"
}

make_vless_link() {
  local host="$1"
  local enc_path
  enc_path=$(urlencode_path "$WS_PATH")
  echo "vless://${UUID}@${host}:443?encryption=none&security=tls&type=ws&host=${host}&path=${enc_path}#${NODE_NAME}"
}

register_link() {
  local link="$1"
  if [[ -z "$EDGE_REGISTER_URL" || -z "$ADMIN_TOKEN" ]]; then
    echo "[warn] EDGE_REGISTER_URL or ADMIN_TOKEN not set; skipping registration" >&2
    return 0
  fi
  local payload
  payload=$(jq -nc --arg link "$link" '{link:$link}')
  local code
  code=$(curl -sS -o /tmp/argo-register.json -w "%{http_code}" \
    -X POST "$EDGE_REGISTER_URL" \
    -H "Content-Type: application/json" \
    -H "X-Admin-Token: ${ADMIN_TOKEN}" \
    --data "$payload" || true)
  if [[ "$code" == "200" ]]; then
    echo "[info] registered argo node in edge worker"
  else
    echo "[warn] edge registration failed, http=$code" >&2
  fi
}

if [[ "$TUNNEL_MODE" == "argo" ]]; then
  echo "[info] starting cloudflared quick tunnel..."
  CF_LOG="/tmp/cloudflared.log"
  : > "$CF_LOG"
  /usr/local/bin/cloudflared tunnel --url "http://127.0.0.1:${PORT}" --no-autoupdate 2>&1 | tee "$CF_LOG" &
  CF_PID=$!

  # wait for trycloudflare domain
  ARGO_HOST=""
  for _ in $(seq 1 60); do
    ARGO_HOST=$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' "$CF_LOG" | head -n1 | sed 's#https://##' || true)
    if [[ -n "$ARGO_HOST" ]]; then break; fi
    sleep 2
  done
  if [[ -z "$ARGO_HOST" ]]; then
    echo "[error] failed to detect trycloudflare.com domain" >&2
  else
    LINK=$(make_vless_link "$ARGO_HOST")
    echo "[info] ARGO_HOST=${ARGO_HOST}"
    echo "[info] VLESS_LINK=${LINK}"
    register_link "$LINK"
  fi

  wait "$XRAY_PID" "$CF_PID"
else
  if [[ -n "$PUBLIC_HOST" ]]; then
    LINK=$(make_vless_link "$PUBLIC_HOST")
    echo "[info] VLESS_LINK=${LINK}"
  else
    echo "[info] direct mode running. Set PUBLIC_HOST to print a public vless:// link."
  fi
  wait "$XRAY_PID"
fi
