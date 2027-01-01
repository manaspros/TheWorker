/* Work that comes back: what runs when, what happened, and what a person can do about it. */

import { useState, type SyntheticEvent } from "react";
import { get, post, type Calendar, type Me, type ScheduleEntry, type ScheduleRow } from "./api";
import { CalendarLink } from "./Pages";
import { count } from "./format";
import { JobChange } from "./JobChange";
import { go, useLoad, useSend } from "./hooks";
import { Proposal, scheduleAsks } from "./ProofPanel";
import { SavedWork } from "./SavedWork";
import { splitCommand, TaskForm } from "./TaskForm";
import { when } from "./time";
import { Listing, useDesk, type Sheet } from "./Desk";
import { Point, Ref } from "./Line";
import { lookOf, NextTimes, WatchFields, type Watching } from "./WhenFields";

const KIND = { job: "Job", watch: "Watch", agent: "Agent" };
const MEANS = {
  job: "A command. No model is called.",
  watch: "An agent starts only when code found a change.",
  agent: "An agent starts each time.",
};

function used(row: ScheduleRow): string {
  if (row.kind === "job") return "None: a job calls no model";
  if (row.tokens_7d === null) return "not reported";
  const unknown = row.unreported_7d;
  const extra = unknown ? `, and ${String(unknown)} ${unknown === 1 ? "run" : "runs"} not reported` : "";
  return `${count(row.tokens_7d)} tokens${extra}`;
}

/** The soonest first. What is paused or has ended does not come by itself, so it is last. */
const soonest = (rows: ScheduleRow[]) => [...rows].sort((a, b) => (a.next[0] ?? "~").localeCompare(b.next[0] ?? "~"));

function summary(row: ScheduleRow): string {
  const state = row.requests.length ? "Waits for your yes. " : row.state === "paused" ? "Paused. " : "";
  const cost = row.kind === "job" ? "Uses no model" : row.tokens_7d === null ? "Tokens not reported" : `${count(row.tokens_7d)} tokens in 7 days`;
  return `${state}${KIND[row.kind]}. ${cost}.`;
}

export function SchedulesPage({ me, version, onChanged }: { me: Me; version: number; onChanged: () => void }) {
  const loaded = useLoad("schedules", () => get<ScheduleRow[]>("/api/schedules"), version);
  const [adding, setAdding] = useState(false);
  const calendar = useLoad("calendar", () => get<Calendar>("/api/calendar"), version);
  const changed = () => {
    loaded.reload();
    onChanged();
  };
  const rows = soonest(loaded.data ?? []);
  const next = rows.find((r) => r.state === "on" && r.next[0]);
  const sheets: Sheet[] = rows.map((row) => ({
    key: row.id,
    at: row.next[0],
    title: row.title,
    status: row.requests.length ? "Needs you" : KIND[row.kind],
    needs: row.requests.length > 0,
    body: <Schedule row={row} hosted={me.hosted} version={version} onChanged={changed} />,
  }));
  // The pile is read from the front down, so what comes soonest lies nearest to it.
  const { front, show, desk, beside } = useDesk([...sheets].reverse(), "The schedule you opened", rows[0]?.id, "Back to the list");
  return (
    <Listing title="Schedules" note="What comes next. Jobs and watches use no AI to look." desk={desk} beside={beside}>
      {loaded.error && (
        <div role="alert">
          <p className="error">{loaded.error}</p>
          <button type="button" className="secondary" onClick={loaded.reload}>
            Try again
          </button>
        </div>
      )}
      {!loaded.data && !loaded.error && <p className="muted">Loading the schedules…</p>}
      {adding ? (
        <TaskForm
          hosted={me.hosted}
          initialGoal=""
          schedule
          askFolder={me.hosted ? null : (me.default_workspace ?? "")}
          onCancel={() => { setAdding(false); }}
          onSubmit={async (body) => {
            await post("/api/tasks", body);
            setAdding(false);
            changed();
          }}
        />
      ) : (
        <p>
          <button type="button" onClick={() => { setAdding(true); }}>
            Add a schedule
          </button>
        </p>
      )}
      {loaded.data?.length === 0 && (
        <p className="muted">Nothing runs on a schedule yet. Add one here, or ask an agent to propose one.</p>
      )}
      <ul className="coming">
        {rows.map((row) => (
          <Point
            key={row.id}
            as="li"
            kind={row.requests.length || row === next ? "later end" : "later"}
            at={row.next[0]}
            sheet={row.id}
            current={front === row.id}
            onPick={() => { show(row.id); }}
            aria-label={row.title}
          >
            <Ref current={front === row.id} onPick={() => { show(row.id); }}>
              <b>{row.title}</b>
              <small>{summary(row)}</small>
            </Ref>
          </Point>
        ))}
      </ul>
      {!me.hosted && <SavedWork version={version} />}
      <p>
        <a href="#/usage">Where the tokens went, and whether the week fits</a>
      </p>
      {calendar.data && (
        <>
          <CalendarLink path={calendar.data.path} onNew={calendar.reload} />
          <p>
            <a href="#/calendar">See everything that waits for a time</a>
          </p>
        </>
      )}
    </Listing>
  );
}

