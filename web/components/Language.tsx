"use client";

import { useRouter } from "next/navigation";
import { createContext, use, useState } from "react";
import { en, type Dict } from "@/lib/i18n/en";
import { hi } from "@/lib/i18n/hi";
import type { Lang } from "@/lib/text";

const Context = createContext<{ lang: Lang; t: Dict; setLang: (lang: Lang) => void } | null>(null);

export function LanguageProvider({ initial, children }: { initial: Lang; children: React.ReactNode }) {
  const [lang, set] = useState<Lang>(initial);
  const router = useRouter();
  const setLang = (next: Lang) => {
    // A cookie, so the server renders the right language on the next visit.
    document.cookie = `tw_lang=${next}; path=/; max-age=31536000; samesite=lax`;
    document.documentElement.lang = next;
    set(next);
    router.refresh();
  };
  return <Context value={{ lang, t: lang === "hi" ? hi : en, setLang }}>{children}</Context>;
}

export function useLang() {
  const value = use(Context);
  if (!value) throw new Error("LanguageProvider is missing");
  return value;
}
