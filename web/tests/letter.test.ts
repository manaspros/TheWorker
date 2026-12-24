import assert from "node:assert/strict";
import { test } from "node:test";
import { en } from "../lib/i18n/en.ts";
import { hi } from "../lib/i18n/hi.ts";
import { fixtureResponse } from "../lib/server/fixtures.ts";
import type { CaseDetail } from "../lib/types.ts";

test("a translated letter is marked as a machine's work in both languages", () => {
  assert.equal(en.case.machineTranslation, "Machine translation. The office's own words are below.");
  assert.match(hi.case.machineTranslation, /अनुवाद/);
});

test("the sample letters cover both shapes: translated, and the original only", async () => {
  const agent = { part: "agent", citizen: "asha" } as const;
  const read = async () => (await (await fixtureResponse(agent, "GET", ["cases", "case_asha_pf"])).json()) as CaseDetail;

  const first = (await read()).letter!;
  assert.equal(first.lang, "en-IN");
  assert.equal(first.translation?.lang, "hi-IN");

  // The next letter is in the person's own language, so nothing is translated.
  const send = (part: Parameters<typeof fixtureResponse>[0], path: string[], body: unknown) =>
    fixtureResponse(part, "POST", path, new TextEncoder().encode(JSON.stringify(body)).buffer as ArrayBuffer, "application/json");
  await send(agent, ["approvals", "ap_asha_refile", "grant"], { payload_hash: (await read()).approval!.payload_hash });
  const queue = (await (await fixtureResponse({ part: "office" }, "GET", ["desk", "queue"])).json()) as { filing_id: string; citizen: string; task: string }[];
  const filing = queue.find((f) => f.citizen === "asha" && f.task === "PF_WITHDRAWAL")!;
  await send({ part: "office" }, ["desk", "filings", filing.filing_id, "decision"], { outcome: "ACCEPTED", letter_text: "नमूना पत्र", letter_lang: "hi-IN" });
  assert.deepEqual((await read()).letter, { text: "नमूना पत्र", lang: "hi-IN" });
});
