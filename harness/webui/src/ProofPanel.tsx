import { useState } from "react";
import { post, type Approval, type Check, type TaskDetail } from "./api";
import { Asking } from "./Asking";
import { Undo } from "./Undo";
import { cost, count, next, state, tokens } from "./format";
import { toInput, when } from "./time";
import { LimitsForm } from "./WaysOut";

const RESULT: Record<NonNullable<Check["status"]>, string> = {
  pass: "Passed",
  fail: "Failed",
  error: "Could not run",
  needs_person: "Waits for you",
  tampered: "Protected file changed",
};

export function useAction(done: () => void) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const run = (path: string, body: unknown = {}) => {
    setBusy(true);
    setError(null);
    post(path, body)
      .then(done)
      .catch((e: unknown) => {
        setError(e instanceof Error ? e.message : "That did not work. Try again.");
      })
      .finally(() => {
        setBusy(false);
      });
  };
  return { run, busy, error };
}

/** The exact bytes being approved, indented for reading. Nothing is left out or summarised. */
function exact(payload: string): string {
  try {
    return JSON.stringify(JSON.parse(payload), null, 2);
  } catch {
    return payload;
  }
}

export const scheduleAsks = (action: string) =>
  action === "schedule" ? "An agent asks to start a schedule" : "An agent asks to change a schedule";

/** An action by the name a person reads. An agent's own names stay as they are: they are what runs. */
const ACTION: Record<string, string> = {
  full_access: "full access to your computer",
  run_command: "a command that cannot be undone",
};

/** The one line in the conversation and the title of the sheet: what is asked, or what became of it. */
export function approvalWords(a: Approval): string {
  const what = a.lines ? scheduleAsks(a.action) : (ACTION[a.action] ?? a.action);
  if (a.status === "expired" || (a.status === "asked" && a.expired)) return `${what}: the request expired`;
  // "used" is an approval that was then acted on.
  if (a.status === "approved" || a.status === "used") return `You approved: ${what}`;
  if (a.status === "denied") return `You denied: ${what}`;
  return a.lines ? what : `Approve ${what}?`;
}

/** The goal, the times, the engine, the access, the checks and what a run used, before the yes. */
export function Proposal({ lines }: { lines: string[] }) {
  return (
    <pre tabIndex={0} aria-label="What you are asked to allow">
      {lines.join("\n")}
    </pre>
  );
}

/** What an approval does not say by itself: who asks. */
export interface Asker {
  who: string;
  task: string;
}

