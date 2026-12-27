/* Ask about a task without disturbing it. What a model says is a claim; only the quotes were looked up. */

import { useEffect, useState } from "react";
import { get, post, type TaskAsk } from "./api";
import { cost } from "./format";
import { message, useLoad, useSend } from "./hooks";
import { when } from "./time";
import { Problem } from "./words";

const KIND: Record<string, string> = { told: "it was told", said: "it said", did: "it did" };

const WAY: Record<string, string> = {
  state: "No answer",
  finding: "From what was found before",
  reader: "A cheap model read its record",
  copy: "A copy of the agent",
  notice: "For you to pass on",
};

/** Where it stood, how old that is, and what the answer cost. */
function facts(ask: TaskAsk): string {
  const working = ask.way === "copy" ? "Asking a copy of it…" : "Reading its record…";
  const parts = [ask.open ? working : (WAY[ask.way ?? "state"] ?? "")];
  if (ask.step !== null && ask.way !== "notice")
    parts.push(`step ${String(ask.step)}${ask.step_at ? `, ${when(ask.step_at)}` : ""}`);
  if (ask.used_model && !ask.open) {
    const small = ask.cost_microusd !== null && ask.cost_microusd > 0 && ask.cost_microusd < 100;
    parts.push(small ? "cost less than $0.0001" : `cost ${cost(ask.cost_microusd)}`);
  }
  return parts.filter(Boolean).join(" · ");
}

function Answer({ ask, onAgain }: { ask: TaskAsk; onAgain: (question: string) => void }) {
  const { send, busy, error } = useSend(() => { onAgain(ask.question); });
  const pair = ask.pair;
  return (
    <li>
      <p className="asked">{ask.question}</p>
      <p className="muted">
        {ask.by === "agent" ? `Asked by ${ask.by_task ? `the agent of “${ask.by_task}”` : "an agent"}, ` : ""}
        {when(ask.created_at)}
      </p>
      {ask.status === "not_said" && (
        <p className="unchecked">
          {ask.way === "copy" ? "The copy does not know it." : "It did not say this in its record."}
        </p>
      )}
      {ask.text && ask.used_model && (
        <p className="muted">
          {ask.way === "copy" ? "What the copy of the agent says." : "What the model that read it says."} Nobody
          checked it:
        </p>
      )}
      {ask.text && <p className="answer">{ask.text}</p>}
      {ask.quotes.length > 0 && (
        <>
          <p className="muted">Found in its record:</p>
          {ask.quotes.map((q, i) => (
            <blockquote key={i}>
              {q.text}
              <footer className="muted">
                step {q.step}, {KIND[q.kind] ?? q.kind}
              </footer>
            </blockquote>
          ))}
        </>
      )}
      {ask.dropped > 0 && <p className="muted">Quotes left out, because they are not in its record: {ask.dropped}</p>}
      {ask.changed.length > 0 && (
        <p className="unchecked">Changed since it last touched them: {ask.changed.join(", ")}</p>
      )}
      {ask.why && !pair && <p>{ask.why}</p>}
      {pair && (
        <>
          <p>
            To answer this, what this agent was told and said would go from {pair[0]} to {pair[1]}. That needs your
            yes, once for all tasks.
          </p>
          <button
            type="button"
            className="secondary"
            disabled={busy}
            onClick={() => { void send(() => post("/api/ask-pairs", { of: pair[0], to: pair[1] })); }}
          >
            Allow it and ask again
          </button>
          <Problem text={error} />
        </>
      )}
      <p className="muted">{facts(ask)}</p>
    </li>
  );
}

export function Asking({ taskId }: { taskId: string }) {
  const path = `/api/tasks/${taskId}/asks`;
  const { data, error, reload } = useLoad(`asks:${taskId}`, () => get<TaskAsk[]>(path));
  const [question, setQuestion] = useState("");
  const [wrong, setWrong] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const waits = data?.some((a) => a.open) ?? false;
  // No event is sent for a question, because the task must not notice it. So the page looks.
  useEffect(() => {
    if (!waits) return;
    const timer = window.setInterval(reload, 1000);
    return () => { window.clearInterval(timer); };
  }, [waits, reload]);
  const ask = (text: string) => {
    setSending(true);
    setWrong(null);
    post(path, { question: text })
      .then(() => {
        setQuestion("");
        reload();
      })
      .catch((e: unknown) => { setWrong(message(e)); })
      .finally(() => { setSending(false); });
  };
  return (
    <section aria-labelledby="h-ask">
      <h2 id="h-ask">Ask about this task</h2>
      <p className="muted">
        The agent is not disturbed and does not hear of it. A cheap model reads what it was told, said and did, without
        the results of its tools. To tell it something, write to it instead.
      </p>
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          if (question.trim()) ask(question);
        }}
      >
        <label>
          Your question
          <input
            value={question}
            maxLength={2000}
            placeholder="Why did you choose this?"
            onChange={(e) => { setQuestion(e.target.value); }}
          />
        </label>
        <button type="submit" className="secondary" disabled={sending || !question.trim()}>
          Ask
        </button>
      </form>
      <Problem text={wrong ?? error} />
      <p className="sr-only" role="status">
        {waits ? "Reading its record" : ""}
      </p>
      {data && data.length > 0 && (
        <ul className="asks" aria-label="Earlier questions">
          {data.map((a) => (
            <Answer key={a.id} ask={a} onAgain={ask} />
          ))}
        </ul>
      )}
    </section>
  );
}
