"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import { useLang } from "@/components/Language";
import { Confirm, Loading, Page, Problem } from "@/components/ui";
import { api, send, useAction, useLoad } from "@/lib/client";
import { approvalState } from "@/lib/shapes";
import { checkText, clockTime, day, eventStory, moveText, shortDay, when } from "@/lib/text";
import type { CaseDetail, Citizen, DocKind, Question } from "@/lib/types";

export function CaseView({ citizen, id }: { citizen: Citizen; id: string }) {
  const { t, lang } = useLang();
  const base = `/api/agent/${citizen}/cases/${encodeURIComponent(id)}`;
  const { data, failure, reload } = useLoad<CaseDetail>(base);
  const action = useAction();
  const [applied, setApplied] = useState(false);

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
          <Link className="button" href={`/${citizen}/approve/${approval.approval_id}`} data-testid="open-approval">
            {t.tell.review}
          </Link>
        )}
        <Listen src={`${base}/speech?lang=${lang === "hi" ? "hi-IN" : "en-IN"}`} />
      </section>

      {action.failure && <Problem failure={action.failure} />}
      {applied && <p className="done-note" role="status">{t.case.applied}</p>}

      {data.questions.length > 0 && (
        <section>
          <h2>{t.case.questions}</h2>
          {data.questions.map((question) => (
            question.code === "NEED_PAPER" || question.field === "service_periods" ? (
              <AddPaper
                key={question.question_id}
                citizen={citizen}
                doc={question.doc ?? "SERVICE_LETTER"}
                onAdded={reload}
                onNone={question.code === "NEED_PAPER" ? () => post("answers", { question_id: question.question_id, value: false }) : undefined}
              />
            ) : (
              <Ask key={question.question_id} question={question} busy={action.busy} onAnswer={(value) => post("answers", { question_id: question.question_id, value })} />
            )
          ))}
        </section>
      )}

      {data.warnings.filter((w) => w.result !== "PASS").length > 0 && (
        <section className="advice" data-testid="warnings">
          <h2>{t.case.warnings}</h2>
          <p>{t.case.warningNote}</p>
          {data.warnings.filter((w) => w.result !== "PASS").map((warning, i) => (
            <div key={`${warning.skill_id}-${i}`} data-testid="warning" data-result={warning.result}>
              <p>{warning.result === "FAIL" ? t.case.mayFail : t.case.cannotTell}</p>
              <p className="value">{checkText(t, lang, warning.check)}</p>
              {warning.moves.map((move, j) => (
                <div key={j} className="move">
                  <p>{moveText(t, move)}</p>
                  <button type="button" className="secondary" disabled={action.busy} data-testid="apply-fix" onClick={() => post("moves", { move }, () => setApplied(true))}>
                    {t.case.applyFix}
                  </button>
                </div>
              ))}
            </div>
          ))}
        </section>
      )}

      {data.receipt && (
        <section className="letter" data-testid="receipt">
          <h2>{t.case.receipt}</h2>
          <p className="stamp">{t.case.accepted}<span>{t.simulated}</span></p>
          <p>{t.officeName[data.receipt.decision.desk]}</p>
          <p className="soft">{t.case.decidedOn(day(lang, data.receipt.decision.decided_at))}</p>
          <h3>{t.case.officeLetter}</h3>
          <p className="office-words" lang={data.receipt.decision.letter_lang.slice(0, 2)}>{data.receipt.decision.letter_text}</p>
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

function Ask({ question, busy, onAnswer }: { question: Question; busy: boolean; onAnswer: (value: unknown) => void }) {
  const { t } = useLang();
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
      {question.declaration && <p className="value">{t.statement[question.declaration]}</p>}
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

function AddPaper({ citizen, doc, onAdded, onNone }: { citizen: Citizen; doc: DocKind; onAdded: () => Promise<void>; onNone?: () => void }) {
  const { t } = useLang();
  const [file, setFile] = useState<File | null>(null);
  const [added, setAdded] = useState(false);
  const action = useAction();
  return (
    <form
      className="question"
      data-testid="question"
      onSubmit={(event) => {
        event.preventDefault();
        if (!file) return;
        void action.run(async () => {
          const form = new FormData();
          form.append("file", file);
          form.append("kind", doc);
          await api(`/api/agent/${citizen}/papers`, { method: "POST", body: form });
          setAdded(true);
          await onAdded();
        });
      }}
    >
      <label htmlFor={`paper-${doc}`}>{t.question.needPaper(t.doc[doc])}</label>
      <input id={`paper-${doc}`} type="file" accept="image/jpeg,image/png,application/pdf" data-testid="paper-file" onChange={(e) => { setFile(e.target.files?.[0] ?? null); setAdded(false); }} />
      {action.failure && <Problem failure={action.failure} />}
      {added && <p className="done-note" role="status">{t.question.paperAdded}</p>}
      <button type="submit" data-testid="paper-submit" disabled={!file || action.busy}>{action.busy ? t.common.working : t.question.sendPaper}</button>
      {onNone && <button type="button" className="secondary" data-testid="answer-none" onClick={onNone}>{t.question.noPaper}</button>}
    </form>
  );
}
