// Sample data in the shapes of CONTRACTS.md, with just enough behaviour to walk the story.
// Shapes the contract leaves open are marked "assumed".

import { createHash } from "node:crypto";
import type {
  Approval, CaseDetail, Citizen, FilingPayload, OfficeLetter, Outcome, SignedDecision, SignedSkill, SkillBody,
  SkillRow, Task, TimelineEntry,
} from "../types.ts";
import type { Target } from "./backend.ts";

const DAY = 86_400_000;
const hex = (text: string) => createHash("sha256").update(text).digest("hex");

interface Agent {
  cases: CaseDetail[];
  approvals: Approval[];
  skills: SkillRow[];
  requests: { request_id: string; peer: string; task: Task; status: string }[];
  pid: number;
  restarts: number;
}
interface Filing {
  filing_id: string;
  citizen: Citizen;
  case_id: string;
  status: "RECEIVED" | "ACCEPTED" | "REFUSED";
  received_at: string;
  payload: FilingPayload;
  decision?: SignedDecision;
}
interface World {
  offset: number;
  agents: Record<Citizen, Agent>;
  filings: Filing[];
  counts: Record<string, number>;
  seq: number;
}

const now = (world: World, days = 0) => new Date(Date.now() + world.offset * 1000 + days * DAY).toISOString();

const pfBefore: FilingPayload = {
  task: "PF_WITHDRAWAL",
  desk: "SIM_PF_OFFICE",
  edition: "2026-A",
  fields: {
    member_name: "Asha Devi",
    account_holder_name: "Asha Devi",
    service_periods: [
      { employer_code: "EMP-KAMAL", start: "2019-04-01", end: "2022-01-31" },
      { employer_code: "EMP-NEEM", start: "2022-07-01", end: "2025-09-30" },
    ],
    claim_amount: 84000,
    passbook_balance: 91250,
  },
  attachments: [
    { kind: "PASSBOOK", sha256: hex("passbook"), issued_on: "2026-11-02" },
    { kind: "BANK_PROOF", sha256: hex("bank"), issued_on: "2026-10-15" },
  ],
  declarations: [],
};

const pfFixed: FilingPayload = {
  ...pfBefore,
  fields: {
    ...pfBefore.fields,
    service_periods: [
      { employer_code: "EMP-KAMAL", start: "2019-04-01", end: "2022-05-31" },
      { employer_code: "EMP-NEEM", start: "2022-07-01", end: "2025-09-30" },
    ],
  },
  attachments: [...pfBefore.attachments, { kind: "SERVICE_LETTER", sha256: hex("letter"), issued_on: "2022-06-04" }],
};

const examPayload = (name: string, concession: boolean): FilingPayload => ({
  task: "EXAM_FORM",
  desk: "SIM_EXAM_BOARD",
  edition: "2026-A",
  fields: { candidate_name: name, marksheet_name: name, exam_code: "TGT-HINDI", fee_concession: concession },
  attachments: [
    { kind: "MARKSHEET", sha256: hex(`marks ${name}`), issued_on: "2024-06-10" },
    { kind: "PHOTO", sha256: hex(`photo ${name}`) },
  ],
  declarations: [],
});

const gapSkill: SkillBody = {
  schema_version: "theworker.skill/1",
  skill_id: "sk_abcdefghabcdefgh",
  version: 2,
  task: "PF_WITHDRAWAL",
  desk: "SIM_PF_OFFICE",
  edition: "2026-A",
  checks: [{ op: "MAX_GAP_DAYS", field: "service_periods", max_days: 60, waived_by: "SERVICE_GAP_EXPLAINED" }],
  on_fail: [{ move: "TAKE_FIELD_FROM_DOC", field: "service_periods", doc: "SERVICE_LETTER" }],
  expires_on: "2027-06-30",
};

