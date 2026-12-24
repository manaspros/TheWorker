"use client";

import Link from "next/link";
import { Fragment, useRef, useState } from "react";
import { AddPaper } from "@/components/AddPaper";
import { Warnings } from "@/components/Warnings";
import { useLang } from "@/components/Language";
import { Confirm, Loading, Page, Problem } from "@/components/ui";
import { send, useAction, useLoad } from "@/lib/client";
import { approvalState } from "@/lib/shapes";
import { clockTime, day, eventStory, shortDay, statementText, when } from "@/lib/text";
import type { CaseDetail, Citizen, FilingPayload, OfficeLetter, Question } from "@/lib/types";

export function CaseView({ citizen, id }: { citizen: Citizen; id: string }) {
  const { t, lang } = useLang();
  const base = `/api/agent/${citizen}/cases/${encodeURIComponent(id)}`;
  const { data, failure, reload } = useLoad<CaseDetail>(base);
  const action = useAction();
  const [applied, setApplied] = useState(false);
  const [replaced, setReplaced] = useState<string | null>(null);

  if (!data) {
    return (
      <Page citizen={citizen}>
        {failure ? <Problem failure={failure} retry={reload} /> : <Loading />}
        <p><Link href={`/${citizen}`}>{t.common.back}</Link></p>
      </Page>
    );
  }

  const post = (path: string, body: unknown, after?: () => void) =>
    action.run(async () => {
      await send(`${base}/${path}`, body);
      after?.();
      await reload();
    });
  const approval = data.approval && approvalState(data.approval) === "pending" ? data.approval : null;
  const open = data.state !== "DONE" && data.state !== "CANCELLED";

  return (
    <Page citizen={citizen}>
      {failure && <Problem failure={failure} retry={reload} stale />}
      <p><Link href={`/${citizen}`} data-testid="back">{t.common.back}</Link></p>
      <h1>{t.task[data.task]}</h1>

      <section className="now" data-testid="case-state" data-state={data.state}>
        <h2>{t.state[data.state]}</h2>
        <p>{t.next[data.state]}</p>
        {data.next_wake_at && open && <p className="soft" data-testid="next-wake">{t.case.nextLook(when(lang, data.next_wake_at))}</p>}
        {approval && (
          <Link className="button" href={`/${citizen}/approve/${approval.approval_id}${replaced && replaced !== approval.approval_id ? `?was=${replaced}` : ""}`} data-testid="open-approval">
            {t.tell.review}
          </Link>
        )}
        <Listen src={`${base}/speech?lang=${lang === "hi" ? "hi-IN" : "en-IN"}`} />
      </section>

      {action.failure && <Problem failure={action.failure} />}
      {applied && <p className="done-note" role="status">{replaced ? (approval ? t.approve.draftChanged : t.approve.preparing) : t.case.applied}</p>}

      <Warnings citizen={citizen} detail={data} onRedraft={async (was, moved) => { setReplaced(was); setApplied(!!was || !!moved); await reload(); }} />

      {data.questions.length > 0 && (
        <section>
          <h2>{t.case.questions}</h2>
          {data.questions.map((question) => {
            const answer = (value: unknown) => post("answers", { question_id: question.question_id, value });
            const paper = question.doc ?? (question.field === "service_periods" ? "SERVICE_LETTER" : null);
            return (
              <Fragment key={question.question_id}>
                {paper && (
                  <AddPaper
                    citizen={citizen}
                    doc={paper}
                    testid="question"
                    label={t.question.needPaper(t.doc[paper])}
                    onAdded={reload}
                  >
                    {question.code === "NEED_PAPER" && (
                      <button type="button" className="secondary" data-testid="answer-none" onClick={() => answer(false)}>{t.question.noPaper}</button>
                    )}
                  </AddPaper>
                )}
                {question.code !== "NEED_PAPER" && question.field !== "service_periods" && (
                  <Ask question={question} draft={data.draft} busy={action.busy} onAnswer={answer} />
                )}
              </Fragment>
            );
          })}
        </section>
      )}

      {data.letter && <Letter letter={data.letter} />}

      {data.receipt && (
        <section className="letter" data-testid="receipt">
          <h2>{t.case.receipt}</h2>
          <p className="stamp">{t.case.accepted}<span>{t.simulated}</span></p>
          <p>{t.officeName[data.receipt.decision.desk]}</p>
          <p className="soft">{t.case.decidedOn(day(lang, data.receipt.decision.decided_at))}</p>
          {/* The same words are not shown twice when this is also the newest letter. */}
          {data.letter?.text !== data.receipt.decision.letter_text && (
            <>
              <h3>{t.case.officeLetter}</h3>
              <p className="office-words" lang={data.receipt.decision.letter_lang.slice(0, 2)}>{data.receipt.decision.letter_text}</p>
            </>
          )}
        </section>
      )}

      <h2>{t.case.history}</h2>
      <ol className="ledger" data-testid="timeline">
        {[...data.timeline].reverse().map((entry, i) => {
          const story = eventStory(t, lang, entry);
          return (
            <li key={`${entry.at}-${entry.code}-${i}`} data-code={entry.code}>
              <time dateTime={entry.at}>
                {shortDay(lang, entry.at)}
                <span>{clockTime(lang, entry.at)}</span>
              </time>
              <div>
                <p>{story.text}</p>
                {story.detail.map((line, j) => <p key={j} className="soft">{line}</p>)}
                {story.letter && <p className="office-words quoted" lang={story.letter.lang}>{story.letter.text}</p>}
              </div>
            </li>
          );
        })}
      </ol>

      {open && (
        <Confirm testid="cancel-case" label={t.case.stop} question={t.case.stopAsk} yes={t.case.stopYes} busy={action.busy} onYes={() => post("cancel", {})} />
      )}
    </Page>
  );
}

