/* What was said before, by the words in it. Who said it stands on each hit, because an agent's word is only its word. */

import { useState } from "react";
import { get, type Found, type RecordHit } from "./api";
import { useLoad } from "./hooks";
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

function Results({ words }: { words: string }) {
  const loaded = useLoad(`record:${words}`, () => get<Found>(`/api/record?words=${encodeURIComponent(words)}`));
  const found = loaded.data;
  return (
    <>
      <State loaded={loaded} what="what was said" />
      <p role="status" className={found?.hits.length ? "sr-only" : undefined}>
        {found &&
          (found.hits.length > 0
            ? `${String(found.hits.length)} found`
            : found.general.length > 0
              ? `Too many texts have “${found.general.join("”, “")}”. Use rarer words, such as a name.`
              : "Nothing was said with these words. Try other words for it.")}
      </p>
      {found && found.hits.length > 0 && (
        <ul className="asks" aria-label="What was said">
          {found.hits.map((h, i) => (
            <Hit key={i} hit={h} />
          ))}
        </ul>
      )}
      {found && found.more > 0 && <p className="muted">At least {found.more} more match. Use more or rarer words.</p>}
      {found && found.behind > 0 && (
        <p className="muted">{found.behind} texts cannot be searched yet. Try again in a minute.</p>
      )}
    </>
  );
}

export function SearchPage() {
  const [typed, setTyped] = useState("");
  const [words, setWords] = useState("");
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
          setWords(typed.trim());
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
        <button type="submit" disabled={!typed.trim()}>
          Search
        </button>
      </form>
      {words && <Results words={words} />}
    </div>
  );
}
