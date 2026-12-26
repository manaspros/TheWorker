/* A program as a service: the exact command, before the yes and after it. A yes is for what was
   shown. If it is another command now, it is shown again and asked again. */

import { useState, type SyntheticEvent } from "react";
import { get, post, type Connection, type ProgramView } from "./api";
import { useLoad, useSend } from "./hooks";
import { when } from "./time";
import { NotReady, Problem, sentence } from "./words";

export function Program({ connection, version, onChanged }: { connection: Connection; version: number; onChanged: () => void }) {
  const path = `/api/connections/${connection.id}`;
  const loaded = useLoad(`command:${connection.id}`, () => get<ProgramView>(`${path}/command`), version);
  const view = loaded.data;
  const reload = () => {
    loaded.reload();
    onChanged();
  };
  const { send, busy: sending, error } = useSend(reload);
  // Fetching a package is the step after the yes, and can take minutes.
  const fetching = useSend(reload);
  const busy = sending || fetching.busy;
  const fetch = () => {
    void fetching.send(() => post<ProgramView>(`${path}/prepare`)).then((ok) => {
      // It failed: what is on this computer may be another thing now.
      if (ok === null) reload();
    });
  };
  // What the person read. A yes is sent for that one only.
  const [seen, setSeen] = useState<string | null>(null);
  const [anyVersion, setAnyVersion] = useState(false);
  const [editing, setEditing] = useState(false);
  if (view && seen === null) setSeen(view.digest);
  if (!view) return loaded.error ? <Problem text={loaded.error} /> : <p className="muted">Loading the command…</p>;
  const { state } = connection;
  // What runs it is missing or gone: the server's notes say which.
  const lacks = view.notes.some((note) => note.startsWith("Warning: This service needs"));
  const moved = seen !== null && seen !== view.digest;
  const lookAgain = () => {
    setSeen(view.digest);
    setAnyVersion(false);
  };
  // After a change of their own, what they are about to read is the command as the server has it now.
  const change = () => {
    void send(() => post<ProgramView>(`${path}/command`, {})).then((made) => {
      if (made) setSeen(made.digest);
    });
  };
  // A value changes what is approved without changing what they read, so the new one is taken over.
  // If anything they read is different, they are asked to look again.
  const given = (made: ProgramView) => {
    const same = made.line === view.line && made.folder === view.folder && made.version === view.version;
    if (same && seen === view.digest) setSeen(made.digest);
    reload();
  };
  const approve = () => {
    void send(() => post(`${path}/approve`, { digest: seen, any_version: anyVersion })).then((ok) => {
      // Refused: the command is another one now. The next load shows it, and asks again.
      if (ok === null) loaded.reload();
      // For a program that is no package this does nothing and answers at once.
      else fetch();
    });
  };
  return (
    <section aria-label="The program" className="program">
      <p>
        <strong>{view.words}</strong>
      </p>
      <p className="runs-label">The exact command</p>
      <pre tabIndex={0} aria-label="Exact command">
        {view.line}
      </pre>
      <dl className="facts">
        <dt>Starts in</dt>
        <dd>
          <code>{view.folder}</code>
        </dd>
        <dt>Version</dt>
        <dd>{view.version ?? (view.fixed ? "Fixed by the files below" : "None is fixed")}</dd>
        {view.package && (
          <>
            <dt>Package</dt>
            <dd>
              <code>{view.package}</code>
            </dd>
          </>
        )}
        {view.publisher && (
          <>
            <dt>Published by</dt>
            <dd>{view.publisher}</dd>
          </>
        )}
        {view.hashes[0] && (
          <>
            <dt>Registry checksum</dt>
            <dd>
              <code>{view.hashes[0]}</code>
              {view.hashes.length > 1 && ` +${String(view.hashes.length - 1)} more`}
            </dd>
          </>
        )}
        <dt>Gets the variables</dt>
        <dd>{view.variables.length ? view.variables.map((v) => v.name).join(", ") : "None"}</dd>
      </dl>
      {view.files.length > 0 && (
        <details>
          <summary>
            {view.files.length === 1 ? "1 file is checked at each start" : `${String(view.files.length)} files are checked at each start`}
          </summary>
          <ul>
            {view.files.map((f) => (
              <li key={f}>
                <code>{f}</code>
              </li>
            ))}
          </ul>
        </details>
      )}
      {view.parts.length > 0 && (
        <details>
          <summary>{view.parts.length === 1 ? "1 package was installed" : `${String(view.parts.length)} packages were installed`}</summary>
          <ul>
            {view.parts.map((part) => (
              <li key={part}>
                <code>{part}</code>
              </li>
            ))}
          </ul>
        </details>
      )}
      {view.notes.map((note) => (
        <p key={note} className={note.startsWith("Warning: ") ? "warning" : "muted"}>
          <Linked text={note} />
        </p>
      ))}
      {moved ? (
        <div role="alert">
          <p className="error">The command changed while you were reading. Nothing was approved.</p>
          <button type="button" onClick={lookAgain}>
            Look at the new command
          </button>
        </div>
      ) : !view.ready ? (
        <>
          <p>This came with a file. Before anybody can say yes, it is looked up on this computer. Nothing of it is run.</p>
          <button type="button" disabled={busy} onClick={change}>
            Get it ready on this computer
          </button>
        </>
      ) : view.approved ? (
        <p>
          Approved{view.approved_by ? ` by ${view.approved_by === "You" ? "you" : view.approved_by}` : ""}
          {view.approved_at ? `, ${when(view.approved_at)}` : ""}. If anything in it changes, it stops until a new yes.
        </p>
      ) : (
        <>
          {view.changed && (
            <p className="error">It was approved before and is another one now. It does not run until you say yes again.</p>
          )}
          {!view.fixed && (
            <label className="choice">
              <input type="checkbox" checked={anyVersion} onChange={(e) => { setAnyVersion(e.target.checked); }} />
              <span>
                <strong>Yes also to a program that can be another one tomorrow</strong>
                <span className="muted">Nothing fixes what it runs.</span>
              </span>
            </label>
          )}
          <button type="button" disabled={busy || (!view.fixed && !anyVersion)} onClick={approve}>
            Approve exactly this command
          </button>
        </>
      )}
      <Problem text={error && sentence(error)} />
      <p role="status">{fetching.busy ? "Fetching the package. This can take some minutes." : ""}</p>
      {!fetching.busy && (
        <>
          {/* The same sentence is not said twice. */}
          <Problem text={fetching.error && !(state.why && fetching.error.startsWith(state.why)) ? sentence(fetching.error) : null} />
          {/* Without the line about a later fetch, the server says why it is not ready. */}
          {!(view.approved && view.fetched === false && !lacks && !fetching.error) && <NotReady state={state} />}
          {view.approved && view.fetched === false && !moved && (
            <>
              {!lacks && !fetching.error && <p>The package is not on this computer yet. If you leave it, it is fetched at the first start.</p>}
              <button type="button" className="secondary" disabled={busy} onClick={fetch}>
                {fetching.error ? "Try again" : "Fetch it now"}
              </button>
            </>
          )}
        </>
      )}
      {view.variables.length > 0 && (
        <div role="group" aria-label="Values it needs">
          {view.variables.map((v) => (
            <Value key={v.name} name={v.name} given={v.given} plain={view.plain.includes(v.name)} path={path} onGiven={given} />
          ))}
        </div>
      )}
      {view.ready && (
        <div className="actions">
          <button type="button" className="quiet" disabled={busy} onClick={() => { void send(() => post(`${path}/command`, {})); }}>
            Check the files again
          </button>
          <button type="button" className="quiet" aria-expanded={editing} onClick={() => { setEditing(!editing); }}>
            Change the command
          </button>
        </div>
      )}
      {editing && (
        <Change view={view} path={path} onSaved={(made) => { setSeen(made.digest); setAnyVersion(false); setEditing(false); }} onClose={() => { setEditing(false); }} onChanged={reload} />
      )}
    </section>
  );
}

