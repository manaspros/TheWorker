/* Settings, Models: one table of what each model did here, and trying a cheaper one first. The server says what the
   numbers mean, so that this page and `worker models` say the same. */

import { Fragment } from "react";
import { get, type ModelChoice, type ModelLine, type ModelsShown } from "./api";
import { cost } from "./format";
import { useLoad } from "./hooks";
import { State } from "./Pages";
import { useAction } from "./ProofPanel";

const HEAD: Record<ModelChoice["status"], (c: ModelChoice) => string> = {
  suggested: (c) => `${c.first} could try first`,
  yes: (c) => `${c.first} tries first`,
  stopped: (c) => `${c.first} does not try first any more`,
};

function Trial({ choice, busy, run }: { choice: ModelChoice; busy: boolean; run: (path: string, body?: unknown) => void }) {
  const { status } = choice;
  const heading = `trial-${choice.id}`;
  return (
    <section className="trial" data-status={status} aria-labelledby={heading}>
      <h2 id={heading}>{HEAD[status](choice)}</h2>
      <p className="muted">
        {choice.task_class}, <span className="mono">{choice.folder}</span>
      </p>
      {status === "yes" ? (
        <ul>
          {choice.account.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      ) : (
        <p>{choice.why}</p>
      )}
      {status === "suggested" && (
        <>
          <h3>What you say yes to</h3>
          <ul>
            {choice.covers.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
          <div className="actions">
            <button type="button" disabled={busy} onClick={() => { run(`/api/models/${choice.id}`, { yes: true }); }}>
              Yes, let it try first
            </button>
            <button type="button" className="secondary" disabled={busy} onClick={() => { run(`/api/models/${choice.id}`, { yes: false }); }}>
              No
            </button>
          </div>
        </>
      )}
      {status === "yes" && (
        <div className="actions">
          <button type="button" className="secondary" disabled={busy} onClick={() => { run(`/api/models/${choice.id}/stop`); }}>
            Go back to {choice.usual}
          </button>
        </div>
      )}
    </section>
  );
}

const of = (proven: number, tried: number) => `${String(proven)} of ${String(tried)}`;

function Row({ line }: { line: ModelLine }) {
  const notes = [
    line.unknown > 0 && `${String(line.unknown)} did not say their cost`,
    line.named > 0 && `${String(line.named)} you gave it by name`,
    !line.said && "it did not say which model answered",
  ].filter(Boolean);
  return (
    <tr>
      <th scope="row">
        {line.label}
        {notes.length > 0 && <small className="muted">{notes.join(", ")}</small>}
      </th>
      <td>
        {of(line.proven, line.tried)}
        {!line.enough && <small className="muted">not enough yet</small>}
      </td>
      <td>{line.after_tried > 0 ? of(line.after_proven, line.after_tried) : "none"}</td>
      <td>{line.proven === 0 ? "none proven" : cost(line.per_proven)}</td>
      <td>{cost(line.spent_on_failed)}</td>
    </tr>
  );
}

function Counts({ shown }: { shown: ModelsShown }) {
  const groups = new Map<string, ModelLine[]>();
  for (const line of shown.lines) {
    const key = JSON.stringify([line.task_class, line.folder]);
    groups.set(key, [...(groups.get(key) ?? []), line]);
  }
  return (
    <section aria-labelledby="models-counts">
      <h2 id="models-counts">What each model did here</h2>
      {shown.lines.length === 0 ? (
        <p className="muted">
          Nothing is counted yet. A model is counted when a check, or you, judged its first try at a task.
        </p>
      ) : (
        <>
          <div className="scroll" tabIndex={0} role="region" aria-labelledby="models-counts">
            <table className="models">
              <thead>
                <tr>
                  <th scope="col">Model</th>
                  <th scope="col">Proven at first try</th>
                  <th scope="col">After another failed</th>
                  <th scope="col">Cost of a proven task</th>
                  <th scope="col">Spent on failed tries</th>
                </tr>
              </thead>
              <tbody>
                {[...groups].map(([key, lines]) => (
                  <Fragment key={key}>
                    <tr className="kind">
                      <th scope="rowgroup" colSpan={5}>
                        {lines[0]?.task_class} <span className="muted mono">{lines[0]?.folder}</span>
                      </th>
                    </tr>
                    {lines.map((line) => (
                      <Row key={line.label} line={line} />
                    ))}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
          <p className="muted">
            Only the first try at a task says something about a model: the second gets what was too hard for the first. Under{" "}
            {shown.enough} first tries nothing can be concluded.
          </p>
        </>
      )}
      {shown.drops.map((text) => (
        <p key={text}>
          <mark>{text}</mark>
        </p>
      ))}
      {shown.cannot_tell.length > 0 && (
        <p className="muted">
          Once a week each model is compared with the time before. With under 10 first tries in four weeks nobody can tell
          whether it got worse: {shown.cannot_tell.join(", ")}.
        </p>
      )}
    </section>
  );
}

function Later({ shown }: { shown: ModelsShown }) {
  const could = shown.could_be_replayed;
  if (could.ended === 0) return null;
  return (
    <details>
      <summary>
        {could.possible} of {could.ended} ended tasks could be done again as a test
      </summary>
      <p className="muted">Nothing is done again and no file is kept. This only shows whether it would be worth building.</p>
      <ul>
        {Object.entries(could.left_out).map(([why, n]) => (
          <li key={why}>
            {n} could not, because {why}.
          </li>
        ))}
      </ul>
      <p className="muted">Each of these is worth building at its number:</p>
      <ul>
        {shown.later.map((one) => (
          <li key={one.what}>
            {one.now} of {one.wanted}: {one.what}.
          </li>
        ))}
      </ul>
    </details>
  );
}

export function ModelsPage({ version }: { version: number }) {
  const loaded = useLoad("models", () => get<ModelsShown>("/api/models"), version);
  const { run, busy, error } = useAction(loaded.reload);
  const shown = loaded.data;
  return (
    <div className="page">
      <h1>Models</h1>
      <State loaded={loaded} what="models" />
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {shown && (
        <>
          {shown.choices.map((choice) => (
            <Trial key={choice.id} choice={choice} busy={busy} run={run} />
          ))}
          <Counts shown={shown} />
          <p className="muted">
            To let a model try first yourself: <code>worker models first claude/haiku --class code --max-usd 1</code>. To let one be
            suggested: <code>worker models add claude/haiku --price 1 0.1 5</code>.
          </p>
          <Later shown={shown} />
        </>
      )}
    </div>
  );
}
