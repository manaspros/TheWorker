export type Group = "needs_you" | "working" | "waiting" | "done";

export interface Wake {
  due_at: string;
  reason: string;
  kind: string;
  tz: string;
  rule: string | null;
}
/** Why a result does not show what a run did: it rests on an earlier run's file, or passed before. */
export type NotChecked = "left_over" | "passed_before";
export interface TaskRow {
  id: string;
  title: string;
  status: string;
  group: Group;
  waiting_kind: string | null;
  /** What the person is needed for, or null when they are not. */
  needs: "approval" | "person" | "budget" | "connection" | null;
  waiting_on: string | null;
  wake: Wake | null;
  checks_passed: number;
  checks_total: number;
  /** The server's sentence when the result does not show what this run did. null when it does. */
  not_checked: string | null;
  updated_at: string;
  /** A schedule that a person paused. */
  paused: boolean;
  /** A run that a newer one replaced before anybody judged it. */
  not_judged: boolean;
}
export interface ChatRow {
  id: string;
  title: string;
  engine: string;
  updated_at: string;
}
export interface Overview {
  seq: number;
  chats: ChatRow[];
  tasks: TaskRow[];
}
export interface Message {
  id: string;
  role: "person" | "agent" | "harness";
  text: string;
  at: string;
}
/** Something that was said before, and who said it. */
export interface RecordHit {
  at: string;
  first_at: string;
  times: number;
  kind: "goal" | "person" | "agent" | "run" | "note" | "finding" | "kept";
  text: string;
  /** The task or the chat. */
  work: string;
  title: string;
  /** What code knows about it now, for a finding. */
  mark: string;
  /** A program at the computer gave it with a command, not the person. */
  by_program: boolean;
  /** The stored name that found it. Empty for the words that were typed. */
  found_as: string;
}
/** Two names for one thing. A person said so, or an agent proposes it. */
export interface NamePair {
  id: string;
  name: string;
  other: string;
  /** An agent proposes it, the person said so, or the person said no. Only `yes` counts. */
  status: "proposed" | "yes" | "no";
  at: string;
  folder: string | null;
}
/** After a pair was taken back. */
export interface Undone {
  /** Folders where the two names still mean the same. */
  still: string[];
  /** Whether a search for one still finds the other, by that or by other pairs. */
  joined: boolean;
}
export interface StoredNames {
  pairs: NamePair[];
  /** For which one can be stored. None on a hosted server, where each person has one folder. */
  folders: string[];
}
export interface Found {
  hits: RecordHit[];
  more: number;
  /** Words that nearly every text has, so they were left out. */
  general: string[];
  /** Texts that are not in the index yet. */
  behind: number;
  /** Words that nothing found has. */
  nowhere: string[];
}
export interface StoredEvent {
  seq: number;
  at: string;
  type: string;
  data: Record<string, unknown>;
  task_id: string | null;
  chat_id: string | null;
  run_id: string | null;
}
export interface Run {
  id: string;
  engine: string;
  engine_version: string | null;
  model: string | null;
  status: string;
  exit_code: number | null;
  summary: string | null;
  usage: { input_tokens?: number; cached_tokens?: number; output_tokens?: number; known?: boolean } | null;
  cost_microusd: number | null;
  started_at: string;
  ended_at: string | null;
}
export interface Check {
  why: NotChecked | null;
  kind: string;
  label: string;
  target: string;
  status: "pass" | "fail" | "error" | "needs_person" | "tampered" | null;
  detail: string | null;
}
export interface Approval {
  id: string;
  action: string;
  payload: string;
  status: string;
  asked_at: string;
  expires_at: string;
  expired: boolean;
  /** For a schedule: what the person is asked to say yes to, one line each. */
  lines: string[] | null;
}
/** A protected file: name, hash on record, hash now. */
export type FileChange = [string, string | null, string | null];
export interface TaskDetail extends TaskRow {
  changed_files: FileChange[];
  /** The task whose limit stopped this one. */
  limit_task: string | null;
  /** What a hosted server allows. null on the person's own computer. */
  limits_allowed: { max_attempts: number; max_tokens: number; may_remove_tokens: boolean } | null;
  goal: string;
  engine: string;
  model: string | null;
  access: string;
  workspace: string | null;
  attempts: number;
  no_progress: number;
  limits: {
    max_attempts: number;
    max_no_progress: number;
    max_tokens: number | null;
    max_microusd: number | null;
    expires_at: string | null;
  };
  checks: Check[];
  protected: string[];
  proof: { passed: boolean; created_at: string } | null;
  runs: Run[];
  approvals: Approval[];
  messages: Message[];
  events: StoredEvent[];
  bot: BotRef | null;
  waiting_calls: WaitingCall[];
}
/** A question about a task, which the task never hears of. */
export interface TaskAsk {
  id: string;
  by: "person" | "agent";
  /** The title of the task whose agent asked. */
  by_task: string | null;
  question: string;
  way: "state" | "finding" | "reader" | "copy" | "notice" | null;
  status: "asked" | "running" | "answered" | "not_said" | "refused" | "failed";
  open: boolean;
  text: string;
  why: string;
  /** Words that code found in the record. */
  quotes: { step: number; kind: string; text: string }[];
  dropped: number;
  changed: string[];
  /** The two providers that need the person's yes: whose words, and who would read them. */
  pair: [string, string] | null;
  step: number | null;
  step_at: string | null;
  used_model: boolean;
  cost_microusd: number | null;
  created_at: string;
}
export interface ChatDetail {
  id: string;
  title: string;
  engine: string;
  model: string | null;
  workspace: string | null;
  messages: Message[];
  events: StoredEvent[];
  runs: Run[];
  busy: boolean;
  waiting: KeptMessages | null;
  bot: BotRef | null;
  waiting_calls: WaitingCall[];
}
/** Messages that wait because the engine's provider does not answer. */
export interface KeptMessages {
  messages: string[];
  why: "down" | "limited" | "money" | "key";
  text: string;
  since: string;
  until: string;
  next_try: string | null;
  answering: boolean;
}
export interface ScheduleRequest {
  id: string;
  action: string;
  expires_at: string;
  lines: string[];
}
export interface ScheduleEntry {
  at: string;
  kind: "run" | "skipped" | "quiet" | "missed" | "paused" | "resumed" | "edited";
  text: string;
  occurrence_id: string | null;
  proven: boolean | null;
  not_checked: string | null;
  tokens: number | null;
  judgement: "" | "awaited" | "not judged";
  unreported: number;
}
export interface ScheduleRow {
  id: string;
  title: string;
  goal: string;
  kind: "job" | "watch" | "agent";
  state: "on" | "paused" | "proposed" | "ended";
  when: string;
  tz: string;
  watch: string | null;
  only_on_change: boolean;
  next: string[];
  last: ScheduleEntry | null;
  tokens_7d: number | null;
  unreported_7d: number;
  wrong: string[];
  change: string | null;
  not_judged: number;
  awaiting: string | null;
  folder: string | null;
  requests: ScheduleRequest[];
  /** What a job runs. Variables by name: their values are not stored. */
  job: JobView | null;
}
export interface JobView {
  commands: string[];
  env: string[];
  tell: "always" | "change" | "failure";
  if_it_fails: "tell" | "agent";
  timeout_s: number;
}
export interface JobPreview extends JobView {
  scripts: { name: string; text: string; changed: boolean }[];
  /** Sent back with the yes, which counts only for what was shown. */
  seen: string;
}
export interface Preview {
  when: string;
  tz: string;
  next: string[];
}
export interface WaitingCall {
  id: string;
  connection: string;
  tool: string;
  status: "needs_sign_in" | "needs_approval";
  detail: string | null;
  /** Whether this person is one who can act. */
  yours: boolean;
  /** For the bot's account: the admins. */
  who: string[];
}
export interface BotRef {
  id: string;
  name: string;
}
export interface Bot {
  id: string;
  name: string;
  instructions: string;
  engine: string;
  model: string | null;
  enabled: boolean;
  role: "admin" | "member";
}
export interface Member {
  person: string;
  name: string;
  role: "admin" | "member";
  /** Manages the server from its command line, and is not changed here. */
  operator: boolean;
}
export type Mode = "shared" | "per_person";
export type Policy = "allow" | "ask" | "off";
export interface ConnectionTool {
  tool: string;
  description: string;
  pin: string;
  read_only: boolean;
  policy: Policy;
  /** The service changed it, and no admin has set its policy since. */
  changed: boolean;
  /** What the tool takes, as the service describes it. */
  schema: { properties?: Record<string, { type?: string; description?: string }>; required?: string[] };
  /** What a bot's file asks for, until an admin sets it here. */
  wanted: Policy | null;
}
export interface Connection {
  id: string;
  name: string;
  url: string;
  auth: "oauth" | "key" | "none";
  mode: Mode;
  enabled: boolean;
  signed_in: boolean;
  account: string | null;
  scopes: string[];
  client_id: string | null;
  issuer: string | null;
  warnings: string[];
  tools: ConnectionTool[];
  kind: "remote" | "program";
  /** A program: the command as it is now has a person's yes. */
  approved: boolean;
  /** Where a key goes: bearer, header:<Name> or address. */
  key_in: string;
  /** How it stands, in the server's words. "not_ready": it has the yes and cannot be started now. */
  state: { code: "on" | "off" | "look" | "not_ready"; word: string; why: string | null; next: string | null };
}
export interface Preset {
  name: string;
  title: string;
  url: string;
  self_register: boolean;
  scopes: string[];
  needs: string;
  note: string;
  tried: boolean;
}
export interface BotDetail {
  bot: Bot;
  you: string;
  hosted: boolean;
  members: Member[];
  connections: Connection[];
  presets: Preset[];
}
export interface Found {
  url: string;
  auth: "oauth" | "key" | "none";
  issuer: string | null;
  self_register: boolean;
  redirect_uri: string | null;
  scopes: string[];
}
/** What a change to a connection would end. */
export interface Effects {
  sign_ins: { of: string | null; account: string | null; kept: boolean }[];
  waiting_calls: number;
  tasks: number;
  chats: number;
}
/** Something one person has to do: sign in, allow, type a key, or approve one call. */
export interface Card {
  id: string;
  kind: "sign_in" | "allow" | "key" | "approve";
  bot_id: string;
  bot: string;
  connection_id: string;
  connection: string;
  mode: Mode;
  account_words: string;
  account: string | null;
  /** Sent back with a yes, which is for this account only. */
  sign_in_id: string | null;
  server: string;
  issuer: string | null;
  scopes: string[];
  tool: string | null;
  arguments: string | null;
  hidden: boolean;
  /** Code mode: the call's number, the calls made so far, then the program. */
  program: string | null;
  asked_by: string | null;
  task_id: string | null;
  chat_id: string | null;
  why: string;
  expires_at: string;
}
export interface SignIn {
  id: string;
  shared: boolean;
  url: string;
  account: string | null;
  scopes: string[];
  made_by: string;
  made_at: string;
  used_by: string[];
}
export interface CallRecord {
  id: string;
  at: string;
  connection: string;
  mode: Mode;
  actor_name: string;
  account: string | null;
  tool: string;
  arguments: string;
  status: string;
  detail: string | null;
  decided_by: string | null;
}
export interface Me {
  signed_in: boolean;
  hosted: boolean;
  name?: string;
  /** The hosted account that manages the others. */
  server_admin?: boolean;
  default_workspace?: string | null;
}
/** First tries only: whoever comes second gets what was too hard for the first. */
export interface ModelCount {
  task_class: string;
  engine: string;
  model: string | null;
  passed: number;
  failed: number;
  known_cost_microusd: number;
  unknown_cost_runs: number;
  tokens: number;
}
export interface ModelLine {
  task_class: string;
  folder: string;
  label: string;
  said: boolean;
  proven: number;
  tried: number;
  named: number;
  after_proven: number;
  after_tried: number;
  spent_on_failed: number;
  unknown: number;
  enough: boolean;
  /** In micro-dollars; null is unknown, or nothing was proven. */
  per_proven: number | null;
}
export interface ModelChoice {
  id: string;
  status: "suggested" | "yes" | "stopped";
  first: string;
  usual: string;
  task_class: string;
  folder: string;
  why: string;
  covers: string[];
  account: string[];
}
export interface ModelsShown {
  lines: ModelLine[];
  enough: number;
  choices: ModelChoice[];
  drops: string[];
  cannot_tell: string[];
  could_be_replayed: { ended: number; possible: number; left_out: Record<string, number> };
  later: { what: string; now: number; wanted: number }[];
}
export interface EngineRow {
  name: string;
  available: boolean;
  version: string | null;
  detail: string;
  resume: boolean;
  tools: boolean;
  local_only: boolean;
  counts: ModelCount[];
}
export interface Skill {
  digest: string;
  name: string;
  version: string;
  description: string;
  status: string;
  status_reason: string | null;
  approved: boolean;
  active: boolean;
  expires_at: string | null;
  origin: string | null;
  saved: boolean | null;
  passed: number | null;
  failed: number | null;
  findings: { severity: string; code: string; path: string; line: number; message: string }[];
}
export interface SkillPlace {
  id: string;
  publisher: string;
  location: string;
  mine: boolean;
}
export interface Registry {
  places: SkillPlace[];
  daily: boolean;
  proven: { id: string; title: string }[];
}
export interface SkillText {
  digest: string;
  version: string;
  compared_version: string | null;
  differences: { path: string; kind: string; cut: boolean; lines: string[] }[];
  grants: string[];
  findings: Skill["findings"];
  files: { path: string; size: number; script: boolean; text: string }[];
}
export interface SkillOffer {
  place: string;
  place_id: string;
  name: string;
  version: string;
  version_shown: string;
  description: string;
  here: boolean;
}
export interface SkillPreview {
  publisher: string;
  location: string;
  key_mark: string;
  files: Record<string, string>;
  claims: { status: string; passed_tasks: number; failed_tasks: number };
  leaks: { file: string; line: number; what: string }[];
  mark: string;
}
export interface SkillUpdate {
  name: string;
  version: string;
  digest: string;
  publisher: string;
  waiting: boolean;
}
export interface MeasurePlan {
  runs: number;
  estimate: number;
  assumed: boolean;
  limit: number;
  models: string[];
  tasks: { task: string; title: string; start: string }[];
  mark: string;
}
export interface MeasureResult {
  state: string;
  why: string;
  planned: number;
  done: number;
  all: { measure: string }[];
  models: {
    model: string;
    word: string;
    pairs: number;
    loaded: number;
    left_out: boolean;
    with_skill: { proven: number; tokens: number; seconds: number };
    without: { proven: number; tokens: number; seconds: number };
  }[];
}
export interface Calendar {
  path: string;
  wakes: { task_id: string; title: string; due_at: string; reason: string; waiting_kind: string | null }[];
}