const nameSkill: SkillBody = {
  ...gapSkill,
  skill_id: "sk_ponmlkjiponmlkji",
  version: 1,
  checks: [{ op: "NAMES_MATCH", field: "member_name", other: "account_holder_name", waived_by: "NAME_VARIANT_SAME_PERSON" }],
  on_fail: [{ move: "ADD_DECLARATION", declaration: "NAME_VARIANT_SAME_PERSON" }],
};

function approval(world: World, id: string, action: Approval["action"], preview: unknown, extra: Partial<Approval>): Approval {
  return {
    approval_id: id,
    action,
    preview,
    payload_hash: hex(JSON.stringify(preview)),
    status: "PENDING",
    expires_at: now(world, 2),
    ...extra,
  };
}

function caseOf(world: World, id: string, task: Task, state: CaseDetail["state"], extra: Partial<CaseDetail>): CaseDetail {
  return {
    case_id: id, task, state, draft: null, warnings: [], field_sources: {}, questions: [],
    approval: null, timeline: [{ at: now(world, -9), code: "OPENED" }], receipt: null, ...extra,
  };
}

const DATA: Record<string, Record<string, unknown>> = {
  REFUSED: {
    letter_lang: "en-IN",
    letter_text: "Simulated letter (sample)\n\nThere is a gap of 151 days between your two jobs. Please send a paper that shows the correct dates.",
  },
  CHECK_DRAFTED: { checks: [{ op: "MAX_GAP_DAYS", field: "service_periods", max_days: 60 }] },
  FIX_APPLIED: { move: { move: "TAKE_FIELD_FROM_DOC", field: "service_periods", doc: "SERVICE_LETTER" } },
  SKILL_RAN: { result: "FAIL" },
};

// The English refusal above, with a Hindi translation as the agent would attach it.
const refusal: OfficeLetter = {
  text: DATA.REFUSED!.letter_text as string,
  lang: "en-IN",
  translation: {
    text: "नकली पत्र (नमूना)\n\nआपकी दो नौकरियों के बीच 151 दिनों का अंतर है। कृपया सही तारीखें दिखाने वाला कागज़ भेजें।",
    lang: "hi-IN",
    by: "sarvam",
  },
};

const events = (world: World, list: [number, string][]): TimelineEntry[] =>
  list.map(([days, code]) => ({ at: now(world, days), code, data: DATA[code] ?? {} }));

const pfSources = {
  member_name: "PASSBOOK", account_holder_name: "BANK_PROOF", service_periods: "SERVICE_LETTER",
  claim_amount: "PASSBOOK", passbook_balance: "PASSBOOK",
} as const;

