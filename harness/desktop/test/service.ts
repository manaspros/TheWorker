/**
 * Adds a service in the packaged app as a person does, from stand-in registries on this computer:
 * `node out/test/service.js python|npm`. The app sees a new user folder without uv, Node, npm, other
 * Pythons and real settings. For `npm`, Node is "installed" while the app runs, as an installer does it:
 * into a folder that only the PATH in the registry names. `withoutRegistry` stands in for that PATH.
 */
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, readFileSync, readdirSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { createServer, type AddressInfo } from "node:net";
import { dirname, join } from "node:path";
import { createInterface } from "node:readline";
import { chromium, type Browser, type Page } from "playwright";
import { call } from "../src/client.js";
import { isAlive } from "../src/harness.js";
import { cleanUp, enter, place, ROOT, times, until } from "./help.js";

const APP = join(ROOT, "var", process.env.MEASURE ?? "package-4", "TheWorker trial-win32-x64");
const kind = process.argv[2];
const LINE = kind === "npm" ? "npx -y tiny-notes@latest" : "uvx tiny-notes";
const freePort = () => new Promise<number>((done) => {
  const probe = createServer().listen(0, "127.0.0.1", () => {
    const { port } = probe.address() as AddressInfo;
    probe.close(() => done(port));
  });
});

/** Without the real folders of this computer: the pictures are public. */
async function picture(page: Page, name: string, hide: [string, string][]): Promise<void> {
  await page.evaluate((pairs) => {
    const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (walk.nextNode()) {
      const node = walk.currentNode;
      let text = node.nodeValue ?? "";
      for (const [from, to] of pairs) text = text.split(from).join(to);
      if (text !== node.nodeValue) node.nodeValue = text;
    }
  }, hide);
  mkdirSync(join(ROOT, "var", "pictures"), { recursive: true });
  await page.screenshot({ path: join(ROOT, "var", "pictures", `${name}.png`) });
}

/**
 * The app's own Python, but what it reads as the PATH in the registry is the text of a file. So nothing
 * that is installed here is found, and the look into the registry itself stays the one of the product.
 * Python reads `sitecustomize` at each start. The package is not changed: its library is only linked.
 */
function withoutRegistry(root: string): { python: string; path: string } {
  const [from, to] = [join(APP, "resources", "runtime"), join(root, "runtime")];
  const [path, ours] = [join(root, "path in the registry.txt"), join(to, "ours")];
  mkdirSync(ours, { recursive: true });
  for (const file of readdirSync(from).filter((n) => n === "python.exe" || n.endsWith(".dll"))) copyFileSync(join(from, file), join(to, file));
  for (const folder of ["Lib", "DLLs"]) symlinkSync(join(from, folder), join(to, folder), "junction");
  writeFileSync(join(to, "python312._pth"), "Lib\nDLLs\nLib\\site-packages\nours\nimport site\n");
  writeFileSync(join(ours, "sitecustomize.py"), [
    "import pathlib, winreg",
    `path, real = pathlib.Path(${JSON.stringify(path)}), winreg.QueryValueEx`,
    'winreg.QueryValueEx = lambda key, name: (path.read_text("utf-8"), winreg.REG_EXPAND_SZ) if name == "Path" else real(key, name)',
    "",
  ].join("\n"));
  writeFileSync(path, "");
  return { python: join(to, "python.exe"), path };
}

