/** Starts the app for a test. Its windows are drawn far outside the screen and take no focus. */
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import type { TestContext } from "node:test";
import { _electron, type ElectronApplication, type Page } from "playwright";
import { cleanUp, ROOT, until, type Place } from "../help.js";

export interface Running {
  app: ElectronApplication;
  own: Page;
  /** The page of the harness. It is a second page to Playwright, and the same window to a person. */
  page(): Promise<Page>;
  quit(): Promise<void>;
}

export async function run(t: TestContext, p: Place): Promise<Running> {
  const env = Object.fromEntries(Object.entries({ ...process.env, ...p.env }).filter((e): e is [string, string] => e[1] !== undefined));
  const app = await _electron.launch({ args: [ROOT], env, colorScheme: "dark" });
  // Not `app.close()`: that waits for the output pipe, which the harness inherits on Windows and keeps.
  const it = app.process();
  const quit = async () => {
    if (it.exitCode !== null) return;
    const gone = new Promise((r) => it.once("exit", r));
    await app.evaluate(({ app: a }) => a.quit()).catch(() => undefined);
    await gone;
  };
  t.after(async () => {
    await quit();
    await cleanUp(p);
  });
  const at = (start: string) => until(`a page at ${start}`, 40, () => app.windows().find((w) => w.url().startsWith(start)));
  const own = await at("app://");
  own.on("pageerror", (error) => assert.fail(`the script of the window failed: ${error.message}`));
  await own.waitForSelector("html[data-script=ran]", { timeout: 10_000 });
  return { app, own, page: () => at("http://127.0.0.1"), quit };
}

export async function picture(page: Page, name: string): Promise<void> {
  mkdirSync(join(ROOT, "var", "pictures"), { recursive: true });
  await page.screenshot({ path: join(ROOT, "var", "pictures", `${name}.png`) });
}

/** The words of the first start are for somebody who never opened a terminal. */
export async function plainWords(own: Page): Promise<void> {
  const seen = await own.locator("body").innerText();
  assert.doesNotMatch(seen, /harness|token|\bMCP\b|\btray\b|worker up/i);
}