/* Setting up a bot (web/setup_routes.py). Text in these comes from services, registries and files:
   it is shown as text and nothing else. */

export interface Variable {
  name: string;
  /** A value came with it, or is kept. The value itself never comes to the page. */
  given: boolean;
  about: string;
}
/** A service that can be added. `mark` names exactly what was shown. */
export interface Candidate {
  kind: "remote" | "program";
  name: string;
  title: string;
  url: string | null;
  key_in: string | null;
  command: string[];
  /** The whole command to look at, with what cannot be seen written out. Empty for an address. */
  line: string;
  variables: Variable[];
  asks: string[];
  proved: string | null;
  notes: string[];
  problem: string | null;
  mark: string;
}
export interface Reading {
  candidates: Candidate[];
  search: string | null;
  unread: string[];
}
export interface Hit {
  id: string;
  title: string;
  description: string;
  website: string | null;
  candidates: Candidate[];
}
export interface Search {
  hits: Hit[];
  updated_at: string | null;
  old: boolean;
  loading: boolean;
  problem: string | null;
}
export interface Other {
  id: string;
  name: string;
  found: boolean;
  candidates: Candidate[];
  unread: string[];
}
export interface Added {
  connection_id: string;
  next: "approve" | "key" | "check";
  card: string | null;
}
export interface ProgramView {
  digest: string;
  line: string;
  argv: string[];
  folder: string;
  variables: Variable[];
  /** Names whose value a person marked as no secret. */
  plain: string[];
  package: string | null;
  version: string | null;
  fixed: boolean;
  files: string[];
  approved: boolean;
  approved_by: string | null;
  approved_at: string | null;
  changed: boolean;
  ready: boolean;
  words: string;
  notes: string[];
  /** The registry's checksums of a package, covered by the yes. */
  hashes: string[];
  publisher: string | null;
  /** null: nothing to fetch. false: nothing of the package is on this computer yet. */
  fetched: boolean | null;
  /** "name version" of everything that was installed. */
  parts: string[];
}
export interface Trial {
  id: string;
  person_name: string;
  tool: string | null;
  passed: boolean;
  said: string;
  next: string | null;
  result: string | null;
  at: string;
  current: boolean;
}
export interface BotSkill {
  name: string;
  state: "on" | "waits";
  digest: string;
  here: boolean;
  version: string | null;
  description: string | null;
  origin: string;
  problem: string | null;
  everywhere: boolean;
}
export interface BotSkills {
  can_change: boolean;
  can_add: boolean;
  skills: BotSkill[];
  available: { digest: string; name: string; version: string; description: string }[];
}
export interface SkillDetail {
  digest: string;
  name: string;
  version: string;
  description: string;
  origin: string;
  text: string;
  files: { path: string; size: number; script: boolean }[];
  findings: { severity: string; path: string; line: number; message: string }[];
  grants: string[];
  words: string;
  compared_to: string | null;
  compared_version: string | null;
  differences: { path: string; kind: "added" | "removed" | "changed"; lines: string[]; cut: boolean }[];
}
export interface SavedBot {
  name: string;
  text: string;
  left_out: string[];
}
export interface OpenedBot {
  bot_id: string;
  name: string;
  left_out: string[];
  next: string[];
}

