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

    // The root path and every path with a wrong or missing secret are hidden.
    if (!isSubscription && !isStatus) {
      return new Response("not found", { status: 404 });
    }
    if (request.method !== "GET" && request.method !== "HEAD") {
      return new Response("method not allowed", { status: 405 });
    }

    // /<密钥>/status returns the latest run statistics as JSON.
    if (isStatus) {
      const stats = await env.BUCKET.get("stats.json");
      if (!stats) return new Response("stats not ready yet", { status: 503 });
      return new Response(stats.body, {
        headers: {
          "content-type": "application/json; charset=utf-8",
          "cache-control": "no-store",
        },
      });
    }

    let object = await env.BUCKET.get("clash-home.yaml");
    if (!object || Date.now() - new Date(object.uploaded).getTime() > 3 * 3600 * 1000) {
      object = await env.BUCKET.get("clash.yaml");
    }
    if (!object) return new Response("subscription not ready yet", { status: 503 });
    return new Response(object.body, {
      headers: {
        "content-type": "text/yaml; charset=utf-8",
        "cache-control": "no-store",
        "profile-update-interval": "1",
        "content-disposition": "attachment; filename=proxy-nodes.yaml",
      },
    });
  },
};