/** The two addresses that a missing program is got from become links. Nothing else does. */
const PLACES = /(https:\/\/nodejs\.org|https:\/\/docs\.astral\.sh\/uv)(?![\w/-])/;

function Linked({ text }: { text: string }) {
  return text.split(PLACES).map((part, i) =>
    i % 2 ? (
      <a key={i} href={part} target="_blank" rel="noreferrer">
        {part}
      </a>
    ) : (
      part
    ),
  );
}

/** A value goes to the server and never comes back. It is hidden in what the program answers, unless a
    person says that it is no secret. */
function Value({
  name,
  given,
  plain,
  path,
  onGiven,
}: {
  name: string;
  given: boolean;
  plain: boolean;
  path: string;
  onGiven: (made: ProgramView) => void;
}) {
  const [value, setValue] = useState("");
  const [open, setOpen] = useState(false);
  const { send, busy, error } = useSend(() => {});
  const give = (next: string | null) => {
    void send(() => post<ProgramView>(`${path}/value`, { name, value: next, plain: !given && open })).then((made) => {
      if (!made) return;
      setValue("");
      onGiven(made);
    });
  };
  const mark = (seen: boolean) => {
    if (!given) setOpen(seen);
    else void send(() => post<ProgramView>(`${path}/value-seen`, { name, plain: seen })).then((made) => { if (made) onGiven(made); });
  };
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        give(value);
      }}
    >
      <label>
        {given ? `${name} has a value. It is not shown again.` : `${name} has no value yet.`}
        <input type="password" autoComplete="off" aria-label={`New value of ${name}`} value={value} onChange={(e) => { setValue(e.target.value); }} />
      </label>
      <label className="choice">
        <input type="checkbox" checked={given ? plain : open} disabled={busy} onChange={(e) => { mark(e.target.checked); }} />
        <span>
          <strong>{name} is no secret</strong>
          <span className="muted">Then it may be seen in what the program answers.</span>
        </span>
      </label>
      <div className="actions">
        <button type="submit" className="secondary" disabled={busy || !value}>
          Save {name}
        </button>
        {given && (
          <button type="button" className="quiet danger" disabled={busy} onClick={() => { give(null); }}>
            Take {name} away
          </button>
        )}
      </div>
      <Problem text={error && sentence(error)} />
    </form>
  );
}

function Change({
  view,
  path,
  onSaved,
  onClose,
  onChanged,
}: {
  view: ProgramView;
  path: string;
  onSaved: (made: ProgramView) => void;
  onClose: () => void;
  onChanged: () => void;
}) {
  const [words, setWords] = useState(view.argv.join("\n"));
  const { send, busy, error } = useSend(onChanged);
  const save = (event: SyntheticEvent) => {
    event.preventDefault();
    void send(() => post<ProgramView>(`${path}/command`, { words: words.split("\n").filter((w) => w !== "") })).then((made) => {
      if (made) onSaved(made);
    });
  };
  return (
    <form onSubmit={save} aria-label="Change the command">
      <label>
        The command, one part on each line
        <textarea rows={6} className="mono" spellCheck={false} value={words} onChange={(e) => { setWords(e.target.value); }} />
      </label>
      <p className="muted">A changed command does not run until you have read it and said yes.</p>
      <Problem text={error && sentence(error)} />
      <div className="actions">
        <button type="submit" disabled={busy || !words.trim()}>
          Use this command
        </button>
        <button type="button" className="secondary" onClick={onClose}>
          Keep it as it is
        </button>
      </div>
    </form>
  );
}
