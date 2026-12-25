import { useState, type SyntheticEvent } from "react";
import { type FileChange, type TaskDetail } from "./api";
import { count } from "./format";
import { go } from "./hooks";
import { useAction } from "./ProofPanel";

const short = (hash: string | null) => (hash ? hash.replace("sha256:", "").slice(0, 12) : "none");
const word = ([, before, now]: FileChange) => (before === null ? "added" : now === null ? "removed" : "changed");
const blank = (value: number | null) => (value === null ? "" : String(value));

/** Change or remove the limits of a task. An empty field removes a token or money limit. */
export function LimitsForm({ task, onDone }: { task: TaskDetail; onDone: () => void }) {
  const { limits, limits_allowed: allowed } = task;
  const money = limits.max_microusd === null ? null : limits.max_microusd / 1e6;
  const [attempts, setAttempts] = useState(String(limits.max_attempts));
  const [tokens, setTokens] = useState(blank(limits.max_tokens));
  const [usd, setUsd] = useState(blank(money));
  const [unchanged, setUnchanged] = useState(false);
  const { run, busy, error } = useAction(onDone);
  const submit = (e: SyntheticEvent) => {
    e.preventDefault();
    const body: Record<string, number | null> = {};
    if (Number(attempts) !== limits.max_attempts) body.max_attempts = Number(attempts);
    if (tokens !== blank(limits.max_tokens)) body.max_tokens = tokens === "" ? null : Number(tokens);
    if (usd !== blank(money)) body.max_microusd = usd === "" ? null : Math.round(Number(usd) * 1e6);
    setUnchanged(Object.keys(body).length === 0);
    if (Object.keys(body).length > 0) run(`/api/tasks/${task.id}/limits`, body);
  };
  return (
    <form className="limits-form" aria-label="Limits of this task" onSubmit={submit}>
      <div className="inline">
        <label>
          Attempts
          <input type="number" min={1} max={allowed?.max_attempts ?? 1000} required value={attempts} onChange={(e) => { setAttempts(e.target.value); }} />
        </label>
        <label>
          Token limit
          <input type="number" min={1} max={allowed?.max_tokens} placeholder="no limit" value={tokens} onChange={(e) => { setTokens(e.target.value); }} />
        </label>
        <label>
          Money limit in USD
          <input type="number" min={0.000001} step="any" placeholder="no limit" value={usd} onChange={(e) => { setUsd(e.target.value); }} />
        </label>
      </div>
      <p className="muted">
        {allowed
          ? `This server allows at most ${count(allowed.max_attempts)} attempts and ${count(allowed.max_tokens)} tokens for this task.${
              allowed.may_remove_tokens ? " A run did not say what it used, so you may empty the token limit." : ""
            }`
          : "Empty a field to remove that limit."}
      </p>
      {unchanged && <p role="status">Nothing was changed. Edit a limit first.</p>}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <button type="submit" className="secondary" disabled={busy}>
        Save limits
      </button>
    </form>
  );
}

/** Protected files that differ from the record. The person accepts exactly what is listed. */
function ChangedFiles({ task, onDone }: { task: TaskDetail; onDone: () => void }) {
  const [asked, setAsked] = useState(false);
  const { run, busy, error } = useAction(onDone);
  const files = task.changed_files;
  const many = files.length === 1 ? "this file" : `these ${files.length} files`;
  return (
    <div className="changed-files">
      <div className="scroll" role="region" aria-label="Changed protected files" tabIndex={0}>
        <table>
          <thead>
            <tr>
              <th scope="col">Protected file</th>
              <th scope="col">Change</th>
              <th scope="col">Recorded</th>
              <th scope="col">Now</th>
            </tr>
          </thead>
          <tbody>
            {files.map((f) => (
              <tr key={f[0]}>
                <td>
                  <code>{f[0]}</code>
                </td>
                <td>{word(f)}</td>
                <td>
                  <code>{short(f[1])}</code>
                </td>
                <td>
                  <code>{short(f[2])}</code>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {asked ? (
        <div className="actions start-actions">
          <span>The checks will run against {many} as they are now.</span>
          <button type="button" disabled={busy} onClick={() => { run(`/api/tasks/${task.id}/accept`, { files }); }}>
            Yes, accept
          </button>
          <button type="button" className="quiet" onClick={() => { setAsked(false); }}>
            Keep the record
          </button>
        </div>
      ) : (
        <button type="button" className="secondary" onClick={() => { setAsked(true); }}>
          Accept {many}
        </button>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

const ON_YOU = ["person", "approval", "budget"];

export const needsBox = (task: TaskDetail) =>
  (task.status === "waiting_on" && ON_YOU.includes(task.waiting_kind ?? "")) || task.changed_files.length > 0;

/** Why the task waits for the person, and the controls that get them out of it. */
export function WaitingBox({ task, onDone }: { task: TaskDetail; onDone: () => void }) {
  const { run, busy, error } = useAction(onDone);
  const [giving, setGiving] = useState(false);
  const confirms = task.checks.some((c) => c.status === "needs_person");
  const asked = task.approvals.some((a) => a.status === "asked" && !a.expired);
  const budget = task.waiting_kind === "budget";
  const above = task.limit_task && task.limit_task !== task.id ? task.limit_task : null;
  // Waking helps when something outside was put right, or to be asked for an approval again.
  const canRun = (task.waiting_kind === "approval" && !asked) || (task.waiting_on?.includes("Run now") ?? false);
  return (
    <section className="waiting" aria-label="Waiting on you">
      {task.waiting_on && !confirms && (
        <p>
          <strong>{task.waiting_on}</strong>
        </p>
      )}
      {task.changed_files.length > 0 && <ChangedFiles key={JSON.stringify(task.changed_files)} task={task} onDone={onDone} />}
      {budget &&
        (above ? (
          <p>
            <button type="button" onClick={() => { go(`/task/${above}`); }}>
              Open the task whose limit this is
            </button>
          </p>
        ) : (
          <LimitsForm task={task} onDone={onDone} />
        ))}
      <div className="actions start-actions">
        {canRun && (
          <button type="button" className="secondary" disabled={busy} onClick={() => { run(`/api/tasks/${task.id}/wake`); }}>
            Run now
          </button>
        )}
        {giving ? (
          <>
            <button type="button" className="secondary danger" disabled={busy} onClick={() => { run(`/api/tasks/${task.id}/cancel`); }}>
              Yes, give it up
            </button>
            <button type="button" className="quiet" onClick={() => { setGiving(false); }}>
              Keep it
            </button>
          </>
        ) : (
          <button type="button" className="quiet danger" onClick={() => { setGiving(true); }}>
            Give up on this task
          </button>
        )}
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
