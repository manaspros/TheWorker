import { when } from "./time";
import type { StoredEvent } from "./api";

export interface Tool {
  id: string;
  name: string;
  input: string;
  /** What the engine sent, as stored. */
  args: Record<string, unknown>;
  ok: boolean | null;
  output: string;
}
export interface Finding {
  question: string;
  answer: string;
  status: string;
  looks: number;
  quotes: { path: string; start: number; quote: string }[];
}
export interface Kept {
  /** Tokens taken out of the conversation, when a search was cut. Null when it never entered. */
  removed: number | null;
  findings: Finding[];
}
export type Item = { seq: number; at: string } & (
  | { kind: "message"; id: string; role: "person" | "agent" | "harness"; text: string }
  | { kind: "tools"; tools: Tool[] }
  | { kind: "kept"; kept: Kept }
  /** A request for a yes. What it says now comes from the request itself. */
  | { kind: "approval"; approval: string }
  | {
      kind: "notice";
      text: string;
      bad: boolean;
      /** The card that this wait is for, while it is open. */
      card?: string;
      /** A check result: the newest one opens the proof. */
      proof?: true;
    }
  /** Where the log does not show, or says otherwise than, what a run's closing text says was done. */
  | { kind: "report"; claims: Said[]; touched: string[] }
);

export interface Said {
  said: string;
  verdict: "contradicted" | "not_shown";
  why: string;
  step: string;
}

const text = (v: unknown) => (typeof v === "string" ? v : "");
const num = (v: unknown) => (typeof v === "number" ? v : null);

function inputLine(input: unknown): string {
  if (typeof input !== "object" || input === null) return "";
  return Object.values(input as Record<string, unknown>)
    .map((v) => (typeof v === "string" ? v : JSON.stringify(v)))
    .join(" ")
    .slice(0, 120);
}

const CALL_ENDED: Record<string, string> = {
  ok: "the call was made",
  error: "the call failed",
  unknown: "sent, but nobody knows whether it was done. It is not sent again",
  cancelled: "the call was not made",
};

