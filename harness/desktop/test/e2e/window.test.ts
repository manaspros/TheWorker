/** What happens to the work when the window, the app or the harness ends, and what the page may do. */
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { isAlive } from "../../src/harness.js";
import { call, type Work } from "../../src/client.js";
import { demoTask, enter, lines, pidOf, place, PYTHON, quietLog, ROOT, task, times, until } from "../help.js";
import type { Page } from "playwright";
import { picture, run } from "./run.js";

const shown = { state: "attached", timeout: 40_000 } as const;

test("HK02 a demo task finishes after the window is closed, and after the app has quit", { timeout: 100_000 }, async (t) => {
  const p = await place();
  const first = await run(t, p);
  await first.own.waitForSelector("body[data-screen=page]", shown);
  const pid = pidOf(p);
  const s = await enter(p);

  const one = await demoTask(s, p, 12);
  await until("the demo to start", 20, () => lines(p).length === 1);
  await first.app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0]?.close());
  await until("the window to close", 5, () => first.app.windows().length === 0);
  assert.equal(lines(p).length, 1, "the window was closed while the demo ran");
  await until("the demo to finish without a window", 30, async () => (await task(s, one)).status === "done");

  const two = await demoTask(s, p, 25);
  await until("the second demo to start", 20, () => lines(p).length === 3);
  await first.quit();
  assert.equal(lines(p).length, 3, "the app quit while the demo ran");
  await until("the demo to finish without the app", 45, async () => (await task(s, two)).status === "done");

  const again = await run(t, p);
  await again.own.waitForSelector("body[data-screen=page]", shown);
  assert.equal(pidOf(p), pid, "the new app connected to the harness that ran");
});

test("HK05 the page has no bridge and no Node, and links do not leave the local server", { timeout: 60_000 }, async (t) => {
  const p = await place();
  const { app, own, page } = await run(t, p);
  await own.waitForSelector("body[data-screen=page]", shown);
  const view = await page();
  const base = view.url();
  assert.deepEqual(await view.evaluate(() => ["require", "process", "app", "electron"].filter((n) => n in window)), []);
  assert.deepEqual(await own.evaluate(() => ["require", "process", "electron"].filter((n) => n in window)), []);
  assert.equal(await view.evaluate(() => document.cookie), "");

  await view.evaluate(() => void (location.href = "https://example.com/a"));
  await view.evaluate(() => void window.open("https://example.com/b"));
  await view.evaluate(() => void window.open("file:///C:/Windows/System32/calc.exe"));
  await view.evaluate(() => void (location.href = "ms-settings:"));
  await view.evaluate(() => void (location.href = "app://worker/"));
  await view.waitForTimeout(500);
  assert.equal(view.url(), base);
  assert.equal(app.windows().length, 2, "no new window");
  assert.deepEqual(quietLog(p), ["browser https://example.com/a", "browser https://example.com/b"]);
  assert.equal(await view.evaluate(() => navigator.permissions.query({ name: "geolocation" }).then((x) => x.state)), "denied");
});

test("the main process checks what the own screen sends", { timeout: 60_000 }, async (t) => {
  const p = await place("missing", false);
  const { own } = await run(t, p);
  await own.evaluate(async () => {
    const loose = (window as unknown as { app: Record<string, (...a: unknown[]) => Promise<void>> }).app;
    await loose.install?.("C:\\Windows\\System32\\calc.exe");
    await loose.signIn?.({ path: "calc.exe" });
    await loose.act?.("rm");
    await loose.go?.("starting");
    await loose.set?.("folder", "C:\\");
    await loose.set?.("startAtLogin", "yes");
    await loose.firstTask?.("x".repeat(20_001));
    await loose.draft?.("Delete my Downloads", "downloads");
    await loose.answer?.("daily", true, "18:00; rm");
    await loose.say?.("hello");
    await loose.connect?.("http://example.com/#token=aaaaaaaaaaaaaaaaaaaaaaaa");
  });
  assert.deepEqual(quietLog(p), []);
  const kept = JSON.parse(readFileSync(join(p.data, "settings.json"), "utf8")) as { folder: string; sent: unknown; draft: { example: unknown } | null };
  assert.equal(kept.folder, p.work);
  assert.equal(kept.sent, null);
  assert.equal(kept.draft?.example ?? null, null, "other words are not an example");
  assert.equal(await own.locator("body").getAttribute("data-screen"), "first");
});