function freshWorld(): World {
  const world: World = { offset: 0, agents: {} as World["agents"], filings: [], counts: { FILE: 3, REMIND: 2 }, seq: 0 };
  const agent = (pid: number): Agent => ({ cases: [], approvals: [], skills: [], requests: [], pid, restarts: 0 });

  const asha = agent(4120);
  const refile = approval(world, "ap_asha_refile", "REFILE", pfFixed, { case_id: "case_asha_pf" });
  asha.cases.push(
    caseOf(world, "case_asha_pf", "PF_WITHDRAWAL", "AWAITING_APPROVAL", {
      draft: pfFixed, field_sources: pfSources, approval: refile, letter: refusal,
      timeline: events(world, [
        [-9, "OPENED"], [-9, "READING"], [-9, "APPROVAL_ASKED"], [-8, "APPROVED"], [-8, "FILED"],
        [-5, "REMINDED"], [-2, "REFUSED"], [-2, "CHECK_DRAFTED"], [-2, "CHECK_PROVEN"], [-1, "FIX_APPLIED"],
        [-1, "APPROVAL_ASKED"],
      ]),
    }),
    caseOf(world, "case_asha_exam", "EXAM_FORM", "FILED", {
      draft: examPayload("Asha Devi", false), next_wake_at: now(world, 3),
      field_sources: { candidate_name: "MARKSHEET", marksheet_name: "MARKSHEET" },
      timeline: events(world, [[-6, "OPENED"], [-6, "APPROVED"], [-6, "FILED"]]),
    }),
  );
  const publish = approval(world, "ap_asha_publish", "PUBLISH_SKILL", gapSkill, { skill_id: gapSkill.skill_id });
  const sent = approval(world, "ap_asha_sent", "FILE", pfBefore, { case_id: "case_asha_pf", status: "CONSUMED", expires_at: now(world, -7) });
  asha.approvals.push(sent, refile, publish);
  asha.skills.push(
    {
      skill: gapSkill, status: "supported", origin: "learned", active: true, published: false,
      evidence: { accepted_after_pass: 1, caught_before_filing: 0, contradicted: 0 },
      versions: [{ version: 1, status: "suspended" }, { version: 2, status: "supported" }],
    },
    {
      skill: nameSkill, status: "candidate", origin: "self_proposed", active: true, published: true,
      evidence: { accepted_after_pass: 0, caught_before_filing: 2, contradicted: 0 },
      versions: [{ version: 1, status: "candidate" }],
    },
  );

  const ravi = agent(5288);
  const raviPf: FilingPayload = {
    ...pfBefore,
    fields: {
      member_name: "Ravi Kumar", account_holder_name: "Ravi Kumar", claim_amount: 52000, passbook_balance: 60400,
      service_periods: [
        { employer_code: "EMP-SURYA", start: "2020-01-06", end: "2023-02-28" },
        { employer_code: "EMP-TARA", start: "2023-08-01", end: "2026-03-31" },
      ],
    },
  };
  const raviFile = approval(world, "ap_ravi_file", "FILE", raviPf, { case_id: "case_ravi_pf" });
  ravi.cases.push(
    caseOf(world, "case_ravi_pf", "PF_WITHDRAWAL", "AWAITING_APPROVAL", {
      draft: raviPf, field_sources: pfSources, approval: raviFile,
      warnings: [{ skill_id: gapSkill.skill_id, version: 2, check: gapSkill.checks[0]!, result: "FAIL", moves: [{ move: "TAKE_FIELD_FROM_DOC", field: "service_periods", doc: "SERVICE_LETTER", needs_doc: "SERVICE_LETTER" }, { move: "ADD_DECLARATION", declaration: "SERVICE_GAP_EXPLAINED" }] }],
      timeline: events(world, [[-1, "OPENED"], [-1, "READING"], [-1, "ASKED"], [-1, "SKILL_RAN"]]),
    }),
  );
  ravi.approvals.push(raviFile);
  ravi.skills.push({
    skill: gapSkill, status: "candidate", origin: "borrowed", active: true, published: false,
    evidence: { accepted_after_pass: 0, caught_before_filing: 1, contradicted: 0 },
    claimed_evidence: { accepted_after_pass: 1, caught_before_filing: 0, contradicted: 0 },
    versions: [{ version: 2, status: "candidate" }],
  });

  world.agents = { asha, ravi, meena: agent(6017) };
  world.filings.push({
    filing_id: "f_asha_exam", citizen: "asha", case_id: "case_asha_exam", status: "RECEIVED",
    received_at: now(world, -6), payload: examPayload("Asha Devi", false),
  });
  return world;
}

const store = globalThis as typeof globalThis & { twWorld?: World };

const json = (body: unknown, status = 200) => Response.json(body, { status });
const fail = (status: number, code: string) => json({ error: { code, message: code } }, status);

export async function fixtureResponse(
  target: Target,
  method: string,
  segments: string[],
  raw?: ArrayBuffer,
  contentType?: string | null,
): Promise<Response> {
  const world = (store.twWorld ??= freshWorld());
  const body = (raw && contentType?.includes("json") ? JSON.parse(new TextDecoder().decode(raw)) : {}) as Record<string, unknown>;
  const [a, b, c, d] = segments;
  const route = `${method} ${segments.join("/")}`;
  if (route === "POST lab/clock") {
    // Offices and helpers share one sample clock, so it moves once however many are asked.
    if (target.part === "office") world.offset += Number(body.advance_seconds);
    return json({ now: now(world) });
  }
  return target.part === "office" ? office(world, method, route, b, c, d, body) : agent(world, target.citizen, route, a, b, c, body);
}

