/**
 * Measures the packaged app on this computer: `node out/test/measure.js start|kill|clis`.
 * It is started as Explorer would do it, with a short PATH, and in quiet mode, so nothing shows.
 */
import { spawn, execFileSync } from "node:child_process";
import { writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import { call } from "../src/client.js";
import { EXAMPLES } from "../src/first.js";
import { isAlive } from "../src/harness.js";
import { look, searchFolders, thisMachine } from "../src/programs.js";
import { cleanUp, demoTask, enter, lines, pidOf, place, ROOT, task, times, until, type Place } from "./help.js";

const EXE = join(ROOT, "var", process.env.MEASURE ?? "package-4", "TheWorker trial-win32-x64", "TheWorker trial.exe");
const keep = ["SystemRoot", "SystemDrive", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "ProgramFiles", "ProgramData", "TEMP", "TMP", "USERNAME", "COMPUTERNAME"];
const short = Object.fromEntries(keep.map((k) => [k, process.env[k] ?? ""]));
short.PATH = `${process.env.SystemRoot}\\System32;${process.env.SystemRoot}`;

function click(p: Place, env: Record<string, string> = p.env) {
  const at = Date.now();
  const child = spawn(EXE, [], { env: { ...short, ...env }, stdio: "ignore", detached: true });
  child.unref();
  return { at, pid: child.pid ?? 0 };
}
/** Memory of a process and everything below it, in MB: working set and private. */
function memory(pid: number): string {
  const ask = `$all=Get-CimInstance Win32_Process; $ids=@(${pid}); do { $n=$ids.Count; $ids+=@($all | ? { $ids -contains $_.ParentProcessId -and $ids -notcontains $_.ProcessId -and $_.Name -ne 'python.exe' } | % ProcessId) } while ($ids.Count -gt $n); $p=Get-Process -Id $ids -ea 0; '{0} processes, {1:n0} MB working set, {2:n0} MB private' -f $p.Count,(($p|measure WorkingSet64 -Sum).Sum/1MB),(($p|measure PrivateMemorySize64 -Sum).Sum/1MB)`;
  return execFileSync("powershell", ["-NoProfile", "-Command", ask], { encoding: "utf8" }).trim();
}
function end(pid: number): void {
  if (isAlive(pid)) execFileSync("taskkill", ["/PID", String(pid), "/F"], { stdio: "ignore" });
}
const seconds = (from: number, to: number | undefined) => (to ? `${((to - from) / 1000).toFixed(2)} s` : "never");
const settle = (ms: number) => new Promise((r) => setTimeout(r, ms));

async function start(): Promise<void> {
  const first = await place("ready", false);
  let run = click(first);
  await until("a harness", 60, () => times(first)["harness-ready"]);
  await until("the agents", 20, () => times(first)["agents-known"]);
  const t = times(first);
  console.log(`first start: visible ${seconds(run.at, t["screen-visible"])}, can type ${seconds(run.at, t["can-type"])}, agents known ${seconds(run.at, t["agents-known"])}, harness ready ${seconds(run.at, t["harness-ready"])}`);
  end(run.pid);
  await cleanUp(first);

  // As if Enter was pressed at once: the task waits in the settings, and starts as soon as it can.
  const eager = await place("ready", false);
  const text = EXAMPLES.downloads.text;
  writeFileSync(join(eager.data, "settings.json"), JSON.stringify({ sent: { text, example: "downloads", at: new Date().toISOString(), key: "0123456789abcdef", first: null } }));
  run = click(eager);
  await until("the first task", 60, () => times(eager)["first-started"]);
  console.log(`first task started, Enter pressed at once: ${seconds(run.at, times(eager)["first-started"])}`);
  end(run.pid);
  await cleanUp(eager);

  const p = await place();
  for (const what of ["harness off", "harness on", "harness off", "harness on"]) {
    if (what === "harness off") await cleanUp(p);
    await settle(500);
    run = click(p);
    const at = run.at;
    const shown = await until("the page", 60, () => ((times(p)["page-visible"] ?? 0) > at ? times(p) : null));
    console.log(`next start, ${what}: visible ${seconds(at, shown["screen-visible"])}, harness ready ${seconds(at, shown["harness-ready"])}, page ${seconds(at, shown["page-visible"])}`);
    if (what === "harness on") {
      await settle(4_000);
      console.log(`  window open: ${memory(run.pid)}\n  harness: ${memory(pidOf(p) ?? 0)}`);
    }
    end(run.pid);
    await settle(3_000); // the next copy quits while this one still ends: only one may run
  }
  await cleanUp(p);
}

async function kill(): Promise<void> {
  const p = await place();
  let run = click(p);
  await until("the page", 60, () => times(p)["page-visible"]);
  let s = await enter(p);
  let id = await demoTask(s, p, 6);
  await until("the demo", 20, () => lines(p).length === 1);
  end(run.pid);
  console.log(`app killed: app alive ${isAlive(run.pid)}, harness alive ${isAlive(pidOf(p) ?? 0)}`);
  await until("its end", 30, async () => (await task(s, id)).status === "done");
  console.log(`  demo task: done, ran ${lines(p).filter((l) => l.startsWith("start")).length} time(s)`);

  await settle(3_000);
  run = click(p);
  await until("the page", 60, () => (times(p)["page-visible"] ?? 0) > run.at);
  id = await demoTask(s, p, 20);
  await until("the demo", 20, () => lines(p).length === 3);
  const script = Number(lines(p)[2]?.split(" ")[1]);
  const at = Date.now();
  end(pidOf(p) ?? 0);
  await settle(300);
  console.log(`harness killed: its command alive ${isAlive(script)}`);
  await until("a new harness", 60, () => (times(p)["harness-ready"] ?? 0) > at);
  console.log(`  the open app started a new one after ${seconds(at, times(p)["harness-ready"])}`);
  s = await enter(p);
  let was = "";
  await until("the end of the demo", 540, async () => {
    const row = (await task(s, id)) as { status: string; wake?: { due_at: string; reason: string } | null };
    const now = `${row.status} ${row.wake?.due_at ?? ""} ${row.wake?.reason ?? ""}`;
    if (now !== was) console.log(`  ${seconds(at, Date.now())}: ${(was = now)}`);
    return row.status === "done" || row.status === "waiting_on";
  });
  console.log(`  ran ${lines(p).filter((l) => l.startsWith("start")).length - 1} time(s)`);
  end(run.pid);
  await cleanUp(p);
}

async function clis(): Promise<void> {
  const real = await thisMachine(homedir(), short);
  const bare = { ...real, loginPath: "" };
  const say = (p: Awaited<ReturnType<typeof look>>) => `${p.name}: ${p.version ?? "none"}, signed in: ${p.signedIn}, ${p.path?.replace(homedir(), "~") ?? p.detail}`;
  for (const [how, m] of [["short PATH and registry", real], ["short PATH, no registry", bare]] as const) {
    const at = Date.now();
    const found = await Promise.all([look("claude", m), look("codex", m)]);
    console.log(`${how} (${searchFolders(m).length} folders, ${Date.now() - at} ms)\n  ${found.map(say).join("\n  ")}`);
  }
  // The harness runs detached and without a terminal, and asks the real programs for their sign-in.
  const p = await place();
  const { WORKER_APP_PROGRAMS: _, ...env } = p.env;
  writeFileSync(join(p.home, "config.toml"), "");
  const run = click(p, env);
  await until("the page", 60, () => times(p)["page-visible"]);
  const engines = await call<{ name: string; available: boolean; version: string | null }[]>(await enter(p), "api/engines");
  console.log("asked by the detached harness, without a terminal:");
  for (const e of engines) if (e.name !== "native") console.log(`  ${e.name}: signed in and usable ${e.available}, version ${e.version}`);
  end(run.pid);
  await cleanUp(p);
}

const work = { start, kill, clis }[process.argv[2] ?? ""];
if (!work) throw new Error("start, kill or clis");
void work().then(() => process.exit(0), (error: unknown) => (console.log(error), process.exit(1)));
