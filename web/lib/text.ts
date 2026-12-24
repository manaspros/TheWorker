// Turns what the services send (codes and typed data) into words. No code reaches the screen.

import type { Dict } from "./i18n/en.ts";
import { gapBetweenJobs } from "./fixes.ts";
import type { Check, Declaration, DocKind, FilingPayload, FieldName, FieldValue, Move, ServicePeriod, TimelineEntry } from "./types.ts";

export type Lang = "hi" | "en";

const LOCALE = { hi: "hi-IN", en: "en-IN" } as const;

const dateFormat = (lang: Lang, options: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat(LOCALE[lang], { timeZone: "Asia/Kolkata", ...options });

function format(lang: Lang, value: string, options: Intl.DateTimeFormatOptions): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "" : dateFormat(lang, options).format(date);
}

export const day = (lang: Lang, value: string) =>
  format(lang, value, { day: "numeric", month: "long", year: "numeric" });
export const shortDay = (lang: Lang, value: string) => format(lang, value, { day: "numeric", month: "short" });
export const clockTime = (lang: Lang, value: string) => format(lang, value, { hour: "numeric", minute: "2-digit" });
export const when = (lang: Lang, value: string) =>
  format(lang, value, { day: "numeric", month: "long", hour: "numeric", minute: "2-digit" });

export const rupees = (value: number) => `₹${new Intl.NumberFormat("en-IN").format(value)}`;

/** "EMP-NEEM" is a code; "Neem" is what a person can recognise. */
export function employer(code: string): string {
  const name = code.replace(/^EMP-/, "");
  return name.length > 1 ? name[0] + name.slice(1).toLowerCase() : name;
}

const MONEY: FieldName[] = ["claim_amount", "passbook_balance"];

/** Exam codes look like "TGT-HINDI"; they are printed on the person's own form. */
export function fieldValue(t: Dict, lang: Lang, field: FieldName, value: FieldValue): string {
  if (typeof value === "boolean") return value ? t.common.yes : t.common.no;
  if (typeof value === "number") return MONEY.includes(field) ? rupees(value) : String(value);
  if (typeof value === "string") return value;
  return value.map((p: ServicePeriod) => `${employer(p.employer_code)}: ${day(lang, p.start)} – ${day(lang, p.end)}`).join("\n");
}

export function checkText(t: Dict, lang: Lang, check: Check): string {
  const c = t.check;
  const f = (name: FieldName) => t.field[name] ?? "";
  const tail = (text: string) => {
    if ("waived_by" in check && check.waived_by) return `${text}, ${c.unless(t.statement[check.waived_by])}`;
    if ("when_true" in check && check.when_true) return `${text}, ${c.when(f(check.when_true))}`;
    return text;
  };
  switch (check.op) {
    case "MAX_GAP_DAYS":
      return tail(c.MAX_GAP_DAYS(check.max_days));
    case "NO_OVERLAP":
      return c.NO_OVERLAP;
    case "NAMES_MATCH":
      return tail(c.NAMES_MATCH(f(check.field), f(check.other)));
    case "FIELD_PRESENT":
      return c.FIELD_PRESENT(f(check.field));
    case "AT_MOST_FIELD":
      return c.AT_MOST_FIELD(f(check.field), f(check.other));
    case "DOC_ATTACHED":
      return tail(c.DOC_ATTACHED(t.doc[check.doc]));
    case "DOC_MAX_AGE_DAYS":
      return tail(c.DOC_MAX_AGE_DAYS(t.doc[check.doc], check.max_days));
    case "DOC_ISSUED_ON_OR_AFTER":
      return tail(c.DOC_ISSUED_ON_OR_AFTER(t.doc[check.doc], day(lang, check.on_or_after)));
    default:
      return c.unknown;
  }
}

export function moveText(t: Dict, move: Move): string {
  switch (move.move) {
    case "TAKE_FIELD_FROM_DOC":
      return t.move.TAKE_FIELD_FROM_DOC(t.field[move.field], t.doc[move.doc]);
    case "ATTACH_DOC":
      return t.move.ATTACH_DOC(t.doc[move.doc]);
    case "ADD_DECLARATION":
      return t.move.ADD_DECLARATION(t.statement[move.declaration]);
    case "ASK_USER":
      return t.move.ASK_USER(t.field[move.field]);
    default:
      return t.check.unknown;
  }
}

export function eventText(t: Dict, code: string): string {
  const value = (t.event as Record<string, unknown>)[code];
  return typeof value === "string" ? value : t.event.other;
}

export interface Told {
  text: string;
  detail: string[];
  letter?: { text: string; lang: string };
}

