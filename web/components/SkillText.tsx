"use client";

import { checkText, day, moveText } from "@/lib/text";
import type { SkillBody } from "@/lib/types";
import { useLang } from "./Language";

/** A learned check in ordinary words: what it looks for, and what it suggests. */
export function SkillText({ skill }: { skill: SkillBody }) {
  const { t, lang } = useLang();
  return (
    <>
      <p className="label">{t.skills.checks}</p>
      <ul className="lines">
        {skill.checks.map((check, i) => <li key={i}>{checkText(t, lang, check)}</li>)}
        {skill.on_fail.map((move, i) => <li key={`m${i}`} className="soft">{moveText(t, move)}</li>)}
      </ul>
      <p className="soft">{t.skills.expires(day(lang, skill.expires_on))}</p>
    </>
  );
}
