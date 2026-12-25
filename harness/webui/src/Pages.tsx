import { useState } from "react";
import { get, post, type Calendar, type EngineRow, type Skill } from "./api";
import { cost, count } from "./format";
import { useLoad, type Loaded } from "./hooks";
import { useAction } from "./ProofPanel";
import { when } from "./time";
import { Point } from "./Line";

function State<T>({ loaded, what }: { loaded: Loaded<T>; what: string }) {
  if (loaded.error)
    return (
      <div role="alert">
        <p className="error">{loaded.error}</p>
        <button type="button" className="secondary" onClick={loaded.reload}>
          Try again
        </button>
      </div>
    );
  return loaded.data === null ? <p className="muted">Loading {what}…</p> : null;
}

export function CalendarPage({ version }: { version: number }) {
  const loaded = useLoad("calendar", () => get<Calendar>("/api/calendar"), version);
  const [note, setNote] = useState("");
  const link = loaded.data ? `${window.location.origin}${loaded.data.path}` : "";
  return (
    <div className="page">
      <h1>Calendar</h1>
      <State loaded={loaded} what="the calendar" />
      {loaded.data && (
        <>
          {loaded.data.wakes.length === 0 ? (
            <p className="muted">No task is waiting for a time. A task shows up here when it has a next run.</p>
          ) : (
            <ul className="coming">
              {loaded.data.wakes.map((w, i) => (
                <Point key={w.task_id} as="li" kind={i === 0 ? "later end" : "later"} at={w.due_at}>
                  <a href={`#/task/${w.task_id}`}>{w.title}</a>
                  <p className="muted">
                    <mark>{when(w.due_at)}</mark>. {w.reason}
                  </p>
                </Point>
              ))}
            </ul>
          )}
          <h2>Subscribe</h2>
          <p>
            Add this link to a calendar app to see these times there. Anyone who has the link can read the task
            titles.
          </p>
          <label>
            Calendar link
            <input readOnly className="mono" value={link} onFocus={(e) => { e.target.select(); }} />
          </label>
          <div className="actions">
            <button
              type="button"
              onClick={() => {
                navigator.clipboard.writeText(link).then(
                  () => { setNote("Link copied."); },
                  () => { setNote("The browser did not allow copying. Select the link and copy it."); },
                );
              }}
            >
              Copy link
            </button>
            <button
              type="button"
              className="secondary"
              onClick={() => {
                post("/api/calendar/rotate").then(
                  () => { setNote("New link made. The old one no longer works."); loaded.reload(); },
                  (e: unknown) => { setNote(e instanceof Error ? e.message : "The link was not changed."); },
                );
              }}
            >
              Make a new link
            </button>
          </div>
          <p role="status">{note}</p>
        </>
      )}
    </div>
  );
}

export function EnginesPage({ version }: { version: number }) {
  const loaded = useLoad("engines", () => get<EngineRow[]>("/api/engines"), version);
  return (
    <div className="page">
      <h1>Engines</h1>
      <p>
        With “auto”, the harness keeps the default engine until your proofs show another does better on the same
        kind of task. These are those counts.
      </p>
      <State loaded={loaded} what="engines" />
      {loaded.data?.length === 0 && (
        <p className="muted">No engine is set up. Add one in config.toml, then restart the harness.</p>
      )}
      <ul className="records">
        {loaded.data?.map((e) => (
          <li key={e.name}>
            <h2>
              {e.name} <span className={e.available ? "tag pass" : "tag fail"}>{e.available ? "Available" : "Not available"}</span>
            </h2>
            <p className="muted">
              {[e.version && `Version ${e.version}.`, e.detail, e.resume ? "Can resume a session." : "", e.tools ? "Can use the harness tools." : ""]
                .filter(Boolean)
                .join(" ")}
            </p>
            {e.counts.length === 0 ? (
              <p>No proofs counted for this engine yet.</p>
            ) : (
              <div className="scroll" tabIndex={0} role="region" aria-label={`Proof counts for ${e.name}`}>
                <table>
                  <thead>
                    <tr>
                      <th scope="col">Kind of task</th>
                      <th scope="col">Passed</th>
                      <th scope="col">Failed</th>
                      <th scope="col">Tokens</th>
                      <th scope="col">Known cost</th>
                      <th scope="col">Runs with unknown cost</th>
                    </tr>
                  </thead>
                  <tbody>
                    {e.counts.map((c) => (
                      <tr key={c.task_class}>
                        <th scope="row">{c.task_class}</th>
                        <td>{c.passed}</td>
                        <td>{c.failed}</td>
                        <td>{count(c.tokens)}</td>
                        <td>{cost(c.known_cost_microusd)}</td>
                        <td>{c.unknown_cost_runs}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

const finding = (f: Skill["findings"][number]) =>
  `${f.severity}: ${f.message} (${f.path}${f.line ? ` line ${f.line}` : ""})`;

export function SkillsPage({ version }: { version: number }) {
  const loaded = useLoad("skills", () => get<{ can_change: boolean; skills: Skill[] }>("/api/skills"), version);
  const { run, busy, error } = useAction(loaded.reload);
  return (
    <div className="page">
      <h1>Skills</h1>
      <p>A skill runs only after you approve its exact bytes. A changed byte needs a new approval.</p>
      <State loaded={loaded} what="skills" />
      {loaded.data && !loaded.data.can_change && (
        <p className="muted">The server’s operator approves and suspends skills. You can read them here.</p>
      )}
      {loaded.data?.skills.length === 0 && (
        <p className="muted">
          No skill is installed. Add one with <code>worker skills add FOLDER</code>.
        </p>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <ul className="records">
        {loaded.data?.skills.map((s) => (
          <li key={s.digest}>
            <h2>
              {s.name} <span className="muted">{s.version}</span>{" "}
              <span className={s.status === "supported" ? "tag pass" : s.status === "suspended" || s.status === "revoked" ? "tag fail" : "tag"}>
                {s.status}
              </span>
            </h2>
            <p>{s.description}</p>
            <p className="muted">
              {s.passed !== null && s.failed !== null ? `${s.passed} tasks passed, ${s.failed} failed with it. ` : ""}
              {s.approved ? "Approved." : "Not approved."} {s.active ? "In use." : ""} {s.status_reason ?? ""}
            </p>
            <p className="muted">
              <code>{s.digest.slice(0, 19)}</code>
              {s.origin ? ` from ${s.origin}` : ""}
            </p>
            {s.findings.length > 0 ? (
              <details>
                <summary>
                  {s.findings.length} scan {s.findings.length === 1 ? "finding" : "findings"}
                </summary>
                <ul>
                  {s.findings.map((f, i) => (
                    <li key={i}>{finding(f)}</li>
                  ))}
                </ul>
              </details>
            ) : (
              <p className="muted">The scan flagged nothing. That does not show the skill is safe.</p>
            )}
            {loaded.data?.can_change && (
              <div className="actions">
                {(!s.approved || !s.active) && (
                  <button type="button" disabled={busy} onClick={() => { run(`/api/skills/${s.digest}/approve`); }}>
                    Approve {s.name}
                  </button>
                )}
                {s.status !== "suspended" && s.status !== "revoked" && (
                  <button type="button" className="secondary" disabled={busy} onClick={() => { run(`/api/skills/${s.digest}/suspend`); }}>
                    Suspend {s.name}
                  </button>
                )}
                {s.active && (
                  <button type="button" className="secondary" disabled={busy} onClick={() => { run(`/api/skills/${s.digest}/rollback`); }}>
                    Roll back {s.name}
                  </button>
                )}
              </div>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
