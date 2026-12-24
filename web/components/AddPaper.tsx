"use client";

import { useId, useState, type ReactNode } from "react";
import { api, useAction } from "@/lib/client";
import type { Citizen, DocKind } from "@/lib/types";
import { useLang } from "./Language";
import { Problem } from "./ui";

/** Choose a photo or file and give it to the helper, right where it is needed. */
export function AddPaper({
  citizen, doc, label, testid, onAdded, children,
}: {
  citizen: Citizen;
  doc: DocKind;
  label: string;
  /** `question` for one the case waits on, `warning-paper` beside a warning. */
  testid: "question" | "warning-paper";
  onAdded: () => Promise<void>;
  children?: ReactNode;
}) {
  const { t } = useLang();
  const [file, setFile] = useState<File | null>(null);
  const [added, setAdded] = useState(false);
  const action = useAction();
  const id = useId();
  return (
    <form
      className="question"
      data-testid={testid}
      onSubmit={(event) => {
        event.preventDefault();
        if (!file) return;
        void action.run(async () => {
          const form = new FormData();
          form.append("file", file);
          form.append("kind", doc);
          await api(`/api/agent/${citizen}/papers`, { method: "POST", body: form });
          await onAdded();
          setAdded(true);
        });
      }}
    >
      <label htmlFor={id}>{label}</label>
      <input id={id} type="file" accept="image/jpeg,image/png,application/pdf" data-testid="paper-file" onChange={(e) => { setFile(e.target.files?.[0] ?? null); setAdded(false); }} />
      {action.failure && <Problem failure={action.failure} />}
      {added && <p className="done-note" role="status">{t.question.paperAdded}</p>}
      <button type="submit" data-testid="paper-submit" disabled={!file || action.busy}>{action.busy ? t.common.working : t.question.sendPaper}</button>
      {children}
    </form>
  );
}
