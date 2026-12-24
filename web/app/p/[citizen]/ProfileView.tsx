"use client";

import Link from "next/link";
import { useState } from "react";
import { useLang } from "@/components/Language";
import { SkillText } from "@/components/SkillText";
import { Loading, Page, Problem } from "@/components/ui";
import { send, useAction, useLoad } from "@/lib/client";
import { CITIZENS, type Citizen, type PublicProfile, type Task } from "@/lib/types";

export function ProfileView({ citizen }: { citizen: Citizen }) {
  const { t } = useLang();
  const { data, failure, reload } = useLoad<PublicProfile>(`/api/agent/${citizen}/public/profile`, 0);
  // The same three choices on every profile, so the list says nothing about whose page this is.
  const [mine, setMine] = useState<Citizen | "">("");
  const [task, setTask] = useState<Task>("PF_WITHDRAWAL");
  const [sent, setSent] = useState(false);
  const action = useAction();
  const same = mine === citizen;

  return (
    <Page citizen={citizen} area="profile">
      <h1>{t.profile.title}</h1>
      <p>{t.profile.intro}</p>
      {failure && <Problem failure={failure} retry={reload} />}
      {!data && !failure && <Loading />}
      {data && <p className="soft" data-testid="agent-handle">{t.profile.handle(data.agent_handle)}</p>}
      {data?.skills.length === 0 && <p className="state" data-testid="empty">{t.profile.empty}</p>}
      {data?.skills.map((shared) => (
        <article className="sheet" key={shared.skill.skill_id} data-testid="public-skill">
          <h2>{t.task[shared.skill.task]}</h2>
          <p className="status" data-status={shared.status}>{t.skills.status[shared.status]}</p>
          <SkillText skill={shared.skill} />
          <ul className="lines">
            <li>{t.skills.acceptedAfterPass(shared.evidence.accepted_after_pass)}</li>
            <li>{t.skills.caught(shared.evidence.caught_before_filing)}</li>
            <li>{t.skills.contradicted(shared.evidence.contradicted)}</li>
          </ul>
        </article>
      ))}

      {!!data?.skills.length && (
        <form
          className="question"
          onSubmit={(event) => {
            event.preventDefault();
            if (!mine || same) return;
            void action.run(async () => {
              setSent(false);
              await send(`/api/agent/${mine}/peers/request-skill`, { peer: citizen, task });
              setSent(true);
            });
          }}
        >
          <h2>{t.profile.requestTitle}</h2>
          <p>{t.profile.requestHelp}</p>
          <label htmlFor="mine">{t.profile.mine}</label>
          <select id="mine" data-testid="request-agent" value={mine} onChange={(e) => { setMine(e.target.value as Citizen | ""); setSent(false); }}>
            <option value="">{t.profile.choose}</option>
            {CITIZENS.map((c) => <option key={c} value={c}>{t.home.person[c]}</option>)}
          </select>
          <label htmlFor="task">{t.profile.forTask}</label>
          <select id="task" data-testid="request-task" value={task} onChange={(e) => setTask(e.target.value as Task)}>
            {(Object.keys(t.task) as Task[]).map((k) => <option key={k} value={k}>{t.task[k]}</option>)}
          </select>
          {same && <p role="alert">{t.profile.same}</p>}
          {action.failure && <Problem failure={action.failure} />}
          <button type="submit" data-testid="request-skill" disabled={!mine || same || action.busy}>{t.profile.request}</button>
          <div aria-live="polite">
            {sent && mine && (
              <p className="done-note" data-testid="request-sent">
                {t.profile.requested} <Link href={`/${mine}/skills`}>{t.profile.seeSkills}</Link>
              </p>
            )}
          </div>
        </form>
      )}
    </Page>
  );
}