function office(world: World, method: string, route: string, b = "", c = "", d = "", body: Record<string, unknown>): Response {
  if (route === "GET public/info") return json({ name: "Sample office", simulated: true, public_key: "A".repeat(43) });
  if (route === "GET desk/queue") {
    return json(world.filings.filter((f) => f.status === "RECEIVED").map((f) => ({
      filing_id: f.filing_id, citizen: f.citizen, task: f.payload.task, status: f.status,
      received_at: f.received_at, reminders: f.citizen === "asha" ? 1 : 0,
    })));
  }
  if (route === "GET lab/counts") return json(world.counts);
  if (route === "POST lab/fault") return json({ ok: true });
  if (route === "POST lab/rule-change") {
    for (const [citizen, concession] of [["asha", false], ["ravi", true]] as const) {
      const agentState = world.agents[citizen];
      let exam = agentState.cases.find((x) => x.task === "EXAM_FORM");
      if (!exam) {
        exam = caseOf(world, `case_${citizen}_exam`, "EXAM_FORM", "FILED", { draft: examPayload("Ravi Kumar", concession) });
        agentState.cases.push(exam);
      }
      exam.timeline.push({ at: now(world), code: "RULE_CHANGED" });
      if (concession && !exam.approval) {
        const payload = { ...examPayload("Ravi Kumar", true), edition: "2026-B" };
        payload.attachments = [...payload.attachments, { kind: "INCOME_CERTIFICATE", sha256: hex("income"), issued_on: "2026-05-02" }];
        const next = approval(world, `ap_${citizen}_amend`, "AMEND", payload, { case_id: exam.case_id });
        Object.assign(exam, { state: "AWAITING_APPROVAL", approval: next, draft: payload });
        agentState.approvals.push(next);
      } else if (!concession) {
        exam.timeline.push({
          at: now(world), code: "NOTHING_TO_DO",
          data: { reasons: [{ code: "DOES_NOT_APPLY", field: "fee_concession", check: { op: "DOC_ATTACHED", doc: "INCOME_CERTIFICATE", when_true: "fee_concession" } }] },
        });
      }
    }
    return json({ ok: true });
  }
  if (b !== "filings") return fail(404, "NOT_FOUND");
  const filing = world.filings.find((f) => f.filing_id === c);
  if (!filing) return fail(404, "NOT_FOUND");
  if (method === "GET") return json({ ...filing, task: filing.payload.task });
  if (d === "draft") {
    return json({
      draft_id: "dr_sample", proposed_outcome: "ACCEPTED", drafted_by: "rules",
      letter_text: "Your filing matches our records. This is a practice letter from a simulated office.",
      reasons: [],
    });
  }
  const outcome = body.outcome as Outcome;
  filing.status = outcome;
  filing.decision = {
    signature: "sample",
    decision: {
      decision_id: `d_${++world.seq}`, filing_id: filing.filing_id, idempotency_key: "sample", payload_hash: "sample",
      desk: filing.payload.desk, outcome, letter_text: String(body.letter_text), decided_at: now(world),
      letter_lang: body.letter_lang as "hi-IN" | "en-IN", simulated: true,
    },
  };
  const found = world.agents[filing.citizen].cases.find((x) => x.case_id === filing.case_id);
  if (found) {
    found.state = outcome === "ACCEPTED" ? "DONE" : "REFUSED";
    found.receipt = outcome === "ACCEPTED" ? filing.decision : null;
    found.next_wake_at = null;
    found.letter = { text: filing.decision.decision.letter_text, lang: filing.decision.decision.letter_lang };
    found.timeline.push({ at: now(world), code: outcome });
  }
  return json(filing.decision);
}