/** The words a person confirms: about their own dates, so an untrue one is easy to spot. */
export function statementText(t: Dict, lang: Lang, declaration: Declaration, payload?: FilingPayload | null): string {
  if (declaration === "NAME_VARIANT_SAME_PERSON") return t.onlyIf.name;
  const periods = payload?.fields.service_periods;
  const gap = Array.isArray(periods) ? gapBetweenJobs(periods) : null;
  return gap ? t.onlyIf.gap(day(lang, gap.left), day(lang, gap.joined)) : t.onlyIf.gapNoDates;
}

const list = <T,>(value: unknown): T[] => (Array.isArray(value) ? (value as T[]) : []);

/** One timeline entry: its sentence, and what its typed data adds. */
export function eventStory(t: Dict, lang: Lang, entry: TimelineEntry): Told {
  const data = entry.data ?? {};
  const told: Told = { text: eventText(t, entry.code), detail: [] };
  // A yes about a learned check is not a yes to send anything, so it must not read like one.
  if (String(data.action ?? "").endsWith("_SKILL")) {
    if (entry.code === "APPROVAL_ASKED") told.text = t.event.skillAsked;
    if (entry.code === "APPROVED") told.text = t.event.skillApproved;
    if (entry.code === "DENIED") told.text = t.event.skillDenied;
  }
  if (entry.code === "SKILL_RAN" && data.result === "FAIL") told.text = t.event.skillFail;
  if (entry.code === "SKILL_RAN" && data.result === "PASS") told.text = t.event.skillPass;
  if (entry.code === "CHECK_DRAFTED" || entry.code === "RULE_CHANGED") {
    told.detail = list<Check>(data.checks).map((check) => checkText(t, lang, check));
  }
  if (entry.code === "FIX_APPLIED" && data.move) told.detail = [moveText(t, data.move as Move)];
  if (entry.code === "NOTHING_TO_DO") {
    told.detail = list<{ code: string; field?: FieldName; check: Check }>(data.reasons).map((why) =>
      why.code === "DOES_NOT_APPLY" && why.field
        ? t.event.DOES_NOT_APPLY(t.field[why.field])
        : t.event.ALREADY_MET(checkText(t, lang, why.check)),
    );
  }
  if (entry.code === "PAPER_USED" && typeof data.doc === "string") told.detail = [t.doc[data.doc as DocKind] ?? ""].filter(Boolean);
  if (entry.code === "DEADLINE_CALL") {
    told.text = t.event.deadlineCall[String(data.result)] ?? t.event.deadlineCall.UNKNOWN!;
    if (typeof data.respond_by === "string") told.detail = [t.event.answerBy(day(lang, data.respond_by))];
  }
  if (entry.code === "REFUSED" && typeof data.letter_text === "string") {
    told.letter = { text: data.letter_text, lang: String(data.letter_lang ?? "hi-IN").slice(0, 2) };
  }
  return told;
}

const isCode = (text: string) => /^[A-Z0-9_]+(:|$)/.test(text);

/** The office's reasons read "SERVICE_GAP: days=90, first=EMP-A, ..." on the wire. */
export function reasonText(t: Dict, lang: Lang, reason: string): string | null {
  const [, rule, rest] = /^([A-Z_]+):\s*(.*)$/.exec(reason) ?? [];
  if (!rule) return isCode(reason) ? null : reason;
  const say = (t.desk.finding as Record<string, (f: Record<string, string>) => string>)[rule];
  if (!say) return null;
  const facts: Record<string, string> = {};
  for (const [, key, value] of rest!.matchAll(/(\w+)=(.*?)(?=, \w+=|$)/g)) facts[key!] = value!;
  for (const key of ["ended", "began", "cutoff"]) if (facts[key]) facts[key] = day(lang, facts[key]);
  if (facts.doc) facts.doc = (t.doc as Record<string, string>)[facts.doc] ?? "";
  if (facts.field) facts.field = (t.field as Record<string, string>)[facts.field] ?? "";
  return say(facts);
}

/** A service's error code as a sentence; anything unknown becomes "that did not work". */
export function errorText(t: Dict, code: string): string {
  if (/AADHAAR|OTP|PII|SENSITIVE/.test(code)) return t.errors.SENSITIVE;
  return (t.errors as Record<string, string>)[code] ?? t.common.failed;
}

export function rejectionText(t: Dict, code: string): string {
  const why = t.lab.why;
  if (/SIGNATURE|KEY$|WRONG_KEY/.test(code) && !/DUPLICATE/.test(code)) return why.SIGNATURE;
  if (/EXPIRED/.test(code)) return why.EXPIRED;
  if (/TOO_/.test(code)) return why.TOO_BIG;
  if (/PII|PERSONAL|SENSITIVE/.test(code)) return why.PERSONAL;
  if (/SCHEMA|JSON|EXACT|NUMBER|DUPLICATE/.test(code)) return why.SCHEMA;
  return why.other;
}
