"use client";

import { useState } from "react";
import { api, send, useAction } from "@/lib/client";
import { fixesFor, plainMove } from "@/lib/fixes";
import { checkText, moveText, statementText } from "@/lib/text";
import type { CaseDetail, Citizen, Move, Warning } from "@/lib/types";
import { AddPaper } from "./AddPaper";
import { useLang } from "./Language";
import { Problem } from "./ui";

/**
 * Advice from learned checks, with the ways out in order of honesty: a paper, a value from a
 * paper already given, and only then a statement. Sending as it is stays open.
 */
export function Warnings({
  citizen, detail, onRedraft,
}: {
  citizen: Citizen;
  detail: CaseDetail;
  /** The form changed; `was` is the approval that no longer counts. */
  onRedraft: (was: string | null, moved?: boolean) => Promise<void> | void;
}) {
  const { t } = useLang();
  const shown = detail.warnings.filter((w) => w.result !== "PASS");
  if (shown.length === 0) return null;
  return (
    <section className="advice" data-testid="warnings">
      <h2>{t.case.warnings}</h2>
      <p>{t.case.warningNote}</p>
      {shown.map((warning, i) => (
        <One key={`${warning.skill_id}-${i}`} citizen={citizen} detail={detail} warning={warning} onRedraft={onRedraft} />
      ))}
    </section>
  );
}

function One({
  citizen, detail, warning, onRedraft,
}: {
  citizen: Citizen;
  detail: CaseDetail;
  warning: Warning;
  onRedraft: (was: string | null, moved?: boolean) => Promise<void> | void;
}) {
  const { t, lang } = useLang();
  const action = useAction();
  const [ticked, setTicked] = useState<string[]>([]);
  const fixes = fixesFor(warning);
  const { paper, takes } = fixes;
  // A statement that an open question already asks for is not asked for twice.
  const statements = fixes.statements.filter((d) => !detail.questions.some((q) => q.declaration === d));
  const base = `/api/agent/${citizen}/cases/${encodeURIComponent(detail.case_id)}`;
  const was = detail.approval?.approval_id ?? null;

  const apply = async (move: Move) => {
    await send(`${base}/moves`, { move: plainMove(move) });
    await onRedraft(was, true);
  };

  // The agent prepares the form again by itself when the paper is one the form can use.
  const paperAdded = async () => {
    const after = await api<CaseDetail>(base);
    await onRedraft(after.approval?.approval_id === was ? null : was);
  };

  return (
    <div className="warning" data-testid="warning" data-result={warning.result}>
      <p>{warning.result === "FAIL" ? t.case.mayFail : t.case.cannotTell}</p>
      <p className="value">{checkText(t, lang, warning.check)}</p>

      {paper && <AddPaper citizen={citizen} doc={paper} label={t.case.addPaper(t.doc[paper])} testid="warning-paper" onAdded={paperAdded} />}

      {takes.map((move, j) => (
        <div key={j} className="move">
          <p>{moveText(t, move)}</p>
          <button type="button" className="secondary" disabled={action.busy} data-testid="apply-fix" data-move={move.move} onClick={() => action.run(() => apply(move))}>
            {t.case.applyFix}
          </button>
        </div>
      ))}

      {statements.map((declaration) => (
        <div key={declaration} className="move">
          <p>{t.case.orState}</p>
          <label className="tick">
            <input
              type="checkbox"
              data-testid="warning-statement"
              checked={ticked.includes(declaration)}
              onChange={(e) => setTicked(e.target.checked ? [...ticked, declaration] : ticked.filter((d) => d !== declaration))}
            />
            <span>{statementText(t, lang, declaration, detail.draft)}</span>
          </label>
          <button
            type="button"
            className="secondary"
            data-testid="apply-fix"
            data-move="ADD_DECLARATION"
            disabled={action.busy || !ticked.includes(declaration)}
            onClick={() => action.run(() => apply({ move: "ADD_DECLARATION", declaration }))}
          >
            {t.case.addStatement}
          </button>
        </div>
      ))}
      {action.failure && <Problem failure={action.failure} />}
    </div>
  );
}
