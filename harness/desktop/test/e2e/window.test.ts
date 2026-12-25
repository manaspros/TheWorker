/** What happens to the work when the window, the app or the harness ends, and what the page may do. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { isAlive } from "../../src/harness.js";
import { demoTask, enter, lines, pidOf, place, quietLog, task, until } from "../help.js";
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
  const id = await demoTask(await enter(p), p, 5);
  await until("the demo to start", 20, () => lines(p).length === 1);
  await menu("Settings");
  await own.waitForSelector("#pause:has-text('Pause')");
  await own.click("#pause");
  await own.waitForSelector("text=Paused. No task starts.", { timeout: 40_000 });
  assert.equal(lines(p).length, 2, "the pause waited for the running task");
  const s = await enter(p);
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
