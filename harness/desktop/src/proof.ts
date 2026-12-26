/**
 * Whether the server on a port is ours. Anybody on this computer can listen on a port, so nothing
 * secret is sent before it has answered a random question with a key that only this user can read.
 * The other side is `web/place.py` in the harness. `signed` is the only place with the signed text.
 */
import { createHmac, randomBytes, timingSafeEqual } from "node:crypto";
import { readFileSync } from "node:fs";
import { join } from "node:path";

/** Always this address. `localhost` can lead to another program on [::1]. */
export const HOST = "127.0.0.1";

export const signed = (port: number, question: string) => `worker-proof 2\n${HOST}:${port}\n${question}`;

interface Note {
  pid: number;
  port: number;
  key: string;
}

function read(home: string, port: number): Note | null {
  try {
    const note = JSON.parse(readFileSync(join(home, "serving", `${port}.json`), "utf8")) as Partial<Note>;
    const { pid, key } = note;
    return note.port === port && Number.isInteger(pid) && typeof key === "string" && key.length >= 32 ? { pid: pid!, port, key } : null;
  } catch {
    return null;
  }
}

/** The process ID of the server with this data folder, if it is the one that answers on the port. */
export async function provenPid(home: string, port: number): Promise<number | null> {
  const note = read(home, port);
  if (!note) return null;
  const question = randomBytes(32).toString("base64url");
  try {
    const reply = await fetch(`http://${HOST}:${port}/api/proof`, {
      method: "POST",
      headers: { "content-type": "application/json", "x-worker": "1" },
      body: JSON.stringify({ question }),
      redirect: "error",
      signal: AbortSignal.timeout(5_000),
    });
    const { answer } = (await reply.json()) as { answer?: unknown };
    const right = createHmac("sha256", note.key).update(signed(port, question)).digest();
    const given = Buffer.from(typeof answer === "string" ? answer : "", "hex");
    return given.length === right.length && timingSafeEqual(given, right) ? note.pid : null;
  } catch {
    return null;
  }
}
