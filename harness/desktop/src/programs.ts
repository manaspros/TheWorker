/**
 * Finds `claude` and `codex` when the app was started by a click, so without a shell's PATH, and
 * asks each for its version and its sign-in with its own commands. Their files are never read.
 */
import { execFile } from "node:child_process";
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import * as nodePath from "node:path";

export type Name = "claude" | "codex";

export interface Program {
  name: Name;
  path: string | null;
  version: string | null;
  signedIn: "yes" | "no" | "unknown";
  detail: string;
}

export interface Machine {
  platform: NodeJS.Platform;
  env: NodeJS.ProcessEnv;
  home: string;
  /** PATH as a new login would get it: the registry on Windows, the login shell elsewhere. */
  loginPath: string;
  /** Where each program was the last time it worked. */
  saved: Partial<Record<Name, string>>;
}

export interface Answer {
  code: number;
  out: string;
}
export type Run = (argv: string[], env: NodeJS.ProcessEnv) => Promise<Answer>;

const ASK: Record<Name, { status: string[]; help: string }> = {
  claude: { status: ["auth", "status"], help: "Run `claude auth login`." },
  codex: { status: ["login", "status"], help: "Run `codex login`." },
};

const pathOf = (m: Machine) => (m.platform === "win32" ? nodePath.win32 : nodePath.posix);

function variable(env: NodeJS.ProcessEnv, name: string): string {
  const key = Object.keys(env).find((k) => k.toUpperCase() === name.toUpperCase());
  return (key && env[key]) || "";
}

/** Folders in which installers put programs, for when no PATH names them. */
function usualFolders(m: Machine): string[] {
  const at = pathOf(m);
  if (m.platform === "win32") {
    const roaming = variable(m.env, "APPDATA") || at.join(m.home, "AppData", "Roaming");
    const local = variable(m.env, "LOCALAPPDATA") || at.join(m.home, "AppData", "Local");
    const programs = variable(m.env, "ProgramFiles") || "C:\\Program Files";
    return [
      at.join(m.home, ".local", "bin"),
      at.join(roaming, "npm"),
      at.join(local, "Programs", "OpenAI", "Codex", "bin"),
      at.join(local, "Microsoft", "WinGet", "Links"),
      at.join(local, "pnpm"),
      at.join(local, "Volta", "bin"),
      at.join(m.home, "scoop", "shims"),
      at.join(m.home, ".bun", "bin"),
      at.join(programs, "nodejs"),
    ];
  }
  const nvm = at.join(m.home, ".nvm", "versions", "node");
  const versions = existsSync(nvm) ? readdirSync(nvm).sort().reverse() : [];
  return [
    at.join(m.home, ".local", "bin"),
    "/opt/homebrew/bin",
    "/usr/local/bin",
    at.join(m.home, ".npm-global", "bin"),
    at.join(m.home, ".volta", "bin"),
    at.join(m.home, ".bun", "bin"),
    ...versions.map((v) => at.join(nvm, v, "bin")),
  ];
}

/** Absolute folders only, so that a program in the current folder is never picked up. */
export function searchFolders(m: Machine): string[] {
  const at = pathOf(m);
  const listed = [variable(m.env, "PATH"), m.loginPath].flatMap((p) => p.split(at.delimiter));
  const seen = new Set<string>();
  // The usual folders come first, so that a click and a terminal find the same program.
  return [...usualFolders(m), ...listed.map((f) => f.trim().replace(/^"|"$/g, ""))].filter((folder) => {
    const key = m.platform === "win32" ? folder.toLowerCase().replace(/\\+$/, "") : folder;
    return at.isAbsolute(folder) && !seen.has(key) && !!seen.add(key);
  });
}

function isFile(path: string): boolean {
  try {
    return statSync(path).isFile();
  } catch {
    // A Windows app alias cannot be looked at, but it can be started.
    return existsSync(path);
  }
}

/** Every place that has it, best first. The saved place wins while the file is there. */
export function findAll(name: string, m: Machine, folders = searchFolders(m)): string[] {
  const endings = m.platform === "win32" ? [".exe", ".cmd", ".bat"] : [""];
  const saved = m.saved[name as Name];
  const all = folders.flatMap((folder) => endings.map((ending) => pathOf(m).join(folder, name + ending)));
  return [...new Set(saved ? [saved, ...all] : all)].filter(isFile);
}

const SHIM = /"%(?:~dp0|dp0%)\\?([^"%]+\.(?:js|cjs|mjs|exe))"/gi;

/**
 * How to start it without a shell. An npm .cmd file is replaced by what it launches, because
 * cmd.exe would read the arguments a second time. The harness does the same (engines/process.py).
 */
export function startOf(path: string, m: Machine): string[] | null {
  if (!/\.(cmd|bat)$/i.test(path)) return [path];
  const at = pathOf(m);
  const folder = at.dirname(path);
  for (const match of [...readFileSync(path, "utf8").matchAll(SHIM)].reverse()) {
    const target = at.join(folder, match[1] ?? "");
    if (/node\.exe$/i.test(target) || !isFile(target)) continue;
    if (/\.exe$/i.test(target)) return [target];
    const node = isFile(at.join(folder, "node.exe")) ? at.join(folder, "node.exe") : (findAll("node", m)[0] ?? null);
    return node ? [node, target] : null;
  }
  return null;
}

