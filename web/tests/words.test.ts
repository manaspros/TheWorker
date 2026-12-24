import assert from "node:assert/strict";
import { test } from "node:test";
import { en } from "../lib/i18n/en.ts";
import { hi } from "../lib/i18n/hi.ts";
import { previewPayload, previousFiling, timeLeft } from "../lib/shapes.ts";
import { employer, errorText, eventStory, eventText, reasonText } from "../lib/text.ts";
import type { Approval } from "../lib/types.ts";

test("unknown codes never reach the screen", () => {
  for (const t of [en, hi]) {
    assert.equal(eventText(t, "SOMETHING_NEW"), t.event.other);
    assert.equal(errorText(t, "SOMETHING_NEW"), t.common.failed);
    assert.equal(reasonText(t, "en", "BRAND_NEW_RULE: x=1"), null);
  }
  assert.equal(employer("EMP-NEEM"), "Neem");
});

test("the office's reason codes become sentences", () => {
  const text = reasonText(en, "en", "SERVICE_GAP: days=151, first=EMP-A, ended=2022-01-31, second=EMP-B, began=2022-07-01");
  assert.equal(text, "151 days with no job, between 31 January 2022 and 1 July 2022.");
});

test("a preview that is not a filing is not guessed at", () => {
  assert.equal(previewPayload({ summary: "trust me" }), null);
  assert.equal(previewPayload(null), null);
});

test("Hindi and English have the same keys", () => {
  const keys = (node: object, at = ""): string[] =>
    Object.entries(node).flatMap(([k, v]) => (typeof v === "object" ? keys(v, `${at}${k}.`) : [`${at}${k}`]));
  assert.deepEqual(keys(hi).sort(), keys(en).sort());
});

test("what changed is measured against the yes that was actually sent", () => {
  const filing = (amount: number) => ({ task: "PF_WITHDRAWAL", fields: { claim_amount: amount }, attachments: [] });
  const approval = (id: string, status: string, amount: number, day: string) =>
    ({ approval_id: id, case_id: "c", status, expires_at: day, preview: filing(amount) }) as unknown as Approval;
  const now = approval("now", "PENDING", 3, "2026-03-03");
  const all = [approval("sent", "CONSUMED", 1, "2026-01-01"), approval("refused", "DENIED", 2, "2026-02-02"), now];
  assert.deepEqual(previousFiling(all, now)?.fields, { claim_amount: 1 });
  assert.equal(previousFiling([now], now), null);
});

test("nothing to do says why", () => {
  const story = eventStory(en, "en", {
    at: "2026-01-01T00:00:00Z",
    code: "NOTHING_TO_DO",
    data: { reasons: [{ code: "DOES_NOT_APPLY", field: "fee_concession", check: { op: "NO_OVERLAP" } }] },
  });
  assert.deepEqual(story.detail, ["The rule is only for when “Fee discount” is yes. For you it is not."]);
});

test("a yes about a learned check does not read like a yes to send", () => {
  const entry = { at: "2026-01-01T00:00:00Z", code: "APPROVAL_ASKED", data: { action: "ACTIVATE_SKILL" } };
  assert.equal(eventStory(en, "en", entry).text, en.event.skillAsked);
});

test("time left is counted on the agent's clock when the agent says what time it is", () => {
  const hour = 3_600_000;
  const device = Date.parse("2026-01-01T00:00:00Z");
  // The agent's clock was moved two days ahead in the lab.
  assert.equal(timeLeft("2026-01-03T05:00:00Z", "2026-01-03T00:00:00Z", hour, device), 4 * hour);
  assert.equal(timeLeft("2026-01-01T05:00:00Z", undefined, hour, device), 5 * hour);
  assert.equal(timeLeft("2026-01-01T05:00:00Z", "2026-01-01T05:00:00Z", 0, device), null);
});

test("a call near a deadline is told in plain words for every result, in both languages", () => {
  for (const [lang, t] of [["en", en], ["hi", hi]] as const) {
    const told = ["PLACED", "NO_CONSENT", "NOT_SET_UP", "FAILED", "UNKNOWN"].map(
      (result) => eventStory(t, lang, { at: "2026-12-25T10:00:00Z", code: "DEADLINE_CALL", data: { result, reason: "X_Y", respond_by: "2026-12-27T10:00:00Z" } }),
    );
    assert.equal(new Set(told.map((s) => s.text)).size, 5);
    for (const story of told) assert.doesNotMatch([story.text, ...story.detail].join(" "), /[A-Z]{2,}_|undefined/);
  }
});
