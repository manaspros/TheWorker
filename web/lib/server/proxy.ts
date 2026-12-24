import { cookies } from "next/headers";
import { apiError, callService, type Credential, type Target } from "./backend.ts";
import { matchRoute, requestAllowed } from "./policy.ts";
import { readSession, SESSION_COOKIE } from "./session.ts";

// The agent takes files up to 10 MB; the extra room is for the form wrapping around one.
const MAX_BODY = 11 * 1024 * 1024;

export function allowedHosts(): string[] {
  // The stack may give a private copy its own port.
  const port = process.env.TW_PORT ?? "3100";
  const extra = process.env.TW_WEB_HOSTS?.split(",").map((h) => h.trim()) ?? [];
  return [`127.0.0.1:${port}`, `localhost:${port}`, ...extra];
}

export async function proxy(request: Request, target: Target, segments: string[]): Promise<Response> {
  if (!requestAllowed(request.method, request.headers, allowedHosts())) {
    return apiError(403, "FORBIDDEN");
  }
  const auth = matchRoute(target.part, request.method, segments);
  if (!auth) return apiError(404, "NOT_FOUND");

  let credential: Credential = auth === "owner" ? "owner" : "none";
  if (auth === "desk" || auth === "officer") {
    if (segments[0] === "lab") {
      credential = "officer";
    } else {
      const role = readSession((await cookies()).get(SESSION_COOKIE)?.value);
      if (!role) return apiError(401, "SIGN_IN");
      if (auth === "officer" && role !== "officer") return apiError(403, "FORBIDDEN");
      credential = role;
    }
  }

  let body: ArrayBuffer | undefined;
  if (request.method === "POST") {
    if (Number(request.headers.get("content-length") ?? 0) > MAX_BODY) return apiError(413, "TOO_LARGE");
    body = await request.arrayBuffer();
    if (body.byteLength > MAX_BODY) return apiError(413, "TOO_LARGE");
  }

  const answer = await callService(target, request.method, segments, {
    credential,
    query: new URL(request.url).search,
    body,
    contentType: request.headers.get("content-type"),
  });
  // Only the body and its type go back; no service header reaches the browser.
  return new Response(answer.body, {
    status: answer.status,
    headers: {
      "content-type": answer.headers.get("content-type") ?? "application/json",
      "cache-control": "no-store",
    },
  });
}