export function ApprovalCard({ approval, from, onDone }: { approval: Approval; from: Asker; onDone: () => void }) {
  const { run, busy, error } = useAction(onDone);
  const open = approval.status === "asked" && !approval.expired;
  return (
    <div className="approval">
      <p className="big">{approvalWords(approval)}</p>
      <dl className="facts">
        <dt>Asked by</dt>
        <dd>{from.who}</dd>
        <dt>For the task</dt>
        <dd>{from.task}</dd>
        <dt>Account</dt>
        <dd>
          {approval.action === "full_access" || approval.action === "run_command"
            ? "Your user on this computer"
            : "No service account is named"}
        </dd>
        <dt>{open ? "Open until" : "Was open until"}</dt>
        <dd>{when(approval.expires_at)}</dd>
        {!open && (
          <>
            <dt>Your answer</dt>
            <dd>{approval.expired ? "expired" : approval.status === "used" ? "approved" : approval.status}</dd>
          </>
        )}
      </dl>
      {approval.lines ? (
        <>
          <Proposal lines={approval.lines} />
          <details>
            <summary>The exact request</summary>
            <pre tabIndex={0} aria-label={`Exact payload of ${approval.action}`}>
              {exact(approval.payload)}
            </pre>
          </details>
        </>
      ) : (
        <pre tabIndex={0} aria-label={`Exact payload of ${approval.action}`}>
          {exact(approval.payload)}
        </pre>
      )}
      {open && (
        <div className="actions">
          <button type="button" disabled={busy} onClick={() => { run(`/api/approvals/${approval.id}`, { yes: true }); }}>
            Approve exactly this
          </button>
          <button type="button" className="secondary" disabled={busy} onClick={() => { run(`/api/approvals/${approval.id}`, { yes: false }); }}>
            Deny
          </button>
        </div>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

/** Shown where an engine or its access is chosen, on a person's own computer. */
export function RunsAsYou() {
  return (
    <p className="muted runs-as-you">
      Claude Code, Codex with write access and command engines run as your computer user. They can do what you can,
      even run <code>worker approve</code>, and TheWorker cannot stop that.
    </p>
  );
}

/** What a check reported. A warning about files that can steer a check is not shown as output. */
function CheckReport({ check }: { check: Check }) {
  if (!check.detail || check.detail === check.target) return null;
  if (check.why === "left_over") return <p className="unchecked">{check.detail}</p>;
  if (check.kind === "steering") return <p className="steer">{check.detail}</p>;
  return (
    <pre className="report" tabIndex={0} aria-label={`What the check reported: ${check.label}`}>
      {check.detail}
    </pre>
  );
}

function NextWake({ task, onDone }: { task: TaskDetail; onDone: () => void }) {
  const { run, busy, error } = useAction(onDone);
  const [editing, setEditing] = useState(false);
  const [at, setAt] = useState("");
  const time = next(task);
  const closed = ["done", "failed", "cancelled", "expired"].includes(task.status);
  return (
    <section aria-labelledby="h-next">
      <h2 id="h-next">{closed ? "Outcome" : "Next run"}</h2>
      <p className="big" data-testid="next-wake">
        {time ? <mark>{time}</mark> : state(task)}
      </p>
      {task.wake && task.wake.reason !== task.checks[0]?.target && <p className="muted">{task.wake.reason}</p>}
      {task.wake?.rule && <p className="muted">Repeats in {task.wake.tz}.</p>}
      {task.wake && !editing && (
        <div className="actions">
          <button
            type="button"
            className="secondary"
            onClick={() => {
              setAt(toInput(task.wake?.due_at ?? new Date().toISOString()));
              setEditing(true);
            }}
          >
            Change time
          </button>
          <button type="button" className="secondary" disabled={busy} onClick={() => { run(`/api/tasks/${task.id}/wake`); }}>
            Run now
          </button>
        </div>
      )}
      {editing && (
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            run(`/api/tasks/${task.id}/schedule`, { at: new Date(at).toISOString() });
            setEditing(false);
          }}
        >
          <label>
            Next run at
            <input type="datetime-local" value={at} onChange={(e) => { setAt(e.target.value); }} required />
          </label>
          <div className="actions">
            <button type="submit" disabled={busy}>
              Save time
            </button>
            <button type="button" className="quiet" onClick={() => { setEditing(false); }}>
              Keep the old time
            </button>
          </div>
        </form>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}

export function ProofPanel({ task, hosted, onDone }: { task: TaskDetail; hosted: boolean; onDone: () => void }) {
  const { run, busy, error } = useAction(onDone);
  const closed = ["done", "failed", "cancelled", "expired"].includes(task.status);
  const { limits } = task;
  const [confirming, setConfirming] = useState(false);
  const [changing, setChanging] = useState(false);
  return (
    <div className="proof-panel">
      <NextWake task={task} onDone={onDone} />

      <Asking taskId={task.id} />

      {!hosted && <Undo id={task.id} version={task.updated_at} onDone={onDone} />}

      <section aria-labelledby="h-proof">
        <h2 id="h-proof">Proof</h2>
        {task.not_checked && <p className="unchecked">{task.not_checked}</p>}
        <p className="muted">
          {!task.proof
            ? "Not checked yet. The checks run after each attempt."
            : task.not_checked
              ? `The checks ran ${when(task.proof.created_at)}.`
              : `${task.proof.passed ? "Passed" : "Not passed"}, checked ${when(task.proof.created_at)}.`}
        </p>
        <ul className="checks">
          {task.checks.map((c, i) => {
            // Green is for done and proven only, so no check of an unchecked result gets it.
            const unchecked = c.status !== "needs_person" && (c.why !== null || (c.status === "pass" && task.not_checked !== null));
            return (
            <li key={i} data-status={unchecked ? "unchecked" : (c.status ?? "none")}>
              <div className="check-head">
                <span title={c.kind === "receipt" ? "Exact name: signed receipt" : undefined}>
                  {c.kind === "receipt" ? "The other system signed for it" : c.label}
                </span>
                <span className="result">{unchecked ? "Not checked" : c.status ? RESULT[c.status] : "Not run"}</span>
              </div>
              {c.target && <code>{c.target}</code>}
              {c.detail !== task.not_checked && <CheckReport check={c} />}
            </li>
            );
          })}
        </ul>
        {task.protected.length > 0 && (
          <p className="muted">
            Protected: <code>{task.protected.join(", ")}</code>
          </p>
        )}
      </section>

      <section aria-labelledby="h-limits">
        <h2 id="h-limits">Limits</h2>
        <dl>
          <dt>Attempts</dt>
          <dd>
            {task.attempts} of {limits.max_attempts}
          </dd>
          <dt>Runs without progress</dt>
          <dd>
            {task.no_progress} of {limits.max_no_progress}
          </dd>
          <dt>Tokens</dt>
          <dd>{limits.max_tokens === null ? "no limit" : count(limits.max_tokens)}</dd>
          <dt>Money</dt>
          <dd>{limits.max_microusd === null ? "no limit" : cost(limits.max_microusd)}</dd>
          <dt>Expires</dt>
          <dd>{limits.expires_at ? when(limits.expires_at) : "never"}</dd>
          <dt>May</dt>
          <dd>{task.access === "read_only" ? "read files" : task.access === "workspace_write" ? "change files" : "do anything, once approved"}</dd>
        </dl>
        {!hosted && <RunsAsYou />}
        {!closed &&
          (changing ? (
            <>
              <LimitsForm task={task} onDone={() => { setChanging(false); onDone(); }} />
              <button type="button" className="quiet" onClick={() => { setChanging(false); }}>
                Keep the limits
              </button>
            </>
          ) : (
            <button type="button" className="secondary" onClick={() => { setChanging(true); }}>
              Change limits
            </button>
          ))}
      </section>

      <section aria-labelledby="h-runs">
        <h2 id="h-runs">Runs</h2>
        {task.runs.length === 0 && <p className="muted">No run yet.</p>}
        <ul className="runs">
          {task.runs.map((r) => (
            <li key={r.id}>
              <p>
                <strong>{r.engine}</strong> {r.model ?? "model unknown"}
                <span className="muted"> {r.status}</span>
              </p>
              <p className="muted">
                {when(r.started_at)}
                {r.engine_version ? `, version ${r.engine_version}` : ""}
                {r.exit_code !== null ? `, exit ${r.exit_code}` : ""}
              </p>
              <p className="muted">Tokens: {tokens(r)}</p>
              <p className="muted">Cost: {cost(r.cost_microusd)}</p>
            </li>
          ))}
        </ul>
      </section>

      {!closed && (
        <section>
          {!confirming ? (
            <button type="button" className="quiet danger" onClick={() => { setConfirming(true); }}>
              Cancel task
            </button>
          ) : (
            <div className="actions">
              <button type="button" className="secondary danger" disabled={busy} onClick={() => { run(`/api/tasks/${task.id}/cancel`); }}>
                Yes, cancel this task
              </button>
              <button type="button" className="quiet" onClick={() => { setConfirming(false); }}>
                Keep it
              </button>
            </div>
          )}
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
        </section>
      )}
    </div>
  );
}
