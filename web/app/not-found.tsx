"use client";

import Link from "next/link";
import { useLang } from "@/components/Language";
import { Page } from "@/components/ui";

export default function NotFound() {
  const { t } = useLang();
  return (
    <Page>
      <h1>{t.common.notFound}</h1>
      <p><Link href="/">{t.common.back}</Link></p>
    </Page>
  );
}