/** The most the server takes in one request. */
export const MOST_BYTES = 256 * 1024;

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, init);
  } catch {
    throw new ApiError("TheWorker did not answer. Check that it is still running.", 0);
  }
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    const said = typeof body?.detail === "string" ? body.detail : `Request failed (${response.status}).`;
    // "Id" is a word for programs. What a person can use is that the thing may be gone.
    const detail = said.replace(/(There is no such [^.]+\.) Check the id\./, "$1 It may have been removed.");
    if (response.status === 401 && path !== "/api/login") window.dispatchEvent(new Event("signed-out"));
    throw new ApiError(detail, response.status);
  }
  return (await response.json()) as T;
}

export const get = <T>(path: string) => request<T>(path, {});

export const postZip = <T>(path: string, file: Blob) =>
  request<T>(path, { method: "POST", headers: { "Content-Type": "application/zip", "X-Worker": "1" }, body: file });

export const post = <T = { ok: boolean }>(path: string, body: unknown = {}) =>
  request<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Worker": "1" },
    body: JSON.stringify(body),
  });

/** That files were put back, or that a run has no picture. */
export interface UndoSaid {
  at: string;
  kind: string;
  text: string;
}
/** What undo would change. `why` is set instead when there is nothing to do. */
export interface UndoPreview {
  why?: string;
  folder?: string;
  seen?: string;
  busy?: boolean;
  notes?: string[];
  changes?: { name: string; action: "back" | "goes" | "changes"; conflict: string | null; forced: boolean }[];
}
export interface SavedJobs {
  enabled: boolean;
  jobs: {
    key: string;
    task_id: string;
    title: string;
    state: string;
    reason: string;
    digest: string | null;
    waiting: string | null;
    runs: number;
    saved_tokens: number | null;
  }[];
}
export interface SavedCard {
  folder: string;
  digest: string | null;
  waiting: boolean;
  checks: string[];
  weak: boolean;
  does?: string;
  commands?: string[];
  env?: string[];
  inputs?: string[];
  reads?: string[];
  network?: boolean;
  pinned?: { name: string; sha256: string; text: string }[];
  reason?: string;
  findings?: string[];
  files?: Record<string, string>;
}
