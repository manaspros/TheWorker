// Mirrors src/theworker/contracts.py and docs/CONTRACTS.md.

export type Task = "PF_WITHDRAWAL" | "EXAM_FORM";
export type Desk = "SIM_PF_OFFICE" | "SIM_EXAM_BOARD";
export type DocKind =
  | "PASSBOOK"
  | "SERVICE_LETTER"
  | "BANK_PROOF"
  | "PHOTO"
  | "MARKSHEET"
  | "INCOME_CERTIFICATE";
export type FieldName =
  | "member_name"
  | "account_holder_name"
  | "service_periods"
  | "claim_amount"
  | "passbook_balance"
  | "candidate_name"
  | "marksheet_name"
  | "exam_code"
  | "fee_concession";
export type Declaration = "SERVICE_GAP_EXPLAINED" | "NAME_VARIANT_SAME_PERSON";

export interface ServicePeriod {
  employer_code: string;
  start: string;
  end: string;
}
export type FieldValue = boolean | number | string | ServicePeriod[];

export interface Attachment {
  kind: DocKind;
  sha256: string;
  issued_on?: string | null;
}
export interface FilingPayload {
  task: Task;
  desk: Desk;
  edition: string;
  fields: Partial<Record<FieldName, FieldValue>>;
  attachments: Attachment[];
  declarations: Declaration[];
}

export type Outcome = "ACCEPTED" | "REFUSED";
export interface Decision {
  decision_id: string;
  filing_id: string;
  idempotency_key: string;
  payload_hash: string;
  desk: Desk;
  outcome: Outcome;
  letter_text: string;
  letter_lang: "en-IN" | "hi-IN";
  decided_at: string;
  simulated: true;
}
export interface SignedDecision {
  decision: Decision;
  signature: string;
}

export type CheckResult = "PASS" | "FAIL" | "CANNOT_TELL";
export type Check =
  | { op: "MAX_GAP_DAYS"; field: "service_periods"; max_days: number; waived_by?: Declaration | null }
  | { op: "NO_OVERLAP"; field: "service_periods" }
  | { op: "NAMES_MATCH"; field: FieldName; other: FieldName; waived_by?: Declaration | null }
  | { op: "FIELD_PRESENT"; field: FieldName }
  | { op: "AT_MOST_FIELD"; field: FieldName; other: FieldName }
  | { op: "DOC_ATTACHED"; doc: DocKind; when_true?: FieldName | null }
  | { op: "DOC_MAX_AGE_DAYS"; doc: DocKind; max_days: number; when_true?: FieldName | null }
  | { op: "DOC_ISSUED_ON_OR_AFTER"; doc: DocKind; on_or_after: string; when_true?: FieldName | null };

/** How the agent marks a move: it can be made now, or it needs a paper first. */
type Mark = { available?: boolean; needs_doc?: DocKind };

export type Move =
  | ({ move: "TAKE_FIELD_FROM_DOC"; field: FieldName; doc: DocKind } & Mark)
  | ({ move: "ATTACH_DOC"; doc: DocKind } & Mark)
  | { move: "ADD_DECLARATION"; declaration: Declaration }
  | { move: "ASK_USER"; field: FieldName };

export interface SkillBody {
  schema_version: "theworker.skill/1";
  skill_id: string;
  version: number;
  task: Task;
  desk: Desk;
  edition: string;
  checks: Check[];
  on_fail: Move[];
  expires_on: string;
}
export type SkillStatus = "draft" | "candidate" | "supported" | "expired" | "suspended" | "revoked";
export interface EvidenceCounts {
  accepted_after_pass: number;
  caught_before_filing: number;
  contradicted: number;
}
export interface SignedSkill {
  skill: SkillBody;
  status: SkillStatus;
  evidence: EvidenceCounts;
  public_key: string;
  signature: string;
}
export interface PublicProfile {
  agent_handle: string;
  public_key: string;
  skills: SignedSkill[];
  simulated: true;
}

export type CaseState =
  | "INTAKE"
  | "READING"
  | "NEEDS_INPUT"
  | "AWAITING_APPROVAL"
  | "SENDING"
  | "FILED"
  | "DONE"
  | "REFUSED"
  | "FIXING"
  | "RULE_CHANGED"
  | "UNCLEAR"
  | "CANCELLED";

export interface CaseSummary {
  case_id: string;
  task: Task;
  state: CaseState;
  next_wake_at?: string | null;
  lang?: string;
  filing_id?: string | null;
}
export interface Warning {
  skill_id: string;
  version: number;
  check: Check;
  result: CheckResult;
  moves: Move[];
}
export interface Question {
  question_id: string;
  code: string;
  field?: FieldName | null;
  declaration?: Declaration | null;
  doc?: DocKind | null;
  choices?: string[];
}
export interface TimelineEntry {
  at: string;
  code: string;
  data?: Record<string, unknown> | null;
}
export type ApprovalAction = "FILE" | "REFILE" | "AMEND" | "ACTIVATE_SKILL" | "PUBLISH_SKILL";
export interface Approval {
  approval_id: string;
  action: ApprovalAction;
  payload_hash: string;
  preview: unknown;
  status: string;
  expires_at: string;
  /** The agent's own time when it answered. */
  now?: string;
  case_id?: string | null;
  skill_id?: string | null;
}
export interface Words {
  text: string;
  lang: "en-IN" | "hi-IN";
}
/** The newest letter from the office. A translation is for reading only and decides nothing. */
export interface OfficeLetter extends Words {
  translation?: Words & { by: string };
}
export interface CaseDetail extends CaseSummary {
  draft?: FilingPayload | null;
  warnings: Warning[];
  field_sources: Partial<Record<FieldName, DocKind>>;
  questions: Question[];
  approval?: Approval | null;
  timeline: TimelineEntry[];
  receipt?: SignedDecision | null;
  letter?: OfficeLetter | null;
}
export interface Told {
  case_id?: string | null;
  heard: string;
  lang: string;
  task?: Task | null;
  brain?: string;
}
export type SkillOrigin = "learned" | "self_proposed" | "borrowed";
export interface SkillRow {
  skill: SkillBody;
  status: SkillStatus;
  origin: SkillOrigin;
  evidence: EvidenceCounts;
  claimed_evidence?: EvidenceCounts | null;
  active: boolean | number;
  published: boolean;
  versions: unknown[];
}

export const CITIZENS = ["asha", "ravi", "meena"] as const;
export type Citizen = (typeof CITIZENS)[number];
export function isCitizen(value: string): value is Citizen {
  return (CITIZENS as readonly string[]).includes(value);
}
