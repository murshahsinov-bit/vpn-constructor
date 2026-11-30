/**
 * TASKO VPN edge proxy.
 *
 * The Netrun worker stays the origin. This Worker mirrors public routes so a
 * backup domain is available without exposing admin or webhook endpoints.
 * No secrets belong in this file.
 */

interface Env {
  ORIGIN_URL?: string;
}

const DEFAULT_ORIGIN = "https://vpn-auth.de1.netrun.io";
const EDGE_BASE_URL = "https://taskovpn-edge.tabasaranbusinessman.workers.dev";

const BLOCKED_PATHS: RegExp[] = [
  /^\/api\/admin(?:\/|$)/,
  /^\/telegram\/webhook(?:\/|$)/,
];

const GET_PATHS: RegExp[] = [
  /^\/$/,
  /^\/healthz$/,
  /^\/api\/plans$/,
  /^\/api\/version$/,
  /^\/api\/license$/,
  /^\/sub\//,
  /^\/download(?:\/|$)/,
  /^\/styles\.css$/,
  /^\/app\.js$/,
  /^\/icon\.png$/,
  /^\/og\.png$/,
  /^\/vendor\//,
  /^\/robots\.txt$/,
  /^\/sitemap\.xml$/,
  /^\/static\//,
  /^\/assets\//,
];

const POST_PATHS: RegExp[] = [
  /^\/api\/trial$/,
  /^\/api\/activate(?:\/|$)/,
];

const STRIP_HEADERS = new Set([
  "host",
  "cf-connecting-ip",
  "cf-ipcountry",
  "cf-ray",
  "x-forwarded-for",
  "x-forwarded-proto",
]);

function matches(patterns: RegExp[], path: string): boolean {
  return patterns.some((pattern) => pattern.test(path));
}

function isAllowed(path: string, method: string): boolean {
  if (matches(BLOCKED_PATHS, path)) return false;
  if (method === "GET" || method === "HEAD") return matches(GET_PATHS, path);
  if (method === "POST") return matches(POST_PATHS, path);
  return false;
}

function forwardedHeaders(headers: Headers): Headers {
  const result = new Headers();
  for (const [name, value] of headers.entries()) {
    if (!STRIP_HEADERS.has(name.toLowerCase())) result.set(name, value);
  }
  result.set("X-Forwarded-Source", "taskovpn-edge");
  return result;
}

function isRewritable(headers: Headers): boolean {
  const contentType = (headers.get("content-type") || "").toLowerCase();
  return (
    contentType.includes("application/json") ||
    contentType.includes("text/plain") ||
    contentType.includes("text/html")
  );
}

/** Публичные ответы edge всегда ссылаются на edge, даже если origin ещё отдаёт старый URL. */
function rewritePublicUrls(body: string, origin: URL): string {
  return body.split(origin.origin).join(EDGE_BASE_URL);
}

async function rewrittenResponse(upstream: Response, origin: URL): Promise<Response> {
  const body = await upstream.text();
  const headers = new Headers(upstream.headers);
  // Длина и кодировка относятся к исходному телу — после замены они недействительны.
  headers.delete("content-length");
  headers.delete("content-encoding");
  headers.delete("etag");
  return new Response(rewritePublicUrls(body, origin), {
    status: upstream.status,
    statusText: upstream.statusText,
    headers,
  });
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const incoming = new URL(request.url);
    const path = incoming.pathname;

    if (!isAllowed(path, request.method)) {
      return new Response("Not found", { status: 404 });
    }

    const origin = new URL(env.ORIGIN_URL || DEFAULT_ORIGIN);
    const target = new URL(path + incoming.search, origin);
    const body = request.method === "GET" || request.method === "HEAD" ? undefined : request.body;

    try {
      const upstream = await fetch(target.toString(), {
        method: request.method,
        headers: forwardedHeaders(request.headers),
        body,
        redirect: "manual",
      });
      if (
        request.method === "HEAD" ||
        !upstream.body ||
        !isRewritable(upstream.headers)
      ) {
        return upstream;
      }
      return await rewrittenResponse(upstream, origin);
    } catch {
      return new Response("Origin unavailable", { status: 502 });
    }
  },
};
