/**
 * What the app does to this computer. In quiet mode (tests) nothing of it is real: no window comes to
 * the front, nothing is registered, no browser and no terminal opens.
 */
import { app, dialog, shell, type BrowserWindow } from "electron";
import { spawn } from "node:child_process";
import { appendFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import type { LoginItems } from "./login.js";
import { startOf, thisMachine, type Machine } from "./programs.js";

export const quiet = process.env.WORKER_APP_QUIET === "1";

const wrote = (what: string) => appendFileSync(join(app.getPath("userData"), "quiet.log"), `${what}\n`);
let atLogin = false;

export const loginItems: LoginItems = quiet
  ? { setLoginItemSettings: (s) => (wrote(`login ${(atLogin = s.openAtLogin)}`), undefined), getLoginItemSettings: () => ({ openAtLogin: atLogin }) }
  : app;

export function openOutside(address: string): void {
  if (quiet) wrote(`browser ${address}`);
  else void shell.openExternal(address);
}

export async function askFolder(over: BrowserWindow): Promise<string | null> {
  if (quiet) return process.env.WORKER_APP_CHOSEN ?? null;
  const done = await dialog.showOpenDialog(over, { properties: ["openDirectory", "createDirectory"] });
  return done.filePaths[0] ?? null;
}

export async function askUpdate(over: BrowserWindow): Promise<string | null> {
  if (quiet) return process.env.WORKER_APP_UPDATE ?? null;
  const filters = [{ name: "Setup of the app", extensions: ["exe"] }];
  return (await dialog.showOpenDialog(over, { properties: ["openFile"], filters })).filePaths[0] ?? null;
}

/** Quiet mode sees only the programs in one folder, so that a test never reaches the real ones. */
export async function readMachine(saved: Machine["saved"]): Promise<Machine> {
  const only = quiet ? process.env.WORKER_APP_PROGRAMS : undefined;
  if (only === undefined) return { ...(await thisMachine(homedir())), saved };
  const { SystemRoot, TEMP } = process.env;
  const env = { SystemRoot, TEMP, PATH: only, APPDATA: only, LOCALAPPDATA: only, ProgramFiles: only };
  return { platform: process.platform, env, home: only, loginPath: "", saved };
}

/**
 * Starts the program's own sign-in. On Windows it gets a terminal window of its own, because it may
 * ask something there. The app does not see what is typed. Both paths come from `programs.ts`.
 */
export function startSignIn(path: string, words: string[], machine: Machine): void {
  const argv = startOf(path, machine);
  if (!argv) throw new Error("This program cannot be started from here. Sign in with its own command.");
  const [file = "", ...rest] = [...argv, ...words];
  const options = { env: machine.env, stdio: "ignore", detached: true } as const;
  if (process.platform === "win32" && !quiet) {
    const line = [file, ...rest].map((part) => `"${part}"`).join(" ");
    const cmd = join(process.env.SystemRoot || "C:\\Windows", "System32", "cmd.exe");
    spawn(cmd, ["/d", "/s", "/c", `"start "Sign in" ${line}"`], { ...options, windowsVerbatimArguments: true, windowsHide: true }).unref();
  } else spawn(file, rest, { ...options, windowsHide: true }).unref();
}