test("HK02 pause lets running work end and starts nothing; 'Stop everything' asks once", { timeout: 100_000 }, async (t) => {
  const p = await place();
  const { app, own } = await run(t, p);
  await own.waitForSelector("body[data-screen=page]", shown);
  const menu = (label: string) =>
    app.evaluate((_, wanted) => {
      const made = (globalThis as unknown as { workerMenu(): Electron.Menu }).workerMenu();
      const item = made.items.find((i) => i.label === wanted);
      if (!item) throw new Error(`no ${wanted} in ${made.items.map((i) => i.label).join(", ")}`);
      item.click();
    }, label);
  const before = pidOf(p);
  const id = await demoTask(await enter(p), p, 5);
  await until("the demo to start", 20, () => lines(p).length === 1);
  await menu("Settings");
  await own.waitForSelector("#pause:has-text('Pause')");
  await own.click("#pause");
  await own.waitForSelector("text=Paused. No task starts.", { timeout: 40_000 });
  assert.equal(lines(p).length, 2, "the pause waited for the running task");
  const s = await enter(p);
  assert.equal(pidOf(p), before, "a pause does not start the background program again");
  assert.equal((await task(s, id)).status, "done");
  const kept = await demoTask(s, p, 6);
  await own.waitForTimeout(4_000);
  assert.equal((await task(s, kept)).status, "waiting_wake", "nothing starts during a pause");

  await menu("Go on");
  await until("the waiting task to run", 40, () => lines(p).length === 3);
  await own.waitForSelector("text=Working on 1 task.");
  const pid = pidOf(p) ?? 0;
  await menu("Stop everything");
  await own.waitForSelector("text=1 task is running. It is cut off now");
  await picture(own, "10-stop-asks");
  assert.ok(isAlive(pid));
  await own.click("#stop-yes");
  await own.waitForSelector("text=Off. No work runs.");
  assert.equal(isAlive(pid), false);
  assert.equal(pidOf(p), null);
});

test("'Stop everything' stays over a new start of the app, until the person starts it again", { timeout: 100_000 }, async (t) => {
  const p = await place();
  const first = await run(t, p);
  await first.own.waitForSelector("body[data-screen=page]", shown);
  const s = await enter(p);
  const id = await demoTask(s, p, 4);
  await until("the demo to start", 20, () => lines(p).length === 1);
  await first.own.evaluate(() => (window as unknown as { app: { act(a: string): Promise<void> } }).app.act("stop-yes"));
  await until("the harness to end", 20, () => pidOf(p) === null);
  await first.quit();

  const again = await run(t, p);
  await again.own.waitForSelector("text=All work is stopped.", { timeout: 30_000 });
  await picture(again.own, "12-stays-stopped");
  await again.own.waitForTimeout(3_000);
  assert.equal(pidOf(p), null, "the app does not start it by itself");
  assert.equal(lines(p).length, 1, "the task that was cut off waits");
  await again.own.click("#start");
  await again.own.waitForSelector("body[data-screen=page]", shown);
  await until("the task to be done", 40, async () => (await task(await enter(p), id)).status === "done");
});

/** Holds a file as Electron holds its lock: nobody else may write or delete it. */
const HOLD = `import ctypes,sys,time
from ctypes import wintypes as w
k=ctypes.WinDLL("kernel32");k.CreateFileW.restype=w.HANDLE
k.CreateFileW.argtypes=[w.LPCWSTR,w.DWORD,w.DWORD,ctypes.c_void_p,w.DWORD,w.DWORD,w.HANDLE]
for _ in range(400):
    h=k.CreateFileW(sys.argv[1],0x40000000,1,None,2,0x04000000,None)
    if h!=w.HANDLE(-1).value: break
    time.sleep(.01)
print("held",flush=True);time.sleep(float(sys.argv[2]))`;

/** Holds every thread of a process, as if it hung. */
const HANG = "import ctypes,sys;k=ctypes.windll.kernel32;k.OpenProcess.restype=ctypes.c_void_p;h=k.OpenProcess(0x800,0,int(sys.argv[1]));sys.exit(ctypes.windll.ntdll.NtSuspendProcess(ctypes.c_void_p(h)))";

test("a harness that hangs is ended too when the person said that work may be cut off", { timeout: 120_000, skip: process.platform !== "win32" }, async (t) => {
  const p = await place();
  const { app, own } = await run(t, p);
  await own.waitForSelector("body[data-screen=page]", shown);
  const pid = pidOf(p)!;
  let ended = false;
  app.process().once("exit", () => (ended = true));
  execFileSync(PYTHON, ["-I", "-c", HANG, String(pid)], { windowsHide: true });
  // As the setup asks for it.
  const exe = await app.evaluate(() => process.execPath);
  spawn(exe, [ROOT, "--end-for-setup"], { env: { ...process.env, ...p.env }, stdio: "ignore", windowsHide: true });
  try {
    await until("the app to end", 70, () => ended);
    assert.equal(isAlive(pid), false);
  } finally {
    if (isAlive(pid)) process.kill(pid); // it would answer nothing that tidies up
  }
});

