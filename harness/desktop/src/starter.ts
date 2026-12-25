/**
 * Who starts the harness. The trial starts it detached, with its output in a file and not in a pipe,
 * so that nothing of it depends on the app. The real app would ask a service of the person's account
 * instead (Task Scheduler, launchd, systemd): that is another function of the type `Starter`.
 */
import { spawn, type ChildProcess } from "node:child_process";
import { closeSync, openSync } from "node:fs";

/** `up` runs due work and serves the page. `web` serves the page only, which is our pause. */
export type Mode = "up" | "web";

export interface Start {
  home: string;
  mode: Mode;
  port: number;
  log: string;
}
export type Starter = (start: Start) => Promise<ChildProcess>;

export function detached(python: string, folder: () => string, path: () => Promise<string>): Starter {
  return async ({ home, mode, port, log }) => {
    const env: NodeJS.ProcessEnv = { ...process.env };
    for (const key of Object.keys(env))
      if (/^(PATH|ELECTRON_.*|NODE_OPTIONS|PYTHON.*)$/i.test(key)) delete env[key];
    env.PATH = await path();
    // -I: nothing from the current folder or the person's own Python. -u: the link is written at once.
    const program = ["-I", "-u", "-X", "utf8", "-m", "theworker_harness.cli", "--home", home];
    const command = mode === "up" ? ["up", "--no-browser"] : ["web"];
    const out = openSync(log, "w", 0o600);
    try {
      const child = spawn(python, [...program, ...command, "--port", String(port)], {
        cwd: folder(),
        env,
        detached: true,
        windowsHide: true,
        stdio: ["ignore", out, out],
      });
      child.unref();
      return child;
    } finally {
      closeSync(out);
    }
  };
}