function Letter({ letter }: { letter: OfficeLetter }) {
  const { t } = useLang();
  const { translation } = letter;
  return (
    <section className="letter" data-testid="office-letter">
      <h2>{t.case.officeLetter}</h2>
      {translation && (
        <>
          <p className="translation-mark" data-testid="letter-translation-mark">{t.case.machineTranslation}</p>
          <p className="office-words" lang={translation.lang.slice(0, 2)} data-testid="letter-translation">{translation.text}</p>
        </>
      )}
      <p className={translation ? "office-words original" : "office-words"} lang={letter.lang.slice(0, 2)} data-testid="letter-original">{letter.text}</p>
    </section>
  );
}

function Listen({ src }: { src: string }) {
  const { t } = useLang();
  const audio = useRef<HTMLAudioElement | null>(null);
  const [playing, setPlaying] = useState(false);
  const [failed, setFailed] = useState(false);

  const toggle = () => {
    if (playing) {
      audio.current?.pause();
      return setPlaying(false);
    }
    setFailed(false);
    const next = new Audio(src);
    next.onended = () => setPlaying(false);
    audio.current = next;
    setPlaying(true);
    next.play().catch(() => {
      setPlaying(false);
      setFailed(true);
    });
  };

  return (
    <>
      <button type="button" className="secondary" aria-pressed={playing} data-testid="listen" onClick={toggle}>
        {playing ? t.case.listenStop : t.case.listen}
      </button>
      {failed && <p role="alert">{t.case.listenFailed}</p>}
    </>
  );
}

function Ask({ question, draft, busy, onAnswer }: { question: Question; draft?: FilingPayload | null; busy: boolean; onAnswer: (value: unknown) => void }) {
  const { t, lang } = useLang();
  const [text, setText] = useState("");
  const id = `q-${question.question_id}`;
  const field = question.field;
  const codes = t.question as Record<string, unknown>;
  const about = typeof codes[question.code] === "string" ? (codes[question.code] as string) : null;
  const labels = t.question.choice as Record<string, string>;
  const choices = question.choices?.filter((choice) => choice in labels) ?? [];
  const yesNo = !!question.declaration || field === "fee_concession";
  const typed = !yesNo && !question.choices;
  const numeric = field === "claim_amount" || field === "passbook_balance";

  const prompt = question.declaration
    ? t.question.declaration
    : (about ?? (field ? (yesNo ? t.question.fieldYesNo : t.question.fieldValue)(t.field[field]) : t.question.other));

  return (
    <form
      className="question"
      data-testid="question"
      onSubmit={(event) => {
        event.preventDefault();
        if (typed && text.trim()) onAnswer(numeric ? Number(text) : text.trim());
      }}
    >
      {question.declaration && <p className="value">{statementText(t, lang, question.declaration, draft)}</p>}
      {typed ? (
        <>
          <label htmlFor={id}>{prompt}</label>
          <input id={id} data-testid="answer-input" type={numeric ? "number" : "text"} inputMode={numeric ? "numeric" : "text"} maxLength={120} value={text} onChange={(e) => setText(e.target.value)} />
          <button type="submit" disabled={busy || !text.trim()} data-testid="answer-submit">{t.case.answer}</button>
        </>
      ) : (
        <>
          <p>{prompt}</p>
          <div className="actions">
            {yesNo ? (
              <>
                <button type="button" className="secondary" disabled={busy} data-testid="answer-yes" onClick={() => onAnswer(true)}>{t.common.yes}</button>
                <button type="button" className="secondary" disabled={busy} data-testid="answer-no" onClick={() => onAnswer(false)}>{t.common.no}</button>
              </>
            ) : (
              choices.map((choice) => (
                <button key={choice} type="button" className="secondary" disabled={busy} data-testid={`answer-${choice}`} onClick={() => onAnswer(choice)}>
                  {labels[choice]}
                </button>
              ))
            )}
          </div>
        </>
      )}
    </form>
  );
}
