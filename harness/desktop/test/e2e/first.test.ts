/** The first start. The number of presses and typed fields of each case is part of its test. */
import assert from "node:assert/strict";
import { existsSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import type { Page } from "playwright";
import { call } from "../../src/client.js";
import { enter, install, place, quietLog, until, type Place } from "../help.js";
import { picture, plainWords, run } from "./run.js";

const LONG = { timeout: 90_000 };
const stage = (own: Page, name: string, timeout = 45_000) => own.waitForSelector(`body[data-stage=${name}]`, { state: "attached", timeout });
const asked = (p: Place) => readFileSync(join(p.programs, "asked.txt"), "utf8").split("\n").filter((l) => l.startsWith("-p") || l.includes("stream-json")).length;
interface Plan { when: string; watch: string | null; only_on_change: boolean }

test("all ready, keyboard only: Enter starts the ready task, code checks it, and two offers follow", LONG, async (t) => {
  const p = await place("ready", false);
  const { app, own } = await run(t, p);
  await own.waitForSelector("#task:focus");
  assert.match(await own.inputValue("#task"), /^Look through my Downloads folder/);
  await plainWords(own);
  await own.waitForSelector("text=Claude is ready", { timeout: 40_000 });
  await own.waitForTimeout(1_200);
  await picture(own, "1-first");
  assert.equal(existsSync(join(p.data, "examples")), false, "no list is made before the person starts the task");
  await own.keyboard.press("Enter"); // 1 press, 0 fields
  await own.keyboard.press("Enter"); // a second one starts nothing
  await own.waitForSelector("text=The app listed: 12 files");
  await stage(own, "running");
  await own.waitForTimeout(400);
  await picture(own, "4-run");
  assert.equal(await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().length), 1);

  await stage(own, "checked");
  await own.waitForSelector("text=Done, and checked.");
  const seen = await own.locator("#first").innerText();
  assert.match(seen, /2 files, 35\.0 MB/, "the app adds up the sizes, not the model");
  assert.match(seen, /Checked: nothing was changed/);
  await plainWords(own);
  await own.waitForTimeout(600);
  await picture(own, "5-result");
  const s = await enter(p);
  const rows = await call<{ status: string; checks_passed: number }[]>(s, "api/tasks");
  assert.deepEqual(rows.map((r) => [r.status, r.checks_passed]), [["done", 1]], "the server has the same proof, and one task");
  assert.deepEqual(readFileSync(join(p.data, "examples", "downloads", "work", "list.txt"), "utf8").split("\n").length, 14);

  await own.focus("#yes");
  await own.keyboard.press("Enter");
  await own.waitForSelector("text=Keep working when I close the window");
  await own.waitForSelector("text=It does this every day at 18:00");
  await own.waitForTimeout(600);
  await picture(own, "6-second-offer");
  const [plan] = await call<Plan[]>(s, "api/schedules");
  assert.equal(plan?.when, "every day at 18:00");
  assert.equal(plan?.only_on_change, true, "no model starts for an unchanged list");
  assert.match(plan?.watch ?? "", /examples\.py/);
  assert.deepEqual(quietLog(p), [], "nothing was registered before the yes");
  await own.focus("#yes");
  await own.keyboard.press("Enter");
  await own.waitForSelector("text=It keeps working when you close this window");
  assert.deepEqual(quietLog(p), ["login true"]);
});

test("not signed in: one press signs in, and the task starts", LONG, async (t) => {
  const p = await place("signed_out", false);
  const { own } = await run(t, p);
  await own.waitForSelector("text=Sign in to Claude once");
  await own.waitForSelector("text=The work runs in Claude Code from Anthropic");
  await plainWords(own);
  await picture(own, "3-sign-in");
  await own.click("#agent-go"); // 1
  await own.waitForSelector("text=Waiting for your sign-in");
  await own.waitForSelector("text=Sign in to Claude once", { state: "detached", timeout: 45_000 });
  await own.focus("#task");
  await own.keyboard.press("Enter"); // 2, 0 fields
  await stage(own, "running");
});

test("nothing installed: the task is started first, and begins by itself", LONG, async (t) => {
  const p = await place("missing", false);
  const { own } = await run(t, p);
  await own.waitForSelector("text=Which one do you use?");
  await plainWords(own);
  await picture(own, "2-none");
  await own.focus("#task");
  await own.keyboard.press("Enter"); // 1, 0 fields
  await stage(own, "need");
  await own.click("#pick-claude"); // 2
  await own.waitForSelector("text=Get Claude for this computer");
  await picture(own, "2-none-get");
  await own.click("#agent-go"); // 3
  await own.waitForSelector("text=Waiting until it is there");
  assert.deepEqual(quietLog(p), ["browser https://code.claude.com/docs/en/setup"]);
  install(p, false);
  await own.waitForSelector("text=Sign in to Claude once", { timeout: 45_000 });
  await own.click("#agent-go", { timeout: 5_000 }); // 4
  await stage(own, "running", 60_000);
});

