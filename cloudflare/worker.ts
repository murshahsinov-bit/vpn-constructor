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
      return await fetch(target.toString(), {
        method: request.method,
        headers: forwardedHeaders(request.headers),
        body,
        redirect: "manual",
      });
    } catch {
      return new Response("Origin unavailable", { status: 502 });
    }
  },
};
