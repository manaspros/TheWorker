/* Jobs that a script does without a model. A yes is for the bytes that were shown, and is sent with
   their digest. */

import { useState } from "react";
import { get, post, type SavedCard, type SavedJobs } from "./api";
import { count } from "./format";
import { useLoad, useSend } from "./hooks";
import { Problem, sentence } from "./words";

export function SavedWork({ version }: { version: number }) {
  const loaded = useLoad("saved", () => get<SavedJobs>("/api/saved"), version);
  const data = loaded.data;
  if (!data) return loaded.error ? <Problem text={loaded.error} /> : null;
  if (data.jobs.length === 0) return null;
  return (
    <section aria-label="Saved work">
      <h2>Saved work</h2>
      <p className="muted">
        A script that did a job can do it again without a model.{" "}
        {!data.enabled && "It is switched off: run worker saved on."}
      </p>
      <ul className="records">
        {data.jobs.map((job) => (
          <SavedJob key={job.key || job.task_id} job={job} onChanged={loaded.reload} />
        ))}
      </ul>
    </section>
  );
}

function SavedJob({ job, onChanged }: { job: SavedJobs["jobs"][number]; onChanged: () => void }) {
  const { send, busy, error } = useSend(onChanged);
  const [open, setOpen] = useState(false);
  const waits = job.waiting !== null;
  return (
    <li aria-label={`Saved work of ${job.title}`}>
      <h3>
        {waits && <span className="dot" aria-hidden="true" />}
        {job.title} <span className="tag">{job.state}</span>
      </h3>
      <p className="muted">
        {job.reason}
        {job.runs > 0 &&
          ` ${String(job.runs)} runs without a model, about ${count(job.saved_tokens ?? 0)} tokens saved (an estimate).`}
      </p>
      {(waits || job.digest !== null) && (
        <div className="actions">
          <button type="button" className="secondary" aria-expanded={open} onClick={() => { setOpen(!open); }}>
            {waits ? "Look at the script" : "Show the script"}
          </button>
          {job.state === "saved" && (
            <button type="button" className="quiet danger" disabled={busy} onClick={() => { void send(() => post(`/api/saved/${job.key}/off`)); }}>
              Stop using it
            </button>
          )}
        </div>
      )}
      {open && <Script id={job.key} onChanged={() => { setOpen(false); onChanged(); }} />}
      <Problem text={error && sentence(error)} />
    </li>
  );
}

function Script({ id, onChanged }: { id: string; onChanged: () => void }) {
  const loaded = useLoad(`saved:${id}`, () => get<SavedCard>(`/api/saved/${id}`));
  const { send, busy, error } = useSend(onChanged);
  const card = loaded.data;
  if (!card) return loaded.error ? <Problem text={loaded.error} /> : <p className="muted">Loading the script…</p>;
  return (
    <div>
      <p>{card.does}</p>
      <dl>
        <dt>Command</dt>
        <dd>
          {card.commands?.map((command) => (
            <div key={command}>
              <code>{command}</code>
            </div>
          ))}
        </dd>
        <dt>Folder</dt>
        <dd className="mono">{card.folder}</dd>
        <dt>Variables</dt>
        <dd>{card.env?.join(", ") || "none"}</dd>
        {card.inputs?.length ? (
          <>
            <dt>Inputs</dt>
            <dd>{card.inputs.join(", ")}</dd>
          </>
        ) : null}
        {card.pinned?.length ? (
          <>
            <dt>Also runs</dt>
            <dd>
              {card.pinned.map((file) => file.name).join(", ")}, of the folder, shown below
            </dd>
          </>
        ) : null}
        <dt>The checks see</dt>
        <dd>{card.checks.join("; ")}</dd>
      </dl>
      <p className="muted">
        They see nothing else that it does. It runs with your own rights. Installed packages, programs
        on PATH and data files are not covered.
      </p>
      {card.network && (
        <p>It uses the network and may send something; it will do so each time without asking.</p>
      )}
      {card.reason && <p className="muted">{card.reason}</p>}
      {card.weak && <p className="error">This is a weak check: a script that only makes the file would pass it.</p>}
      {card.findings?.map((finding) => (
        <p key={finding} className="muted">{finding}</p>
      ))}
      {Object.entries(card.files ?? {}).map(([name, text]) => (
        <figure key={name}>
          <figcaption className="muted">{name}</figcaption>
          <pre tabIndex={0} aria-label={`Text of ${name}`}>{text}</pre>
        </figure>
      ))}
      {card.pinned?.map((file) => (
        <figure key={file.name}>
          <figcaption className="muted">
            {file.name} of the folder, <span className="mono">sha256 {file.sha256.slice(0, 12)}</span>
          </figcaption>
          <pre tabIndex={0} aria-label={`Text of ${file.name}`}>{file.text}</pre>
        </figure>
      ))}
      {card.waiting && (
        <div className="actions">
          <button type="button" disabled={busy} onClick={() => { void send(() => post(`/api/saved/${id}/yes`, { digest: card.digest })); }}>
            Let it run
          </button>
          <button type="button" className="secondary" disabled={busy} onClick={() => { void send(() => post(`/api/saved/${id}/no`)); }}>
            No
          </button>
        </div>
      )}
      <Problem text={error && sentence(error)} />
    </div>
  );
}
