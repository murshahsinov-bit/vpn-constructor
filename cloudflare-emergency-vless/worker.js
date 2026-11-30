/*
 * Placeholder ONLY. Deploy the official open-source VLESS-over-WebSocket
 * template (for example cmliu/edgetunnel or Cloudflare_vless_trojan) as a
 * SEPARATE Worker. Do not paste real UUIDs or secret paths into this file.
 *
 * Use the Workers dashboard or `wrangler secret put UUID` for credentials.
 * The final vless:// link goes to CF_VLESS_EMERGENCY_LINK in the Netrun
 * worker environment, never into the repository.
 */
export default {
  async fetch() {
    return new Response(
      "TASKO VPN emergency VLESS worker is not configured.\nDeploy an open-source VLESS WS template here and set CF_VLESS_EMERGENCY_LINK separately.",
      { status: 503, headers: { "content-type": "text/plain; charset=utf-8" } },
    );
  },
};
