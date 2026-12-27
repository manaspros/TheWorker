/* What was said before, by the words in it. Who said it stands on each hit, because an agent's word is only its word. */

import { useState } from "react";
import { get, post, type Found, type RecordHit, type StoredNames } from "./api";
import { useLoad, useSend } from "./hooks";
import { State } from "./Pages";
import { when } from "./time";

const WHO: Record<RecordHit["kind"], string> = {
  goal: "The goal",
  person: "You",
  agent: "An agent",
  run: "An agent, at the end of a run",
  note: "An agent’s note",
  finding: "Found by an agent",
  kept: "You wrote down",
};

function Hit({ hit }: { hit: RecordHit }) {
  const times = hit.times > 1 ? `, ${String(hit.times)} times since ${when(hit.first_at)}` : "";
  return (
    <li>
      <p className="muted">
        {hit.by_program ? "A program" : WHO[hit.kind]}, {when(hit.at)}
        {times}
        {hit.found_as && (
          <>
            , found as <b>{hit.found_as}</b>
          </>
        )}
        {hit.title && (
          <>
            {" in "}
            <a href={`#/${hit.work.startsWith("chat_") ? "chat" : "task"}/${hit.work}`}>{hit.title}</a>
          </>
        )}
      </p>
      <p className="answer">{hit.text}</p>
      {hit.mark && <p className="unchecked">{hit.mark}</p>}
    </li>
  );
}

interface Asked {
  words: string;
  also: string[];
}

function Results({ asked, version }: { asked: Asked; version: number }) {
  const query = new URLSearchParams([["words", asked.words], ...asked.also.map((name) => ["also", name])]).toString();
  const loaded = useLoad(`record:${query}`, () => get<Found>(`/api/record?${query}`), version);
  const found = loaded.data;
  const little = found && found.hits.length + found.more < 3;
  const missing = found?.nowhere.slice(0, 3).join("”, “");
  return (
    <>
      <State loaded={loaded} what="what was said" />
      <p role="status" className={found?.hits.length ? "sr-only" : undefined}>
        {found &&
          (found.hits.length > 0
            ? `${String(found.hits.length)} found`
            : found.general.length > 0
              ? `Too many texts have “${found.general.join("”, “")}”. Use rarer words, such as a name.`
              : "Nothing was said with these words.")}
      </p>
      {found && found.hits.length > 0 && (
        <ul className="asks" aria-label="What was said">
          {found.hits.map((h, i) => (
            <Hit key={i} hit={h} />
          ))}
        </ul>
      )}
      {found && (little || missing) && !found.hits.some((h) => h.found_as) && (
        <p className="muted">
          {missing ? `No text found has “${missing}”.` : "Little was found."} If the thing has another name, add it above.
        </p>
      )}
      {found && found.names_left > 0 && <p className="muted">Only the first 5 other names were looked for.</p>}
      {found && found.more > 0 && <p className="muted">At least {found.more} more match. Use more or rarer words.</p>}
      {found && found.behind > 0 && (
        <p className="muted">{found.behind} texts cannot be searched yet. Try again in a minute.</p>
      )}
    </>
  );
}

/** Which names mean the same. The person decides; an agent can only propose. */
function Names({ version, onChange }: { version: number; onChange: () => void }) {
  const loaded = useLoad("names", () => get<StoredNames>("/api/names"), version);
  const [name, setName] = useState("");
  const [other, setOther] = useState("");
  const [folder, setFolder] = useState("");
  const { send, busy, error } = useSend(onChange);
  const folders = loaded.data?.folders ?? [];
  const place = folder || folders[0];
  return (
    <section aria-label="Names that mean the same">
      <h2>Names that mean the same</h2>
      <p className="muted">
        A search for one finds the other too, for you and for your agents in that folder. An agent can propose two names;
        they count only after your yes.
      </p>
      <State loaded={loaded} what="the names" />
      <ul className="members">
        {loaded.data?.pairs.map((pair) => (
          <li key={pair.id}>
            <span>
              {pair.name} = {pair.other}{" "}
              <span className="muted">
                {pair.waits ? "an agent proposes" : "since"} {when(pair.at)}
                {pair.folder && `, ${pair.folder}`}
              </span>
            </span>
            <span className="actions">
              {pair.waits && (
                <button
                  type="button"
                  disabled={busy}
                  aria-label={`Yes, ${pair.name} is ${pair.other}`}
                  onClick={() => { void send(() => post(`/api/names/${pair.id}/yes`)); }}
                >
                  Yes, the same
                </button>
              )}
              <button
                type="button"
                className="quiet"
                disabled={busy}
                aria-label={`${pair.waits ? "No" : "Take back"}, ${pair.name} is not ${pair.other}`}
                onClick={() => { void send(() => post(`/api/names/${pair.id}/undo`)); }}
              >
                {pair.waits ? "No" : "Take back"}
              </button>
            </span>
          </li>
        ))}
      </ul>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void send(() => post("/api/names", { name, other, ...(place ? { folder: place } : {}) })).then((ok) => {
            if (!ok) return;
            setName("");
            setOther("");
          });
        }}
      >
        <div className="inline">
          <label>
            One name
            <input value={name} maxLength={60} placeholder="invoices" onChange={(e) => { setName(e.target.value); }} />
          </label>
          <label>
            The other name
            <input value={other} maxLength={60} placeholder="billing" onChange={(e) => { setOther(e.target.value); }} />
          </label>
          {folders.length > 1 && (
            <label>
              In the folder
              <select value={place} onChange={(e) => { setFolder(e.target.value); }}>
                {folders.map((f) => (
                  <option key={f}>{f}</option>
                ))}
              </select>
            </label>
          )}
          <button type="submit" className="secondary" disabled={busy || !name.trim() || !other.trim()}>
            Store
          </button>
        </div>
      </form>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}

export function SearchPage({ version }: { version: number }) {
  const [typed, setTyped] = useState("");
  const [others, setOthers] = useState("");
  const [asked, setAsked] = useState<Asked | null>(null);
  const [changed, setChanged] = useState(0);
  return (
    <div className="page">
      <h1>Search</h1>
      <p>
        Finds what you and your agents said in every task and chat. It looks for the words you type, not for what you
        mean. What was said may have changed since, and nobody checked what an agent said.
      </p>
      <form
        className="stack"
        role="search"
        onSubmit={(e) => {
          e.preventDefault();
          setAsked({ words: typed.trim(), also: others.split(",").map((name) => name.trim()).filter(Boolean).slice(0, 20) });
        }}
      >
        <label>
          Words
          <input
            type="search"
            value={typed}
            maxLength={1000}
            placeholder="billing port"
            onChange={(e) => { setTyped(e.target.value); }}
          />
        </label>
        <label>
          Other names for it, with commas
          <input
            value={others}
            maxLength={400}
            placeholder="invoices, payments"
            onChange={(e) => { setOthers(e.target.value); }}
          />
        </label>
        <button type="submit" disabled={!typed.trim()}>
          Search
        </button>
      </form>
      {asked && <Results asked={asked} version={changed} />}
      <Names version={version + changed} onChange={() => { setChanged((n) => n + 1); }} />
    </div>
  );
}
