/** The few calls that the app makes to the local server. */
import { HOST } from "./proof.js";

export interface TaskRow {
  id: string;
  status: string;
  group: string;
}

/** `api/work`: all work together. */
export interface Work {
  state: "on" | "paused" | "stopped";
  running: number;
  next_due: string | null;
  awake: { on: boolean; holding: boolean; problem: string | null };
}

export interface Session {
  base: string;
  /** Name and value of the session cookie. Kept in memory only. */
  cookie: { name: string; value: string };
}

const WAIT = 5_000;

/** Trades the start token for a session, as the page itself does. null: wrong token. Only after `provenPid`. */
export async function signIn(port: number, token: string): Promise<Session | null> {
  const base = `http://${HOST}:${port}/`;
  try {
    const answer = await fetch(`${base}api/login`, {
      method: "POST",
      headers: { "content-type": "application/json", "x-worker": "1" },
      body: JSON.stringify({ token }),
      redirect: "error",
      signal: AbortSignal.timeout(WAIT),
    });
    const found = /^([^=;]+)=([^;]+)/.exec(answer.headers.getSetCookie()[0] ?? "");
    return answer.ok && found?.[1] && found[2]
      ? { base, cookie: { name: found[1], value: found[2] } }
      : null;
  } catch {
    return null;
  }
}

/** One call as the page makes it. Throws the server's own words. */
export async function call<T>(session: Session, path: string, body?: unknown): Promise<T> {
  const answer = await fetch(session.base + path, {
    method: body === undefined ? "GET" : "POST",
    headers: {
      cookie: `${session.cookie.name}=${session.cookie.value}`,
      "content-type": "application/json",
      "x-worker": "1",
    },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    redirect: "error",
    signal: AbortSignal.timeout(20_000),
  });
  const data = (await answer.json()) as T & { detail?: string };
  if (!answer.ok) throw new Error(data.detail ?? `Error ${answer.status}`);
  return data;
}

/** The same, or null when the server does not answer or refuses. */
export const ask = <T>(session: Session, path: string): Promise<T | null> => call<T>(session, path).catch(() => null);