test("an answer that does not hold is never called checked", LONG, async (t) => {
  const p = await place("ready", false);
  writeFileSync(join(p.programs, "wrong"), "");
  writeFileSync(join(p.programs, "seconds"), "1");
  const { own } = await run(t, p);
  await own.waitForSelector("#task:focus");
  await own.keyboard.press("Enter");
  await stage(own, "unchecked", 70_000);
  const seen = await own.locator("#first").innerText();
  assert.match(seen, /It is not checked/);
  assert.match(seen, /Claude tries once more at \d\d:\d\d/);
  assert.match(seen, /names a number that is not in the list/);
  assert.doesNotMatch(seen, /Done, and checked|every day/);
  await picture(own, "5-not-checked");
});

test("own words: only the person can say that it is right", LONG, async (t) => {
  const p = await place("ready", false);
  writeFileSync(join(p.programs, "seconds"), "1");
  const { app, own } = await run(t, p);
  await own.waitForSelector("#task:focus");
  await own.keyboard.type("Say hello"); // replaces the ready one: 1 field
  await until("the letters to be kept", 5, () => readFileSync(join(p.data, "settings.json"), "utf8").includes("Say hello"));
  assert.equal(existsSync(p.work), false, "the folder is made with the first task, not before");
  await own.keyboard.press("Enter");
  await stage(own, "unchecked");
  await own.waitForSelector("text=The folder is empty. I changed nothing.");
  assert.ok(existsSync(p.work));
  await picture(own, "5-own-words");
  await own.click("#right");
  await until("the yes", 10, async () => (await call<{ status: string }[]>(await enter(p), "api/tasks"))[0]?.status === "done");
  await stage(own, "checked");
  await own.click("#no"); // only while the window is open
  await own.waitForSelector("text=It works only while this window is open");
  const gone = new Promise((r) => app.process().once("exit", r));
  await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0]?.close());
  await gone;
  assert.equal(readFileSync(join(p.data, "harness.json"), "utf8"), "null", "it ended with the window, as the person chose");
});

test("the sign-in ended: the task is safe and goes on after one press", LONG, async (t) => {
  const p = await place("ready", false);
  writeFileSync(join(p.programs, "seconds"), "1");
  writeFileSync(join(p.programs, "refused"), "");
  const { own } = await run(t, p);
  await own.waitForSelector("#task:focus");
  await own.keyboard.press("Enter");
  await stage(own, "signin");
  await picture(own, "8-fail-signin");
  await own.click("#agent-go");
  await stage(own, "checked");
});

test("the plan is used up: the time is the maker's, or there is none", LONG, async (t) => {
  const p = await place("ready", false);
  writeFileSync(join(p.programs, "seconds"), "1");
  const at = Math.floor(Date.now() / 1000) + 7_200;
  writeFileSync(join(p.programs, "limit"), String(at));
  const { own } = await run(t, p);
  await own.waitForSelector("#task:focus");
  await own.keyboard.press("Enter");
  await stage(own, "limit");
  const time = new Date(at * 1000).toTimeString().slice(0, 5);
  await own.waitForSelector(`text=Claude has a break until ${time}.`);
  await picture(own, "9-fail-limit");
  assert.equal(asked(p), 1);
});

test("the second start opens the page, and the settings show the first start again", LONG, async (t) => {
  const p = await place("ready");
  const { app, own } = await run(t, p);
  await own.waitForSelector("body[data-screen=page]", { state: "attached", timeout: 40_000 });
  assert.equal(await own.locator("#first").isVisible(), false);
  await picture(await app.context().pages().find((w) => w.url().startsWith("http://127"))!, "10-again");
  await app.evaluate(() => {
    const menu = (globalThis as unknown as { workerMenu(): Electron.Menu }).workerMenu();
    menu.items.find((i) => i.label === "Settings")?.click();
  });
  await own.waitForSelector("#settings-title:focus");
  await own.waitForSelector("#settings-agents >> text=Found and signed in");
  await picture(own, "11-settings");
  await own.click("#awake");
  await own.waitForSelector("#awake[aria-checked=true]");
  await own.click("#first-again");
  await own.waitForSelector("text=Hand over some work.");
  await own.click("#skip");
  await own.waitForSelector("body[data-screen=page]", { state: "attached" });
});

test("a failed start says what to do, keeps the task, and tries again", LONG, async (t) => {
  const p = await place("ready", false);
  writeFileSync(join(p.home, "config.toml"), "this is not a setting\n");
  const { own } = await run(t, p);
  await own.waitForSelector("#task:focus");
  await own.keyboard.press("Enter");
  await stage(own, "unstarted");
  await own.waitForSelector("text=Something did not start.");
  await plainWords(own);
  await picture(own, "7-fail");
  await own.click("text=It did not help");
  assert.match(await own.locator("#talk pre").innerText(), /config\.toml/);
  rmSync(join(p.home, "config.toml"));
  writeFileSync(join(p.home, "config.toml"), "[engines.codex]\nenabled = false\n");
  await own.click("#retry");
  await stage(own, "running");
  assert.equal((await call<unknown[]>(await enter(p), "api/tasks")).length, 1);
});
