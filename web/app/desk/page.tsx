"use client";

import { useState } from "react";
import { Attachments, Fields } from "@/components/Filing";
import { useLang } from "@/components/Language";
import { Loading, Page, Problem } from "@/components/ui";
import { send, useAction, useLoad } from "@/lib/client";
import { reasonText, when } from "@/lib/text";
import type { Citizen, FilingPayload, Outcome, SignedDecision, Task } from "@/lib/types";

type Role = "clerk" | "officer" | null;
type Status = "RECEIVED" | "ACCEPTED" | "REFUSED";
interface Queued {
  filing_id: string;
  citizen: Citizen;
  task: Task;
  status: Status;
  received_at: string;
  reminders?: number;
}
interface Draft {
  proposed_outcome: Outcome;
  letter_text: string;
  letter_lang?: "hi-IN" | "en-IN";
  reasons: string[];
}
interface Opened extends Omit<Queued, "reminders"> {
  payload: FilingPayload;
  draft?: Draft | null;
  decision?: SignedDecision | null;
}

export default function DeskPage() {
  const { t, lang } = useLang();
  const session = useLoad<{ role: Role }>("/api/desk/session", 0);
  const role = session.data?.role ?? null;
  const queue = useLoad<Queued[]>(role ? "/api/office/desk/queue" : null);
  const [openId, setOpenId] = useState<string | null>(null);
  const [recorded, setRecorded] = useState(false);
  const action = useAction();

  const signIn = (next: Role) =>
    action.run(async () => {
      await send("/api/desk/session", { role: next });
      setOpenId(null);
      await session.reload();
    });

  if (!session.data) {
    return (
      <Page area="desk">
        {session.failure ? <Problem failure={session.failure} retry={session.reload} /> : <Loading />}
      </Page>
    );
  }

  if (!role) {
    return (
      <Page area="desk">
        <h1>{t.desk.signInTitle}</h1>
        <p>{t.desk.signInHelp}</p>
        {action.failure && <Problem failure={action.failure} />}
        <div className="actions">
          <button type="button" data-testid="signin-officer" disabled={action.busy} onClick={() => signIn("officer")}>{t.desk.asOfficer}</button>
          <button type="button" className="secondary" data-testid="signin-clerk" disabled={action.busy} onClick={() => signIn("clerk")}>{t.desk.asClerk}</button>
        </div>
      </Page>
    );
  }

  return (
    <Page area="desk" wide>
      <h1>{t.desk.title}</h1>
      <div className="signed">
        <p data-testid="desk-role" data-role={role}>{role === "officer" ? t.desk.signedOfficer : t.desk.signedClerk}</p>
        <button type="button" className="plain" data-testid="signout" onClick={() => signIn(null)}>{t.desk.signOut}</button>
      </div>
      {recorded && <p className="done-note" role="status" data-testid="decision-recorded">{t.desk.recorded}</p>}
      <div className="columns">
        <section>
          <h2>{t.desk.queue}</h2>
          {queue.failure && <Problem failure={queue.failure} retry={queue.reload} stale={!!queue.data} />}
          {!queue.data && !queue.failure && <Loading />}
          {queue.data?.length === 0 && <p className="state" data-testid="empty">{t.desk.emptyQueue}</p>}
          {!!queue.data?.length && (
            <ul className="files">
              {queue.data?.map((item) => (
                <li key={item.filing_id}>
                  <button type="button" aria-pressed={openId === item.filing_id} data-testid="queue-item" onClick={() => { setOpenId(item.filing_id); setRecorded(false); }}>
                    <span className="file-name">{t.task[item.task]}</span>
                    <span>{t.desk.forPerson(t.desk.person[item.citizen])}</span>
                    <span className="soft">{t.desk.received(when(lang, item.received_at))}</span>
                    {!!item.reminders && <span className="soft">{t.desk.reminders(item.reminders)}</span>}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
        {openId && (
          <Filing
            key={openId}
            id={openId}
            role={role}
            onDecided={() => {
              setOpenId(null);
              setRecorded(true);
              void queue.reload();
            }}
          />
        )}
      </div>
    </Page>
  );
}

function Filing({ id, role, onDecided }: { id: string; role: "clerk" | "officer"; onDecided: () => void }) {
  const { t, lang } = useLang();
  const base = `/api/office/desk/filings/${encodeURIComponent(id)}`;
  const filing = useLoad<Opened>(base, 0);
  const [fresh, setFresh] = useState<Draft | null>(null);
  const [outcome, setOutcome] = useState<Outcome | "">("");
  const [letter, setLetter] = useState("");
  const [letterLang, setLetterLang] = useState<"hi-IN" | "en-IN">(lang === "hi" ? "hi-IN" : "en-IN");
  const [note, setNote] = useState("");
  const action = useAction();
  const data = filing.data;
  const draft = fresh ?? data?.draft;

  if (!data) return <section>{filing.failure ? <Problem failure={filing.failure} retry={filing.reload} /> : <Loading />}</section>;

  return (
    <section data-testid="filing">
      <article className="sheet">
        <h2>{t.desk.filing}</h2>
        <p className="value">{t.task[data.task]}</p>
        <p className="soft">{t.desk.status[data.status]}</p>
        <Fields payload={data.payload} />
        <h3>{t.approve.attachments}</h3>
        <Attachments payload={data.payload} />
        {data.payload.declarations.length > 0 && (
          <>
            <h3>{t.approve.declarations}</h3>
            <ul className="lines">{data.payload.declarations.map((d) => <li key={d}>{t.statement[d]}</li>)}</ul>
          </>
        )}
      </article>

      {data.status === "RECEIVED" && (
        <>
          <button
            type="button"
            className="secondary"
            data-testid="make-draft"
            disabled={action.busy}
            onClick={() => action.run(async () => setFresh(await send<Draft>(`${base}/draft`, { letter_lang: letterLang })))}
          >
            {action.busy ? t.common.working : t.desk.makeDraft}
          </button>
          {action.failure && <Problem failure={action.failure} />}
          {draft && (
            <div className="draft" data-testid="draft">
              <p className="draft-mark">{t.desk.draftTitle}</p>
              <p>{t.desk.draftProposes[draft.proposed_outcome]}</p>
              {draft.reasons.map((r) => reasonText(t, lang, r)).filter(Boolean).length > 0 && (
                <>
                  <p className="label">{t.desk.reasons}</p>
                  <ul className="lines">
                    {draft.reasons.map((r, i) => {
                      const text = reasonText(t, lang, r);
                      return text && <li key={i}>{text}</li>;
                    })}
                  </ul>
                </>
              )}
              <p className="office-words">{draft.letter_text}</p>
              {role === "officer" && (
                <button type="button" className="secondary" data-testid="use-draft" onClick={() => { setLetter(draft.letter_text); if (draft.letter_lang) setLetterLang(draft.letter_lang); }}>
                  {t.desk.useDraft}
                </button>
              )}
            </div>
          )}

          {role === "clerk" ? (
            <p className="advice" data-testid="clerk-cannot-decide">{t.desk.clerk}</p>
          ) : (
            <form
              className="question"
              onSubmit={(event) => {
                event.preventDefault();
                if (!outcome || !letter.trim()) return;
                void action.run(async () => {
                  await send(`${base}/decision`, {
                    outcome,
                    letter_text: letter.trim(),
                    letter_lang: letterLang,
                    ...(note.trim() && { internal_note: note.trim() }),
                  });
                  onDecided();
                });
              }}
            >
              <h2>{t.desk.decide}</h2>
              <fieldset>
                <legend className="sr-only">{t.desk.decide}</legend>
                {(["ACCEPTED", "REFUSED"] as const).map((value) => (
                  <label key={value} className="tick">
                    <input type="radio" name="outcome" data-testid={`outcome-${value}`} checked={outcome === value} onChange={() => setOutcome(value)} />
                    <span>{t.desk.outcome[value]}</span>
                  </label>
                ))}
              </fieldset>
              <label htmlFor="letter">{t.desk.letter}</label>
              <textarea id="letter" data-testid="letter" rows={8} maxLength={5000} value={letter} onChange={(e) => setLetter(e.target.value)} />
              <label htmlFor="letter-lang">{t.desk.letterLang}</label>
              <select id="letter-lang" data-testid="letter-lang" value={letterLang} onChange={(e) => setLetterLang(e.target.value as "hi-IN" | "en-IN")}>
                <option value="hi-IN">हिन्दी</option>
                <option value="en-IN">English</option>
              </select>
              <label htmlFor="note">{t.desk.note}</label>
              <textarea id="note" data-testid="internal-note" rows={2} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} />
              <p className="soft">{t.desk.choose}</p>
              <button type="submit" data-testid="record-decision" disabled={action.busy || !outcome || !letter.trim()}>{t.desk.record}</button>
            </form>
          )}
        </>
      )}
    </section>
  );
}
