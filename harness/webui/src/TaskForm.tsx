import { useState, type SyntheticEvent } from "react";
import { toInput, zone } from "./time";
import { RunsAsYou } from "./ProofPanel";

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
  receipt: "A signed receipt is valid",
};

const TARGET: Record<Kind, string> = {
  person: "Question to ask you",
  command: "Command",
  file: "File in the folder",
  http: "Address",
  receipt: "Receipt file in the folder",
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
} as const;

export function TaskForm({
  hosted,
  initialGoal,
  onSubmit,
  onCancel,
}: {
  hosted: boolean;
  initialGoal: string;
  onSubmit: (body: Record<string, unknown>) => Promise<void>;
  onCancel: () => void;
}) {
  const [goal, setGoal] = useState(initialGoal);
  const [checks, setChecks] = useState<Draft[]>([
    { key: 1, kind: hosted ? "person" : "command", target: "", extra: "" },
  ]);
  const [start, setStart] = useState<"now" | "later">("now");
  const [at, setAt] = useState(() => toInput(new Date(Date.now() + 3_600_000).toISOString()));
  const [repeat, setRepeat] = useState<keyof typeof REPEATS>("once");
  const [access, setAccess] = useState(hosted ? "read_only" : "workspace_write");
  const [attempts, setAttempts] = useState("12");
  const [protect, setProtect] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const kinds: Kind[] = hosted ? ["person", "file", "receipt"] : ["command", "file", "http", "receipt", "person"];
  const change = (key: number, patch: Partial<Draft>) => {
    setChecks((all) => all.map((c) => (c.key === key ? { ...c, ...patch } : c)));
  };

  const submit = (event: SyntheticEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    const rule = REPEATS[repeat][1];
    onSubmit({
      goal,
      checks: checks.map(toCheck),
      protected: protect.split(",").map((p) => p.trim()).filter(Boolean),
      access,
      tz: zone(),
      max_attempts: Number(attempts),
      ...(start === "later" ? { start_at: new Date(at).toISOString() } : {}),
      ...(rule ? { rule } : {}),
    }).catch((e: unknown) => {
      setError(e instanceof Error ? e.message : "The task was not created. Try again.");
      setBusy(false);
    });
  };

  return (
    <form className="task-form" onSubmit={submit} aria-labelledby="task-form-title">
      <h2 id="task-form-title">Make it a task</h2>
      <label>
        Goal
        <textarea value={goal} onChange={(e) => { setGoal(e.target.value); }} required rows={3} />
      </label>

      <fieldset>
        <legend>Checks that prove it is done</legend>
        <p className="muted">The harness runs these itself. An agent saying it is done does not count.</p>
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
                Signer's public key
                <input className="mono" value={c.extra} onChange={(e) => { change(c.key, { extra: e.target.value }); }} required />
              </label>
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
      </fieldset>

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
        <p className="muted">If a check fails, it continues later by itself. Times are in {zone()}.</p>
      </fieldset>

      <div className="inline">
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
      </div>

      {!hosted && <RunsAsYou />}

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div className="actions">
        <button type="submit" disabled={busy}>
          Create task
        </button>
        <button type="button" className="quiet" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}
