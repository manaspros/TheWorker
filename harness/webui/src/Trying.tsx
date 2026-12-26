/* Whether a service works: a test that is kept, and one tool that only reads, tried by hand. */

import { useEffect, useRef, useState, type SyntheticEvent } from "react";
import { get, post, type Connection, type ConnectionTool, type Trial } from "./api";
import { useLoad, useSend } from "./hooks";
import { when } from "./time";
import { Problem, sentence } from "./words";

export function Trying({
  connection,
  admin,
  atOnce,
  onStarted,
  onChanged,
}: {
  connection: Connection;
  admin: boolean;
  /** It was added just now with all that it needs, so it is tested without being asked. */
  atOnce: boolean;
  onStarted: () => void;
  onChanged: () => void;
}) {
  const path = `/api/connections/${connection.id}`;
  const past = useLoad(`tests:${connection.id}`, () => get<Trial[]>(`${path}/tests`));
  const { send, busy, error } = useSend(() => {
    past.reload();
    onChanged();
  });
  const test = () => {
    void send(() => post<Trial>(`${path}/check`));
  };
  const started = useRef(false);
  const run = useRef(test);
  useEffect(() => {
    run.current = test;
  });
  useEffect(() => {
    if (!atOnce || started.current) return;
    started.current = true;
    onStarted();
    run.current();
  }, [atOnce, onStarted]);
  const latest = past.data?.[0];
  const earlier = past.data?.slice(1) ?? [];
  const tools = connection.tools.filter((t) => t.read_only && t.policy !== "off");
  return (
    <section aria-label="Testing">
      <div className="actions">
        {admin && (
          <button type="button" className="secondary" disabled={busy} onClick={test}>
            Test it
          </button>
        )}
        <span role="status" className="muted">
          {busy ? "Trying it. Trying changes nothing." : ""}
        </span>
      </div>
      <Problem text={error && sentence(error)} />
      <Problem text={past.error} />
      {latest && <Outcome trial={latest} />}
      {tools.length > 0 && <TryOne path={path} tools={tools} busy={busy} send={send} />}
      {earlier.length > 0 && (
        <details>
          <summary>Earlier tests</summary>
          {earlier.map((t) => (
            <Outcome key={t.id} trial={t} />
          ))}
        </details>
      )}
    </section>
  );
}

function Outcome({ trial }: { trial: Trial }) {
  return (
    <div className="outcome" data-passed={trial.passed}>
      <p>
        <strong className={trial.passed ? "" : "error"}>
          {trial.tool ? (trial.passed ? `${trial.tool} worked` : `${trial.tool} did not work`) : trial.passed ? "It works" : "Test failed"}
        </strong>{" "}
        <span className="muted">
          {when(trial.at)}
          {trial.person_name !== "You" && `, by ${trial.person_name}`}
          {!trial.current && ". From before the last change"}
        </span>
      </p>
      <p>{sentence(trial.said)}</p>
      {trial.next && <p>{sentence(trial.next)}</p>}
      {trial.result && (
        <pre tabIndex={0} aria-label={trial.tool ? `What ${trial.tool} answered` : "What the program said"}>
          {trial.result}
        </pre>
      )}
    </div>
  );
}

const SIMPLE = new Set(["string", "number", "integer", "boolean"]);

function TryOne({
  path,
  tools,
  busy,
  send,
}: {
  path: string;
  tools: ConnectionTool[];
  busy: boolean;
  send: <T>(work: () => Promise<T>) => Promise<T | null>;
}) {
  const [name, setName] = useState(tools[0]?.tool ?? "");
  const [values, setValues] = useState<Record<string, string>>({});
  const [raw, setRaw] = useState("");
  const [wrong, setWrong] = useState<string | null>(null);
  const tool = tools.find((t) => t.tool === name) ?? tools[0];
  if (!tool) return null;
  const properties = Object.entries(tool.schema.properties ?? {});
  const plain = properties.every(([, p]) => SIMPLE.has(p.type ?? ""));
  const required = new Set(tool.schema.required ?? []);
  const go = (event: SyntheticEvent) => {
    event.preventDefault();
    setWrong(null);
    let given: unknown;
    if (plain) {
      given = Object.fromEntries(
        properties
          .filter(([key]) => (values[key] ?? "") !== "")
          .map(([key, p]) => {
            const value = values[key] ?? "";
            return [key, p.type === "string" ? value : p.type === "boolean" ? value === "true" : Number(value)];
          }),
      );
    } else {
      try {
        given = raw.trim() ? (JSON.parse(raw) as unknown) : {};
      } catch {
        setWrong("That is not complete. It has to be JSON, such as {\"name\": \"value\"}.");
        return;
      }
    }
    void send(() => post<Trial>(`${path}/try`, { tool: tool.tool, arguments: given }));
  };
  return (
    <form onSubmit={go} aria-label="Try a tool" className="try-tool">
      <label>
        Try one thing it can read
        <select value={tool.tool} onChange={(e) => { setName(e.target.value); setValues({}); setRaw(""); setWrong(null); }}>
          {tools.map((t) => (
            <option key={t.tool} value={t.tool}>
              {t.tool}
            </option>
          ))}
        </select>
      </label>
      <p className="muted">{tool.description}</p>
      {plain &&
        properties.map(([key, p]) => (
          <label key={key}>
            {key}
            {required.has(key) ? "" : " (may stay empty)"}
            {p.type === "boolean" ? (
              <select value={values[key] ?? ""} required={required.has(key)} onChange={(e) => { setValues({ ...values, [key]: e.target.value }); }}>
                <option value="">Not given</option>
                <option value="true">Yes</option>
                <option value="false">No</option>
              </select>
            ) : (
              <input
                type={p.type === "string" ? "text" : "number"}
                step={p.type === "integer" ? 1 : "any"}
                required={required.has(key)}
                value={values[key] ?? ""}
                onChange={(e) => { setValues({ ...values, [key]: e.target.value }); }}
              />
            )}
            {p.description && <span className="muted">{p.description}</span>}
          </label>
        ))}
      {!plain && (
        <label>
          What to send, as JSON. Leave it empty if it needs nothing.
          <textarea rows={3} className="mono" spellCheck={false} value={raw} onChange={(e) => { setRaw(e.target.value); }} />
        </label>
      )}
      <Problem text={wrong} />
      <button type="submit" className="secondary" disabled={busy}>
        Try it
      </button>
    </form>
  );
}
