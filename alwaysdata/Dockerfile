FROM node:20-slim

WORKDIR /app

# Copy only the server file (no npm deps required)
COPY vless-ws.js ./vless-ws.js

# HF Spaces commonly uses port 7860; allow override via PORT env var.
ENV NODE_ENV=production
ENV WS_PATH=/ws
ENV PORT=7860

EXPOSE 7860

CMD ["node", "vless-ws.js"]
