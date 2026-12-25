import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { expand, findAll, look, pathForHarness, readStatus, searchFolders, startOf, type Machine, type Run } from "../../src/programs.js";

const windows = { skip: process.platform !== "win32" && "needs Windows paths" };
const NPM_SHIM = `@ECHO off\r\nIF EXIST "%dp0%\\node.exe" (\r\n  SET "_prog=%dp0%\\node.exe"\r\n) ELSE (\r\n  SET "_prog=node"\r\n)\r\n"%_prog%"  "%dp0%\\node_modules\\@openai\\codex\\bin\\codex.js" %*\r\n`;

function computer(path = "C:\\Windows\\System32"): Machine & { put(file: string, text?: string): string } {
  const home = mkdtempSync(join(tmpdir(), "worker-find-"));
  const env = { Path: path, APPDATA: join(home, "Roaming"), LOCALAPPDATA: join(home, "Local"), ProgramFiles: join(home, "Programs") };
  const put = (file: string, text = "") => {
    const at = join(home, file);
    mkdirSync(join(at, ".."), { recursive: true });
    writeFileSync(at, text);
    return at;
  };
  return { platform: "win32", env, home, loginPath: "", saved: {}, put };
}

test("HK03 a program is found in its usual folder when PATH does not name it", windows, () => {
  const m = computer();
  const claude = m.put(".local/bin/claude.exe");
  assert.equal(findAll("claude", m)[0], claude);
  assert.deepEqual(findAll("codex", m), []);
});

test("HK03 the PATH of the registry is searched too", windows, () => {
  const m = computer();
  const codex = m.put("elsewhere/codex.exe");
  assert.equal(findAll("codex", { ...m, loginPath: join(m.home, "elsewhere") })[0], codex);
});

test("the usual folder comes before PATH, and the saved place before both", windows, () => {
  const m = computer();
  const usual = m.put(".local/bin/claude.exe");
  const listed = m.put("mine/claude.exe");
  const saved = m.put("old/claude.exe");
  const env = { ...m.env, Path: join(m.home, "mine") };
  assert.deepEqual(findAll("claude", { ...m, env }), [usual, listed]);
  assert.deepEqual(findAll("claude", { ...m, env, saved: { claude: saved } }), [saved, usual, listed]);
  assert.deepEqual(findAll("claude", { ...m, env, saved: { claude: join(m.home, "gone.exe") } }), [usual, listed]);
});

test("a program that does not start is passed over for the next one", windows, async () => {
  const m = computer();
  const broken = m.put(".local/bin/codex.exe");
  const good = m.put("Roaming/npm/codex.exe");
  const fake: Run = async (argv) =>
    argv[0] === broken ? { code: -1, out: "" } : { code: 0, out: argv.includes("--version") ? "codex-cli 0.9.1" : "Logged in using ChatGPT" };
  const found = await look("codex", m, fake);
  assert.deepEqual([found.path, found.version, found.signedIn], [good, "0.9.1", "yes"]);
});

test("a folder that is not absolute is never searched", windows, () => {
  const folders = searchFolders(computer(".;tools;;C:\\Tools"));
  assert.ok(folders.includes("C:\\Tools"));
  assert.ok(!folders.includes(".") && !folders.includes("tools") && !folders.includes(""));
});

test("HK03 an npm .cmd file is replaced by node and the script it starts", windows, () => {
  const m = computer();
  const shim = m.put("Roaming/npm/codex.cmd", NPM_SHIM);
  const script = m.put("Roaming/npm/node_modules/@openai/codex/bin/codex.js");
  const node = m.put("Programs/nodejs/node.exe");
  assert.equal(findAll("codex", m)[0], shim);
  assert.deepEqual(startOf(shim, m), [node, script]);
});

test("a .cmd file that we cannot read is not started through cmd.exe", windows, async () => {
  const m = computer();
  m.put("Roaming/npm/claude.cmd", "@echo off\r\ncall something %*\r\n");
  const started: string[][] = [];
  const found = await look("claude", m, async (argv) => (started.push(argv), { code: 0, out: "" }));
  assert.equal(found.version, null);
  assert.deepEqual(started, []);
});

test("only the version and status commands are run, and nothing private is kept", windows, async () => {
  const m = computer();
  const path = m.put(".local/bin/claude.exe");
  const started: string[][] = [];
  const fake: Run = async (argv) => {
    started.push(argv);
    return argv.includes("--version")
      ? { code: 0, out: "2.1.9 (Claude Code)" }
      : { code: 0, out: '{"loggedIn":true,"authMethod":"claude.ai","email":"someone@example.com"}' };
  };
  const found = await look("claude", m, fake);
  assert.deepEqual(started, [[path, "--version"], [path, "auth", "status"]]);
  assert.deepEqual(found, { name: "claude", path, version: "2.1.9", signedIn: "yes", detail: "Signed in with claude.ai." });
});

test("a status is yes, no or unknown", () => {
  assert.equal(readStatus("claude", { code: 1, out: '{"loggedIn":false}' }).signedIn, "no");
  assert.equal(readStatus("claude", { code: 0, out: "oops" }).signedIn, "unknown");
  assert.equal(readStatus("codex", { code: 1, out: "Not logged in" }).signedIn, "no");
  assert.equal(readStatus("codex", { code: -1, out: "" }).signedIn, "unknown");
  const key = readStatus("codex", { code: 0, out: "Logged in using an API key - sk-abc***xyz" });
  assert.deepEqual(key, { signedIn: "yes", detail: "Logged in using an API key." });
});

test("the harness gets the folder of the program first, then its own PATH", windows, () => {
  const m = computer();
  m.put(".local/bin/claude.exe");
  assert.ok(pathForHarness(m).startsWith(`${join(m.home, ".local", "bin")};C:\\Windows\\System32;`));
});

test("names in a registry PATH are filled in", () => {
  assert.equal(expand("%AppData%\\npm;%nope%\\x", { APPDATA: "C:\\R" }), "C:\\R\\npm;%nope%\\x");
});
