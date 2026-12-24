"use client";

import Link from "next/link";
import { useState } from "react";
import { useLang } from "@/components/Language";
import { Loading, Page, Problem } from "@/components/ui";
import { TalkButton } from "@/components/TalkButton";
import { api, send, useAction, useLoad } from "@/lib/client";
import { approvalState } from "@/lib/shapes";
import type { Approval, CaseSummary, Citizen, Told } from "@/lib/types";

export function Home({ citizen }: { citizen: Citizen }) {
  const { t } = useLang();
  const base = `/api/agent/${citizen}`;
  const cases = useLoad<CaseSummary[]>(`${base}/cases`);
  const approvals = useLoad<Approval[]>(`${base}/approvals`);
  const [text, setText] = useState("");
  const [told, setTold] = useState<Told | null>(null);
  const { busy, failure, run } = useAction();

  const tell = (request: () => Promise<Told>) =>
    run(async () => {
      setTold(null);
      setTold(await request());
      setText("");
      await cases.reload();
    });

  const speak = (audio: Blob) => {
    const form = new FormData();
    form.append("audio", audio, `speech.${audio.type.includes("mp4") ? "mp4" : "webm"}`);
    return tell(() => api<Told>(`${base}/tell/voice`, { method: "POST", body: form }));
  };

  const waiting = approvals.data?.filter((a) => approvalState(a) === "pending") ?? [];
  const open = cases.data?.filter((c) => c.state !== "DONE" && c.state !== "CANCELLED") ?? [];
  const closed = cases.data?.filter((c) => c.state === "DONE" || c.state === "CANCELLED") ?? [];

  const row = (item: CaseSummary) => (
    <li key={item.case_id}>
      <Link href={`/${citizen}/cases/${item.case_id}`} data-testid="case-link" data-task={item.task} data-state={item.state}>
        <span className="file-name">{t.task[item.task]}</span>
        <span className="file-state">{t.state[item.state]}</span>
        <span className="soft">{t.next[item.state]}</span>
      </Link>
    </li>
  );

  return (
    <Page citizen={citizen}>
      {waiting.length > 0 && (
        <section className="ask-yes" data-testid="needs-yes">
          <h2>{t.tell.needsYes}</h2>
          <ul>
            {waiting.map((item) => (
              <li key={item.approval_id}>
                <p>{t.approve.action[item.action]}</p>
                <Link className="button" href={`/${citizen}/approve/${item.approval_id}`} data-testid="approval-link" data-action={item.action}>
                  {t.tell.review}
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}

      <h1>{t.tell.title}</h1>
      <TalkButton busy={busy} onAudio={speak} />

      <form
        className="type-box"
        onSubmit={(event) => {
          event.preventDefault();
          if (text.trim()) void tell(() => send<Told>(`${base}/tell`, { text: text.trim() }));
        }}
      >
        <label htmlFor="tell-text">{t.tell.typeLabel}</label>
        <textarea id="tell-text" data-testid="tell-text" rows={2} maxLength={500} placeholder={t.tell.typeExample} value={text} onChange={(e) => setText(e.target.value)} />
        <button type="submit" data-testid="tell-submit" disabled={busy || !text.trim()}>{busy ? t.tell.sending : t.tell.start}</button>
      </form>

      <div aria-live="polite">
        {failure && <Problem failure={failure} />}
        {told && (
          <section className="heard" data-testid="heard">
            <h2>{t.tell.heard}</h2>
            <blockquote lang={told.lang.slice(0, 2)}>{told.heard}</blockquote>
            {told.brain === "rules" && <p className="soft">{t.tell.fallback}</p>}
            {told.case_id && (
              <Link className="button secondary" href={`/${citizen}/cases/${told.case_id}`} data-testid="heard-open-case">
                {t.tell.openCase}
              </Link>
            )}
          </section>
        )}
      </div>

      <h2>{t.tell.yourWork}</h2>
      {cases.failure && <Problem failure={cases.failure} retry={cases.reload} stale={!!cases.data} />}
      {!cases.data && !cases.failure && <Loading />}
      {cases.data?.length === 0 && <p className="state" data-testid="empty">{t.tell.noWork}</p>}
      {open.length > 0 && <ul className="files">{open.map(row)}</ul>}
      {!!cases.data?.length && open.length === 0 && <p className="state">{t.tell.noOpenWork}</p>}
      {closed.length > 0 && (
        <>
          <h2>{t.tell.finished}</h2>
          <ul className="files done">{closed.map(row)}</ul>
        </>
      )}
    </Page>
  );
}
