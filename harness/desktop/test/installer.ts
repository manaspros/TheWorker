/**
 * The setup file as a person meets it: installed without a window into a new folder, started without
 * Python, Node, uv and git, updated while a task runs, and removed. `node out/test/installer.js`, with
 * `folders` for a short one of only the folders, and `build` to make its two versions first (needs `npm run runtime`, some minutes and 5 GB under var/).
 *
 * Everything that Windows keeps about it has a name that only this test uses, and is removed at the end by
 * exactly that name, also after a failure. It is not a clean computer: libraries that Windows or another
 * program put here once are found here too.
 */
import assert from "node:assert/strict";
import { execFileSync, spawn, spawnSync } from "node:child_process";
import { generateKeyPairSync, randomBytes } from "node:crypto";
import { copyFileSync, cpSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { chromium, type Browser, type Page } from "playwright";
import { call, type TaskRow, type Work } from "../src/client.js";
import { isAlive } from "../src/harness.js";
import { cleanUp, enter, freePort, pidOf, ROOT, until, type Place } from "./help.js";

const OUT = join(ROOT, "var", "setup-test");
const KIND = { name: "TheWorker setup test", id: "TheWorker.SetupTest.0d5f", data: "TheWorker setup test", port: 8871 };
const [OLD, NEW] = ["0.1.0", "0.1.1"] as const;
const setupOf = (version: string) => join(OUT, `TheWorker-setup-test-Setup-${version}.exe`);
const script = (name: string) => import(pathToFileURL(join(ROOT, "scripts", name)).href) as Promise<Record<string, (...a: unknown[]) => Promise<string>>>;

async function build(): Promise<void> {
  const [{ makePackage }, { makeInstaller }, { signFile }] = [await script("package.mjs"), await script("installer.mjs"), await script("sign.mjs")];
  mkdirSync(OUT, { recursive: true });
  const keys = generateKeyPairSync("ed25519");
  const updateKey = keys.publicKey.export({ type: "spki", format: "pem" });
  const ours = join(ROOT, "var", "runtime-4", "runtime");
  // The new version also has a new form of the data, as a later release will.
  const next = join(OUT, "runtime");
  rmSync(next, { recursive: true, force: true });
  cpSync(ours, next, { recursive: true });
  const store = join(next, "Lib", "site-packages", "theworker_harness", "store");
  const db = readFileSync(join(store, "db.py"), "utf8");
  const now = Number(/^SCHEMA_VERSION = (\d+)/m.exec(db)?.[1]);
  writeFileSync(join(store, "db.py"), db.replace(/^SCHEMA_VERSION = \d+/m, `SCHEMA_VERSION = ${now + 1}`));
  writeFileSync(join(store, "steps", `${now + 1}.sql`), "CREATE TABLE made_by_the_update (id INTEGER PRIMARY KEY) STRICT;\n");
  for (const [version, runtime] of [[OLD, ours], [NEW, next]] as const) {
    const folder = await makePackage!({ out: join(OUT, version), kind: { ...KIND, updateKey }, version, runtime });
    const file = await makeInstaller!({ source: folder, out: OUT, kind: KIND, version, fast: true });
    console.log(`${file}: ${(statSync(file).size / 1e6).toFixed(0)} MB`);
    rmSync(join(OUT, version), { recursive: true });
  }
  await signFile!(setupOf(NEW), NEW, keys.privateKey.export({ type: "pkcs8", format: "pem" }));
  rmSync(next, { recursive: true });
}

const system32 = join(process.env.SystemRoot ?? "C:\\Windows", "System32");
const reg = (...args: string[]) => spawnSync(join(system32, "reg.exe"), args, { encoding: "utf8", windowsHide: true });
const RUN = "HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run";
const UNINSTALL = `HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\${KIND.id}_is1`;
const LINK = join(process.env.APPDATA ?? "", "Microsoft", "Windows", "Start Menu", "Programs", `${KIND.name}.lnk`);
const inWindows = () => ({ entry: reg("query", UNINSTALL).status === 0, login: reg("query", RUN, "/v", KIND.name).status === 0, link: existsSync(LINK) });
const NOTHING = { entry: false, login: false, link: false };

const step = (what: string) => console.log(`ok  ${what}`);

/** Holds a file open, so that Windows does not delete it. The answer lets it go. */
async function hold(file: string): Promise<() => void> {
  const holder = spawn(join(system32, "cmd.exe"), ["/d", "/c", `ping -n 200 127.0.0.1 > "${file}"`], { stdio: "ignore", windowsHide: true, windowsVerbatimArguments: true });
  await until("the held file", 10, () => existsSync(file));
  return () => void spawnSync(join(system32, "taskkill.exe"), ["/PID", String(holder.pid), "/T", "/F"], { windowsHide: true });
}

/** Only what the setup does with folders, with one small file as the app. Some seconds. */
async function folders(): Promise<void> {
  assert.deepEqual(inWindows(), NOTHING, "an earlier test left something behind");
  const root = mkdtempSync(join(tmpdir(), "worker-app-folders-"));
  const [source, installed] = [join(root, "source"), join(root, "installed")];
  mkdirSync(source);
  writeFileSync(join(source, "app.txt"), "the app");
  const { makeInstaller } = await script("installer.mjs");
  const file = await makeInstaller!({ source, out: root, kind: KIND, version: OLD, fast: true });
  const SILENT = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/CURRENTUSER"];
  const setup = () => spawnSync(file, [...SILENT, `/DIR=${installed}`], { windowsHide: true }).status;
  const uninstall = async () => {
    spawnSync(join(installed, "unins000.exe"), SILENT, { windowsHide: true });
    await until("the uninstaller", 60, () => !inWindows().entry && !existsSync(join(installed, "unins000.exe")));
  };
  const made = () => readdirSync(installed).filter((n) => !n.startsWith("unins")).sort();
  let letGo = () => undefined as void;
  try {
    assert.equal(setup(), 0);
    assert.deepEqual([made(), readdirSync(join(installed, "current")).sort()], [["current"], ["app.txt", "made-by-setup.txt"]]);
    cpSync(join(installed, "current"), join(installed, "previous"), { recursive: true });
    letGo = await hold(join(installed, "previous", "held.txt"));
    assert.equal(setup(), 20);
    assert.deepEqual(readdirSync(join(installed, "previous")).sort(), ["held.txt", "made-by-setup.txt"], "it still says whose it is");
    assert.deepEqual(readdirSync(join(installed, "current")).sort(), ["app.txt", "made-by-setup.txt"]);
    letGo();
    assert.equal(setup(), 0, "it is not a foreign folder");
    assert.deepEqual(made(), ["current"]);
    step("what is left of a folder with a file in use still says whose it is, and the next setup removes it");

    letGo = await hold(join(installed, "current", "held.txt"));
    await uninstall();
    assert.deepEqual(readdirSync(join(installed, "current")).sort(), ["held.txt", "made-by-setup.txt"]);
    letGo();
    assert.equal(setup(), 0, "it can be installed there again");
    await uninstall();
    assert.equal(existsSync(installed), false);
    step("the same after an uninstall, and the last one leaves nothing");
  } finally {
    letGo();
    if (existsSync(join(installed, "unins000.exe"))) await uninstall().catch(() => undefined);
    if (inWindows().entry) reg("delete", UNINSTALL, "/f");
    rmSync(LINK, { force: true });
    rmSync(root, { recursive: true, force: true, maxRetries: 10 });
    console.log(`left in Windows: ${JSON.stringify(inWindows())}`);
  }
}

async function main(): Promise<void> {
  assert.deepEqual(inWindows(), NOTHING, "an earlier test left something behind");
  const root = mkdtempSync(join(tmpdir(), "worker-app-setup-"));
  const at = (name: string) => join(root, name);
  for (const name of ["home", "app", "work", "programs", "downloads", "starts", "user"]) mkdirSync(at(name));
  writeFileSync(join(at("home"), "config.toml"), "[engines.codex]\nenabled = false\n");
  const installed = at("installed");
  const exe = join(installed, "current", `${KIND.name}.exe`);
  const chosen = at("chosen.exe");
  const token = randomBytes(32).toString("base64url");
  const { SystemRoot = "", SystemDrive = "", TEMP = "", APPDATA = "", USERPROFILE = "" } = process.env;
  // The setup asks Windows for the real folders of the person. The app gets new and empty ones.
  const bare = { SystemRoot, SystemDrive, TEMP, TMP: TEMP, PATH: `${system32};${SystemRoot}`, WORKER_HOME: at("home") };
  const env = {
    ...bare, USERPROFILE: at("user"), APPDATA: join(at("user"), "Roaming"), LOCALAPPDATA: join(at("user"), "Local"),
    WORKER_APP_QUIET: "1", WORKER_APP_DATA: at("app"), WORKER_APP_HOME: at("home"), WORKER_APP_PORT: String(await freePort()),
    WORKER_APP_FOLDER: at("work"), WORKER_APP_PROGRAMS: at("programs"), WORKER_APP_DOWNLOADS: at("downloads"), WORKER_APP_STARTS: at("starts"), WORKER_APP_UPDATE: chosen, WORKER_APP_TOKEN: token,
  };
  const p = { root, data: at("app"), home: at("home"), work: at("work"), programs: at("programs"), downloads: at("downloads"), port: Number(env.WORKER_APP_PORT), token, env } as unknown as Place;
  const SILENT = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/CURRENTUSER"];
  const setup = (version: string, ...more: string[]) => spawnSync(setupOf(version), [...SILENT, ...(more.some((m) => m.startsWith("/DIR=")) ? [] : [`/DIR=${installed}`]), `/LOG=${at(`setup-${version}.log`)}`, ...more], { env: { ...env, ...bare, USERPROFILE, APPDATA }, windowsHide: true }).status;
  const uninstall = (...more: string[]) => spawnSync(join(installed, "unins000.exe"), [...SILENT, `/LOG=${at("uninstall.log")}`, ...more], { env, windowsHide: true }).status;
  const log = () => (existsSync(join(p.data, "app.log")) ? readFileSync(join(p.data, "app.log"), "utf8") : "");
  const count = (word: string) => log().split("\n").filter((l) => l.split(" ")[1] === word).length;
  const python = join(installed, "current", "resources", "runtime", "python.exe");
  const demo = async (seconds: number, name: string) => {
    writeFileSync(join(p.work, `${name}.py`), `import time\nopen("${name}.txt","a").write("start ")\ntime.sleep(${seconds})\nopen("${name}.txt","a").write("end ")\n`);
    return (await call<{ id: string }>(await enter(p), "api/tasks", { goal: `Demo ${name}`, workspace: p.work, run: [`"${python}" ${name}.py`] })).id;
  };
  const wrote = (name: string) => (existsSync(join(p.work, `${name}.txt`)) ? readFileSync(join(p.work, `${name}.txt`), "utf8") : "");
  const status = async (id: string) => (await call<TaskRow>(await enter(p), `api/tasks/${id}`)).status;
  const mainPid = () => (JSON.parse(readFileSync(join(p.data, "app.json"), "utf8")) as { pid: number }).pid;
  const opened = async () => {
    const [debug, before] = [await freePort(), count("page-visible")];
    spawn(exe, [`--remote-debugging-port=${debug}`], { env, stdio: "ignore", detached: true }).unref();
    const browser = await until("the app", 60, () => chromium.connectOverCDP(`http://127.0.0.1:${debug}`).catch(() => null));
    const at = (from: Browser, start: string) => from.contexts().flatMap((c) => c.pages()).find((w) => w.url().startsWith(start));
    // A page that was made after the connection is not seen through it, so this one makes its own.
    const page = async (start: string) => {
      const late = await chromium.connectOverCDP(`http://127.0.0.1:${debug}`);
      return until(`a page at ${start}`, 30, () => at(late, start));
    };
    return { browser, own: await until("its own screen", 30, () => at(browser, "app://")), page, before };
  };
  const quit = async (browser: Browser) => {
    const pid = mainPid();
    await browser.close().catch(() => undefined);
    if (isAlive(pid)) process.kill(pid); // our own app; the harness goes on, as after "Quit"
    await until("the app to end", 20, () => !isAlive(pid));
  };
  const picture = async (page: Page, name: string) => {
    mkdirSync(join(ROOT, "var", "pictures"), { recursive: true });
    await page.screenshot({ path: join(ROOT, "var", "pictures", `${name}.png`) });
  };

  try {
    // A folder of the person, with names that the setup uses too.
    const theirs = at("theirs");
    for (const name of ["new", "current", "previous"]) {
      mkdirSync(join(theirs, name), { recursive: true });
      writeFileSync(join(theirs, name, "keep.txt"), "mine");
      assert.equal(setup(OLD, `/DIR=${theirs}`), 7);
      assert.equal(readFileSync(join(theirs, name, "keep.txt"), "utf8"), "mine");
      rmSync(join(theirs, name), { recursive: true });
    }
    writeFileSync(join(theirs, "letter.txt"), "mine");
    assert.equal(setup(OLD, `/DIR=${theirs}`), 7);
    assert.deepEqual([readdirSync(theirs), inWindows()], [["letter.txt"], NOTHING]);
    step("a folder that is not empty and not ours is refused, and nothing in it is touched");

    let from = Date.now();
    assert.equal(setup(OLD), 0);
    assert.deepEqual(inWindows(), { entry: true, login: false, link: true });
    assert.deepEqual(readdirSync(installed).filter((n) => !n.startsWith("unins")), ["current"]);
    step(`installed without a window and without an administrator in ${((Date.now() - from) / 1000).toFixed(0)} s`);

    for (const name of ["python", "py", "node", "uv", "git"])
      assert.notEqual(spawnSync(join(system32, "where.exe"), [name], { env, windowsHide: true }).status, 0, `${name} is on the PATH`);
    from = Date.now();
    const first = await opened();
    await first.own.waitForSelector("text=Hand over some work.", { timeout: 60_000 });
    await until("the harness", 90, () => count("harness-ready"));
    await first.own.click("#skip");
    await until("the page to be seen", 30, () => count("page-visible"));
    const page = await first.page("http://127.0.0.1");
    assert.match(await page.locator("body").innerText(), /New chat/);
    step(`HK01 the page works without Python, Node, uv and git on the PATH, ${((Date.now() - from) / 1000).toFixed(0)} s after the first start`);
    const one = await demo(1, "one");
    await until("a task to be done", 60, async () => (await status(one)) === "done");
    step("a task runs on the Python that came with it");

    // As Electron writes it when the person switches it on. The app itself registers nothing in a test.
    assert.equal(reg("add", RUN, "/v", KIND.name, "/d", `"${exe}" --hidden`, "/f").status, 0);

    const own = first.own;
    await own.evaluate(() => (window as unknown as { app: { go(s: string): Promise<void> } }).app.go("settings"));
    const says = () => own.locator("#update-says").innerText();
    const refused = async (words: RegExp) => {
      await own.click("#update-choose");
      await until(`the refusal ${String(words)}`, 60, async () => words.test(await says()));
      assert.deepEqual(existsSync(join(p.data, "updates")) ? readdirSync(join(p.data, "updates")) : [], []);
    };
    copyFileSync(setupOf(NEW), chosen);
    await refused(/There is no proof/);
    copyFileSync(`${setupOf(NEW)}.proof`, `${chosen}.proof`);
    const bytes = readFileSync(chosen);
    bytes[bytes.length - 5000]! ^= 1;
    writeFileSync(chosen, bytes);
    await refused(/The proof does not hold/);
    await own.locator("#update-row").scrollIntoViewIfNeeded();
    await picture(own, "21-update-refused");
    assert.equal(readFileSync(join(installed, "current", "resources", "build.json"), "utf8").includes(`"${OLD}"`), true);
    step("HK06 a file without a proof, and one with a changed byte, are refused");

    copyFileSync(setupOf(NEW), chosen);
    const harness = pidOf(p);
    const long = await demo(30, "long");
    await until("the long task to run", 30, () => wrote("long") === "start ");
    const secrets = [join(p.data, "harness.log"), join(p.data, "harness.json"), join(p.data, "app.log"), join(p.data, "settings.json")];
    for (const file of secrets) assert.ok(!readFileSync(file, "utf8").includes(token), `${file} has the token`);
    await until("the app to see it", 10, async () => (await own.locator("#state").textContent())?.includes("Working on 1 task"));
    await own.click("#update-choose");
    await own.waitForSelector("#update-install", { timeout: 60_000 });
    assert.match(await says(), /1 task still runs\. The update can wait/);
    await own.locator("#update-row").screenshot({ path: join(ROOT, "var", "pictures", "22-update-asks.png") });
    // The background program dies and is started again just when the person presses. Nobody knows then what runs.
    process.kill(harness!);
    await own.click("#update-install");
    await until("the harness to be started again", 60, () => count("harness-ready") === 2);
    await until("the task to run again", 60, () => wrote("long") === "start start ");
    const again = pidOf(p);
    await until("the wait", 20, async () => /starts when 1 task is finished/.test(await says()));
    const later = await demo(1, "later");
    await own.waitForTimeout(4_000);
    assert.deepEqual([wrote("long"), wrote("later"), pidOf(p)], ["start start ", "", again], "the running task goes on, and no new one starts");
    assert.equal(count("update-started"), 0);
    const app = mainPid();
    await until("the end of the running task", 60, () => wrote("long") === "start start end ");
    await until("the update to start", 40, () => count("update-started"));
    await until("the old app to end", 40, () => !isAlive(app));
    await until("the new version to be there", 240, () => count("update-done"));
    await until("its harness", 90, () => count("harness-ready") === 3);
    assert.equal(wrote("long"), "start start end ", "not cut off by the update");
    assert.equal(await status(long), "done");
    await until("the task that waited", 60, async () => (await status(later)) === "done");
    assert.equal((await call<Work>(await enter(p), "api/work")).state, "on");
    step("HK06 the update waited for the running task, also while the harness was just starting, and what had to wait ran after it");

    const version = (file: string) => Number(execFileSync(python, ["-I", "-c", "import sqlite3,sys;print(sqlite3.connect(sys.argv[1]).execute('PRAGMA user_version').fetchone()[0])", file], { encoding: "utf8" }));
    const db = join(p.home, "worker.db");
    const now = version(db);
    assert.equal(version(`${db}.version-${now - 1}`), now - 1);
    assert.equal(await status(one), "done", "the old tasks are there");
    step(`HK06 the data went from form ${now - 1} to ${now}, and a copy of the old one is beside it`);
    assert.deepEqual(inWindows(), { entry: true, login: true, link: true });
    assert.deepEqual(readdirSync(installed).filter((n) => !n.startsWith("unins")), ["current"], "nothing of the old version is left");
    first.browser.close().catch(() => undefined);
    const pid = mainPid();
    process.kill(pid);
    await until("the new app to end", 20, () => !isAlive(pid));
    const second = await opened();
    await until("its page", 60, () => count("page-visible") > second.before);
    await second.own.evaluate(() => (window as unknown as { app: { go(s: string): Promise<void> } }).app.go("settings"));
    await second.own.waitForSelector(`text=Version ${NEW}`);
    await second.own.click("#update-choose");
    await until("the same version to be refused", 60, async () => /same version that you have/.test(await second.own.locator("#update-says").innerText()));
    step("the new version starts again, and refuses the same update");

    assert.equal(setup(OLD), 7, "a setup that is started by hand does not touch an app that runs");
    assert.ok(isAlive(mainPid()));
    await quit(second.browser);
    assert.notEqual(uninstall(), 0, "the harness works on without its window, so it is not removed either");
    assert.ok(existsSync(exe));
    step("setup and uninstaller refuse while it works, and change nothing");

    mkdirSync(join(installed, "previous"));
    writeFileSync(join(installed, "previous", "keep.txt"), "mine");
    assert.equal(setup(NEW, "/ENDWORK=1"), 7);
    assert.equal(readFileSync(join(installed, "previous", "keep.txt"), "utf8"), "mine");
    rmSync(join(installed, "previous"), { recursive: true });
    step("a folder that the person put into ours stays too");

    // The swap fails: something else holds a file of the old version.
    const letGo = await hold(join(installed, "current", "held.txt"));
    assert.equal(setup(NEW, "/ENDWORK=1"), 20);
    letGo();
    assert.deepEqual(readdirSync(installed).filter((n) => !n.startsWith("unins")), ["current"]);
    assert.ok(existsSync(exe));
    step("a swap that fails leaves the old version as it was, and says so with code 20");
    const third = await opened();
    await until("its page", 60, () => count("page-visible") > third.before);
    assert.equal((await call<Work>(await enter(p), "api/work")).state, "on", "what the setup ended goes on at the next start");
    await third.browser.close().catch(() => undefined);

    uninstall("/ENDWORK=1");
    await until("everything to be removed", 90, () => !existsSync(installed) && !inWindows().entry);
    assert.deepEqual(inWindows(), NOTHING, "the entry for starting after sign-in is gone too");
    assert.ok(existsSync(db) && existsSync(join(p.data, "settings.json")));
    assert.match(readFileSync(at("uninstall.log"), "utf8"), /the data stays in .*TheWorker setup test/);
    step("the uninstaller ends the work, removes the program and its entries, and leaves the data");
  } finally {
    // Exactly what has the name of this test.
    if (existsSync(join(p.data, "app.json")) && isAlive(mainPid()) && existsSync(exe)) spawnSync(join(system32, "taskkill.exe"), ["/F", "/IM", `${KIND.name}.exe`], { windowsHide: true });
    await cleanUp(p).catch((error: unknown) => console.log(`clean-up: ${String(error)}`));
    if (existsSync(join(installed, "unins000.exe"))) {
      uninstall("/ENDWORK=1");
      await until("the uninstaller", 60, () => !inWindows().entry).catch(() => undefined);
    }
    reg("delete", RUN, "/v", KIND.name, "/f");
    if (inWindows().entry) reg("delete", UNINSTALL, "/f");
    rmSync(LINK, { force: true });
    console.log(`left in Windows: ${JSON.stringify(inWindows())}; files of the test: ${root}`);
  }
}

void ({ build, folders }[process.argv[2] ?? ""] ?? main)().then(() => process.exit(0), (error: unknown) => (console.log(error), process.exit(1)));
