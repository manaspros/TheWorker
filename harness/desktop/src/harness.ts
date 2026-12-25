/**
 * The harness as a background program that outlives the app.
 *
 * `starter.ts` starts it. The start token is read from its output; it is worth nothing after that
 * run ends.
 */
import { execFile } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { signIn, tasks, type Session, type TaskRow } from "./client.js";
import { readLink } from "./rules.js";
import type { Mode, Starter } from "./starter.js";

interface Record {
  pid: number;
  startedAt: number;
  mode: Mode;
}

export interface Options {
  data: string;
  home: string;
  port: number;
  starter: Starter;
}

const START_MS = 60_000;

export function isAlive(pid: number): boolean {
  try {
    process.kill(pid, 0);
    return true;
  } catch (error) {
    return (error as NodeJS.ErrnoException).code === "EPERM";
  }
}

const output = (file: string, args: string[]) =>
  new Promise<string>((resolve) => {
    execFile(file, args, { windowsHide: true, timeout: 15_000 }, (_, out) => resolve(String(out).trim()));
  });

const system32 = (...parts: string[]) => join(process.env.SystemRoot || "C:\\Windows", "System32", ...parts);

/** When the process with this ID was started. An ID is used again after its process ended. */
export async function startTimeOf(pid: number): Promise<number | null> {
  if (process.platform === "win32") {
    const ask = `[DateTimeOffset]::new((Get-Process -Id ${pid}).StartTime).ToUnixTimeMilliseconds()`;
    const shell = system32("WindowsPowerShell", "v1.0", "powershell.exe");
    return Number(await output(shell, ["-NoProfile", "-NonInteractive", "-Command", ask])) || null;
  }
  return Date.parse(await output("ps", ["-o", "lstart=", "-p", String(pid)])) || null;
}

function freePort(wanted: number): Promise<number> {
  return new Promise((resolve, reject) => {
    const probe = createServer();
    probe.once("error", (error: NodeJS.ErrnoException) => {
      if (wanted !== 0 && (error.code === "EADDRINUSE" || error.code === "EACCES")) resolve(freePort(0));
      else reject(error);
    });
    probe.listen({ port: wanted, host: "127.0.0.1", exclusive: true }, () => {
      const address = probe.address();
      probe.close(() => resolve(typeof address === "object" && address ? address.port : wanted));
    });
  });
}

export class Harness {
  readonly #o: Options;
  #record: Record | null = null;
  #session: Session | null = null;

  constructor(options: Options) {
    this.#o = options;
    mkdirSync(options.data, { recursive: true });
  }

  get session(): Session | null {
    return this.#session;
  }
  get mode(): Mode {
    return this.#record?.mode ?? "up";
  }
  /** Started by this app, now or in an earlier start of it. */
  get ours(): boolean {
    return this.#record !== null;
  }
  get pid(): number | null {
    return this.#record?.pid ?? null;
  }
  get #log(): string {
    return join(this.#o.data, "harness.log");
  }
  get #file(): string {
    return join(this.#o.data, "harness.json");
  }

  /** The link in the output of the run that we started last. */
  #link() {
    if (!existsSync(this.#log)) return null;
    const line = /^Open (http:\S+)$/m.exec(readFileSync(this.#log, "utf8"));
    return line?.[1] ? readLink(line[1]) : null;
  }

  /** Connects to the harness that this app left running, if it still runs. */
  async attach(): Promise<boolean> {
    if (!existsSync(this.#file)) return false;
    const record = JSON.parse(readFileSync(this.#file, "utf8")) as Record | null;
    const link = this.#link();
    if (!record || !link || !isAlive(record.pid)) return false;
    // Only the process that made the token accepts it, so an answer also says that it is ours.
    const session = await signIn(link.port, link.token);
    if (!session) return false;
    this.#record = record;
    this.#session = session;
    return true;
  }

  /** Connects to a harness that somebody started in a terminal, with the link that it printed. */
  async connect(text: string): Promise<boolean> {
    const link = readLink(text);
    const session = link && (await signIn(link.port, link.token));
    if (!session) return false;
    this.#session = session;
    this.#record = null;
    return true;
  }

  async start(mode: Mode = "up"): Promise<void> {
    if (await this.attach()) return;
    const port = await freePort(this.#o.port);
    if (existsSync(this.#log)) renameSync(this.#log, join(this.#o.data, "harness.old.log"));
    const startedAt = Date.now();
    const child = await this.#o.starter({ home: this.#o.home, mode, port, log: this.#log });
    let ended: string | null = null;
    child.once("error", (error) => (ended = error.message));
    child.once("exit", (code) => (ended ??= `It ended with code ${code}.`));
    if (child.pid !== undefined) this.#write({ pid: child.pid, startedAt, mode });
    while (Date.now() - startedAt < START_MS) {
      const link = this.#link();
      const session = link && (await signIn(link.port, link.token));
      if (session) {
        this.#session = session;
        return;
      }
      if (ended !== null) break;
      await sleep(50);
    }
    if (ended === null) await this.stop();
    this.#write(null);
    throw new Error(ended ?? "It gave no answer for a minute.");
  }

  /**
   * Ends the harness and every program that it started. Only the process that we started is ended:
   * its ID and its start time must both match.
   *
   * On Windows it is a kill, because the harness offers no way to ask a program without a console.
   */
  async stop(): Promise<void> {
    const record = this.#record;
    if (!record) throw new Error("This one was started in a terminal. Stop it there with Ctrl+C.");
    if (isAlive(record.pid)) {
      const started = await startTimeOf(record.pid);
      if (started !== null && Math.abs(started - record.startedAt) < 5_000) await this.#end(record.pid);
    }
    this.#session = null;
    this.#write(null);
  }

  async #end(pid: number): Promise<void> {
    if (process.platform === "win32") await output(system32("taskkill.exe"), ["/PID", String(pid), "/T", "/F"]);
    else process.kill(pid, "SIGTERM");
    for (let i = 0; i < 200 && isAlive(pid); i++) await sleep(50);
    if (isAlive(pid)) throw new Error(`The background program (process ${pid}) did not end.`);
  }

  /** A server that is slow to answer is not dead. Only an ended process is. */
  get gone(): boolean {
    return this.#record !== null && !isAlive(this.#record.pid);
  }

  /** The end of what it wrote, for "Show details". The link in it is left out. */
  lastWords(): string {
    if (!existsSync(this.#log)) return "";
    const lines = readFileSync(this.#log, "utf8").trim().split("\n").slice(-20);
    return lines.map((l) => l.replace(/#token=\S+/, "#…")).join("\n");
  }

  async tasks(): Promise<TaskRow[] | null> {
    return this.#session && (await tasks(this.#session));
  }

  #write(record: Record | null): void {
    this.#record = record;
    writeFileSync(this.#file, JSON.stringify(record), { mode: 0o600 });
  }
}
