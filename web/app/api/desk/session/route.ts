import { cookies } from "next/headers";
import { apiError } from "@/lib/server/backend";
import { allowedHosts } from "@/lib/server/proxy";
import { requestAllowed } from "@/lib/server/policy";
import { readSession, SESSION_COOKIE, signSession } from "@/lib/server/session";

export async function GET(request: Request) {
  if (!requestAllowed("GET", request.headers, allowedHosts())) return apiError(403, "FORBIDDEN");
  return Response.json({ role: readSession((await cookies()).get(SESSION_COOKIE)?.value) });
}

export async function POST(request: Request) {
  if (!requestAllowed("POST", request.headers, allowedHosts())) return apiError(403, "FORBIDDEN");
  const { role } = (await request.json().catch(() => ({}))) as { role?: unknown };
  const jar = await cookies();
  if (role === "clerk" || role === "officer") {
    jar.set(SESSION_COOKIE, signSession(role), { httpOnly: true, sameSite: "strict", path: "/" });
    return Response.json({ role });
  }
  jar.delete(SESSION_COOKIE);
  return Response.json({ role: null });
}