function Schedule({
  row,
  hosted,
  version,
  onChanged,
}: {
  row: ScheduleRow;
  hosted: boolean;
  version: number;
  onChanged: () => void;
}) {
  const { send, busy, error } = useSend(onChanged);
  const [open, setOpen] = useState<"" | "edit" | "history" | "pause" | "remove">("");
  const [until, setUntil] = useState("");
  const [started, setStarted] = useState("");
  const path = `/api/schedules/${row.id}`;
  const act = (name: string, body: unknown = {}) => {
    setStarted("");
    return send(() => post<{ id?: string }>(`${path}/${name}`, body));
  };
  const toggle = (what: typeof open) => {
    setOpen(open === what ? "" : what);
  };
  return (
    <section data-state={row.state} aria-label={row.title} id={`schedule-${row.id}`}>
      <h2 className="big">
        <a href={`#/task/${row.id}`}>{row.title}</a>
        <span className="tag">{KIND[row.kind]}</span>
        {row.state === "paused" && <span className="tag">Paused</span>}
        {row.state === "proposed" && <span className="tag">Waits for your yes</span>}
      </h2>
      <p className="muted">{MEANS[row.kind]}</p>
      <dl className="facts">
        <dt>When</dt>
        <dd>
          {row.when} ({row.tz})
        </dd>
        <dt>Next</dt>
        <dd>
          {row.next[0] ? <mark>{when(row.next[0])}</mark> : row.state === "paused" ? "Not while paused" : "Not yet"}
          {row.next.length > 1 && <span className="muted">, then {row.next.slice(1, 3).map((at) => when(at)).join(", ")}</span>}
        </dd>
        {row.watch && (
          <>
            <dt>Watches</dt>
            <dd>
              {row.watch}
              {row.only_on_change ? "" : ", or after a day without a start"}
            </dd>
          </>
        )}
        <dt>Last result</dt>
        <dd>{row.last ? `${when(row.last.at)}: ${row.last.not_checked ?? row.last.text}` : "It has not run yet"}</dd>
        <dt>Used in 7 days</dt>
        <dd>{used(row)}</dd>
        {row.folder && (
          <>
            <dt>Folder</dt>
            <dd className="mono">{row.folder}</dd>
          </>
        )}
      </dl>
      {/* What a request below says is not said twice. */}
      {row.wrong.filter((w) => !(row.requests.length && /^(An agent proposed|A change waits)/.test(w))).map((w) => (
        <p key={w} className="error">
          {w}
        </p>
      ))}
      {row.requests.map((r) => (
        <section key={r.id} className="request" aria-label={scheduleAsks(r.action)}>
          <p>
            <strong>{scheduleAsks(r.action)}</strong> <span className="muted">expires {when(r.expires_at)}</span>
          </p>
          <Proposal lines={r.lines} />
          <div className="actions">
            <button type="button" disabled={busy} onClick={() => { void send(() => post(`/api/approvals/${r.id}`, { yes: true })); }}>
              Approve exactly this
            </button>
            <button type="button" className="secondary" disabled={busy} onClick={() => { void send(() => post(`/api/approvals/${r.id}`, { yes: false })); }}>
              Say no
            </button>
          </div>
        </section>
      ))}
      {row.state !== "proposed" && (
        <div className="actions">
          <button
            type="button"
            className="secondary"
            disabled={busy}
            onClick={() => {
              void act("run").then((made) => {
                if (made?.id) setStarted(made.id);
              });
            }}
          >
            Run once now
          </button>
          {row.state === "paused" ? (
            <button type="button" disabled={busy} onClick={() => { void act("resume"); }}>
              Resume
            </button>
          ) : (
            <button type="button" className="secondary" aria-expanded={open === "pause"} onClick={() => { toggle("pause"); }}>
              Pause
            </button>
          )}
          <button type="button" className="secondary" aria-expanded={open === "edit"} onClick={() => { toggle("edit"); }}>
            Change
          </button>
          <button type="button" className="secondary" aria-expanded={open === "history"} onClick={() => { toggle("history"); }}>
            History
          </button>
          <button type="button" className="quiet danger" aria-expanded={open === "remove"} onClick={() => { toggle("remove"); }}>
            Remove
          </button>
        </div>
      )}
      <p role="status">
        {started && (
          <>
            Started. <button type="button" className="quiet" onClick={() => { go(`/task/${started}`); }}>See the run</button>
          </>
        )}
      </p>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {open === "pause" && row.state === "on" && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void act("pause", { until: until ? new Date(until).toISOString() : null }).then((ok) => {
              if (ok) setOpen("");
            });
          }}
        >
          <label>
            Start again by itself at (optional)
            <input type="datetime-local" value={until} onChange={(e) => { setUntil(e.target.value); }} />
          </label>
          <button type="submit" disabled={busy}>
            Pause it
          </button>
        </form>
      )}
      {open === "remove" && (
        <div className="actions">
          <span>It never starts again. Its runs and history stay.</span>
          <button type="button" disabled={busy} onClick={() => { void act("remove"); }}>
            Yes, remove it
          </button>
          <button type="button" className="secondary" onClick={() => { setOpen(""); }}>
            Keep it
          </button>
        </div>
      )}
      {open === "edit" && (
        <>
          {row.job && !hosted && (
            <JobChange key={JSON.stringify(row.job)} row={{ ...row, job: row.job }} onDone={() => { setOpen(""); onChanged(); }} />
          )}
          <h3>When it runs</h3>
          <Edit row={row} hosted={hosted} onDone={() => { setOpen(""); onChanged(); }} />
        </>
      )}
      {open === "history" && <History id={row.id} job={row.kind === "job"} version={version} />}
    </section>
  );
}

