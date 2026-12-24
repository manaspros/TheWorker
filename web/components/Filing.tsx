"use client";

import { day, fieldValue } from "@/lib/text";
import type { DocKind, FieldName, FilingPayload } from "@/lib/types";
import { useLang } from "./Language";

/** The filled form, line by line: what it says, which paper said it, and what is different. */
export function Fields({
  payload, sources, previous,
}: {
  payload: FilingPayload;
  sources?: Partial<Record<FieldName, DocKind>>;
  previous?: FilingPayload | null;
}) {
  const { t, lang } = useLang();
  const names = (Object.keys(t.field) as FieldName[]).filter((name) => payload.fields[name] !== undefined);
  return (
    <dl className="form-lines">
      {names.map((name) => {
        const before = previous?.fields[name];
        const changed = before !== undefined && JSON.stringify(before) !== JSON.stringify(payload.fields[name]);
        const source = sources?.[name];
        return (
          <div key={name} data-testid={`field-${name}`} data-changed={changed || undefined}>
            <dt>{t.field[name]}</dt>
            <dd className="value">{fieldValue(t, lang, name, payload.fields[name]!)}</dd>
            {changed && (
              <dd className="changed">
                <strong>{t.approve.changed}</strong>
                <span className="was">{t.approve.was} {fieldValue(t, lang, name, before)}</span>
              </dd>
            )}
            {sources && <dd className="source">{source ? t.approve.from(t.doc[source]) : t.approve.fromYou}</dd>}
          </div>
        );
      })}
    </dl>
  );
}

export function Attachments({ payload, previous }: { payload: FilingPayload; previous?: FilingPayload | null }) {
  const { t, lang } = useLang();
  if (payload.attachments.length === 0) return <p>{t.approve.noAttachments}</p>;
  return (
    <ul className="lines" data-testid="attachments">
      {payload.attachments.map((paper) => (
        <li key={paper.sha256}>
          {t.doc[paper.kind]}
          {paper.issued_on && <span className="soft">, {t.approve.issued(day(lang, paper.issued_on))}</span>}
          {previous && !previous.attachments.some((old) => old.sha256 === paper.sha256) && (
            <strong className="tag">{t.approve.newPaper}</strong>
          )}
        </li>
      ))}
    </ul>
  );
}
