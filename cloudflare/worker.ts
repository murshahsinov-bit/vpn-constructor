/**
 * TASKO VPN edge proxy.
 *
 * The Netrun worker stays the origin. This Worker mirrors public routes so a
 * backup domain is available without exposing admin or webhook endpoints.
 * No secrets belong in this file.
 */

interface Env {
  ORIGIN_URL?: string;
  CF_VLESS_EMERGENCY_LINK?: string;
  CF_WARP_WIREGUARD_LINK?: string;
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

function validUri(value: string | undefined, scheme: "vless" | "wireguard"): string {
  const link = (value || "").trim();
  if (!link.startsWith(`${scheme}://`)) return "";
  try {
    new URL(link);
    return link;
  } catch {
    return "";
  }
}

function renameLink(link: string, name: string): string {
  const hash = link.indexOf("#");
  const base = hash === -1 ? link : link.slice(0, hash);
  return `${base}#${encodeURIComponent(name)}`;
}

/** Резервные узлы добавляются только в подписки и только в конец. */
function injectFallbacks(body: string, path: string, env: Env): string {
  const emergency = validUri(env.CF_VLESS_EMERGENCY_LINK, "vless");
  const warp = validUri(env.CF_WARP_WIREGUARD_LINK, "wireguard");
  if (!emergency && !warp) return body;

  const lines = body.split(/\r?\n/).filter((line) => line.trim());
  if (!lines.length) return body;
  const has = (link: string) => lines.some((line) => line.includes(link.split("#")[0]));

  if (path === "/sub/incy.txt") {
    if (!emergency || has(emergency)) return body;
    if (lines.length >= 5) {
      lines[lines.length - 1] = renameLink(emergency, "Auto 5");
    } else {
      lines.push(renameLink(emergency, `Auto ${lines.length + 1}`));
    }
    return `${lines.join("\n")}\n`;
  }

  if (path === "/sub/auto_happ.txt") {
    if (warp && !has(warp)) lines.push(renameLink(warp, "Резерв · WARP"));
    if (emergency && !has(emergency)) {
      lines.push(renameLink(emergency, "Резерв · Текст/Telegram"));
    }
    return `${lines.join("\n")}\n`;
  }

  return body;
}

async function rewrittenResponse(
  upstream: Response,
  origin: URL,
  path: string,
  env: Env
): Promise<Response> {
  const body = await upstream.text();
  const headers = new Headers(upstream.headers);
  // Длина и кодировка относятся к исходному телу — после замены они недействительны.
  headers.delete("content-length");
  headers.delete("content-encoding");
  headers.delete("etag");
  const rewritten = injectFallbacks(rewritePublicUrls(body, origin), path, env);
  return new Response(rewritten, {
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
      return await rewrittenResponse(upstream, origin, path, env);
    } catch {
      return new Response("Origin unavailable", { status: 502 });
    }
  },
};
