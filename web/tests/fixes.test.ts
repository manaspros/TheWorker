import assert from "node:assert/strict";
import { test } from "node:test";
import { fixesFor, gapBetweenJobs, plainMove } from "../lib/fixes.ts";
import type { Warning } from "../lib/types.ts";

const gap = (moves: unknown[]) =>
  ({
    skill_id: "sk",
    version: 1,
    result: "FAIL",
    check: { op: "MAX_GAP_DAYS", field: "service_periods", max_days: 60 },
    moves,
  }) as Warning;
const declare = { move: "ADD_DECLARATION", declaration: "SERVICE_GAP_EXPLAINED" };
const take = { move: "TAKE_FIELD_FROM_DOC", field: "service_periods", doc: "SERVICE_LETTER" };

test("a gap warning can always be settled with a paper, even when the only move is a statement", () => {
  assert.deepEqual(fixesFor(gap([declare])), { paper: "SERVICE_LETTER", takes: [], statements: ["SERVICE_GAP_EXPLAINED"] });
});

test("a value is taken only from a paper the agent says it has", () => {
  const given = fixesFor(gap([{ ...take, available: true }, declare]));
  assert.equal(given.takes.length, 1);
  assert.equal(given.paper, null, "a paper already given is not asked for again");
  const missing = fixesFor(gap([{ ...take, needs_doc: "SERVICE_LETTER" }, declare]));
  assert.deepEqual([missing.takes.length, missing.paper], [0, "SERVICE_LETTER"]);
});

test("the agent's marks are not sent back with the move", () => {
  assert.deepEqual(plainMove({ ...take, available: true } as never), take);
});

test("the statement names the dates it is about", () => {
  const periods = [
    { employer_code: "B", start: "2022-11-01", end: "2025-01-31" },
    { employer_code: "A", start: "2019-01-01", end: "2022-07-31" },
  ];
  assert.deepEqual(gapBetweenJobs(periods), { left: "2022-07-31", joined: "2022-11-01" });
  assert.equal(gapBetweenJobs([periods[0]!]), null);
});
