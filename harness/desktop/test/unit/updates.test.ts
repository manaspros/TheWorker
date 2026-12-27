import assert from "node:assert/strict";
import { generateKeyPairSync } from "node:crypto";
import { closeSync, constants, existsSync, mkdirSync, mkdtempSync, openSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test, type TestContext } from "node:test";
import { prove } from "../../src/update.js";
import { Updates, type Work } from "../../src/updates.js";

const keys = generateKeyPairSync("ed25519");
const build = { app: "TheWorker", version: "0.1.0", platform: "win32-x64" };

/** An installed app with one proven update beside it. `running` null: the harness is just starting. */
async function installed(t: TestContext) {
  const root = mkdtempSync(join(tmpdir(), "worker-updates-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  mkdirSync(join(root, "current"));
  writeFileSync(join(root, "unins000.exe"), "");
  const [data, setup] = [join(root, "data"), join(root, "setup.exe")];
  mkdirSync(data);
  writeFileSync(setup, "the whole installer");
  writeFileSync(`${setup}.proof`, JSON.stringify(await prove(setup, { ...build, version: "0.2.0" }, keys.privateKey)));
  const now = { running: 0 as number | null, answers: true, goesOn: true, atEnd: () => undefined as void };
  const did: string[] = [];
  const work: Work = {
    hold: () => (did.push("hold"), now.answers ? Promise.resolve(now.running) : Promise.reject(new Error("no answer"))),
    goOn: () => (did.push("go on"), now.goesOn ? Promise.resolve() : Promise.reject(new Error("no answer"))),
    running: () => now.running,
    end: (cut) => (did.push(cut ? "cut" : "end"), now.atEnd(), Promise.resolve()),
  };
  const make = () => new Updates({
    data, build, key: keys.publicKey.export({ type: "spki", format: "pem" }).toString(), program: join(root, "current", "app.exe"),
    quiet: true, work, changed: () => undefined, remember: () => undefined, note: () => undefined, quit: () => void did.push("quit"),
    run: (file) => (did.push(`run ${readFileSync(file, "utf8")}`), Promise.resolve()),
  }, null);
  const copies = () => (existsSync(join(data, "updates")) ? readdirSync(join(data, "updates"), { recursive: true, encoding: "utf8" }).filter((n) => n.endsWith(".exe")).map((n) => join(data, "updates", n)) : []);
  return { data, setup, now, did, make, copies };
}

test("HK06 while nobody knows whether work runs, the update waits and cuts nothing", async (t) => {
  const f = await installed(t);
  const updates = f.make();
  await updates.choose(f.setup);
  f.now.running = null;
  assert.equal(updates.view().running, null, "the person is not told that nothing runs");
  await updates.install(false);
  await updates.tick();
  assert.equal(updates.view().state, "waiting");
  assert.deepEqual(f.did, ["hold"]);
  f.now.running = 1; // the harness is there, and has begun the task again
  await updates.tick();
  await updates.tick();
  assert.deepEqual(f.did, ["hold", "hold"], "held as soon as it is known, and only once");
  assert.equal(updates.view().state, "waiting");
  f.now.running = 0;
  await updates.tick();
  assert.deepEqual(f.did.slice(2), ["hold", "end", "run the whole installer", "quit"]);
});

test("HK06 a harness that gives no answer counts as one that works", async (t) => {
  const f = await installed(t);
  const updates = f.make();
  await updates.choose(f.setup);
  f.now.answers = false;
  await updates.install(false);
  assert.equal(updates.view().state, "waiting");
  assert.deepEqual(f.did, ["hold"]);
});

test("HK06 the copy is looked at again after the work has ended, right before it is started", async (t) => {
  const f = await installed(t);
  const updates = f.make();
  await updates.choose(f.setup);
  f.now.atEnd = () => writeFileSync(f.copies()[0] ?? "", "another program");
  await updates.install(false);
  assert.deepEqual(f.did, ["hold", "end", "go on"], "not started, and the work goes on");
  assert.equal(updates.view().state, "refused");
});

test("HK06 a harness that hangs leaves no dead end: a sentence, a way on, and the work goes on when it answers", async (t) => {
  for (const press of ["don't wait", "not now"] as const) {
    const f = await installed(t);
    const updates = f.make();
    await updates.choose(f.setup);
    Object.assign(f.now, { answers: false, goesOn: false, running: null, atEnd: () => { throw new Error("no answer"); } });
    await updates.install(false);
    assert.equal(updates.view().state, "waiting");
    await (press === "not now" ? updates.cancel() : updates.install(true));
    assert.equal(updates.view().state, "refused", "a state with a button");
    assert.match(updates.view().why ?? "", /does not answer.*goes on as soon as it does.*restart the computer/s, press);
    f.did.length = 0;
    await updates.tick();
    assert.deepEqual(f.did, ["go on"], "it is tried again");
    f.now.goesOn = true;
    await updates.tick();
    await updates.tick();
    assert.deepEqual(f.did, ["go on", "go on"], "until it worked");
    f.now.atEnd = () => undefined;
    Object.assign(f.now, { answers: true, running: 0 });
    await updates.choose(f.setup);
    await updates.install(false);
    assert.ok(f.did.includes("quit"), "the next try works");
  }
});

test("the app starts although the setup file of the last update is still in use", { skip: process.platform !== "win32" && "Windows only" }, async (t) => {
  const f = await installed(t);
  await f.make().choose(f.setup);
  const [left = ""] = f.copies();
  const held = openSync(left, constants.O_RDONLY | 0x10000000); // libuv's UV_FS_O_EXLOCK: shared with nobody
  try {
    assert.throws(() => rmSync(left), "it is really in use");
    const next = f.make();
    await next.choose(f.setup);
    assert.equal(next.view().state, "ready", "and the next update does not need its place");
    await next.cancel();
  } finally {
    closeSync(held);
  }
  f.make();
  assert.deepEqual(f.copies(), []);
});
