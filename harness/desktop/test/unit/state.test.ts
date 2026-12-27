import assert from "node:assert/strict";
import { test } from "node:test";
import type { Work } from "../../src/client.js";
import { startAtLogin } from "../../src/login.js";
import { stateOf } from "../../src/state.js";

const work = (state: Work["state"], running: number): Work => ({ state, running, next_due: null, awake: { on: false, holding: false, problem: null } });
const asks = { id: "b", status: "waiting_on", group: "needs_you" };

test("the tray says what is going on", () => {
  assert.equal(stateOf(null, []).kind, "off");
  assert.equal(stateOf(work("stopped", 0), []).kind, "off");
  assert.equal(stateOf(work("on", 0), []).kind, "idle");
  assert.equal(stateOf(work("on", 1), []).text, "Working on 1 task.");
  assert.equal(stateOf(work("on", 1), [asks]).kind, "needs_you");
  assert.equal(stateOf(work("paused", 1), []).text, "Pausing. 1 task still runs.");
  assert.equal(stateOf(work("paused", 0), [asks]).kind, "paused");
});

test("starting at login opens no window, and says what the system kept", () => {
  let kept = { openAtLogin: false, args: [] as string[], name: "" };
  const items = { setLoginItemSettings: (s: typeof kept) => void (kept = s), getLoginItemSettings: () => kept };
  assert.equal(startAtLogin(items, true, "TheWorker"), true);
  assert.deepEqual(kept, { openAtLogin: true, args: ["--hidden"], name: "TheWorker" });
  assert.equal(startAtLogin(items, false, "TheWorker"), false);
});
