#!/bin/sh
# TASKO VPN free node installer for Serv00/CT8 (FreeBSD user shell).
# No secrets are stored in repo. Pass secrets via env vars.
set -eu

UUID="${UUID:-}"
WS_PATH="${WS_PATH:-/ws}"
PORT="${PORT:-8080}"
TUNNEL_MODE="${TUNNEL_MODE:-argo}"   # argo | direct
EDGE_REGISTER_URL="${EDGE_REGISTER_URL:-}"
ADMIN_TOKEN="${ADMIN_TOKEN:-}"
NODE_NAME="${NODE_NAME:-TASKO-Free}"
BASE_DIR="${HOME}/taskovpn-node"
BIN_DIR="${BASE_DIR}/bin"
LOG_DIR="${BASE_DIR}/logs"
CFG="${BASE_DIR}/xray.json"

if [ -z "$UUID" ]; then
  echo "[error] UUID is required" >&2
  exit 1
fi
case "$WS_PATH" in /*) ;; *) WS_PATH="/$WS_PATH" ;; esac

mkdir -p "$BIN_DIR" "$LOG_DIR"

ARCH=$(uname -m)
case "$ARCH" in
  amd64|x86_64) XRAY_ARCH="64"; CF_ARCH="amd64" ;;
  arm64|aarch64) XRAY_ARCH="arm64-v8a"; CF_ARCH="arm64" ;;
  *) echo "[error] unsupported arch: $ARCH" >&2; exit 1 ;;
esac

# Xray
if [ ! -x "$BIN_DIR/xray" ]; then
  echo "[info] downloading xray..."
  curl -fsSL "https://github.com/XTLS/Xray-core/releases/latest/download/Xray-freebsd-${XRAY_ARCH}.zip" -o "$BASE_DIR/xray.zip"
  unzip -oq "$BASE_DIR/xray.zip" -d "$BIN_DIR"
  chmod +x "$BIN_DIR/xray" || true
  rm -f "$BASE_DIR/xray.zip"
fi

# cloudflared (for argo mode)
if [ "$TUNNEL_MODE" = "argo" ] && [ ! -x "$BIN_DIR/cloudflared" ]; then
  echo "[info] downloading cloudflared..."
  curl -fsSL "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-freebsd-${CF_ARCH}.tgz" -o "$BASE_DIR/cloudflared.tgz" \
    || curl -fsSL "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-${CF_ARCH}" -o "$BIN_DIR/cloudflared"
  if [ -f "$BASE_DIR/cloudflared.tgz" ]; then
    tar -xzf "$BASE_DIR/cloudflared.tgz" -C "$BIN_DIR" || true
    rm -f "$BASE_DIR/cloudflared.tgz"
  fi
  chmod +x "$BIN_DIR/cloudflared" || true
fi

cat > "$CFG" <<JSON
{
  "log": {"loglevel": "warning"},
  "inbounds": [{
    "listen": "127.0.0.1",
    "port": ${PORT},
    "protocol": "vless",
    "settings": {"clients": [{"id": "${UUID}"}], "decryption": "none"},
    "streamSettings": {"network": "ws", "wsSettings": {"path": "${WS_PATH}"}}
  }],
  "outbounds": [{"protocol": "freedom"}]
}
JSON

cat > "$BASE_DIR/run.sh" <<'RUN'
#!/bin/sh
set -eu
BASE_DIR="${HOME}/taskovpn-node"
BIN_DIR="$BASE_DIR/bin"
LOG_DIR="$BASE_DIR/logs"
CFG="$BASE_DIR/xray.json"
ENV_FILE="$BASE_DIR/.env"
[ -f "$ENV_FILE" ] && . "$ENV_FILE"

UUID="${UUID:-}"
WS_PATH="${WS_PATH:-/ws}"
PORT="${PORT:-8080}"
TUNNEL_MODE="${TUNNEL_MODE:-argo}"
EDGE_REGISTER_URL="${EDGE_REGISTER_URL:-}"
ADMIN_TOKEN="${ADMIN_TOKEN:-}"
NODE_NAME="${NODE_NAME:-TASKO-Free}"

pgrep -f "$BIN_DIR/xray run -config $CFG" >/dev/null 2>&1 || nohup "$BIN_DIR/xray" run -config "$CFG" >> "$LOG_DIR/xray.log" 2>&1 &

if [ "$TUNNEL_MODE" = "argo" ]; then
  if ! pgrep -f "cloudflared tunnel --url http://127.0.0.1:${PORT}" >/dev/null 2>&1; then
    nohup "$BIN_DIR/cloudflared" tunnel --url "http://127.0.0.1:${PORT}" --no-autoupdate >> "$LOG_DIR/cloudflared.log" 2>&1 &
    sleep 15
  fi
  HOST=$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' "$LOG_DIR/cloudflared.log" | tail -n1 | sed 's#https://##' || true)
  if [ -n "$HOST" ] && [ -n "$EDGE_REGISTER_URL" ] && [ -n "$ADMIN_TOKEN" ]; then
    ENC_PATH=$(printf '%s' "$WS_PATH" | sed 's#/#%2F#g')
    LINK="vless://${UUID}@${HOST}:443?encryption=none&security=tls&type=ws&host=${HOST}&path=${ENC_PATH}#${NODE_NAME}"
    curl -sS -X POST "$EDGE_REGISTER_URL" -H "Content-Type: application/json" -H "X-Admin-Token: ${ADMIN_TOKEN}" --data "{\"link\":\"$LINK\"}" >/dev/null 2>&1 || true
    echo "$LINK" > "$LOG_DIR/current_link.txt"
  fi
fi
RUN
chmod +x "$BASE_DIR/run.sh"

# Save env (permissions restricted)
umask 077
cat > "$BASE_DIR/.env" <<ENV
UUID="$UUID"
WS_PATH="$WS_PATH"
PORT="$PORT"
TUNNEL_MODE="$TUNNEL_MODE"
EDGE_REGISTER_URL="$EDGE_REGISTER_URL"
ADMIN_TOKEN="$ADMIN_TOKEN"
NODE_NAME="$NODE_NAME"
ENV
umask 022

# Cron: check every 5 minutes
CRON_LINE="*/5 * * * * $BASE_DIR/run.sh >/dev/null 2>&1"
(crontab -l 2>/dev/null | grep -v "$BASE_DIR/run.sh" || true; echo "$CRON_LINE") | crontab -

"$BASE_DIR/run.sh"
echo "[ok] TASKO VPN node installed in $BASE_DIR"
echo "[ok] cron installed (every 5 min). Logs: $LOG_DIR"
