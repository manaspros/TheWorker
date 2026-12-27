/**
 * The harness as a background program that outlives the app.
 *
 * `starter.ts` starts it. The app makes the token that signs in to it, and hands it over on its input. The
 * token is sent only to a server that has proven to be ours (`proof.ts`), and is worth nothing after that run
 * ends. It is kept encrypted by the system, because an engine can read the files of this person.
 */
import { execFile } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { call, signIn, type Session } from "./client.js";
import { HOST, provenPid } from "./proof.js";
import { readLink, type Link } from "./rules.js";
import type { Starter } from "./starter.js";

interface Record {
  pid: number;
  startedAt: number;
  port: number;
  /** Encrypted. null: this system has no way to do that. */
  token: string | null;
}
/** How the token is made and kept. */
export interface Keep {
  make(): string;
  seal(token: string): string | null;
  open(sealed: string | null): string | null;
}

export interface Options {
  data: string;
  home: string;
  /** Where a harness may run that somebody started in a terminal. */
  otherHomes?: string[];
  port: number;
  starter: Starter;
  keep: Keep;
}

const START_MS = 60_000;
const STOP_MS = 30_000;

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
    probe.listen({ port: wanted, host: HOST, exclusive: true }, () => {
      const address = probe.address();
      probe.close(() => resolve(typeof address === "object" && address ? address.port : wanted));
    });
  });
}

/** Where `worker up` keeps its data, as `home.py` decides it. A test has no home of a person. */
export function homesInTerminals(env: NodeJS.ProcessEnv, platform: NodeJS.Platform, user: string | null): string[] {
  if (env.WORKER_HOME) return [env.WORKER_HOME];
  if (!user) return [];
  if (platform === "win32") return [join(env.LOCALAPPDATA || join(user, "AppData", "Local"), "worker")];
  if (platform === "darwin") return [join(user, "Library", "Application Support", "worker")];
  return [join(env.XDG_DATA_HOME || join(user, ".local", "share"), "worker")];
}

export class Harness {
  readonly #o: Options;
  #record: Record | null = null; // of the one that this app started, now or in an earlier start of it
  #session: Session | null = null;
  #pid: number | null = null;

  constructor(options: Options) {
    this.#o = options;
    mkdirSync(options.data, { recursive: true });
  }

  get session(): Session | null {
    return this.#session;
  }
  /** Started by this app, so its folder follows the setting and it may end with the window. */
  get ours(): boolean {
    return this.#record !== null;
  }
  get pid(): number | null {
    return this.#pid;
  }
  get #log(): string {
    return join(this.#o.data, "harness.log");
  }
  get #file(): string {
    return join(this.#o.data, "harness.json");
  }

  #read(): Record | null {
    return existsSync(this.#file) ? (JSON.parse(readFileSync(this.#file, "utf8")) as Record | null) : null;
  }

  #write(record: Record | null): void {
    this.#record = record;
    this.#pid = record?.pid ?? null;
    writeFileSync(this.#file, JSON.stringify(record), { mode: 0o600 });
  }