async function main(): Promise<void> {
  const p = await place();
  rmSync(join(p.programs, "node.exe")); // a computer without Node
  const user = join(p.root, "user");
  const [roaming, local] = [join(user, "AppData", "Roaming"), join(user, "AppData", "Local")];
  for (const folder of [roaming, local]) mkdirSync(folder, { recursive: true });
  const harness = join(ROOT, "..");
  const standin = spawn(join(harness, ".venv", "Scripts", "python.exe"), ["-m", "desktop.test.standin", join(p.root, "standin")], { cwd: harness, stdio: ["pipe", "pipe", "inherit"] });
  const said = createInterface({ input: standin.stdout })[Symbol.asyncIterator]();
  const registries = JSON.parse((await said.next()).value as string) as Record<string, string>;
  const { SystemRoot = "", SystemDrive = "", TEMP = "" } = process.env;
  const env = { SystemRoot, SystemDrive, TEMP, TMP: TEMP, USERPROFILE: user, APPDATA: roaming, LOCALAPPDATA: local, PATH: join(SystemRoot, "System32"), ...registries, ...p.env };
  const standIn = kind === "npm" ? withoutRegistry(p.root) : null;
  const debug = await freePort();
  const app = spawn(join(APP, "TheWorker trial.exe"), [`--remote-debugging-port=${debug}`], { env: { ...env, ...(standIn && { WORKER_APP_PYTHON: standIn.python }) }, stdio: "ignore", detached: true });
  let browser: Browser | null = null;
  try {
    await until("the page", 60, () => times(p)["page-visible"]);
    browser = await chromium.connectOverCDP(`http://127.0.0.1:${debug}`);
    const page = await until("the page of the harness", 20, () => browser?.contexts().flatMap((c) => c.pages()).find((w) => w.url().startsWith("http://127.0.0.1")));
    page.setDefaultTimeout(30_000);
    const session = await enter(p);
    const bot = (await call<{ id: string }>(session, "api/bots", { name: "Helper" })).id;
    await page.evaluate((id) => void (location.hash = `/bot/${id}`), bot);
    const box = page.getByRole("textbox", { name: /^Add a service/ });
    await box.fill(LINE);
    await box.press("Enter");
    await page.getByRole("button", { name: "Add it and read the exact command" }).click();
    const program = page.getByRole("region", { name: "The program" });
    const command = program.getByLabel("Exact command");
    await command.waitFor();
    console.log(`${LINE}\n  shown before the yes: ${await command.innerText()}`);
    const packages = join(p.home, "programs", "packages");
    const there = () => (existsSync(packages) ? readdirSync(packages) : []);
    assert.deepEqual(there(), [], "nothing is fetched before the yes");
    const hide: [string, string][] = [[p.root, "C:\\Users\\you\\worker"], [APP, "C:\\Programs\\worker"]];
    await picture(page, `13-service-${kind}-before-the-yes`, hide);
    const row = page.locator("button.item").filter({ hasText: "tiny-notes" });
    const card = page.getByRole("article", { name: "tiny-notes" });
    const warning = program.getByText("Warning: This service needs npm, which is not on this computer");
    assert.equal(await warning.count(), standIn ? 1 : 0, "what is missing is said before the yes, and only then");
    await program.getByRole("button", { name: "Approve exactly this command" }).click();
    const failed = program.getByRole("alert").filter({ hasText: /\S/ });
    const notReady = card.locator(".not-ready");
    const fetched = program.getByText(/packages? (was|were) installed$/);
    if (standIn) {
      const again = program.getByRole("button", { name: "Try again" });
      await again.waitFor({ timeout: 90_000 });
      await notReady.waitFor();
      assert.match(await notReady.innerText(), /needs npm, which is not on this computer: it comes with Node\.js.*Install it, then try again\./s);
      assert.match(await row.innerText(), /Not ready/);
      assert.deepEqual(there(), [], "nothing is left of the try");
      console.log(`  after the yes, without Node: ${await notReady.innerText()}`);
      await notReady.scrollIntoViewIfNeeded();
      await picture(page, "14-service-npm-without-node", hide);
      const from = dirname(execFileSync("where.exe", ["node"], { encoding: "utf8" }).split("\r\n")[0] ?? "");
      const node = join(p.root, "nodejs");
      mkdirSync(node);
      symlinkSync(join(from, "node_modules"), join(node, "node_modules"), "junction");
      for (const file of ["node.exe", "npm.cmd"]) copyFileSync(join(from, file), join(node, file));
      writeFileSync(standIn.path, `%SystemRoot%;${node}`); // the app runs on with its old PATH
      await again.click();
    }
    await failed.or(fetched).first().waitFor({ timeout: 90_000 });
    if (await failed.count()) throw new Error(await failed.first().innerText());
    console.log(`  after the yes${standIn ? ", Node is there now, without a restart" : ""}: ${await fetched.innerText()}`);
    await row.filter({ hasText: /On/ }).waitFor();
    assert.equal(await notReady.count(), 0);
    if (kind === "python") {
      const made = join(packages, there()[0] ?? "", "env", "pyvenv.cfg");
      const home = /^home\s*=\s*(.+)$/m.exec(readFileSync(made, "utf8"))?.[1]?.trim() ?? "";
      console.log(`  runs on: ${home.replace(APP, "<app>")}`);
      assert.equal(home.toLowerCase(), join(APP, "resources", "runtime").toLowerCase(), "the app's own Python");
    }
    const tool = kind === "npm" ? "version" : "count";
    await card.getByRole("button", { name: "Test it" }).click();
    const testing = card.getByRole("region", { name: "Testing" });
    await testing.getByText("It works").first().waitFor();
    await testing.getByLabel("Try one thing it can read").selectOption(tool);
    await testing.getByRole("button", { name: "Try it" }).click();
    await testing.getByText(`${tool} worked`).waitFor();
    console.log(`  tested: it works. ${tool} answered: ${await testing.getByLabel(`What ${tool} answered`).innerText()}`);
    await testing.scrollIntoViewIfNeeded();
    await picture(page, `15-service-${kind}-works`, hide);
    if (kind === "python") {
      await page.getByText("How it works", { exact: true }).click();
      await page.getByRole("button", { name: "Make the file" }).click();
      await page.getByRole("link", { name: /^Download / }).click();
      const saved = await until("the bot as a file", 10, () => readdirSync(p.data).find((n) => n.endsWith(".json") && /helper/i.test(n)));
      console.log(`  the bot as a file: ${saved}, ${readFileSync(join(p.data, saved), "utf8").length} characters`);
    }
  } finally {
    await browser?.close().catch(() => undefined);
    if (app.pid && isAlive(app.pid)) execFileSync("taskkill", ["/PID", String(app.pid), "/F"], { stdio: "ignore" });
    await cleanUp(p);
    standin.stdin.end();
    console.log(`  asked of the registries: ${(await said.next()).value as string}`);
  }
}
void main().then(() => process.exit(0), (error: unknown) => (console.log(error), process.exit(1)));
