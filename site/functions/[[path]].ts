/**
 * Cloudflare Pages mirror for TASKO VPN edge.
 *
 * Deploy as a free Cloudflare Pages project. It transparently proxies requests
 * to the main edge worker, so a *.pages.dev URL can be used as a backup mirror.
 *
 * No secrets are stored here. Admin/webhook paths are not proxied.
 */

interface Env {
  ORIGIN_URL?: string;
}

const DEFAULT_ORIGIN = "https://taskovpn-edge.tabasaranbusinessman.workers.dev";

const BLOCKED_PATHS: RegExp[] = [
  /^\/api\/admin(?:\/|$)/,
  /^\/telegram\/webhook(?:\/|$)/,
];

const STRIP_HEADERS = new Set([
  "host",
  "cf-connecting-ip",
  "cf-ipcountry",
  "cf-ray",
  "x-forwarded-for",
  "x-forwarded-proto",
]);

function blocked(pathname: string): boolean {
  return BLOCKED_PATHS.some((re) => re.test(pathname));
}

function forwardedHeaders(headers: Headers): Headers {
  const result = new Headers();
  for (const [name, value] of headers.entries()) {
    if (!STRIP_HEADERS.has(name.toLowerCase())) result.set(name, value);
  }
  result.set("X-Forwarded-Source", "taskovpn-pages-mirror");
  return result;
}

export const onRequest: PagesFunction<Env> = async (context) => {
  const incoming = new URL(context.request.url);
  if (blocked(incoming.pathname)) {
    return new Response("Not found", { status: 404 });
  }
  if (context.request.headers.get("X-Tasko-Internal") === "1") {
    return context.next();
  }

  const origin = new URL(context.env.ORIGIN_URL || DEFAULT_ORIGIN);
  const target = new URL(incoming.pathname + incoming.search, origin);
  const method = context.request.method.toUpperCase();
  const body = method === "GET" || method === "HEAD" ? undefined : context.request.body;

  try {
    return await fetch(target.toString(), {
      method,
      headers: forwardedHeaders(context.request.headers),
      body,
      redirect: "manual",
    });
  } catch {
    return new Response("Origin unavailable", { status: 502 });
  }
};
