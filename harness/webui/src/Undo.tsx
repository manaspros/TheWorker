/* Put back what a task or a reply changed in its folder. Nothing changes before the person has seen the list. */

import { useState } from "react";
import { get, post, type UndoPreview, type UndoSaid } from "./api";
import { message, useLoad } from "./hooks";
import { when } from "./time";

const WORDS = { back: "comes back", goes: "is removed", changes: "changes" } as const;
const LISTED = 100;
type Kind = "undo" | "redo";

export function Undo({ id, version, onDone }: { id: string; version: string | number; onDone: () => void }) {
  const [changed, setChanged] = useState(0);
  const said = useLoad(`undo:${id}:${String(version)}:${String(changed)}`, () =>
    get<UndoSaid[]>(`/api/undo/said?id=${encodeURIComponent(id)}`),
  );
  const [kind, setKind] = useState<Kind>("undo");
  const [preview, setPreview] = useState<UndoPreview | null>(null);
  const [diffs, setDiffs] = useState<Record<string, string>>({});
  const [also, setAlso] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const ask = async <T,>(call: () => Promise<T>) => {
    setBusy(true);
    setError(null);
    try {
      return await call();
    } catch (e) {
      setError(message(e));
      return null;
    } finally {
      setBusy(false);
    }
  };
  const look = async (wanted: Kind) => {
    const found = await ask(() => get<UndoPreview>(`/api/undo?id=${encodeURIComponent(id)}&kind=${wanted}`));
    setKind(wanted);
    setPreview(found);
    setDiffs({});
    setAlso(false);
  };
  const show = async (name: string) => {
    if (name in diffs) return;
    const query = `id=${encodeURIComponent(id)}&kind=${kind}&name=${encodeURIComponent(name)}`;
    const found = await ask(() => get<{ diff: string }>(`/api/undo/diff?${query}`));
    if (found) setDiffs((old) => ({ ...old, [name]: found.diff }));
  };
  const apply = async (seen: string) => {
    const done = await ask(() => post(`/api/undo`, { id, kind, seen, also_changed: also }));
    if (done === null) return;
    setPreview(null);
    setChanged((n) => n + 1);
    onDone();
  };

  const changes = preview?.changes ?? [];
  const chosen = changes.filter((c) => !c.conflict || (also && c.forced)).length;
  const restored = said.data?.find((s) => s.kind === "files.restored");
  return (
    <section className="undo" aria-label="Files">
      <h2>Files</h2>
      {said.data?.slice(0, 3).map((s) => (
        <p key={`${s.at}${s.text}`} className="muted">
          {s.text} {when(s.at)}
        </p>
      ))}
      {!preview && (
        <div className="actions">
          <button type="button" className="secondary" disabled={busy} onClick={() => { void look("undo"); }}>
            Undo file changes…
          </button>
          {restored && (
            <button type="button" className="secondary" disabled={busy} onClick={() => { void look("redo"); }}>
              Redo…
            </button>
          )}
        </div>
      )}
      {preview?.why && (
        <>
          <p className="muted">{preview.why}</p>
          <button type="button" className="quiet" onClick={() => { setPreview(null); }}>
            Close
          </button>
        </>
      )}
      {preview?.seen !== undefined && (
        <>
          <p className="muted">
            {kind === "undo" ? "Putting back would change" : "Doing it again would change"} <code>{preview.folder}</code>:
          </p>
          <ul>
            {changes.slice(0, LISTED).map((c) => (
              <li key={c.name}>
                <details onToggle={(e) => { if (e.currentTarget.open) void show(c.name); }}>
                  <summary>
                    <code>{c.name}</code> {WORDS[c.action]}
                    {c.conflict && (
                      <span className="unchecked"> {also && c.forced ? c.conflict : `left alone: ${c.conflict}`}</span>
                    )}
                  </summary>
                  <pre tabIndex={0} aria-label={`What changes in ${c.name}`}>
                    {diffs[c.name] ?? "Loading…"}
                  </pre>
                </details>
              </li>
            ))}
          </ul>
          {changes.length > LISTED && <p className="muted">And {changes.length - LISTED} more files.</p>}
          {preview.notes?.map((n) => (
            <p key={n} className="muted">
              {n}
            </p>
          ))}
          <p className="muted">
            Not covered: what git ignores, such as build output, and files that may hold keys, as .env.
          </p>
          {changes.some((c) => c.conflict && c.forced) && (
            <label className="check">
              <input type="checkbox" checked={also} onChange={(e) => { setAlso(e.target.checked); }} />
              Also the files that were changed since
            </label>
          )}
          {preview.busy && <p className="unchecked">A run works in this folder. Wait for it, or stop it.</p>}
          <div className="actions">
            <button
              type="button"
              disabled={busy || preview.busy || chosen === 0}
              onClick={() => { void apply(preview.seen ?? ""); }}
            >
              {kind === "undo" ? "Put back" : "Do again"} {chosen} {chosen === 1 ? "file" : "files"}
            </button>
            <button type="button" className="quiet" onClick={() => { setPreview(null); }}>
              Cancel
            </button>
          </div>
        </>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
