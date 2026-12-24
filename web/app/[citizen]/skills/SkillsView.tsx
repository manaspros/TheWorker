"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useLang } from "@/components/Language";
import { SkillText } from "@/components/SkillText";
import { Confirm, Loading, Page, Problem } from "@/components/ui";
import { send, useAction, useLoad } from "@/lib/client";
import { approvalState, versionList } from "@/lib/shapes";
import type { Approval, Citizen, EvidenceCounts, SkillRow } from "@/lib/types";

export function SkillsView({ citizen }: { citizen: Citizen }) {
  const { t } = useLang();
  const router = useRouter();
  const base = `/api/agent/${citizen}`;
  const skills = useLoad<SkillRow[]>(`${base}/skills`);
  const approvals = useLoad<Approval[]>(`${base}/approvals`);
  const action = useAction();
  const [done, setDone] = useState(false);

  const act = (skillId: string, verb: "unpublish" | "rollback" | "revoke") =>
    action.run(async () => {
      setDone(false);
      await send(`${base}/skills/${skillId}/${verb}`);
      setDone(true);
      await skills.reload();
    });
  const publish = (skillId: string) =>
    action.run(async () => {
      const approval = await send<Approval>(`${base}/skills/${skillId}/publish`);
      router.push(`/${citizen}/approve/${approval.approval_id}`);
    });

  const waiting = approvals.data?.filter((a) => a.skill_id && approvalState(a) === "pending") ?? [];
  const counts = (e: EvidenceCounts) => (
    <ul className="lines">
      <li>{t.skills.acceptedAfterPass(e.accepted_after_pass)}</li>
      <li>{t.skills.caught(e.caught_before_filing)}</li>
      <li>{t.skills.contradicted(e.contradicted)}</li>
    </ul>
  );

  return (
    <Page citizen={citizen}>
      <h1>{t.skills.title}</h1>
      <p>{t.skills.intro}</p>

      {waiting.length > 0 && (
        <section className="ask-yes" data-testid="needs-yes">
          <h2>{t.skills.waiting}</h2>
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

      <div aria-live="polite">
        {action.failure && <Problem failure={action.failure} />}
        {done && !action.failure && <p className="done-note">{t.skills.done}</p>}
      </div>
      {skills.failure && <Problem failure={skills.failure} retry={skills.reload} stale={!!skills.data} />}
      {!skills.data && !skills.failure && <Loading />}
      {skills.data?.length === 0 && <p className="state" data-testid="empty">{t.skills.empty}</p>}

      {skills.data?.map((row) => {
        const id = row.skill.skill_id;
        const usable = row.status === "candidate" || row.status === "supported";
        const versions = versionList(row.versions);
        return (
          <article className="sheet" key={id} data-testid="skill" data-status={row.status}>
            <h2>{t.task[row.skill.task]}</h2>
            <p className="status" data-status={row.status}>{t.skills.status[row.status]}</p>
            <p className="soft">{t.skills.origin[row.origin]}</p>
            <p className="soft">{row.published ? t.skills.published : row.active ? t.skills.inUse : t.skills.notInUse}</p>
            <SkillText skill={row.skill} />
            <p className="label">{t.skills.evidence}</p>
            {counts(row.evidence)}
            {row.claimed_evidence && (
              <>
                <p className="label">{t.skills.claimed}</p>
                <div className="soft">{counts(row.claimed_evidence)}</div>
              </>
            )}
            {versions.length > 0 && (
              <details>
                <summary>{t.skills.versions}</summary>
                <ul className="lines">
                  {versions.map((v) => (
                    <li key={v.version}>
                      {t.skills.version(v.version)}
                      {v.status && v.status in t.skills.status && `: ${t.skills.status[v.status as SkillRow["status"]]}`}
                    </li>
                  ))}
                </ul>
              </details>
            )}
            <div className="actions">
              {usable && !row.published && (
                <button type="button" className="secondary" data-testid="skill-publish" disabled={action.busy} onClick={() => publish(id)}>
                  {t.skills.publish}
                </button>
              )}
              {row.published && (
                <button type="button" className="secondary" data-testid="skill-unpublish" disabled={action.busy} onClick={() => act(id, "unpublish")}>
                  {t.skills.unpublish}
                </button>
              )}
              {row.skill.version > 1 && row.status !== "revoked" && (
                <Confirm testid="skill-rollback" label={t.skills.rollback} question={t.skills.rollbackAsk} yes={t.skills.confirm} busy={action.busy} onYes={() => act(id, "rollback")} />
              )}
              {row.status !== "revoked" && (
                <Confirm testid="skill-revoke" label={t.skills.revoke} question={t.skills.revokeAsk} yes={t.skills.confirm} busy={action.busy} onYes={() => act(id, "revoke")} />
              )}
            </div>
          </article>
        );
      })}
    </Page>
  );
}
