/**
 * Who starts the harness. The trial starts it detached, with its output in a file and not in a pipe,
 * so that nothing of it depends on the app. The real app would ask a service of the person's account
 * instead (Task Scheduler, launchd, systemd): that is another function of the type `Starter`.
 */
import { spawn, type ChildProcess } from "node:child_process";
import { closeSync, openSync } from "node:fs";

export interface Start {
  home: string;
  port: number;
  log: string;
  /** The person asked for it. Otherwise an earlier "Stop everything" still counts, and it ends with code 0. */
  asked: boolean;
}
export type Starter = (start: Start) => Promise<ChildProcess>;

export function detached(python: string, folder: () => string, path: () => Promise<string>): Starter {
  return async ({ home, port, log, asked }) => {
    const env: NodeJS.ProcessEnv = { ...process.env };
    for (const key of Object.keys(env))
      if (/^(PATH|ELECTRON_.*|NODE_OPTIONS|PYTHON.*)$/i.test(key)) delete env[key];
    env.PATH = await path();
    // -I: nothing from the current folder or the person's own Python. -u: the link is written at once.
    const program = ["-I", "-u", "-X", "utf8", "-m", "theworker_harness.cli", "--home", home];
    const command = ["up", "--no-browser", "--port", String(port), ...(asked ? [] : ["--unless-stopped"])];
    const out = openSync(log, "w", 0o600);
    try {
      const child = spawn(python, [...program, ...command], {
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
