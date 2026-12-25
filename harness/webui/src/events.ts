import type { StoredEvent } from "./api";

export interface Tool {
  id: string;
  name: string;
  input: string;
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
export type Item =
  | { kind: "message"; seq: number; id: string; role: "person" | "agent" | "harness"; text: string }
  | { kind: "tools"; seq: number; tools: Tool[] }
  | { kind: "kept"; seq: number; kept: Kept }
  | { kind: "notice"; seq: number; text: string; bad: boolean };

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
  const settle = (seq: number) => {
    if (streaming.trim()) items.push({ kind: "message", seq: seq - 0.5, id: `text-${String(seq)}`, role: "agent", text: streaming });
    streaming = "";
  };
  for (const { seq, type, data, run_id } of events) {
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
      items.push({ kind: "message", seq, id: text(data.id), role, text: text(data.text) });
    } else if (type === "text") {
      streaming += text(data.text);
    } else if (type === "tool_started") {
      settle(seq);
      const tool: Tool = { id: text(data.id), name: text(data.name), input: inputLine(data.input), ok: null, output: "" };
      tools.set(tool.id, tool);
      const last = items.at(-1);
      if (last?.kind === "tools") last.tools.push(tool);
      else items.push({ kind: "tools", seq, tools: [tool] });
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
      items.push({ kind: "notice", seq, text: "You withdrew what you had written.", bad: false });
    } else if (type === "started") {
      settle(seq);
      since = items.length;
    } else if (type === "finished") {
      settle(seq);
      failure = -1;
      if (data.status !== "ok" && data.status !== "cancelled" && !(run_id && kept.has(run_id))) {
        failure = items.length;
        items.push({ kind: "notice", seq, text: text(data.error) || "The run did not finish.", bad: true });
      }
    } else if (type === "note" || type === "finding") {
      const inner = (type === "note" ? data.data : data) as Record<string, unknown>;
      const findings = Array.isArray(data.findings) ? (data.findings as Finding[]) : [];
      if (type === "finding") {
        if (findings.length) items.push({ kind: "kept", seq, kept: { removed: null, findings } });
      } else if (data.kind === "cut") {
        // The finding stored during this search is shown by the cut itself.
        const last = items.findLastIndex((i) => i.kind === "kept" && i.kept.removed === null);
        if (last >= 0) items.splice(last, 1);
        items.push({ kind: "kept", seq, kept: { removed: num(inner.tokens_removed), findings } });
      } else if (data.kind === "stale") {
        items.push({ kind: "notice", seq, text: text(inner.text), bad: false });
      }
    } else if (type === "chat_error") {
      items.push({ kind: "notice", seq, text: text(data.message), bad: true });
    } else if (type === "chat_stopped") {
      settle(seq);
      items.push({ kind: "notice", seq, text: "You stopped the answer.", bad: false });
    } else if (type === "contract_set" || type === "limits_set") {
      const said = type === "contract_set" ? "You changed what done means." : "You changed the limits.";
      items.push({ kind: "notice", seq, text: said, bad: false });
    } else if (type === "connection.waiting") {
      settle(seq);
      items.push({ kind: "notice", seq, text: text(data.text), bad: false });
    } else if (type === "connection.call") {
      const status = text(data.status);
      const said = CALL_ENDED[status] ?? status;
      const why = status === "ok" ? "" : ` ${text(data.detail)}`;
      items.push({ kind: "notice", seq, text: `${text(data.tool)}: ${said}.${why}`, bad: status === "error" || status === "unknown" });
    } else if (type === "proof") {
      const verdict = text(data.verdict);
      items.push({
        kind: "notice",
        seq,
        text: verdict === "pass" ? "Checks passed." : verdict === "needs_person" ? "Checks wait for your decision." : "Checks did not pass.",
        bad: verdict === "fail" || verdict === "tampered",
      });
    }
  }
  return { items: items.filter((i) => i.kind !== "message" || !withdrawn.has(i.id)), streaming };
}