function agent(world: World, citizen: Citizen, route: string, a = "", b = "", c = "", body: Record<string, unknown>): Response {
  const me = world.agents[citizen];
  if (route === "GET cases") {
    return json(me.cases.map(({ case_id, task, state, next_wake_at }) => ({ case_id, task, state, next_wake_at })));
  }
  if (route === "GET approvals") {
    for (const item of me.approvals) {
      if (item.status === "PENDING" && item.expires_at < now(world)) item.status = "EXPIRED";
    }
    return json(me.approvals.map((item) => ({ ...item, now: now(world) })));
  }
  if (route === "GET skills") return json(me.skills);
  if (route === "GET peers/requests") return json(me.requests);
  if (route === "GET public/profile") {
    const skills: SignedSkill[] = me.skills
      .filter((s) => s.published)
      .map((s) => ({ skill: s.skill, status: s.status, evidence: s.evidence, public_key: "A".repeat(43), signature: "A".repeat(86) }));
    return json({ agent_handle: `agent-${{ asha: "cabdefgh", ravi: "hgfedcba", meena: "aaccbbdd" }[citizen]}`, public_key: "A".repeat(43), skills, simulated: true });
  }
  if (route === "POST peers/request-skill") {
    const peer = world.agents[body.peer as Citizen];
    const request = { request_id: `rq_${++world.seq}`, peer: String(body.peer), task: body.task as Task, status: "RECEIVED" };
    me.requests.push(request);
    for (const shared of peer.skills.filter((s) => s.published && s.skill.task === body.task)) {
      if (!me.skills.some((s) => s.skill.skill_id === shared.skill.skill_id)) {
        me.skills.push({
          ...shared, status: "candidate", origin: "borrowed", published: false, claimed_evidence: shared.evidence,
          evidence: { accepted_after_pass: 0, caught_before_filing: 0, contradicted: 0 },
        });
      }
    }
    return json(request);
  }
  if (route === "GET lab/worker") return json({ pid: me.pid, lease: "held", restarts: me.restarts });
  if (route === "POST lab/kill") {
    if (body.point === "NOW") Object.assign(me, { pid: me.pid + 11, restarts: me.restarts + 1 });
    return json({ armed: true });
  }
  if (route === "POST lab/inject-skill") {
    const signature = (body as { signature?: string }).signature ?? "";
    return json({ accepted: false, code: signature.startsWith("forged") ? "BAD_SIGNATURE" : "BAD_SCHEMA" });
  }
  if (route === "POST papers") {
    // The paper that was asked for is now on file.
    for (const item of me.cases) {
      for (const warning of item.warnings) {
        warning.moves = warning.moves.map((m) => ("needs_doc" in m ? { move: m.move, field: "field" in m ? m.field : undefined, doc: m.doc, available: true } : m)) as typeof warning.moves;
      }
    }
    return json({ ok: true });
  }
  if (route === "POST tell" || route === "POST tell/voice") {
    const text = route === "POST tell" ? String(body.text ?? "") : "मेरा पीएफ निकलवा दो";
    if (/\d{4}[ -]?\d{4}[ -]?\d{4}|otp|ओटीपी/i.test(text)) return fail(400, "SENSITIVE");
    const task: Task | null = /exam|परीक्षा/i.test(text) ? "EXAM_FORM" : /pf|पीएफ|provident/i.test(text) ? "PF_WITHDRAWAL" : null;
    if (!task) return fail(422, "NOT_UNDERSTOOD");
    let found = me.cases.find((x) => x.task === task && x.state !== "DONE" && x.state !== "CANCELLED");
    if (!found) {
      found = caseOf(world, `case_${citizen}_${++world.seq}`, task, "READING", { timeline: [{ at: now(world), code: "OPENED" }] });
      me.cases.push(found);
    }
    return json({ case_id: found.case_id, heard: text, lang: "hi-IN", task, brain: "rules" });
  }
  if (a === "cases") {
    const found = me.cases.find((x) => x.case_id === b);
    if (!found) return fail(404, "NOT_FOUND");
    if (!c) return json(found);
    if (c === "speech") return new Response(silence(), { headers: { "content-type": "audio/wav" } });
    if (c === "cancel") {
      Object.assign(found, { state: "CANCELLED", questions: [], approval: null });
      for (const item of me.approvals) if (item.case_id === b) item.status = "CANCELLED";
    } else if (c === "answers") {
      found.questions = found.questions.filter((q) => q.question_id !== body.question_id);
      found.timeline.push({ at: now(world), code: "ANSWERED" });
    } else if (c === "moves" && found.draft && found.approval) {
      // A changed draft voids the old approval and asks again.
      const move = body.move as { move: string; declaration?: FilingPayload["declarations"][number] };
      const draft: FilingPayload = structuredClone(found.draft);
      if (move.move === "ADD_DECLARATION" && move.declaration) draft.declarations.push(move.declaration);
      if (move.move === "TAKE_FIELD_FROM_DOC") {
        const periods = draft.fields.service_periods;
        if (Array.isArray(periods) && periods[0] && periods[1]) periods[0].end = "2023-07-15";
      }
      found.approval.status = "SUPERSEDED";
      const next = approval(world, `ap_${citizen}_${++world.seq}`, found.approval.action, draft, { case_id: b });
      Object.assign(found, { draft, approval: next, warnings: [] });
      found.timeline.push({ at: now(world), code: "FIX_APPLIED" });
      me.approvals.push(next);
    }
    return json(found);
  }
  if (a === "approvals") {
    const item = me.approvals.find((x) => x.approval_id === b);
    if (!item) return fail(404, "NOT_FOUND");
    if (item.status !== "PENDING") return fail(409, "APPROVAL_NOT_PENDING");
    if (c === "grant" && body.payload_hash !== item.payload_hash) return fail(409, "PAYLOAD_CHANGED");
    item.status = c === "grant" ? "CONSUMED" : "DENIED";
    const found = me.cases.find((x) => x.case_id === item.case_id);
    if (found) {
      found.approval = null;
      found.timeline.push({ at: now(world), code: c === "grant" ? "APPROVED" : "DENIED" });
      if (c === "grant") {
        const payload = item.preview as FilingPayload;
        const filing_id = `f_${++world.seq}`;
        world.filings.push({ filing_id, citizen, case_id: found.case_id, status: "RECEIVED", received_at: now(world), payload });
        const kind = item.action === "AMEND" ? "AMEND" : "FILE";
        world.counts[kind] = (world.counts[kind] ?? 0) + 1;
        Object.assign(found, { state: "FILED", next_wake_at: now(world, 3), questions: [] });
        found.timeline.push({ at: now(world), code: "FILED" });
      }
    }
    const skill = me.skills.find((s) => s.skill.skill_id === item.skill_id);
    if (skill && c === "grant" && item.action === "PUBLISH_SKILL") skill.published = true;
    return json(item);
  }
  if (a === "skills") {
    const skill = me.skills.find((s) => s.skill.skill_id === b);
    if (!skill) return fail(404, "NOT_FOUND");
    if (c === "publish") {
      const next = approval(world, `ap_${citizen}_${++world.seq}`, "PUBLISH_SKILL", skill.skill, { skill_id: b });
      me.approvals.push(next);
      return json(next);
    }
    if (c === "unpublish") skill.published = false;
    if (c === "revoke") Object.assign(skill, { status: "revoked", active: false, published: false });
    if (c === "rollback") {
      skill.skill = { ...skill.skill, version: skill.skill.version - 1 };
      skill.status = "candidate";
    }
    return json(skill);
  }
  return fail(404, "NOT_FOUND");
}

/** A short silent WAV, so the listen button has something real to play. */
function silence(): ArrayBuffer {
  const samples = 4000;
  const view = new DataView(new ArrayBuffer(44 + samples * 2));
  const text = (at: number, value: string) => [...value].forEach((ch, i) => view.setUint8(at + i, ch.charCodeAt(0)));
  text(0, "RIFF");
  view.setUint32(4, 36 + samples * 2, true);
  text(8, "WAVEfmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, 8000, true);
  view.setUint32(28, 16000, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  text(36, "data");
  view.setUint32(40, samples * 2, true);
  return view.buffer;
}
