/* Changing what a job runs. The commands and the text of their scripts are shown before the yes,
   and the yes counts only for what was shown. */

import { useState, type SyntheticEvent } from "react";
import { post, type JobPreview, type ScheduleRow } from "./api";
import { message } from "./hooks";
import { envNames, envProblem, JobChoices, TELL, IF_IT_FAILS } from "./TaskForm";

const CHANGED_SINCE = "It changed since you looked. Look again.";

export function JobChange({ row, onDone }: { row: ScheduleRow & { job: NonNullable<ScheduleRow["job"]> }; onDone: () => void }) {
  const was = row.job;
  const [commands, setCommands] = useState(was.commands.join("\n"));
  const [env, setEnv] = useState(was.env.join(", "));
  const [tell, setTell] = useState(was.tell);
  const [onFail, setOnFail] = useState(was.if_it_fails);
  const [timeout, setTimeout] = useState(String(was.timeout_s));
  const [shown, setShown] = useState<{ changes: Record<string, unknown>; preview: JobPreview } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const path = `/api/schedules/${row.id}/job`;
  /** Anything typed after looking means that what was looked at is no longer what is asked. */
  const edited = <T,>(set: (value: T) => void) => {
    return (value: T) => {
      set(value);
      setShown(null);
    };
  };
  const work = (task: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    task()
      .catch((e: unknown) => {
        const said = message(e);
        setShown(null);
        setError(said.includes("Look again") ? CHANGED_SINCE : said);
      })
      .finally(() => {
        setBusy(false);
      });
  };
  const look = (event: SyntheticEvent) => {
    event.preventDefault();
    const problem = envProblem(env);
    if (problem) {
      setError(problem);
      return;
    }
    // Only what was changed is sent. What is not given stays.
    const lines = commands.split("\n").map((c) => c.trim()).filter(Boolean);
    const changes = {
      ...(lines.join("\n") === was.commands.join("\n") ? {} : { run: lines }),
      ...(envNames(env).join() === was.env.join() ? {} : { env: envNames(env) }),
      ...(tell === was.tell ? {} : { tell }),
      ...(onFail === was.if_it_fails ? {} : { if_it_fails: onFail }),
      ...(Number(timeout) === was.timeout_s ? {} : { timeout_s: Number(timeout) }),
    };
    work(async () => {
      setShown({ changes, preview: await post<JobPreview>(`${path}/preview`, changes) });
    });
  };
  const preview = shown?.preview;
  return (
    <section className="job-change" aria-label={`What ${row.title} runs`}>
      <h3>What it runs</h3>
      <form className="task-form" aria-label={`Change what ${row.title} runs`} onSubmit={look}>
        <label>
          Commands, one on each line
          <textarea className="mono" rows={3} required value={commands} onChange={(e) => { edited(setCommands)(e.target.value); }} />
        </label>
        <label>
          Variables it may see, names only (optional)
          <input className="mono" value={env} onChange={(e) => { edited(setEnv)(e.target.value); }} />
        </label>
        <JobChoices tell={tell} onTell={edited(setTell)} onFail={onFail} onOnFail={edited(setOnFail)} />
        <label>
          Stop a command after this many seconds
          <input type="number" min={1} max={3600} required value={timeout} onChange={(e) => { edited(setTimeout)(e.target.value); }} />
        </label>
        <button type="submit" className="secondary" disabled={busy}>
          Show what would run
        </button>
      </form>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {shown && preview && (
        <section className="request" aria-label="What would run">
          <p>
            <strong>This would run each time</strong>
          </p>
          <pre tabIndex={0} aria-label="Commands that would run">
            {preview.commands.join("\n")}
          </pre>
          <dl className="facts">
            <dt>Variables</dt>
            <dd>{preview.env.join(", ") || "None"}</dd>
            <dt>Tells you</dt>
            <dd>{TELL[preview.tell]}</dd>
            <dt>If it fails</dt>
            <dd>{IF_IT_FAILS[preview.if_it_fails]}</dd>
            <dt>Stopped after</dt>
            <dd>{preview.timeout_s} seconds</dd>
          </dl>
          {preview.scripts.map((script) => (
            <div key={script.name}>
              <p>
                <code>{script.name}</code>
                <span className="tag">{script.changed ? "Changed since the last yes" : "As before"}</span>
              </p>
              <pre tabIndex={0} aria-label={`Text of ${script.name}`}>
                {script.text}
              </pre>
            </div>
          ))}
          <div className="actions">
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                work(async () => {
                  await post(path, { ...shown.changes, seen: preview.seen });
                  onDone();
                });
              }}
            >
              Yes, run exactly this
            </button>
            <button type="button" className="secondary" onClick={() => { setShown(null); }}>
              Not now
            </button>
          </div>
        </section>
      )}
    </section>
  );
}
