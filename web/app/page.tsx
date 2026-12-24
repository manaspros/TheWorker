"use client";

import Link from "next/link";
import { useLang } from "@/components/Language";
import { Page } from "@/components/ui";
import { CITIZENS } from "@/lib/types";

export default function Chooser() {
  const { t } = useLang();
  return (
    <Page>
      <h1>{t.home.chooseTitle}</h1>
      <p className="soft">{t.home.chooseHelp}</p>
      <ul className="files">
        {CITIZENS.map((citizen) => (
          <li key={citizen}>
            <Link href={`/${citizen}`} data-testid={`choose-${citizen}`}>{t.home.person[citizen]}</Link>
          </li>
        ))}
      </ul>
      <h2>{t.home.otherPages}</h2>
      <ul className="files">
        <li><Link href="/desk" data-testid="choose-desk">{t.nav.desk}</Link></li>
        <li><Link href="/lab" data-testid="choose-lab">{t.nav.lab}</Link></li>
      </ul>
    </Page>
  );
}
