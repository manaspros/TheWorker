import { useState, type SyntheticEvent } from "react";
import { toInput, zone } from "./time";
import { RunsAsYou } from "./ProofPanel";
import { lookOf, NextTimes, WatchFields, type Watching } from "./WhenFields";

type Kind = "person" | "command" | "file" | "http" | "receipt";

interface Draft {
  key: number;
  kind: Kind;
  target: string;
  extra: string;
}

const KINDS: Record<Kind, string> = {
  person: "I decide",
  command: "A command succeeds",
  file: "A file exists",
  http: "An address answers 200",
  receipt: "Another system signs that it happened",
};

const TARGET: Record<Kind, string> = {
  person: "Question to ask you",
  command: "Command",
  file: "File in the folder",
  http: "Address",
  receipt: "The signed file, in the folder",
};

/** Splits a command line into arguments without a shell. Quotes keep spaces together. */
export function splitCommand(line: string): string[] {
  return [...line.matchAll(/"([^"]*)"|'([^']*)'|(\S+)/g)].map((m) => m[1] ?? m[2] ?? m[3] ?? "");
}

function toCheck(d: Draft): Record<string, unknown> {
  if (d.kind === "person") return d.target ? { kind: "person", question: d.target } : { kind: "person" };
  if (d.kind === "command") return { kind: "command", argv: splitCommand(d.target) };
  if (d.kind === "file")
    return { kind: "file", path: d.target, ...(d.extra ? { contains: d.extra } : {}) };
  if (d.kind === "http") return { kind: "http", url: d.target };
  return { kind: "receipt", path: d.target, public_key: d.extra };
}

const REPEATS = {
  once: ["Once", null],
  daily: ["Every day", "FREQ=DAILY"],
  weekdays: ["Every weekday", "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR"],
  weekly: ["Every week", "FREQ=WEEKLY"],
  words: ["Other, in words", null],
} as const;

export const envNames = (text: string) => text.split(/[\s,]+/).filter(Boolean);

/** A value typed beside a name would be stored with the job, so it is not sent at all. */
export const envProblem = (text: string) =>
  text.includes("=") ? "Write names only, such as REPORT_TOKEN. Do not type the values here." : null;

export const TELL = { failure: "When it fails", change: "When the result changes", always: "After each run" } as const;
export const IF_IT_FAILS = { tell: "Tell me", agent: "Let an agent look into it" } as const;

export function JobChoices<T extends string, F extends string>({
  tell,
  onTell,
  onFail,
  onOnFail,
}: {
  tell: T;
  onTell: (tell: T) => void;
  onFail: F;
  onOnFail: (onFail: F) => void;
}) {
  return (
    <div className="inline">
      <label>
        Tell me
        <select value={tell} onChange={(e) => { onTell(e.target.value as T); }}>
          {Object.entries(TELL).map(([value, words]) => (
            <option key={value} value={value}>
              {words}
            </option>
          ))}
        </select>
      </label>
      <label>
        If it fails
        <select value={onFail} onChange={(e) => { onOnFail(e.target.value as F); }}>
          {Object.entries(IF_IT_FAILS).map(([value, words]) => (
            <option key={value} value={value}>
              {words}
            </option>
          ))}
        </select>
      </label>
    </div>
  );
}

