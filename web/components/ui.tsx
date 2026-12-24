"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import type { Failure } from "@/lib/client";
import { errorText } from "@/lib/text";
import type { Citizen } from "@/lib/types";
import { useLang } from "./Language";

export function Header({ citizen, area }: { citizen?: Citizen; area?: "profile" | "desk" | "lab" }) {
  const { t, lang, setLang } = useLang();
  // The public page must not name the person, so it links only to itself and the chooser.
  const links =
    citizen && area !== "profile"
      ? [
          { href: `/${citizen}`, label: t.nav.tell, id: "nav-tell" },
          { href: `/${citizen}/skills`, label: t.nav.skills, id: "nav-skills" },
          { href: `/p/${citizen}`, label: t.nav.profile, id: "nav-profile" },
        ]
      : [];
  const [here, setHere] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setHere(window.location.pathname), 0);
    return () => clearTimeout(timer);
  }, []);
  return (
    <header className="top">
      <a className="skip" href="#main">{t.skipToContent}</a>
      <div className="top-row">
        <Link className="brand" href="/" data-testid="nav-home">{t.appName}</Link>
        <button
          type="button"
          className="lang"
          data-testid="lang-switch"
          aria-label={t.langSwitch}
          lang={lang === "hi" ? "en" : "hi"}
          onClick={() => setLang(lang === "hi" ? "en" : "hi")}
        >
          {lang === "hi" ? "English" : "हिन्दी"}
        </button>
      </div>
      {links.length > 0 && (
        <nav className="tabs">
          {links.map((link) => (
            <Link key={link.href} href={link.href} data-testid={link.id} aria-current={here === link.href ? "page" : undefined}>
              {link.label}
            </Link>
          ))}
        </nav>
      )}
      {/* Every screen touches an office, and every office here is invented. */}
      <p className="simulated" data-testid="simulated-label">
        <strong>{t.simulated}</strong> {t.simulatedNote}
      </p>
    </header>
  );
}

export function Page({
  citizen, area, wide, children,
}: {
  citizen?: Citizen;
  area?: "profile" | "desk" | "lab";
  wide?: boolean;
  children: React.ReactNode;
}) {
  return (
    <>
      <Header citizen={citizen} area={area} />
      <main id="main" className={wide ? "wide" : undefined}>{children}</main>
    </>
  );
}

export function Loading() {
  const { t } = useLang();
  return <p className="state" role="status" data-testid="loading">{t.common.loading}</p>;
}

export function Problem({ failure, retry, stale }: { failure: Failure; retry?: () => void; stale?: boolean }) {
  const { t } = useLang();
  const message =
    failure.kind === "offline" ? t.common.offline
    : failure.kind === "notFound" ? t.common.notFound
    : errorText(t, failure.code);
  return (
    <div className="problem" role="alert" data-testid="problem">
      <p>{message}{stale && ` ${t.common.stale}`}</p>
      {retry && <button type="button" className="secondary" onClick={retry}>{t.common.retry}</button>}
    </div>
  );
}

/** A button that asks once more before doing something that cannot be taken back. */
export function Confirm({
  label, question, yes, onYes, busy, testid,
}: {
  label: string; question: string; yes: string; onYes: () => void; busy?: boolean; testid: string;
}) {
  const { t } = useLang();
  const [asking, setAsking] = useState(false);
  if (!asking) {
    return (
      <button type="button" className="plain danger" data-testid={testid} onClick={() => setAsking(true)}>
        {label}
      </button>
    );
  }
  return (
    <div className="confirm" role="group" aria-label={label}>
      <p>{question}</p>
      <div className="actions">
        <button type="button" className="danger-solid" disabled={busy} data-testid={`${testid}-yes`} onClick={() => { setAsking(false); onYes(); }}>
          {yes}
        </button>
        <button type="button" className="secondary" autoFocus onClick={() => setAsking(false)}>{t.common.cancel}</button>
      </div>
    </div>
  );
}