  /** Whether exactly that process still runs. */
  async #runs({ pid, startedAt }: Record): Promise<boolean> {
    const started = isAlive(pid) ? await startTimeOf(pid) : null;
    return started !== null && Math.abs(started - startedAt) < 5_000;
  }

  /** The way in to the run that we started last. */
  #link(record: Record): Link | null {
    const token = this.#o.keep.open(record.token ?? null);
    return token && record.port ? { port: record.port, token } : null;
  }

  /** Signs in, after the server behind it has proven that it is ours. */
  async #enter(link: Link | null, homes: string[]): Promise<boolean> {
    if (!link) return false;
    for (const home of homes) {
      const pid = await provenPid(home, link.port);
      const session = pid === null ? null : await signIn(link.port, link.token);
      if (!session) continue;
      this.#session = session;
      this.#pid = pid;
      return true;
    }
    return false;
  }

  /** Connects to the harness that this app left running, if it still runs. */
  async attach(): Promise<boolean> {
    const record = this.#read();
    if (!record || !isAlive(record.pid) || !(await this.#enter(this.#link(record), [this.#o.home]))) return false;
    this.#record = record;
    return true;
  }

  /** Connects to a harness that somebody started in a terminal, with the link that it printed. */
  async connect(text: string): Promise<boolean> {
    if (!(await this.#enter(readLink(text), [this.#o.home, ...(this.#o.otherHomes ?? [])]))) return false;
    this.#record = null;
    return true;
  }

  /** `stopped`: the person stopped everything before, and nobody asked for this start. */
  async start(asked: boolean): Promise<"ready" | "stopped"> {
    if (await this.attach()) return "ready";
    let ended: string | null = null;
    const left = this.#read();
    const since = Date.now();
    // The app can end while the harness starts. That one is waited for, and no second one is started.
    let link = left && (await this.#runs(left)) ? this.#link(left) : null;
    if (link) this.#write(left);
    else {
      // One that still runs, and whose token this computer cannot read any more. Two on one folder would be worse.
      this.#record = left;
      await this.end();
      const port = await freePort(this.#o.port);
      if (existsSync(this.#log)) renameSync(this.#log, join(this.#o.data, "harness.old.log"));
      const child = await this.#o.starter({ home: this.#o.home, port, log: this.#log, asked });
      child.once("error", (error) => (ended = error.message));
      child.once("exit", (code) => (ended ??= code === 0 ? "" : `It ended with code ${code}.`));
      child.stdin?.on("error", () => undefined); // it ended before it read
      const token = this.#o.keep.make();
      // Written first. If the app dies between the two, the harness gets no token and ends by itself.
      if (child.pid !== undefined) this.#write({ pid: child.pid, startedAt: Date.now(), port, token: this.#o.keep.seal(token) });
      child.stdin?.end(`${token}\n`);
      link = { port, token };
    }
    const waited = left !== null && this.#record === left; // it is not our child, so nobody tells us its end
    while (Date.now() - since < START_MS && ended === null) {
      if (await this.#enter(link, [this.#o.home])) {
        if (this.#record && this.#pid !== this.#record.pid) this.#write({ ...this.#record, pid: this.#pid! });
        return "ready";
      }
      if (waited && this.gone) ended = "";
      await sleep(50);
    }
    if (ended === null) await this.end();
    this.#write(null);
    if (ended === "" && !asked) return "stopped";
    throw new Error(ended === null ? "It gave no answer for a minute." : ended || "It ended at once.");
  }

  /** Stops all work and the server, and keeps that: only the person starts it again. */
  async stop(): Promise<void> {
    if (this.#session) await call(this.#session, "api/work/stop", {});
    for (const from = Date.now(); this.#pid !== null && isAlive(this.#pid) && Date.now() - from < STOP_MS; ) await sleep(50);
    await this.end();
  }

  /**
   * Ends the harness that we started, if it still runs. Its ID and its start time must both match.
   * This is not "Stop everything": the next start works again. Used when nothing runs any more.
   */
  async end(): Promise<void> {
    const record = this.#record;
    if (record && (await this.#runs(record))) await this.#kill(record.pid);
    this.#session = null;
    this.#pid = null;
    if (record) this.#write(null); // one from a terminal is not in our file
  }

  async #kill(pid: number): Promise<void> {
    if (process.platform === "win32") await output(system32("taskkill.exe"), ["/PID", String(pid), "/T", "/F"]);
    else process.kill(pid, "SIGTERM");
    for (let i = 0; i < 200 && isAlive(pid); i++) await sleep(50);
    if (isAlive(pid)) throw new Error(`The background program (process ${pid}) did not end.`);
  }

  /** A server that is slow to answer is not dead. Only an ended process is. */
  get gone(): boolean {
    return this.#pid !== null && !isAlive(this.#pid);
  }

  /** The end of what it wrote, for "Show details". */
  lastWords(): string {
    if (!existsSync(this.#log)) return "";
    return readFileSync(this.#log, "utf8").trim().split("\n").slice(-20).join("\n");
  }
}
