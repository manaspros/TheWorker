/* When a schedule comes: the preview of its next times, and what has to change for it to start. */

import { useEffect, useState } from "react";
import { post, type Preview } from "./api";
import { message } from "./hooks";
import { when } from "./time";

export type Watching = "" | "files" | "http" | "command" | "checks";

const WATCH: Record<Exclude<Watching, "">, string> = {
  files: "Files changed",
  http: "What an address answers changed",
  command: "What a command says changed",
  checks: "The checks do not pass",
};

const TARGET: Record<Exclude<Watching, "" | "checks">, [string, string]> = {
  files: ["Files in the folder, comma separated", "prices.html, data/*.csv"],
  http: ["Address", "https://"],
  command: ["Command", "git ls-remote origin"],
};

/** The `watch` the server expects, or null for a start at every time. */
export function lookOf(kind: Watching, target: string, split: (line: string) => string[]) {
  if (kind === "") return null;
  if (kind === "files") return { kind, patterns: target.split(",").map((p) => p.trim()).filter(Boolean) };
  if (kind === "http") return { kind, url: target.trim() };
  if (kind === "command") return { kind, argv: split(target) };
  return { kind };
}

export function WatchFields({
  hosted,
  kind,
  target,
  onlyOnChange,
  none,
  onKind,
  onTarget,
  onOnlyOnChange,
}: {
  hosted: boolean;
  kind: Watching;
  target: string;
  onlyOnChange: boolean;
  /** What the choice of no watch is called here. */
  none: string;
  onKind: (kind: Watching) => void;
  onTarget: (target: string) => void;
  onOnlyOnChange: (only: boolean) => void;
}) {
  const kinds = (Object.keys(WATCH) as Exclude<Watching, "">[]).filter((k) => !hosted || k !== "command");
  return (
    <>
      <label>
        Start only when
        <select value={kind} onChange={(e) => { onKind(e.target.value as Watching); onTarget(""); }}>
          <option value="">{none}</option>
          {kinds.map((k) => (
            <option key={k} value={k}>
              {WATCH[k]}
            </option>
          ))}
        </select>
      </label>
      {kind !== "" && kind !== "checks" && (
        <label>
          {TARGET[kind][0]}
          <input className="mono" value={target} required placeholder={TARGET[kind][1]} onChange={(e) => { onTarget(e.target.value); }} />
        </label>
      )}
      {kind !== "" && (
        <>
          <label className="choice">
            <input type="checkbox" checked={onlyOnChange} onChange={(e) => { onOnlyOnChange(e.target.checked); }} />
            <span>Never without a change</span>
          </label>
          <p className="muted">
            Looking uses no AI, so it costs nothing. {onlyOnChange ? "" : "It also starts once a day without a change, in case the look misses something."}
          </p>
        </>
      )}
    </>
  );
}

/** The next five exact times, asked for as the words are typed. */
export function NextTimes({ every, rule, tz, start }: { every: string; rule: string | null; tz: string; start: string | null }) {
  const [found, setFound] = useState<{ key: string; data: Preview | null; error: string }>({ key: "", data: null, error: "" });
  const body = every.trim() ? { every, tz, start_at: start } : rule ? { rule, tz, start_at: start } : null;
  const key = body ? JSON.stringify(body) : "";
  useEffect(() => {
    if (!key) return;
    let current = true;
    const timer = window.setTimeout(() => {
      post<Preview>("/api/schedules/preview", JSON.parse(key)).then(
        (data) => {
          if (current) setFound({ key, data, error: "" });
        },
        (e: unknown) => {
          if (current) setFound({ key, data: null, error: message(e) });
        },
      );
    }, 300);
    return () => {
      current = false;
      window.clearTimeout(timer);
    };
  }, [key]);
  if (!key || found.key !== key) return <p className="muted" role="status">{key ? "Working out the times…" : ""}</p>;
  if (!found.data) return <p className="error" role="status">{found.error}</p>;
  return (
    <div role="status">
      <p>Runs {found.data.when}. Next times:</p>
      <ol className="times">
        {found.data.next.map((at) => (
          <li key={at}>{when(at)}</li>
        ))}
      </ol>
      <p className="muted">Times are in {found.data.tz}.</p>
    </div>
  );
}
