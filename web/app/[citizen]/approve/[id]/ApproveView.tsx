"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Attachments, Fields } from "@/components/Filing";
import { useLang } from "@/components/Language";
import { Warnings } from "@/components/Warnings";
import { SkillText } from "@/components/SkillText";
import { Loading, Page, Problem } from "@/components/ui";
import { send, useAction, useLoad } from "@/lib/client";
import { approvalState, previewPayload, previewSkill, previousFiling, timeLeft } from "@/lib/shapes";
import { statementText, when } from "@/lib/text";
import type { Approval, CaseDetail, Citizen } from "@/lib/types";

export function ApproveView({ citizen, id, was }: { citizen: Citizen; id: string; was?: string }) {
  const { t, lang } = useLang();
  const base = `/api/agent/${citizen}`;
  const approvals = useLoad<Approval[]>(`${base}/approvals`, 3000);
  const [answered, setAnswered] = useState<{ approval: Approval; yes: boolean } | null>(null);
  const [first, setFirst] = useState<Approval>();
  const [readHash, setReadHash] = useState<string>();
  const [ticked, setTicked] = useState<{ hash: string; on: string[] }>({ hash: "", on: [] });
  const action = useAction();

  const asked = approvals.data?.find((a) => a.approval_id === id) ?? first;
  const listed = approvals.data?.find((a) => a.approval_id === id);
  // A changed draft voids the old approval and asks again under a new one.
  const replacement =
    asked && (!listed || approvalState(listed) !== "pending")
      ? approvals.data?.find(
          (a) =>
            a.approval_id !== asked.approval_id && a.action === asked.action && a.case_id === asked.case_id &&
            a.skill_id === asked.skill_id && approvalState(a) === "pending",
        )
      : undefined;
  const current = answered?.approval ?? replacement ?? listed ?? asked;
  if (current && !first) setFirst(current);

  const caseId = current?.case_id;
  const detail = useLoad<CaseDetail>(caseId ? `${base}/cases/${encodeURIComponent(caseId)}` : null);
  const remaining = useRemaining(current?.expires_at, current?.now);
  const reloadDetail = detail.reload;
  // A new form has new warnings and new sources.
  useEffect(() => {
    if (current?.payload_hash) void reloadDetail();
  }, [current?.payload_hash, reloadDetail]);

  const back = (
    <Link className="button secondary" href={caseId ? `/${citizen}/cases/${caseId}` : `/${citizen}/skills`} data-testid="approve-back">
      {t.common.back}
    </Link>
  );

  if (!current) {
    return (
      <Page citizen={citizen}>
        {approvals.failure ? (
          <Problem failure={approvals.failure} retry={approvals.reload} />
        ) : approvals.data ? (
          <p className="state" data-testid="empty">{t.common.notFound}</p>
        ) : (
          <Loading />
        )}
        <p><Link href={`/${citizen}`}>{t.common.back}</Link></p>
      </Page>
    );
  }

  const state = approvalState(current);
  // Voided by a change, and the new one has not arrived yet.
  if (!answered && current.status === "SUPERSEDED") {
    return (
      <Page citizen={citizen}>
        <p className="outcome" role="status" data-testid="preparing">{t.approve.preparing}</p>
        <Loading />
        {back}
      </Page>
    );
  }
  if (answered || state !== "pending") {
    const isFiling = !!current.case_id;
    const message = answered
      ? answered.yes ? (isFiling ? t.approve.sent : t.approve.agreed) : t.approve.declined
      : state === "expired" ? t.approve.expired : state === "declined" ? t.approve.declined : t.approve.used;
    return (
      <Page citizen={citizen}>
        <p className="outcome" role="status" data-testid="approve-result">{message}</p>
        {back}
      </Page>
    );
  }

  const filing = previewPayload(current.preview);
  // The form this one replaced: the one in the link, or the one that changed while on screen.
  const old = approvals.data?.find((a) => a.approval_id === was) ?? (replacement ? asked : undefined);
  const previous = !filing ? null : old ? previewPayload(old.preview) : previousFiling(approvals.data ?? [], current);
  const warned = !!filing && !!detail.data?.warnings.some((w) => w.result !== "PASS");
  // Which paper said what is part of what is being agreed to, so it is waited for.
  const sourcesComing = !!filing && !detail.data && !detail.failure;
  const skill = filing ? null : previewSkill(current.preview);
  const hash = current.payload_hash;
  const changed = (!!old && old.payload_hash !== hash) || (!!first && first.payload_hash !== hash);
  const unread = changed && readHash !== hash;
  const ticks = ticked.hash === hash ? ticked.on : [];
  const declarations = filing?.declarations ?? [];
  const allTicked = declarations.every((d) => ticks.includes(d));
  const yesLabel =
    current.action === "PUBLISH_SKILL" ? t.approve.yesPublish : current.action === "ACTIVATE_SKILL" ? t.approve.yesUse : warned ? t.approve.asIs : t.approve.yesSend;

  // The hash sent is the one for what is on screen, never a fresher one.
  const answer = (yes: boolean) =>
    action.run(async () => {
      try {
        await send(`${base}/approvals/${encodeURIComponent(current.approval_id)}/${yes ? "grant" : "deny"}`, yes ? { payload_hash: hash } : {});
      } catch (error) {
        await approvals.reload();
        throw error;
      }
      setAnswered({ approval: current, yes });
    });

  return (
    <Page citizen={citizen}>
      {approvals.failure && <Problem failure={approvals.failure} retry={approvals.reload} stale />}
      <h1>{filing || !skill ? t.approve.title : t.approve.titleSkill}</h1>
      <p>{t.approve.action[current.action]}</p>

      <div aria-live="assertive">
        {changed && (
          <div className="changed-banner" data-testid="draft-changed">
            <p>{t.approve.draftChanged}</p>
            {unread && (
              <button type="button" className="secondary" data-testid="read-new" onClick={() => setReadHash(hash)}>
                {t.approve.readNew}
              </button>
            )}
          </div>
        )}
      </div>

      {filing && (
        <article className="sheet" data-testid="preview">
          <header>
            <p className="label">{t.approve.to}</p>
            <p className="value">{t.officeName[filing.desk]}</p>
            <p>{t.task[filing.task]}</p>
            <p className="soft">{t.approve.edition(filing.edition)}</p>
          </header>
          <h2>{t.approve.fields}</h2>
          {sourcesComing ? <Loading /> : <Fields payload={filing} sources={detail.data?.field_sources} previous={previous} />}
          {!previous && current.action !== "FILE" && <p className="soft">{t.approve.nothingChanged}</p>}
          <h2>{t.approve.attachments}</h2>
          <Attachments payload={filing} previous={previous} />
          {declarations.length > 0 && (
            <fieldset data-testid="declarations">
              <legend>{t.approve.declarations}</legend>
              <p className="soft">{t.approve.declarationHelp}</p>
              {declarations.map((d) => (
                <label key={d} className="tick">
                  <input
                    type="checkbox"
                    data-testid={`declaration-${d}`}
                    checked={ticks.includes(d)}
                    onChange={(e) => setTicked({ hash, on: e.target.checked ? [...ticks, d] : ticks.filter((x) => x !== d) })}
                  />
                  <span>{statementText(t, lang, d, filing)}</span>
                </label>
              ))}
            </fieldset>
          )}
        </article>
      )}
      {skill && (
        <article className="sheet" data-testid="preview">
          <p className="value">{t.task[skill.task]}</p>
          <SkillText skill={skill} />
        </article>
      )}
      {!filing && !skill && <p className="problem" role="alert">{t.approve.unreadable}</p>}

      {filing && detail.data && (
        <Warnings citizen={citizen} detail={detail.data} onRedraft={async () => { await Promise.all([approvals.reload(), detail.reload()]); }} />
      )}

      <section className="decide">
        <p data-testid="time-left">
          {remaining ? t.approve.timeLeft(duration(t, remaining)) + " " : ""}
          {t.approve.until(when(lang, current.expires_at))}
        </p>
        {action.failure && <Problem failure={action.failure} />}
        {!allTicked && <p className="soft">{t.approve.tickFirst}</p>}
        <button type="button" data-testid="approve-yes" disabled={action.busy || unread || sourcesComing || !allTicked || (!filing && !skill)} onClick={() => answer(true)}>
          {action.busy ? t.common.working : yesLabel}
        </button>
        <button type="button" className="secondary" data-testid="approve-no" disabled={action.busy} onClick={() => answer(false)}>
          {t.approve.notNow}
        </button>
      </section>
    </Page>
  );
}

/** Ticks forward from the moment the agent's `now` arrived; the service has the final word. */
function useRemaining(expires: string | undefined, agentNow: string | undefined) {
  const [left, setLeft] = useState<number | null>(null);
  useEffect(() => {
    if (!expires) return;
    // performance.now, so that changing the phone's clock while reading changes nothing.
    const received = performance.now();
    const tick = () => setLeft(timeLeft(expires, agentNow, performance.now() - received, Date.now()));
    const first = setTimeout(tick, 0);
    const timer = setInterval(tick, 30_000);
    return () => {
      clearTimeout(first);
      clearInterval(timer);
    };
  }, [expires, agentNow]);
  return left;
}

function duration(t: ReturnType<typeof useLang>["t"], ms: number): string {
  const minutes = Math.ceil(ms / 60_000);
  if (minutes < 60) return t.approve.minutes(minutes);
  const hours = Math.round(minutes / 60);
  return hours < 48 ? t.approve.hours(hours) : t.approve.days(Math.floor(hours / 24));
}
