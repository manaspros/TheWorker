// What a person can do about one warning: show a paper, take a value from a paper already
// given, or, last and only if it is true, state something.

import type { Declaration, DocKind, FieldName, Move, ServicePeriod, Warning } from "./types.ts";

/** The paper that a value is read from. */
const HOME: Record<FieldName, DocKind> = {
  member_name: "PASSBOOK",
  passbook_balance: "PASSBOOK",
  claim_amount: "PASSBOOK",
  service_periods: "SERVICE_LETTER",
  account_holder_name: "BANK_PROOF",
  candidate_name: "MARKSHEET",
  marksheet_name: "MARKSHEET",
  exam_code: "MARKSHEET",
  fee_concession: "MARKSHEET",
};

export function settlingPaper({ check, moves }: Warning): DocKind | null {
  const named = moves.find((m) => m.move === "TAKE_FIELD_FROM_DOC" || m.move === "ATTACH_DOC");
  if (named) return named.doc;
  switch (check.op) {
    case "MAX_GAP_DAYS":
    case "NO_OVERLAP":
      return "SERVICE_LETTER";
    case "NAMES_MATCH":
      return HOME[check.other];
    case "DOC_ATTACHED":
    case "DOC_MAX_AGE_DAYS":
    case "DOC_ISSUED_ON_OR_AFTER":
      return check.doc;
    case "FIELD_PRESENT":
    case "AT_MOST_FIELD":
      return HOME[check.field];
    default:
      return null;
  }
}

const needsDoc = (move: Move) => ("needs_doc" in move ? move.needs_doc : undefined);

export function fixesFor(warning: Warning) {
  const takes = warning.moves.filter((m) => (m.move === "TAKE_FIELD_FROM_DOC" || m.move === "ATTACH_DOC") && !needsDoc(m));
  const wanted = warning.moves.map(needsDoc).find(Boolean) ?? settlingPaper(warning);
  return {
    // Not asked for again once the person has given it and it can be used.
    paper: takes.some((m) => "doc" in m && m.doc === wanted) ? null : wanted,
    takes,
    statements: warning.moves.flatMap((m): Declaration[] => (m.move === "ADD_DECLARATION" ? [m.declaration] : [])),
  };
}

/** The move as the agent accepts it: it refuses any extra key. */
export function plainMove(move: Move): Move {
  const keys = ["move", "field", "doc", "declaration"];
  return Object.fromEntries(Object.entries(move).filter(([key]) => keys.includes(key))) as Move;
}

/** The longest break between two jobs: the last day of one and the first day of the next. */
export function gapBetweenJobs(periods: ServicePeriod[]): { left: string; joined: string } | null {
  const inOrder = [...periods].sort((a, b) => a.start.localeCompare(b.start));
  let worst: { left: string; joined: string; days: number } | null = null;
  for (let i = 1; i < inOrder.length; i++) {
    const left = inOrder[i - 1]!.end;
    const joined = inOrder[i]!.start;
    const days = (Date.parse(joined) - Date.parse(left)) / 86_400_000;
    if (days > 1 && days > (worst?.days ?? 0)) worst = { left, joined, days };
  }
  return worst && { left: worst.left, joined: worst.joined };
}