export const run: Run = (argv, env) =>
  new Promise((resolve) => {
    const [file = "", ...rest] = argv;
    const options = { env, windowsHide: true, timeout: 20_000, encoding: "utf8" as const };
    const child = execFile(file, rest, options, (error, stdout, stderr) => {
      const code = error ? (typeof error.code === "number" ? error.code : -1) : 0;
      resolve({ code, out: `${stdout}\n${stderr}`.trim() });
    });
    child.stdin?.end();
  });

/** Only yes or no and the kind of sign-in. The full answer also holds an address or part of a key. */
export function readStatus(name: Name, answer: Answer): Pick<Program, "signedIn" | "detail"> {
  if (name === "claude") {
    try {
      const status = JSON.parse(answer.out) as { loggedIn?: unknown; authMethod?: unknown };
      if (status.loggedIn !== true) return { signedIn: "no", detail: ASK.claude.help };
      const how = String(status.authMethod ?? "");
      return { signedIn: "yes", detail: /^[\w.-]{1,40}$/.test(how) ? `Signed in with ${how}.` : "Signed in." };
    } catch {
      return { signedIn: "unknown", detail: "Its status command gave no answer that we can read." };
    }
  }
  const line = answer.out.split("\n").find((l) => l.startsWith("Logged in"));
  if (answer.code === 0 && line) return { signedIn: "yes", detail: `${line.split(" - ")[0]?.trim()}.` };
  if (/not logged in/i.test(answer.out)) return { signedIn: "no", detail: ASK.codex.help };
  return { signedIn: "unknown", detail: "Its status command gave no answer that we can read." };
}

/** The first place where it really starts. */
export async function look(name: Name, m: Machine, start: Run = run): Promise<Program> {
  const at = pathOf(m);
  const env: NodeJS.ProcessEnv = { ...m.env };
  for (const key of Object.keys(env)) if (key.toUpperCase() === "PATH") delete env[key];
  env.PATH = searchFolders(m).join(at.delimiter);
  let last: Program = { name, path: null, version: null, signedIn: "unknown", detail: "Not found on this computer." };
  for (const path of findAll(name, m)) {
    const argv = startOf(path, m);
    if (!argv) {
      last = { ...last, path, detail: "Found, but we cannot see what this file starts, or Node is missing." };
      continue;
    }
    const version = await start([...argv, "--version"], env);
    const number = /\d+\.\d+\.\d+[\w.-]*/.exec(version.out)?.[0];
    if (version.code === 0 && number)
      return { name, path, version: number, ...readStatus(name, await start([...argv, ...ASK[name].status], env)) };
    last = { ...last, path, detail: "Found, but it does not start." };
  }
  return last;
}

/**
 * The PATH for the harness. The two programs come first, so that the harness starts the ones that
 * the app shows. The other folders come last, so that a program that is installed later is found.
 */
export function pathForHarness(m: Machine): string {
  const at = pathOf(m);
  const folders = searchFolders(m);
  const programs = ["claude", "codex"].flatMap((n) => findAll(n, m, folders).slice(0, 1).map((p) => at.dirname(p)));
  const own = variable(m.env, "PATH").split(at.delimiter).filter(Boolean);
  return [...new Set([...programs, ...own, ...folders])].join(at.delimiter);
}

/** `%NAME%` in a registry PATH. An unknown name stays as it is, and is then not a folder. */
export function expand(text: string, env: NodeJS.ProcessEnv): string {
  return text.replace(/%([^%;]+)%/g, (whole, name: string) => variable(env, name) || whole);
}

export async function thisMachine(home: string, env = process.env, start: Run = run): Promise<Machine> {
  let loginPath = "";
  if (process.platform === "win32") {
    const reg = nodePath.join(variable(env, "SystemRoot") || "C:\\Windows", "System32", "reg.exe");
    const keys = [
      "HKLM\\SYSTEM\\CurrentControlSet\\Control\\Session Manager\\Environment",
      "HKCU\\Environment",
    ];
    const answers = await Promise.all(keys.map((k) => start([reg, "query", k, "/v", "Path"], env)));
    loginPath = answers
      .map((a) => /REG_(?:EXPAND_)?SZ\s+(.*)/.exec(a.out)?.[1]?.trim() ?? "")
      .map((p) => expand(p, env))
      .join(";");
  } else {
    // Programs such as nvm change PATH only in the files that an interactive login shell reads.
    const answer = await start([env.SHELL || "/bin/sh", "-ilc", 'printf "<<%s>>" "$PATH"'], env);
    loginPath = /<<(.*)>>/s.exec(answer.out)?.[1] ?? "";
  }
  return { platform: process.platform, env, home, loginPath, saved: {} };
}