test("after a killed app the next start waits for its lock", { timeout: 100_000, skip: process.platform !== "win32" }, async (t) => {
  const p = await place();
  const first = await run(t, p);
  await first.own.waitForSelector("body[data-screen=page]", shown);
  const pid = pidOf(p);
  // The key that the token of the harness is encrypted with is written some seconds after the very first start.
  const from = Date.now();
  await until("the key on disk", 40, () => existsSync(join(p.data, "Local State")) && readFileSync(join(p.data, "Local State"), "utf8").includes("encrypted_key"));
  console.log(`the key was on disk ${Date.now() - from} ms after the page`);
  const main = await first.app.evaluate(() => process.pid); // Playwright's own is that of a shell around it
  process.kill(main, "SIGKILL");
  await until("the app to end", 10, () => !isAlive(main));
  const holder = spawn(PYTHON, ["-c", HOLD, join(p.data, "lockfile"), "8"], { stdio: ["ignore", "pipe", "inherit"], windowsHide: true });
  t.after(() => holder.kill());
  await new Promise((r) => holder.stdout.once("data", r));
  const again = await run(t, p);
  await again.own.waitForSelector("body[data-screen=page]", shown);
  assert.ok(times(p)["lock-of-a-dead-copy"], "the lock was really held");
  assert.equal(pidOf(p), pid, "it connected to the harness that ran");
});

test("work that ends with the window goes on at the next start", { timeout: 100_000 }, async (t) => {
  const p = await place();
  const first = await run(t, p);
  await first.own.waitForSelector("body[data-screen=page]", shown);
  await first.own.evaluate(() => (window as unknown as { app: { set(n: string, on: boolean): Promise<void> } }).app.set("keepRunning", false));
  const s = await enter(p);
  const id = await demoTask(s, p, 5);
  await until("the demo to start", 20, () => lines(p).length === 1);
  const gone = new Promise((r) => first.app.process().once("exit", r));
  await first.app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0]?.close());
  await until("the pause", 10, async () => (await call<Work>(s, "api/work")).state === "paused");
  assert.equal((await task(s, id)).status, "running", "what runs is finished first");
  await gone;
  assert.equal(lines(p).length, 2);
  assert.equal(pidOf(p), null);

  const again = await run(t, p);
  await again.own.waitForSelector("body[data-screen=page]", shown);
  assert.equal((await call<Work>(await enter(p), "api/work")).state, "on");
  await again.quit(); // "Quit this app, keep working"
  assert.equal((await call<Work>(await enter(p), "api/work")).state, "on", "only closing the window ends the work");
});

test("a link connects only to a server of this person", { timeout: 100_000 }, async (t) => {
  const [p, other] = [await place(), await place()];
  const terminal = spawn(PYTHON, ["-I", "-u", "-X", "utf8", "-m", "theworker_harness.cli", "--home", other.home, "up", "--no-browser", "--port", String(other.port)], { cwd: other.work, stdio: ["ignore", "pipe", "ignore"], windowsHide: true });
  t.after(() => terminal.kill());
  let said = "";
  terminal.stdout.on("data", (part) => (said += String(part)));
  const link = await until("its link", 30, () => /^Open (http:\S+)/m.exec(said)?.[1]);
  const connect = (own: Page, text: string) => own.evaluate((l) => (window as unknown as { app: { connect(l: string): Promise<void> } }).app.connect(l), text);

  const stranger = await run(t, p); // it does not know that data folder, so nothing proves whose server this is
  await stranger.own.waitForSelector("body[data-screen=page]", shown);
  await connect(stranger.own, link);
  await until("the refusal", 10, async () => (await stranger.own.locator("#link-problem").textContent())?.startsWith("No worker of yours"));
  assert.match((await stranger.page()).url(), new RegExp(`:${p.port}/`));
  await stranger.quit();

  const known = await run(t, { ...p, env: { ...p.env, WORKER_HOME: other.home } } as typeof p);
  await known.own.waitForSelector("body[data-screen=page]", shown);
  await connect(known.own, link);
  await until("the page of the other one", 15, () => known.app.windows().some((w) => w.url().startsWith(`http://127.0.0.1:${other.port}/`)));
  await known.quit();
  assert.equal(terminal.exitCode, null, "it goes on in its terminal");
  assert.notEqual(pidOf(p), null, "ours is still known as ours");
});
