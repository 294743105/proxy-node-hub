// Cloudflare Worker bindings expected by this file:
//   BUCKET: a private R2 bucket containing clash.yaml and stats.json.
//   SUB_TOKEN: a long secret value. The URL path must equal this value.
// Keep SUB_TOKEN in Worker secrets; never commit it to the repository.
export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const path = url.pathname.replace(/^\/+|\/+$/g, "");
    const isSubscription = env.SUB_TOKEN && path === env.SUB_TOKEN;
    const isStatus = env.SUB_TOKEN && path === `${env.SUB_TOKEN}/status`;
    const isBase64 = env.SUB_TOKEN && path === `${env.SUB_TOKEN}/base64`;

    // The root path and every path with a wrong or missing secret are hidden.
    if (!isSubscription && !isStatus && !isBase64) {
      return new Response("not found", { status: 404 });
    }
    if (request.method !== "GET" && request.method !== "HEAD") {
      return new Response("method not allowed", { status: 405 });
    }

    // /<密钥>/status returns the latest run statistics as JSON.
    if (isStatus) {
      const stats = (await env.BUCKET.get("stats-home.json")) || (await env.BUCKET.get("stats.json"));
      if (!stats) return new Response("stats not ready yet", { status: 503 });
      return new Response(stats.body, {
        headers: {
          "content-type": "application/json; charset=utf-8",
          "cache-control": "no-store",
        },
      });
    }

    // /<密钥>/base64 serves a base64 URI subscription (Shadowrocket, v2rayN...).
    const homeKey = isBase64 ? "sub-home.txt" : "clash-home.yaml";
    const fallbackKey = isBase64 ? "sub.txt" : "clash.yaml";
    let object = await env.BUCKET.get(homeKey);
    if (!object || Date.now() - new Date(object.uploaded).getTime() > 3 * 3600 * 1000) {
      object = (await env.BUCKET.get(fallbackKey)) || object;
    }
    if (!object) return new Response("subscription not ready yet", { status: 503 });
    return new Response(object.body, {
      headers: {
        "content-type": isBase64 ? "text/plain; charset=utf-8" : "text/yaml; charset=utf-8",
        "cache-control": "no-store",
        "profile-update-interval": "1",
        "content-disposition": "attachment; filename=proxy-nodes.yaml",
      },
    });
  },
};
