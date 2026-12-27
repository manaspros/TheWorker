/** An update: from the file that the person chose, over the wait for running work, to the setup that takes over. */
import { spawn } from "node:child_process";
import { existsSync, rmSync } from "node:fs";
import { basename, dirname, join } from "node:path";
import { contentOf, takeUpdate, type Build, type Taken } from "./update.js";
import type { UpdateView } from "./view.js";

export interface Work {
  /** Starts no new task from now on, and says how many still run. The next start of the app goes on. */
  hold(): Promise<number>;
  /** Takes that back. */
  goOn(): Promise<void>;
  running(): number;
  /** Ends the harness, and with `cut` also what runs. That is started again later. */
  end(cut: boolean): Promise<void>;
}

export interface Options {
  data: string;
  build: Build;
  key: string | null;
  /** The program that runs now: `<folder of the installation>\current\<name>.exe`. */
  program: string;
  quiet: boolean;
  work: Work;
  changed(): void;
  /** Kept over the restart: from which version to which. */
  remember(update: { from: string; to: string } | null): void;
  quit(): void;
  note(what: string): void;
}

/** The folder that the setup installed into, or null for a copy that came in another way. */
export function installedIn(program: string): string | null {
  const [current, root] = [dirname(program), dirname(dirname(program))];
  return basename(current).toLowerCase() === "current" && existsSync(join(root, "unins000.exe")) ? root : null;
}

export class Updates {
  readonly #o: Options;
  #state: UpdateView["state"] = null;
  #why: string | null = null;
  #taken: Taken | null = null;
  #to: string | null = null;

  constructor(options: Options, before: { from: string; to: string } | null) {
    this.#o = options;
    rmSync(this.#folder, { recursive: true, force: true });
    if (!before) return;
    this.#to = before.to;
    this.#state = options.build.version === before.to ? "done" : "failed";
    options.note(`update-${this.#state} ${before.from} ${before.to}`);
  }

  get #folder(): string {
    return join(this.#o.data, "updates");
  }

  view(): UpdateView {
    return { version: this.#o.build.version, state: this.#state, to: this.#to, why: this.#why, running: this.#o.work.running() };
  }

  #now(state: UpdateView["state"], why: string | null = null): void {
    this.#state = state;
    this.#why = why;
    this.#o.changed();
  }

  /** Nothing is started here. The person sees what it is, and says yes after that. */
  async choose(file: string): Promise<void> {
    if (this.#state === "checking" || this.#state === "waiting" || this.#state === "installing") return;
    this.#o.remember(null);
    this.#now("checking");
    try {
      if (!installedIn(this.#o.program)) throw new Error("This copy of the app was not installed with its setup, so it cannot replace itself. Install the new version by hand.");
      this.#taken = await takeUpdate(file, this.#folder, this.#o.key, this.#o.build);
      this.#to = this.#taken.version;
      this.#now("ready");
    } catch (error) {
      this.#o.note("update-refused");
      this.#now("refused", error instanceof Error ? error.message : String(error));
    }
  }

  /** `cut`: the person does not want to wait for what runs. */
  async install(cut: boolean): Promise<void> {
    if (!this.#taken || (this.#state !== "ready" && this.#state !== "waiting")) return;
    const running = await this.#o.work.hold(); // first, so that nothing starts between the look and the end
    if (running > 0 && !cut) {
      if (this.#state !== "waiting") this.#o.note("update-waits");
      return this.#now("waiting");
    }
    this.#now("installing");
    try {
      await this.#start(cut);
    } catch (error) {
      this.#o.note(`update ${String(error)}`);
      this.#o.remember(null);
      await this.#o.work.goOn();
      this.#now("refused", "The update did not start. Nothing was changed, and your work goes on.");
    }
  }

  /** Called again and again while it waits. */
  async tick(): Promise<void> {
    if (this.#state === "waiting" && this.#o.work.running() === 0) await this.install(false);
  }

  async cancel(): Promise<void> {
    if (this.#state === "installing" || this.#state === "checking") return;
    const waited = this.#state === "waiting";
    this.#taken = null;
    this.#to = null;
    this.#o.remember(null);
    rmSync(this.#folder, { recursive: true, force: true });
    if (waited) await this.#o.work.goOn();
    this.#now(null);
  }

  async #start(cut: boolean): Promise<void> {
    const { build, data, program, quiet } = this.#o;
    const [root, taken] = [installedIn(program), this.#taken!];
    if (!root || (await contentOf(taken.file)).sha256 !== taken.sha256) throw new Error("the file changed");
    this.#o.remember({ from: build.version, to: taken.version });
    await this.#o.work.end(cut);
    // The setup shows how far it is, waits until this app has ended, and starts the app again in any case.
    const words = [quiet ? "/VERYSILENT" : "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/CURRENTUSER", `/DIR=${root}`, `/RELAUNCH=${program}`, `/LOG=${join(data, "update.log")}`];
    const setup = spawn(taken.file, words, { detached: true, stdio: "ignore", cwd: root });
    await new Promise<void>((done, failed) => setup.once("spawn", done).once("error", failed));
    setup.unref();
    this.#o.note("update-started");
    this.#o.quit();
  }
}
