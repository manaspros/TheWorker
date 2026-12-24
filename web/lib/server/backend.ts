// The one way out to the services. TW_FIXTURES=1 answers from typed sample data instead.

import { readFile } from "node:fs/promises";
import path from "node:path";
import type { Citizen } from "../types.ts";
import { fixtureResponse } from "./fixtures.ts";
import type { DeskRole } from "./session.ts";

export type Target = { part: "office" } | { part: "agent"; citizen: Citizen };
export type Credential = "none" | "owner" | DeskRole;

export const usingFixtures = () => process.env.TW_FIXTURES === "1";

export function apiError(status: number, code: string, message = code): Response {
  return Response.json({ error: { code, message } }, { status });
}

/** `var/local.json`, written by `theworker.stack`, holds each service's address and tokens. */
interface Local {
  office?: { url?: string; tokens?: { officer?: string; clerk?: string } };
  agents?: Partial<Record<Citizen, { url?: string; owner_token?: string }>>;
}

async function local(): Promise<Local> {
  const file = process.env.TW_LOCAL ?? path.join(process.cwd(), "..", "var", "local.json");
  try {
    return JSON.parse(await readFile(/* turbopackIgnore: true */ file, "utf8")) as Local;
  } catch {
    return {};
  }
}

const DEFAULT_URL = { office: 8100, asha: 8101, ravi: 8102, meena: 8103 } as const;

async function resolve(target: Target, credential: Credential) {
  const config = await local();
  if (target.part === "office") {
    const token = credential === "officer" || credential === "clerk" ? config.office?.tokens?.[credential] : undefined;
    return { url: config.office?.url ?? `http://127.0.0.1:${DEFAULT_URL.office}`, token };
  }
  const agent = config.agents?.[target.citizen];
  return {
    url: agent?.url ?? `http://127.0.0.1:${DEFAULT_URL[target.citizen]}`,
    token: credential === "owner" ? agent?.owner_token : undefined,
  };
}

export async function callService(
  target: Target,
  method: string,
  segments: string[],
  options: { credential: Credential; query?: string; body?: ArrayBuffer; contentType?: string | null },
): Promise<Response> {
  if (usingFixtures()) {
    return fixtureResponse(target, method, segments, options.body, options.contentType);
  }
  const headers = new Headers();
  if (options.contentType) headers.set("content-type", options.contentType);
  const { url, token } = await resolve(target, options.credential);
  if (options.credential !== "none") {
    if (!token) return apiError(503, "SERVICE_OFFLINE", "service tokens are not set up");
    headers.set("authorization", `Bearer ${token}`);
  }
  try {
    return await fetch(`${url}/${segments.join("/")}${options.query ?? ""}`, {
      method,
      headers,
      body: options.body,
      cache: "no-store",
      redirect: "error",
      // Speech and planning call a model, so anything that may reach one gets longer.
      signal: AbortSignal.timeout(method === "GET" && target.part === "office" ? 10_000 : 60_000),
    });
  } catch {
    return apiError(503, "SERVICE_OFFLINE", "service did not answer");
  }
}
