/** The state of the first task, and the checks of app/examples.py on made-up folders. */
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { appendFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { offerNow, stageOf, type TaskDetail } from "../../src/first.js";
import { PYTHON, ROOT } from "../help.js";

const NOW = Date.parse("2026-12-25T10:00:00Z");
const task = (part: Partial<TaskDetail>): TaskDetail => ({
  id: "a", status: "waiting_on", group: "waiting", waiting_kind: null, waiting_on: null, wake: null, proof: null, checks: [], runs: [], ...part,
});
const stage = (part: Partial<TaskDetail>) => stageOf(task(part), NOW).stage;

test("done is called checked only with a proof that passed", () => {
  assert.equal(stage({ status: "done", proof: { passed: true } }), "checked");
  assert.equal(stage({ status: "done" }), "unchecked");
  assert.equal(stage({ group: "needs_you", waiting_kind: "person", checks: [{ kind: "person", status: "needs_person" }] }), "unchecked");
  assert.equal(stage({ group: "needs_you", waiting_kind: "person", checks: [{ kind: "command", status: "fail" }] }), "unchecked");
  assert.equal(stage({ group: "needs_you", waiting_kind: "person" }), "asks");
  const again = { status: "waiting_wake", wake: { due_at: "2026-12-25T10:05:00Z" }, checks: [{ kind: "command", status: "fail" }] };
  const run = (status: string) => ({ ...again, runs: [{ status, summary: null, started_at: "", ended_at: "" }] });
  assert.deepEqual(stageOf(task(run("ok")), NOW), { stage: "unchecked", until: "2026-12-25T10:05:00Z" });
  assert.equal(stage(run("lost")), "running", "a run that was cut off starts again by itself");
});

test("a time is shown only if the maker gave it", () => {
  const limit = (due_at: string) => stageOf(task({ waiting_kind: "engine", waiting_on: "A limit of claude is reached.", wake: { due_at } }), NOW);
  assert.deepEqual(limit("2026-12-25T14:00:00Z"), { stage: "limit", until: "2026-12-25T14:00:00Z" });
  assert.deepEqual(limit("2026-12-25T10:15:00Z"), { stage: "limit", until: null });
  assert.equal(stage({ waiting_kind: "engine", waiting_on: "claude refused the key or the sign-in." }), "signin");
  assert.equal(stage({ waiting_kind: "engine", waiting_on: "claude does not answer." }), "away");
});

test("one offer at a time, only after a result, and never twice", () => {
  const first = { id: "a", engine: "claude", example: "downloads" } as const;
  const none = { daily: undefined, keep: undefined };
  assert.equal(offerNow(first, "running", none), null);
  assert.equal(offerNow(first, "unchecked", none), null);
  assert.equal(offerNow(first, "checked", none), "daily");
  assert.equal(offerNow(first, "checked", { ...none, daily: null }), "keep");
  assert.equal(offerNow(first, "checked", { daily: "18:00", keep: false }), null);
  assert.equal(offerNow({ ...first, example: null }, "unchecked", none), "keep");
});

function desk(kind: string) {
  const root = mkdtempSync(join(tmpdir(), "worker-check-"));
  const [folder, source] = [join(root, kind), join(root, "source")];
  mkdirSync(source);
  const run = (what: string) => spawnSync(PYTHON, ["-I", "-X", "utf8", join(ROOT, "app", "examples.py"), what, kind, folder, source], { encoding: "utf8" });
  const check = (answer: unknown) => {
    writeFileSync(join(folder, "work", "answer.json"), JSON.stringify(answer));
    const done = run("check");
    return { code: done.status, said: done.stdout, proof: JSON.parse(readFileSync(join(folder, "proof.json"), "utf8")) as Record<string, unknown> };
  };
  return { folder, source, run, check };
}

test("Downloads: code adds up the sizes, and sees every change", () => {
  const d = desk("downloads");
  writeFileSync(join(d.source, "big.zip"), Buffer.alloc(3_000_000));
  writeFileSync(join(d.source, "small.txt"), "hello");
  writeFileSync(join(d.source, "half.crdownload"), "not yet");
  const list = d.run("list").stdout;
  assert.match(list, /^2 files, 3\.0 MB in Downloads/);
  assert.equal(d.run("list").stdout, list, "an unchanged folder gives the same list, so that no model starts");
  const good = { intro: "Look.", groups: [{ name: "Archives", items: [1] }], outro: "" };
  assert.deepEqual(d.check(good).proof.rows, [["Archives", "1 file, 3.0 MB"]]);
  assert.equal(d.check({ ...good, groups: [{ name: "x", items: [3] }] }).code, 1);
  assert.equal(d.check({ ...good, groups: [{ name: "x", items: [1] }, { name: "y", items: [1] }] }).code, 1);
  assert.equal(d.check({ intro: "Look." }).code, 1);
  writeFileSync(join(d.source, "new.txt"), "came in meanwhile");
  assert.equal(d.check(good).code, 0);
  appendFileSync(join(d.source, "small.txt"), " changed");
  assert.match(d.check(good).said, /changed while the task ran/);
  d.run("list");
  assert.equal(existsSync(join(d.folder, "proof.json")), false, "an old proof does not stay for a new list");
});

test("what starts by itself: each one is explained once", () => {
  const d = desk("starts");
  for (const name of ["Player.lnk", "Cloud.lnk"]) writeFileSync(join(d.source, name), "");
  assert.match(d.run("list").stdout, /^2 apps start by themselves/);
  const app = (item: number) => ({ item, what: "It plays music.", needed: false });
  assert.equal(d.check({ intro: "Two.", apps: [app(1), app(2)] }).code, 0);
  assert.equal(d.check({ intro: "Two.", apps: [app(1)] }).code, 1);
  assert.equal(d.check({ intro: "Two.", apps: [app(1), app(1), app(2)] }).code, 1);
});

test("dinners: everything is on the list, and none takes too long", () => {
  const d = desk("dinners");
  d.run("list");
  const dinner = (minutes: number) => ({ name: "Pasta", minutes, needs: ["Pasta", "garlic"] });
  const plan = (minutes: number, to_buy: string[]) => d.check({ intro: "Three.", dinners: [dinner(20), dinner(15), dinner(minutes)], to_buy });
  assert.equal(plan(30, ["pasta", "Garlic"]).code, 0);
  assert.match(plan(30, ["pasta"]).said, /garlic/);
  assert.equal(plan(31, ["pasta", "garlic"]).code, 1);
});
