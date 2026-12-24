import type { Metadata, Viewport } from "next";
import { cookies } from "next/headers";
import "@fontsource/mukta/400.css";
import "@fontsource/mukta/500.css";
import "@fontsource/mukta/700.css";
import "@fontsource/tiro-devanagari-hindi/400.css";
import { LanguageProvider } from "@/components/Language";
import { usingFixtures } from "@/lib/server/backend";
import { en } from "@/lib/i18n/en";
import { hi } from "@/lib/i18n/hi";
import "./globals.css";

export const metadata: Metadata = { title: "TheWorker", icons: { icon: "data:," } };
export const viewport: Viewport = { width: "device-width", initialScale: 1, themeColor: "#eef2ea" };

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const lang = (await cookies()).get("tw_lang")?.value === "en" ? "en" : "hi";
  return (
    <html lang={lang}>
      <body>
        <LanguageProvider initial={lang}>
          {usingFixtures() && <p className="sample" data-testid="sample-data">{(lang === "hi" ? hi : en).sampleData}</p>}
          {children}
        </LanguageProvider>
      </body>
    </html>
  );
}