/** What happened, in order, from the stored events of one chat or task. */
export function timeline(events: StoredEvent[]): { items: Item[]; streaming: string } {
  const items: Item[] = [];
  let streaming = "";
  let since = 0;
  const tools = new Map<string, Tool>();
  // Runs that try to answer messages that were kept: what the provider says is shown once, as why.
  const kept = new Set<string>();
  const withdrawn = new Set<string>();
  let failure = -1;
  // Streamed text that no stored message has replaced yet keeps its place in the order.
  const settle = (seq: number, at: string) => {
    if (streaming.trim()) items.push({ kind: "message", at, seq: seq - 0.5, id: `text-${String(seq)}`, role: "agent", text: streaming });
    streaming = "";
  };
  for (const { seq, at, type, data, run_id } of events) {
    if (type === "message") {
      const role = data.role === "person" || data.role === "agent" ? data.role : "harness";
      if (role === "agent") {
        streaming = "";
        const said = text(data.text);
        for (let i = items.length - 1; i >= since; i--) {
          const item = items[i];
          if (item?.kind === "message" && item.id.startsWith("text-") && said.includes(item.text.trim()))
            items.splice(i, 1);
        }
      }
      items.push({ kind: "message", seq, at, id: text(data.id), role, text: text(data.text) });
    } else if (type === "text") {
      streaming += text(data.text);
    } else if (type === "tool_started") {
      settle(seq, at);
      const args = typeof data.input === "object" && data.input !== null ? (data.input as Record<string, unknown>) : {};
      const tool: Tool = { id: text(data.id), name: text(data.name), input: inputLine(data.input), args, ok: null, output: "" };
      tools.set(tool.id, tool);
      const last = items.at(-1);
      if (last?.kind === "tools") last.tools.push(tool);
      else items.push({ kind: "tools", seq, at, tools: [tool] });
    } else if (type === "tool_finished") {
      const tool = tools.get(text(data.id));
      if (tool) {
        tool.ok = data.ok === true;
        tool.output = text(data.output);
      }
    } else if (type === "run.started") {
      if (Array.isArray(data.answers) && run_id) kept.add(run_id);
    } else if (type === "chat.waits") {
      if (failure >= 0) items.splice(failure, 1);
      failure = -1;
    } else if (type === "chat.withdrawn") {
      streaming = "";
      for (const id of Array.isArray(data.messages) ? data.messages : []) withdrawn.add(text(id));
      items.push({ kind: "notice", seq, at, text: "You withdrew what you had written.", bad: false });
    } else if (type === "started") {
      settle(seq, at);
      since = items.length;
    } else if (type === "finished") {
      settle(seq, at);
      failure = -1;
      if (data.status !== "ok" && data.status !== "cancelled" && !(run_id && kept.has(run_id))) {
        failure = items.length;
        const why = text(data.error) || "The run did not finish.";
        // A time that has passed is not the next one.
        const next = text(data.retry_at);
        const then = Date.parse(next) > Date.now() ? ` It can be tried again ${when(next)}.` : "";
        items.push({ kind: "notice", seq, at, text: why + then, bad: true });
      }
    } else if (type === "note" || type === "finding") {
      const inner = (type === "note" ? data.data : data) as Record<string, unknown>;
      const findings = Array.isArray(data.findings) ? (data.findings as Finding[]) : [];
      if (type === "finding") {
        if (findings.length) items.push({ kind: "kept", seq, at, kept: { removed: null, findings } });
      } else if (data.kind === "cut") {
        // The finding stored during this search is shown by the cut itself.
        const last = items.findLastIndex((i) => i.kind === "kept" && i.kept.removed === null);
        if (last >= 0) items.splice(last, 1);
        items.push({ kind: "kept", seq, at, kept: { removed: num(inner.tokens_removed), findings } });
      } else if (data.kind === "stale") {
        items.push({ kind: "notice", seq, at, text: text(inner.text), bad: false });
      } else if (data.kind === "features_not_switched_off") {
        const said = "Your Codex apps, plugins and hooks could not be switched off for this run.";
        items.push({ kind: "notice", seq, at, text: said, bad: false });
      }
    } else if (type === "chat_error") {
      items.push({ kind: "notice", seq, at, text: text(data.message), bad: true });
    } else if (type === "chat_stopped") {
      settle(seq, at);
      items.push({ kind: "notice", seq, at, text: "You stopped the answer.", bad: false });
    } else if (type === "contract_set" || type === "limits_set") {
      const said = type === "contract_set" ? "You changed what done means." : "You changed the limits.";
      items.push({ kind: "notice", seq, at, text: said, bad: false });
    } else if (type === "connection.waiting") {
      settle(seq, at);
      items.push({ kind: "notice", seq, at, text: text(data.text), bad: false, card: text(data.card) });
    } else if (type === "approval.asked") {
      settle(seq, at);
      items.push({ kind: "approval", seq, at, approval: text(data.id) });
    } else if (type === "connection.call") {
      const status = text(data.status);
      const said = CALL_ENDED[status] ?? status;
      const why = status === "ok" ? "" : ` ${text(data.detail)}`;
      items.push({ kind: "notice", seq, at, text: `${text(data.tool)}: ${said}.${why}`, bad: status === "error" || status === "unknown" });
    } else if (type === "claims") {
      // Quiet when everything that was said is shown.
      const claims = (Array.isArray(data.claims) ? (data.claims as (Said | { verdict: "shown" })[]) : []).filter(
        (c): c is Said => c.verdict !== "shown",
      );
      const touched = Array.isArray(data.touched) ? data.touched.map(text) : [];
      if (claims.length || touched.length) items.push({ kind: "report", seq, at, claims, touched });
    } else if (type === "proof") {
      const verdict = text(data.verdict);
      items.push({
        kind: "notice",
        seq,
        at,
        proof: true,
        text: verdict === "pass" ? "Checks passed." : verdict === "needs_person" ? "Checks wait for your decision." : "Checks did not pass.",
        bad: verdict === "fail" || verdict === "tampered",
      });
    }
  }
  return { items: items.filter((i) => i.kind !== "message" || !withdrawn.has(i.id)), streaming };
}
