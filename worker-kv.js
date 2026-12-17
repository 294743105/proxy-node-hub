// KV version of worker.js — for accounts without R2 (R2 requires a payment card).
// Bindings expected:
//   SUB_KV: a Workers KV namespace holding clash.yaml / clash-home.yaml /
//           sub.txt / sub-home.txt / stats.json, plus *-ts keys (upload time, ms).
//   SUB_TOKEN: <redacted> — keep in Worker secrets, never commit it.
export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const path = url.pathname.replace(/^\/+|\/+$/g, "");
    const isSubscription = env.SUB_TOKEN && path === env.SUB_TOKEN;
    const isStatus = env.SUB_TOKEN && path === `${env.SUB_TOKEN}/status`;
    const isBase64 = env.SUB_TOKEN && path === `${env.SUB_TOKEN}/base64`;
    if (!isSubscription && !isStatus && !isBase64) {
      return new Response("not found", { status: 404 });
    }
    if (request.method !== "GET" && request.method !== "HEAD") {
      return new Response("method not allowed", { status: 405 });
    }
    if (isStatus) {
      const stats = (await env.SUB_KV.get("stats-home.json")) || (await env.SUB_KV.get("stats.json"));
      if (!stats) return new Response("stats not ready yet", { status: 503 });
      return new Response(stats, {
        headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" },
      });
    }
    const homeKey = isBase64 ? "sub-home.txt" : "clash-home.yaml";
    const fallbackKey = isBase64 ? "sub.txt" : "clash.yaml";
    let body = await env.SUB_KV.get(homeKey);
    const ts = Number((await env.SUB_KV.get(`${homeKey}-ts`)) || 0);
    if (!body || Date.now() - ts > 3 * 3600 * 1000) {
      // Prefer a fresh fallback, but never drop a stale home subscription
      // when there is no fallback (home-only deployment).
      body = (await env.SUB_KV.get(fallbackKey)) || body;
    }
    if (!body) return new Response("subscription not ready yet", { status: 503 });
    return new Response(body, {
      headers: {
        "content-type": isBase64 ? "text/plain; charset=utf-8" : "text/yaml; charset=utf-8",
        "cache-control": "no-store",
        "profile-update-interval": "1",
        "content-disposition": "attachment; filename=proxy-nodes.yaml",
      },
    });
  },
};
