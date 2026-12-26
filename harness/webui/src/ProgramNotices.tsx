/* What happened to a trial of a model is told, and what an agent says that another one must know, and each yes to a
   program or a skill, also one that was given while the page was closed, so that a yes that nobody remembers does not
   stay unseen. What was seen is remembered in this browser. */

import { useState } from "react";
import { get } from "./api";
import { useLoad } from "./hooks";
import { when } from "./time";

export interface ProgramNotice {
  seq: number;
  at: string;
  text: string;
}

export function ProgramNotices({ person, live }: { person: string; live: ProgramNotice[] }) {
  const key = `programs.seen:${person}`;
  const earlier = useLoad("program-notices", () => get<ProgramNotice[]>("/api/programs/notices"));
  const [seen, setSeen] = useState(() => Number(localStorage.getItem(key) ?? 0));
  const all = new Map([...(earlier.data ?? []), ...live].map((n) => [n.seq, n]));
  const shown = [...all.values()].filter((n) => n.seq > seen).sort((a, b) => b.seq - a.seq);
  const newest = shown[0];
  // The region is there before its words, so that they are read out when they come.
  if (!newest) return <div className="sr-only" role="status" />;
  const done = () => {
    localStorage.setItem(key, String(newest.seq));
    setSeen(newest.seq);
  };
  return (
    <div className="told" role="status">
      <button type="button" className="quiet" onClick={done}>
        {shown.length === 1 ? "I have seen this" : `I have seen these ${String(shown.length)}`}
      </button>
      {shown.map((n) => (
        <span key={n.seq} className="one">
          <time className="muted" dateTime={n.at}>
            {when(n.at)}
          </time>{" "}
          {n.text}
        </span>
      ))}
    </div>
  );
}