function Edit({ row, hosted, onDone }: { row: ScheduleRow; hosted: boolean; onDone: () => void }) {
  const [every, setEvery] = useState("");
  const [watching, setWatching] = useState<Watching>("");
  const [target, setTarget] = useState("");
  const [only, setOnly] = useState(false);
  const [everyTime, setEveryTime] = useState(false);
  const { send, busy, error } = useSend(onDone);
  const submit = (e: SyntheticEvent) => {
    e.preventDefault();
    const look = lookOf(watching, target, splitCommand);
    void send(() =>
      post(`/api/schedules/${row.id}/edit`, {
        ...(every.trim() ? { every } : {}),
        ...(look ? { watch: look, only_on_change: only } : {}),
        ...(everyTime ? { every_time: true } : {}),
      }),
    );
  };
  return (
    <form className="task-form" aria-label={`Change ${row.title}`} onSubmit={submit}>
      <label>
        How often (empty keeps {row.when})
        <input value={every} onChange={(e) => { setEvery(e.target.value); }} placeholder="monday 8am" />
      </label>
      <NextTimes every={every} rule={null} tz={row.tz} start={null} />
      <WatchFields
        hosted={hosted}
        kind={watching}
        target={target}
        onlyOnChange={only}
        none={row.watch ? "Keep watching as now" : "It is time, each time"}
        onKind={(k) => { setWatching(k); setEveryTime(false); }}
        onTarget={setTarget}
        onOnlyOnChange={setOnly}
      />
      {row.watch && watching === "" && (
        <label className="choice">
          <input type="checkbox" checked={everyTime} onChange={(e) => { setEveryTime(e.target.checked); }} />
          <span>Stop watching, and start at each time</span>
        </label>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <button type="submit" disabled={busy || (!every.trim() && !watching && !everyTime)}>
        Save the change
      </button>
    </form>
  );
}

const WHAT: Record<ScheduleEntry["kind"], string> = {
  run: "Run",
  skipped: "Skipped",
  quiet: "Looked",
  missed: "Missed",
  paused: "Paused",
  resumed: "Resumed",
  edited: "Changed",
};

function tokensOf(entry: ScheduleEntry, job: boolean): string {
  if (job) return "";
  if (entry.tokens === null) return "Tokens not reported";
  if (!entry.tokens) return "";
  return `${count(entry.tokens)} tokens${entry.unreported ? ", and some not reported" : ""}`;
}

function History({ id, job, version }: { id: string; job: boolean; version: number }) {
  const loaded = useLoad(`history:${id}`, () => get<{ history: ScheduleEntry[] }>(`/api/schedules/${id}`), version);
  if (loaded.error) return <p className="error">{loaded.error}</p>;
  if (!loaded.data) return <p className="muted">Loading the history…</p>;
  if (loaded.data.history.length === 0) return <p className="muted">It was not due yet.</p>;
  return (
    <ol className="records history" aria-label="History">
      {loaded.data.history.map((e, i) => (
        <li key={`${e.at}-${String(i)}`}>
          <p>
            <strong>{when(e.at)}</strong>
            <span className={e.proven === true ? "tag pass" : e.proven === false ? "tag fail" : "tag"}>
              {e.judgement === "not judged"
                ? "Not judged"
                : e.judgement === "awaited"
                  ? "Waits for you"
                  : e.not_checked
                    ? "Not checked"
                    : WHAT[e.kind]}
            </span>
          </p>
          <p>{e.not_checked ?? e.text}</p>
          <p className="muted">
            {e.kind === "run" ? tokensOf(e, job) : ""}{" "}
            {e.occurrence_id && <a href={`#/task/${e.occurrence_id}`}>Open the run</a>}
          </p>
        </li>
      ))}
    </ol>
  );
}
