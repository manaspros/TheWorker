// What the browser may ask the services for. Anything not listed here is refused.

export type Part = "agent" | "office";
/** Which token the server adds. "desk" means the signed-in desk role. */
export type Auth = "public" | "owner" | "desk" | "officer";

type Rule = [method: "GET" | "POST", path: string, auth: Auth];

const RULES: Record<Part, Rule[]> = {
  agent: [
    ["GET", "cases", "owner"],
    ["GET", "cases/:id", "owner"],
    ["GET", "cases/:id/speech", "owner"],
    ["POST", "cases/:id/answers", "owner"],
    ["POST", "cases/:id/moves", "owner"],
    ["POST", "cases/:id/cancel", "owner"],
    ["POST", "papers", "owner"],
    ["POST", "tell", "owner"],
    ["POST", "tell/voice", "owner"],
    ["GET", "approvals", "owner"],
    ["POST", "approvals/:id/grant", "owner"],
    ["POST", "approvals/:id/deny", "owner"],
    ["GET", "skills", "owner"],
    ["POST", "skills/:id/publish", "owner"],
    ["POST", "skills/:id/unpublish", "owner"],
    ["POST", "skills/:id/revoke", "owner"],
    ["POST", "skills/:id/rollback", "owner"],
    ["GET", "peers/requests", "owner"],
    ["POST", "peers/request-skill", "owner"],
    ["GET", "public/profile", "public"],
    ["GET", "lab/worker", "owner"],
    ["POST", "lab/clock", "owner"],
    ["POST", "lab/kill", "owner"],
    ["POST", "lab/inject-skill", "owner"],
  ],
  office: [
    ["GET", "public/info", "public"],
    ["GET", "desk/queue", "desk"],
    ["GET", "desk/filings/:id", "desk"],
    ["POST", "desk/filings/:id/draft", "desk"],
    ["POST", "desk/filings/:id/decision", "officer"],
    // Lab controls act as the officer. The office serves them only with TW_LAB=1.
    ["GET", "lab/counts", "officer"],
    ["POST", "lab/clock", "officer"],
    ["POST", "lab/fault", "officer"],
    ["POST", "lab/rule-change", "officer"],
  ],
};

const ID = /^[A-Za-z0-9_-]{1,64}$/;

export function matchRoute(part: Part, method: string, segments: string[]): Auth | null {
  for (const [m, path, auth] of RULES[part]) {
    if (m !== method) continue;
    const want = path.split("/");
    if (want.length !== segments.length) continue;
    if (want.every((w, i) => (w === ":id" ? ID.test(segments[i]!) : w === segments[i]))) return auth;
  }
  return null;
}

/**
 * The Host check stops DNS rebinding from reading private data; the Origin check stops another
 * site from writing with the tokens this server adds.
 */
export function requestAllowed(method: string, headers: Headers, hosts: string[]): boolean {
  const host = headers.get("host");
  if (!host || !hosts.includes(host)) return false;
  if (method === "GET" || method === "HEAD") return true;
  const site = headers.get("sec-fetch-site");
  if (site && site !== "same-origin") return false;
  const origin = headers.get("origin");
  return origin === `http://${host}` || origin === `https://${host}`;
}
