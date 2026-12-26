/* The pile of sheets beside the line: one in front, the others showing their top edge. On a narrow
   window it comes up from below when a line that has a sheet is pressed. */

import { useState, type ReactNode } from "react";
import { Drawer } from "./Drawer";
import { useMedia } from "./hooks";
import { brief } from "./time";

export interface Sheet {
  key: string;
  title: string;
  status?: string;
  at?: string | undefined;
  /** A person has to act on it, so it comes to the front. */
  needs?: boolean;
  body: ReactNode;
}

/** More than this many are folded away, the oldest first. */
const BEHIND = 5;

function Pile({ sheets, front, onPick }: { sheets: Sheet[]; front: string; onPick: (key: string) => void }) {
  const [all, setAll] = useState(false);
  const behind = sheets.filter((s) => s.key !== front);
  const kept = new Set(
    [...behind.filter((s) => s.needs), ...behind.slice(-BEHIND).reverse()].slice(0, BEHIND).map((s) => s.key),
  );
  const shown = all ? sheets : sheets.filter((s) => s.key === front || kept.has(s.key));
  const older = sheets.length - shown.length;
  const nearest = shown.filter((s) => s.key !== front).at(-1)?.key;
  return (
    <>
      {(older > 0 || all) && (
        <button type="button" className="older" aria-expanded={all} onClick={() => { setAll(!all); }}>
          {all ? "Fold the older ones away" : `${String(older)} older`}
        </button>
      )}
      {shown.map((s) => {
        const first = s.key === front;
        return (
          <section
            key={s.key}
            className={`sheet${first ? " front" : ""}${s.key === nearest ? " near" : ""}`}
            data-id={s.key}
            data-needs={s.needs || undefined}
          >
            <button type="button" className="tab" aria-expanded={first} onClick={() => { onPick(s.key); }}>
              {s.at && <time dateTime={s.at}>{brief(s.at)}</time>}
              <b>{s.title}</b>
              <span>{s.status}</span>
            </button>
            {first && <div className="face">{s.body}</div>}
          </section>
        );
      })}
    </>
  );
}

export function useDesk(sheets: Sheet[], label: string, fallback?: string, back = "Back to the talk") {
  const narrow = useMedia("(max-width: 60em)");
  const [open, setOpen] = useState(false);
  const [chosen, setChosen] = useState<{ key: string | null; seen: string[] }>({ key: null, seen: [] });
  const has = (key: string | null | undefined) => sheets.some((s) => s.key === key);
  const needs = sheets.filter((s) => s.needs).map((s) => s.key);
  const fresh = needs.find((key) => !chosen.seen.includes(key));
  if (fresh) {
    // A decision that is in front is never swapped for another: its buttons could be pressed unseen.
    const busy = sheets.some((s) => s.key === chosen.key && s.needs);
    setChosen({ key: busy ? chosen.key : fresh, seen: [...chosen.seen, ...needs.filter((k) => !chosen.seen.includes(k))] });
  }
  const front = has(chosen.key) ? chosen.key : has(fallback) ? (fallback ?? null) : (sheets.at(-1)?.key ?? null);
  if (open && (!narrow || front === null)) setOpen(false);

  const choose = (key: string) => {
    setChosen((old) => ({ ...old, key }));
  };
  /** From the line: brings the sheet to the front, and on a narrow window brings the pile up. */
  const show = (key: string) => {
    choose(key);
    if (narrow) setOpen(true);
  };
  const pick = (key: string) => {
    choose(key);
    if (!narrow) document.querySelector(`[data-sheet="${CSS.escape(key)}"]`)?.scrollIntoView({ block: "nearest" });
  };
  const pile = front === null ? null : <Pile sheets={sheets} front={front} onPick={pick} />;
  const desk = narrow ? (
    <Drawer open={open && pile !== null} side="bottom" label={label} closeLabel={back} focus=".front .tab" onClose={() => { setOpen(false); }}>
      <div className="pile">{pile}</div>
    </Drawer>
  ) : (
    pile && (
      <aside className="desk" aria-label={label}>
        <div className="pile">{pile}</div>
      </aside>
    )
  );
  return { front, show, choose, desk, narrow, beside: !narrow && pile !== null };
}

/** A page with a list in the middle. What is opened from it lies on the pile. */
export function Listing({
  title,
  note,
  desk,
  beside,
  children,
}: {
  title: ReactNode;
  note?: ReactNode;
  desk: ReactNode;
  beside: boolean;
  children: ReactNode;
}) {
  return (
    <div className={beside ? "view listing has-desk" : "view listing"}>
      <header className="head">
        <h1>{title}</h1>
        {note && <p className="muted">{note}</p>}
      </header>
      <div className="flow">
        <div className="column">{children}</div>
      </div>
      {desk}
    </div>
  );
}
