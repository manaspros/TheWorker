/** An update: from the file that the person chose, over the wait for running work, to the setup that takes over. */
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { basename, dirname, join } from "node:path";
import { contentOf, takeUpdate, type Build, type Taken } from "./update.js";
import type { UpdateView } from "./view.js";

export interface Work {
  /**
   * Starts no new task from now on, and says how many still run. The next start of the app goes on.
   * null: nobody knows, as while the harness starts. Then work may run.
   */
  hold(): Promise<number | null>;
  /** Takes that back. */
  goOn(): Promise<void>;
  running(): number | null;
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
  /** Starts the setup. A test has its own. */
  run?(file: string, words: string[], folder: string): Promise<void>;
}

async function run(file: string, words: string[], folder: string): Promise<void> {
  const setup = spawn(file, words, { detached: true, stdio: "ignore", cwd: folder });
  await new Promise<void>((done, failed) => setup.once("spawn", done).once("error", failed));
  setup.unref();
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
  #late = false; // the harness did not hear yet that it may go on
  #held = false; // the harness has said how many run, and starts no new one

  constructor(options: Options, before: { from: string; to: string } | null) {
    this.#o = options;
    this.#clear();
    if (!before) return;
    this.#to = before.to;
    this.#state = options.build.version === before.to ? "done" : "failed";
    options.note(`update-${this.#state} ${before.from} ${before.to}`);
  }

  get #folder(): string {
    return join(this.#o.data, "updates");
  }

  /** The setup that has just started this app can still hold its own file. Then the next start removes it. */
  #clear(): void {
    try {
      rmSync(this.#folder, { recursive: true, force: true });
    } catch (error) {
      this.#o.note(`update-file-stays ${(error as NodeJS.ErrnoException).code ?? ""}`);
    }
  }

  /** The work is held for an update, also over a new start of the harness. */
  get holds(): boolean {
    return this.#state === "waiting" || this.#state === "installing";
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
      mkdirSync(this.#folder, { recursive: true });
      // A new folder each time: nobody has put anything beside the copy, and an old one is not in the way.
      this.#taken = await takeUpdate(file, mkdtempSync(join(this.#folder, "new-")), this.#o.key, this.#o.build);
      this.#to = this.#taken.version;
      this.#now("ready");
    } catch (error) {
      this.#o.note("update-refused");
      this.#clear();
      this.#now("refused", error instanceof Error ? error.message : String(error));
    }
  }

  /** Ends in a state with a button, whatever the harness says. If it hangs, `tick` tells it later. */
  async #back(state: "refused" | null, what: string): Promise<void> {
    try {
      await this.#o.work.goOn();
      this.#late = false;
      this.#now(state, state && `${what} Nothing was changed, and your work goes on.`);
    } catch (error) {
      this.#o.note(`go-on ${String(error)}`);
      this.#late = true;
      this.#now("refused", `${what} Nothing was changed. But the background program does not answer. Your work goes on as soon as it does. If that takes long, restart the computer.`);
    }
  }

  /** `cut`: the person does not want to wait for what runs. */
  async install(cut: boolean): Promise<void> {
    const was = this.#state;
    if (!this.#taken || (was !== "ready" && was !== "waiting")) return;
    // First, so that nothing starts between the look and the end. No answer is not "nothing runs".
    const running = await this.#o.work.hold().catch(() => null);
    if (this.#state !== was) return this.#state === null ? this.#back(null, "The update is off.") : undefined; // another press meanwhile
    this.#held = running !== null;
    if (running !== 0 && !cut) {
      if (was !== "waiting") this.#o.note("update-waits");
      return this.#now("waiting");
    }
    this.#now("installing");
    try {
      await this.#start(cut);
    } catch (error) {
      this.#o.note(`update ${String(error)}`);
      this.#o.remember(null);
      await this.#back("refused", "The update did not start.");
    }
  }

  /** Called again and again while it waits. */
  async tick(): Promise<void> {
    if (this.#late && !this.holds) {
      this.#late = await this.#o.work.goOn().then(() => false, () => true);
      if (!this.#late && this.#state === "refused") this.#now("refused", "The background program answers again, and your work goes on. The update did not start. You can choose the file again.");
    }
    if (this.#state !== "waiting") return;
    const running = this.#o.work.running();
    if (running === 0 || (running !== null && !this.#held)) await this.install(false);
  }

  async cancel(): Promise<void> {
    if (this.#state === "installing" || this.#state === "checking") return;
    const waited = this.#state === "waiting";
    this.#taken = null;
    this.#to = null;
    this.#o.remember(null);
    this.#clear();
    if (waited) await this.#back(null, "The update is off.");
    else this.#now(null);
  }

  async #start(cut: boolean): Promise<void> {
    const { build, data, program, quiet } = this.#o;
    const [root, taken] = [installedIn(program), this.#taken!];
    if (!root) throw new Error("not installed");
    this.#o.remember({ from: build.version, to: taken.version });
    await this.#o.work.end(cut);
    // The setup shows how far it is, waits until this app has ended, and starts the app again in any case.
    const words = [quiet ? "/VERYSILENT" : "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/CURRENTUSER", `/DIR=${root}`, `/RELAUNCH=${program}`, `/LOG=${join(data, "update.log")}`];
    // Last of all, because the end of the work takes seconds. A program of this person that is quick enough
    // could still change it, and could as well change the installed app itself.
    if ((await contentOf(taken.file)).sha256 !== taken.sha256) throw new Error("the file changed");
    await (this.#o.run ?? run)(taken.file, words, root);
    this.#o.note("update-started");
    this.#o.quit();
  }
}