export function TaskForm({
  hosted,
  initialGoal,
  onSubmit,
  onCancel,
  schedule = false,
  askFolder = null,
}: {
  hosted: boolean;
  initialGoal: string;
  onSubmit: (body: Record<string, unknown>) => Promise<void>;
  onCancel: () => void;
  /** From the Schedules page: it repeats. */
  schedule?: boolean;
  /** Where it works, if nothing else says so. */
  askFolder?: string | null;
}) {
  const [goal, setGoal] = useState(initialGoal);
  const [checks, setChecks] = useState<Draft[]>([
    { key: 1, kind: hosted ? "person" : "command", target: "", extra: "" },
  ]);
  const [start, setStart] = useState<"now" | "later">("now");
  const [at, setAt] = useState(() => toInput(new Date(Date.now() + 3_600_000).toISOString()));
  const [repeat, setRepeat] = useState<keyof typeof REPEATS>(schedule ? "words" : "once");
  const [every, setEvery] = useState("");
  const [runs, setRuns] = useState<"agent" | "job">("agent");
  const [commands, setCommands] = useState("");
  const [env, setEnv] = useState("");
  const [tell, setTell] = useState("failure");
  const [onFail, setOnFail] = useState("tell");
  const [watching, setWatching] = useState<Watching>("");
  const [target, setTarget] = useState("");
  const [onlyOnChange, setOnlyOnChange] = useState(false);
  const [folder, setFolder] = useState(askFolder ?? "");
  const [access, setAccess] = useState(hosted ? "read_only" : "workspace_write");
  const [attempts, setAttempts] = useState("12");
  const [work, setWork] = useState("");
  const [protect, setProtect] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const kinds: Kind[] = hosted ? ["person", "file", "receipt"] : ["command", "file", "http", "receipt", "person"];
  const change = (key: number, patch: Partial<Draft>) => {
    setChecks((all) => all.map((c) => (c.key === key ? { ...c, ...patch } : c)));
  };

  const job = runs === "job";
  const rule = REPEATS[repeat][1];

  const submit = (event: SyntheticEvent) => {
    event.preventDefault();
    const problem = job ? envProblem(env) : null;
    if (problem) {
      setError(problem);
      return;
    }
    setBusy(true);
    setError(null);
    const rule = REPEATS[repeat][1];
    const look = repeat === "once" ? null : lookOf(watching, target, splitCommand);
    onSubmit({
      goal,
      checks: job ? [] : checks.map(toCheck),
      ...(job
        ? {
            run: commands.split("\n").map((c) => c.trim()).filter(Boolean),
            env: envNames(env),
            tell,
            if_it_fails: onFail,
          }
        : {}),
      ...(repeat === "words" ? { every } : {}),
      ...(look ? { watch: look, only_on_change: onlyOnChange } : {}),
      ...(askFolder !== null && folder ? { workspace: folder } : {}),
      protected: protect.split(",").map((p) => p.trim()).filter(Boolean),
      access,
      tz: zone(),
      max_attempts: Number(attempts),
      ...(!job && work.trim() ? { task_class: work.trim() } : {}),
      ...(start === "later" ? { start_at: new Date(at).toISOString() } : {}),
      ...(rule ? { rule } : {}),
    }).catch((e: unknown) => {
      setError(e instanceof Error ? e.message : "The task was not created. Try again.");
      setBusy(false);
    });
  };

  return (
    <form className="task-form" onSubmit={submit} aria-labelledby="task-form-title">
      <h2 id="task-form-title">{schedule ? "Add a schedule" : "Make it a task"}</h2>
      {!hosted && (
        <label>
          What runs
          <select value={runs} onChange={(e) => { setRuns(e.target.value as "agent" | "job"); }}>
            <option value="agent">An agent</option>
            <option value="job">A command, with no AI (a job)</option>
          </select>
        </label>
      )}
      {askFolder !== null && (
        <label>
          Folder
          <input className="mono" value={folder} onChange={(e) => { setFolder(e.target.value); }} />
        </label>
      )}
      <label>
        {job ? "Name" : "Goal"}
        <textarea value={goal} onChange={(e) => { setGoal(e.target.value); }} required rows={3} />
      </label>

      {job && (
        <fieldset>
          <legend>The commands</legend>
          <label>
            One command on each line
            <textarea className="mono" rows={3} required value={commands} onChange={(e) => { setCommands(e.target.value); }} placeholder="python report.py" />
          </label>
          <p className="muted">
            Each one runs by itself in the folder, so shell signs such as | do not work. It is done when all of them finish without an error. No AI is used.
          </p>
          <label>
            Variables it may see, names only (optional)
            <input className="mono" value={env} onChange={(e) => { setEnv(e.target.value); }} placeholder="REPORT_TOKEN" />
          </label>
          <JobChoices tell={tell} onTell={setTell} onFail={onFail} onOnFail={setOnFail} />
        </fieldset>
      )}

      {!job && <fieldset>
        <legend>Checks that prove it is done</legend>
        <p className="muted">TheWorker runs these itself. An agent saying it is done does not count.</p>
        {checks.map((c, index) => (
          <div className="check-draft" key={c.key}>
            <label>
              Check {index + 1}
              <select value={c.kind} onChange={(e) => { change(c.key, { kind: e.target.value as Kind, target: "", extra: "" }); }}>
                {kinds.map((k) => (
                  <option key={k} value={k}>
                    {KINDS[k]}
                  </option>
                ))}
              </select>
            </label>
            <label>
              {TARGET[c.kind]}
              <input
                className={c.kind === "person" ? undefined : "mono"}
                value={c.target}
                onChange={(e) => { change(c.key, { target: e.target.value }); }}
                required={c.kind !== "person"}
                placeholder={c.kind === "command" ? "python -m pytest -q" : c.kind === "person" ? "Is this done?" : ""}
              />
            </label>
            {c.kind === "file" && (
              <label>
                Text it must contain (optional)
                <input value={c.extra} onChange={(e) => { change(c.key, { extra: e.target.value }); }} />
              </label>
            )}
            {c.kind === "receipt" && (
              <label>
                The other system’s public key
                <input className="mono" value={c.extra} onChange={(e) => { change(c.key, { extra: e.target.value }); }} required />
              </label>
            )}
            {c.kind === "receipt" && (
              <p className="muted">
                The exact name of this is a signed receipt: a file that the other system signs with its own key, so
                that nobody else can make it.
              </p>
            )}
            {checks.length > 1 && (
              <button type="button" className="quiet" onClick={() => { setChecks(checks.filter((x) => x.key !== c.key)); }}>
                Remove check {index + 1}
              </button>
            )}
          </div>
        ))}
        <button
          type="button"
          className="quiet"
          onClick={() => {
            setChecks([...checks, { key: Math.max(...checks.map((c) => c.key)) + 1, kind: "file", target: "", extra: "" }]);
          }}
        >
          Add a check
        </button>
        <label>
          Files the agent must not change (optional, comma separated)
          <input className="mono" value={protect} onChange={(e) => { setProtect(e.target.value); }} placeholder="tests/**" />
        </label>
      </fieldset>}

      <fieldset>
        <legend>When it runs</legend>
        <div className="inline">
          <label>
            Start
            <select value={start} onChange={(e) => { setStart(e.target.value as "now" | "later"); }}>
              <option value="now">Now</option>
              <option value="later">At a time</option>
            </select>
          </label>
          {start === "later" && (
            <label>
              Start time
              <input type="datetime-local" value={at} onChange={(e) => { setAt(e.target.value); }} required />
            </label>
          )}
          <label>
            Repeat
            <select value={repeat} onChange={(e) => { setRepeat(e.target.value as keyof typeof REPEATS); }}>
              {Object.entries(REPEATS).map(([key, [label]]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
          </label>
        </div>
        {repeat === "words" && (
          <label>
            How often
            <input value={every} required onChange={(e) => { setEvery(e.target.value); }} placeholder="weekday 9am, 30m, last friday 5pm" />
          </label>
        )}
        {repeat !== "once" && (
          <>
            <NextTimes
              every={repeat === "words" ? every : ""}
              rule={rule}
              tz={zone()}
              start={start === "later" && at ? new Date(at).toISOString() : null}
            />
            <WatchFields
              hosted={hosted}
              kind={watching}
              target={target}
              onlyOnChange={onlyOnChange}
              none="It is time, each time"
              onKind={setWatching}
              onTarget={setTarget}
              onOnlyOnChange={setOnlyOnChange}
            />
          </>
        )}
        <p className="muted">
          {job ? "" : "If a check fails, it continues later by itself. "}Times are in {zone()}.
        </p>
      </fieldset>

      {(!job || onFail === "agent") && <div className="inline">
        {!hosted && (
          <label>
            The agent may
            <select value={access} onChange={(e) => { setAccess(e.target.value); }}>
              <option value="read_only">Read files</option>
              <option value="workspace_write">Change files in the folder</option>
              <option value="full">Do anything (asks you to approve)</option>
            </select>
          </label>
        )}
        <label>
          Ask me after this many attempts
          <input type="number" min={1} max={1000} value={attempts} onChange={(e) => { setAttempts(e.target.value); }} required />
        </label>
        {!job && (
          <label>
            Kind of work (optional)
            <input
              value={work}
              maxLength={40}
              onChange={(e) => { setWork(e.target.value); }}
              placeholder="code"
              title="Models are counted apart for each kind."
            />
          </label>
        )}
      </div>}

      {!hosted && <RunsAsYou />}

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div className="actions">
        <button type="submit" disabled={busy}>
          {schedule ? "Add the schedule" : "Create task"}
        </button>
        <button type="button" className="quiet" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}
