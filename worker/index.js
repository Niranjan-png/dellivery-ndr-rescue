// The public front door. It stays tiny so it fits the free plan's 10 ms CPU limit:
// web pages come from ./public, /api/* goes to the Python app on Render, /db lets that app use D1.
async function sameSecret(a, b) {
  const digest = (s) => crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
  const [x, y] = await Promise.all([digest(a), digest(b)]);
  return crypto.subtle.timingSafeEqual(x, y);
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/db") {
      const given = request.headers.get("x-gateway-secret") || "";
      if (!env.GATEWAY_SECRET || !(await sameSecret(given, env.GATEWAY_SECRET))) return new Response("Not found", { status: 404 });
      const { sql, args } = await request.json();
      try {
        const r = await env.DB.prepare(sql).bind(...args).all();
        return Response.json({ rows: r.results, changes: r.meta.changes });
      } catch (e) {
        return Response.json({ error: String(e.message || e) }, { status: 400 });
      }
    }
    if (!env.BACKEND_URL) return Response.json({ detail: "Backend not configured" }, { status: 503 });
    return fetch(new Request(env.BACKEND_URL + url.pathname + url.search, request));
  },

  // Starts the scheduled jobs. This also keeps Render's free plan awake (it sleeps after 15 quiet minutes).
  async scheduled(event, env) {
    if (env.BACKEND_URL) await fetch(env.BACKEND_URL + "/api/internal/tick", { method: "POST", headers: { "x-gateway-secret": env.GATEWAY_SECRET || "" } });
  },
};
