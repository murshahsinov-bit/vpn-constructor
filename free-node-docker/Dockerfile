FROM alpine:3.20

RUN apk add --no-cache ca-certificates curl bash jq unzip

# Install Xray-core
ARG XRAY_VERSION=latest
RUN set -eux; \
    arch="$(apk --print-arch)"; \
    case "$arch" in \
      x86_64) xarch="64" ;; \
      aarch64) xarch="arm64-v8a" ;; \
      *) echo "unsupported arch: $arch" >&2; exit 1 ;; \
    esac; \
    if [ "$XRAY_VERSION" = "latest" ]; then \
      url="https://github.com/XTLS/Xray-core/releases/latest/download/Xray-linux-${xarch}.zip"; \
    else \
      url="https://github.com/XTLS/Xray-core/releases/download/${XRAY_VERSION}/Xray-linux-${xarch}.zip"; \
    fi; \
    curl -fsSL "$url" -o /tmp/xray.zip; \
    unzip -q /tmp/xray.zip -d /usr/local/bin; \
    chmod +x /usr/local/bin/xray; \
    rm -f /tmp/xray.zip

# Install cloudflared
ARG CLOUDFLARED_VERSION=latest
RUN set -eux; \
    arch="$(apk --print-arch)"; \
    case "$arch" in \
      x86_64) carch="amd64" ;; \
      aarch64) carch="arm64" ;; \
      *) echo "unsupported arch: $arch" >&2; exit 1 ;; \
    esac; \
    if [ "$CLOUDFLARED_VERSION" = "latest" ]; then \
      url="https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-${carch}"; \
    else \
      url="https://github.com/cloudflare/cloudflared/releases/download/${CLOUDFLARED_VERSION}/cloudflared-linux-${carch}"; \
    fi; \
    curl -fsSL "$url" -o /usr/local/bin/cloudflared; \
    chmod +x /usr/local/bin/cloudflared

WORKDIR /app
COPY entrypoint.sh /app/entrypoint.sh
RUN chmod +x /app/entrypoint.sh

ENV PORT=8080 \
    WS_PATH=/ws \
    TUNNEL_MODE=direct

EXPOSE 8080
ENTRYPOINT ["/app/entrypoint.sh"]
