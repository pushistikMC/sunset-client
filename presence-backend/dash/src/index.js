// Sunset Presence dashboard Worker: the page (static assets) and /api/stats, aggregates only, from Analytics Engine.
// Nothing here can see presence sessions, UUIDs or servers: they never reach Analytics Engine.

import { queries, summarise } from "./analytics.js";

const CACHE_SECONDS = 300;
const enc = new TextEncoder();

// HTTP Basic auth against the DASH_PASSWORD secret (any username). Unset: closed to everyone.
export async function passwordOk(req, env) {
  if (!env.DASH_PASSWORD) return false;
  const h = req.headers.get("authorization") || "";
  if (!h.startsWith("Basic ")) return false;
  let given;
  try {
    const raw = atob(h.slice(6).trim());
    given = raw.slice(raw.indexOf(":") + 1);
  } catch {
    return false;
  }
  // Compare digests so the time taken doesn't depend on where the strings differ.
  const [a, b] = await Promise.all([given, env.DASH_PASSWORD].map(async (x) => new Uint8Array(await crypto.subtle.digest("SHA-256", enc.encode(x)))));
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a[i] ^ b[i];
  return diff === 0;
}

async function query(env, sql) {
  const response = await fetch(`https://api.cloudflare.com/client/v4/accounts/${env.ACCOUNT_ID}/analytics_engine/sql`, {
    method: "POST",
    headers: { authorization: `Bearer ${env.AE_TOKEN}` },
    body: sql,
    signal: AbortSignal.timeout(8000),
  });
  if (!response.ok) throw new Error(`Analytics Engine ${response.status}`);
  const { data } = await response.json();
  if (!Array.isArray(data)) throw new Error("Invalid Analytics Engine response");
  return data;
}

async function checkIngest(env) {
  const start = Date.now();
  try {
    // Same-account Workers use the service binding.
    const response = await env.INGEST.fetch("https://ingest/health", { signal: AbortSignal.timeout(5000) });
    await response.body?.cancel();
    return { ok: response.ok, ms: Date.now() - start };
  } catch {
    return { ok: false, ms: null };
  }
}

async function stats(env, ctx) {
  const cache = caches.default;
  const key = new Request("https://sunset-presence-dash.cache/stats/v4");
  const hit = await cache.match(key);
  const headers = { "content-type": "application/json", "cache-control": "private, no-cache" };
  if (hit) return new Response(hit.body, { headers });

  const asOf = Math.floor(Date.now() / 1000) * 1000;
  const entries = Object.entries(queries(asOf));
  const [ingest, results] = await Promise.all([
    checkIngest(env),
    Promise.allSettled(entries.map(([, sql]) => query(env, sql))),
  ]);
  const rows = Object.fromEntries(entries.map(([name], i) => [
    name, results[i].status === "fulfilled" ? results[i].value : null,
  ]));
  if (!rows.recent || !rows.daily) {
    const body = { at: new Date(asOf).toISOString(), health: { ingest, analytics: "unavailable" } };
    return Response.json(body, { status: 503, headers: { "cache-control": "no-store" } });
  }

  const analytics = results.every((result) => result.status === "fulfilled") ? "available" : "partial";
  const body = JSON.stringify({ ...summarise(rows, asOf), health: { ingest, analytics } });
  if (analytics === "available" && ingest.ok) {
    ctx.waitUntil(cache.put(key, new Response(body, {
      headers: { "content-type": "application/json", "cache-control": `max-age=${CACHE_SECONDS}` },
    })));
  }
  return new Response(body, { headers });
}

export default {
  async fetch(req, env, ctx) {
    if (!(await passwordOk(req, env)))
      return new Response("Password required", { status: 401, headers: { "www-authenticate": 'Basic realm="Sunset Presence", charset="UTF-8"', "cache-control": "no-store" } });
    const url = new URL(req.url);
    if (url.pathname === "/api/stats") return stats(env, ctx);
    return env.ASSETS.fetch(req);
  },
};
