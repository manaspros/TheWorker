import assert from "node:assert/strict";
import { test } from "node:test";
import type { TaskRow } from "../../src/client.js";
import { Awake, startAtLogin } from "../../src/power.js";
import { stateOf, workIsDue } from "../../src/state.js";

const NOW = Date.parse("2026-12-25T10:00:00Z");
const running: TaskRow = { id: "a", waiting_kind: null, status: "running", group: "working", paused: false, wake: null };
const asks: TaskRow = { id: "b", waiting_kind: "person", status: "waiting_on", group: "needs_you", paused: false, wake: null };
const due = (at: string): TaskRow => ({ id: "c", waiting_kind: null, status: "waiting_wake", group: "waiting", paused: false, wake: { due_at: at } });

test("the tray says what is going on", () => {
  assert.equal(stateOf(null, "up", false).kind, "off");
  assert.equal(stateOf([], "up", false).kind, "idle");
  assert.equal(stateOf([running], "up", false).text, "Working on 1 task.");
  assert.equal(stateOf([running, asks], "up", false).kind, "needs_you");
  assert.equal(stateOf([running], "up", true).text, "Pausing. 1 task still runs.");
  assert.equal(stateOf([asks], "web", false).kind, "paused");
});

test("work is due when it runs or starts within 15 minutes, and never while paused", () => {
  assert.ok(workIsDue([running], "up", NOW));
  assert.ok(workIsDue([due("2026-12-25T10:14:00Z")], "up", NOW));
  assert.ok(!workIsDue([due("2026-12-25T10:16:00Z")], "up", NOW));
  assert.ok(!workIsDue([asks], "up", NOW));
  assert.ok(!workIsDue([running], "web", NOW));
  assert.ok(!workIsDue(null, "up", NOW));
});

test("the computer is kept awake once, only when wanted and due", () => {
  const calls: string[] = [];
  const awake = new Awake({ start: (type) => (calls.push(type), 7), stop: (id) => void calls.push(`stop ${id}`) });
  awake.update(false, true);
  awake.update(true, false);
  assert.deepEqual(calls, []);
  awake.update(true, true);
  awake.update(true, true);
  assert.ok(awake.on);
  awake.update(true, false);
  assert.deepEqual(calls, ["prevent-app-suspension", "stop 7"]);
});

test("starting at login opens no window, and says what the system kept", () => {
  let kept = { openAtLogin: false, args: [] as string[] };
  const items = { setLoginItemSettings: (s: typeof kept) => void (kept = s), getLoginItemSettings: () => kept };
  assert.equal(startAtLogin(items, true), true);
  assert.deepEqual(kept, { openAtLogin: true, args: ["--hidden"] });
  assert.equal(startAtLogin(items, false), false);
});
