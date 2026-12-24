import type { NextRequest } from "next/server";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";
export const maxDuration = 180;

const uuid = "[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}";
const permits: Record<string, RegExp> = {
  GET: new RegExp(
    `^(auth/me|profile(?:/personalization)?|cart|restaurants(?:/R[0-9]{3}/menu)?|orders(?:/${uuid})?|conversations(?:/${uuid})?)$`,
  ),
  PATCH: /^profile(?:\/personalization)?$/,
  POST: new RegExp(
    `^(auth/(?:login|signup|refresh|logout|mcp-token)|profile/personalization/reset|orders/${uuid}/cancel|conversations(?:/${uuid}/(?:turns|actions))?)$`,
  ),
};

async function forward(request: NextRequest, context: RouteContext<"/api/[...segments]">) {
  const { segments } = await context.params;
  const path = segments.join("/");
  if (!permits[request.method]?.test(path)) {
    return Response.json({ detail: "Not found" }, { status: 404 });
  }
  const origin = request.headers.get("origin");
  const expectedOrigin =
    process.env.TWIGGY_WEB_ORIGIN ??
    `${request.nextUrl.protocol}//${request.headers.get("host") ?? request.nextUrl.host}`;
  if (
    request.method !== "GET" &&
    (request.headers.get("sec-fetch-site") === "cross-site" ||
      (origin && origin !== expectedOrigin))
  ) {
    return Response.json({ detail: "Request origin rejected" }, { status: 403 });
  }
  const configured =
    process.env.TWIGGY_API_URL ||
    (process.env.NODE_ENV === "development" ? "http://127.0.0.1:8000" : undefined);
  if (!configured) return Response.json({ detail: "Backend unavailable" }, { status: 503 });
  const cookieRoute = /^auth\/(signup|login|refresh|logout)$/.test(path);
  const headers = new Headers();
  for (const name of ["authorization", "content-type", "accept", "last-event-id"]) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  if (cookieRoute) {
    const refresh = request.cookies.get("twiggy_refresh");
    if (refresh) headers.set("cookie", `twiggy_refresh=${encodeURIComponent(refresh.value)}`);
    if (origin) headers.set("origin", origin);
  }
  const body = request.method === "GET" ? undefined : await request.text();
  if (body && body.length > 16384)
    return Response.json({ detail: "Request too large" }, { status: 413 });
  try {
    const url = new URL(`/api/${path}${request.nextUrl.search}`, configured);
    const result = await fetch(url, {
      method: request.method,
      headers,
      body: body || undefined,
      cache: "no-store",
      redirect: "manual",
      signal: request.signal,
    });
    if (result.status >= 300 && result.status < 400) {
      return Response.json({ detail: "Unexpected backend redirect" }, { status: 502 });
    }
    const outgoing = new Headers({ "Cache-Control": "no-store" });
    for (const name of ["content-type", "www-authenticate", "retry-after", "x-accel-buffering"]) {
      const value = result.headers.get(name);
      if (value) outgoing.set(name, value);
    }
    if (cookieRoute)
      for (const cookie of result.headers.getSetCookie()) outgoing.append("set-cookie", cookie);
    return new Response(result.body, { status: result.status, headers: outgoing });
  } catch {
    return Response.json({ detail: "Could not reach Twiggy. Try again shortly." }, { status: 502 });
  }
}

export const GET = forward;
export const PATCH = forward;
export const POST = forward;
