// Server-side bridge to the Django API. The admin token lives here and never
// reaches the browser.
import type { NextRequest } from "next/server";

const API_URL = (process.env.API_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");
const ADMIN_API_TOKEN = process.env.ADMIN_API_TOKEN ?? "dev-admin-token";

type Context = { params: Promise<{ path: string[] }> };

function json(status: number, detail: string) {
  return Response.json({ detail }, { status });
}

async function forward(request: NextRequest, context: Context) {
  const { path } = await context.params;
  const changesData = !["GET", "HEAD"].includes(request.method);

  // A page on another site cannot set this header without a CORS preflight,
  // which this route never approves. That blocks cross-site form posts.
  if (changesData && request.headers.get("x-agov-dashboard") !== "1") {
    return json(403, "Request did not come from the dashboard.");
  }

  const target = `${API_URL}/api/admin/${path.map(encodeURIComponent).join("/")}/${request.nextUrl.search}`;
  let upstream: Response;
  try {
    upstream = await fetch(target, {
      method: request.method,
      headers: { Authorization: `Bearer ${ADMIN_API_TOKEN}`, "Content-Type": "application/json" },
      body: changesData ? await request.text() : undefined,
      cache: "no-store",
    });
  } catch {
    return json(502, `The governance API is not reachable at ${API_URL}. Start it, then reload.`);
  }

  if (upstream.status === 204) return new Response(null, { status: 204 });
  return new Response(await upstream.text(), {
    status: upstream.status,
    headers: { "Content-Type": upstream.headers.get("Content-Type") ?? "application/json" },
  });
}

export { forward as GET, forward as POST, forward as PATCH, forward as PUT, forward as DELETE };
