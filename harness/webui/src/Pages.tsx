import { useState, type ReactNode } from "react";
import { get, post, type Calendar, type EngineRow } from "./api";
import { cost, count } from "./format";
import { useLoad, type Loaded } from "./hooks";
import { when } from "./time";
import { Point } from "./Line";

export function State<T>({ loaded, what }: { loaded: Loaded<T>; what: string }) {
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
          <CalendarLink path={loaded.data.path} onNew={loaded.reload} />
        </>
      )}
    </div>
  );
}

/** The same times for a calendar app, on the calendar and beside the schedules. */
export function CalendarLink({ path, onNew }: { path: string; onNew: () => void }) {
  const [note, setNote] = useState("");
  const link = `${window.location.origin}${path}`;
  return (
    <>
      <h2>See these times in your calendar</h2>
      <p>Add this link to a calendar app. Anyone who has the link can read the task titles.</p>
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
              () => { setNote("New link made. The old one no longer works."); onNew(); },
              (e: unknown) => { setNote(e instanceof Error ? e.message : "The link was not changed."); },
            );
          }}
        >
          Make a new link
        </button>
      </div>
      <p role="status">{note}</p>
    </>
  );
}

export function EnginesPage({ version }: { version: number }) {
  const loaded = useLoad("engines", () => get<EngineRow[]>("/api/engines"), version);
  return (
    <div className="page">
      <h1>Engines</h1>
      <p>
        Engines are the AI programs that do the work. With “Choose for me”, TheWorker uses the usual one until the results
        below show that another does better on that kind of work. Only the first try at a task is counted.
      </p>
      <State loaded={loaded} what="engines" />
      {loaded.data?.length === 0 && (
        <p className="muted">No engine is set up. Add one in the settings file, config.toml, then start TheWorker again.</p>
      )}
      <ul className="records">
        {loaded.data?.map((e) => (
          <li key={e.name}>
            <h2>
              {e.name} <span className={e.available ? "tag pass" : "tag fail"}>{e.available ? "Available" : "Not available"}</span>
            </h2>
            <p className="muted">
              {[e.version && `Version ${e.version}.`, e.detail, e.resume ? "Can pick up an earlier conversation." : "", e.tools ? "Can use TheWorker’s own tools." : ""]
                .filter(Boolean)
                .join(" ")}
            </p>
            {e.counts.length === 0 ? (
              <p>No results counted for this engine yet.</p>
            ) : (
              <div className="scroll" tabIndex={0} role="region" aria-label={`Proof counts for ${e.name}`}>
                <table>
                  <thead>
                    <tr>
                      <th scope="col">Kind of work</th>
                      <th scope="col">Model</th>
                      <th scope="col">Passed</th>
                      <th scope="col">Failed</th>
                      <th scope="col">Tokens</th>
                      <th scope="col">Cost</th>
                      <th scope="col">Runs with no cost reported</th>
                    </tr>
                  </thead>
                  <tbody>
                    {e.counts.map((c) => (
                      <tr key={`${c.task_class} ${c.model ?? ""}`}>
                        <th scope="row">{c.task_class}</th>
                        <td>{c.model ?? "Its own default"}</td>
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

function Setting({ name, about, children }: { name: string; about: string; children: ReactNode }) {
  return (
    <li>
      <span>
        <b>{name}</b>
        <small className="muted">{about}</small>
      </span>
      {children}
    </li>
  );
}

export function SettingsPage({
  theme,
  onTheme,
  large,
  onLarge,
  serverAdmin,
  hosted,
  onSignOut,
}: {
  theme: string;
  onTheme: (theme: string) => void;
  large: boolean;
  onLarge: (large: boolean) => void;
  serverAdmin: boolean;
  hosted: boolean;
  onSignOut: () => void;
}) {
  const open = (path: string, name: string) => (
    <a className="button secondary" href={`#${path}`} aria-label={`Open ${name}`}>
      Open
    </a>
  );
  return (
    <div className="page settings">
      <h1>Settings</h1>
      <section aria-labelledby="set-look">
        <h2 id="set-look">How it looks</h2>
        <ul>
          <Setting name="Colours" about="Kept in this browser.">
            <select aria-label="Theme" value={theme} onChange={(e) => { onTheme(e.target.value); }}>
              <option value="dark">Dark</option>
              <option value="light">Light</option>
              <option value="system">As the system</option>
            </select>
          </Setting>
          <Setting name="Larger text" about="The larger size shows less at once.">
            <input
              type="checkbox"
              role="switch"
              aria-label="Larger text"
              checked={large}
              onChange={(e) => { onLarge(e.target.checked); }}
            />
          </Setting>
        </ul>
      </section>
      <section aria-labelledby="set-work">
        <h2 id="set-work">What does the work</h2>
        <ul>
          <Setting name="Engines" about="The AI programs that do the tasks, and how often each one succeeded.">
            {open("/engines", "Engines")}
          </Setting>
          {!hosted && (
            <Setting name="Models" about="What each model did here and what it cost, and trying a cheaper one first.">
              {open("/models", "Models")}
            </Setting>
          )}
          <Setting name="Skills" about="Written guides an agent may follow. You read and approve each one.">
            {open("/skills", "Skills")}
          </Setting>
        </ul>
      </section>
      <section aria-labelledby="set-who">
        <h2 id="set-who">Accounts</h2>
        <ul>
          <Setting name="My sign-ins" about="Services you are signed in to, and what was sent to them.">
            {open("/signins", "My sign-ins")}
          </Setting>
          {serverAdmin && (
            <Setting name="People" about="Who has an account on this server.">
              {open("/people", "People")}
            </Setting>
          )}
          <Setting name="This browser" about="Signing out here does not stop tasks or schedules.">
            <button type="button" className="secondary" onClick={onSignOut}>
              Sign out
            </button>
          </Setting>
        </ul>
      </section>
    </div>
  );
}
