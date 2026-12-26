/** The lock of a killed copy, and the proof of a server. */
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHmac } from "node:crypto";
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import type { AddressInfo } from "node:net";
import { createServer as createWeb } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { onlyOne } from "../../src/lock.js";
import { provenPid, signed } from "../../src/proof.js";

const folder = () => mkdtempSync(join(tmpdir(), "worker-unit-"));
const DEAD = spawnSync(process.execPath, ["-e", ""]).pid;

test("the lock of a dead copy is waited for, that of a living one is not", async () => {
  const file = join(folder(), "app.json");
  const after = (n: number) => () => n-- <= 0;
  const notes: string[] = [];
  const say = (what: string) => void notes.push(what);
  assert.equal(await onlyOne(after(9), file, say), false, "nobody wrote who holds it");
  writeFileSync(file, JSON.stringify({ pid: process.pid }));
  assert.equal(await onlyOne(after(9), file, say), false, "the first copy lives");
  assert.deepEqual(notes, []);
  writeFileSync(file, JSON.stringify({ pid: DEAD }));
  assert.equal(await onlyOne(after(2), file, say), true);
  assert.equal(notes.length, 2);
  assert.deepEqual(JSON.parse(readFileSync(file, "utf8")), { pid: process.pid }, "it says who holds it now");
  writeFileSync(file, JSON.stringify({ pid: DEAD }));
  assert.equal(await onlyOne(() => false, file, say, 300), false, "it does not wait for ever");
});

test("the signed text gives the value that the harness gives", () => {
  const answer = createHmac("sha256", "a".repeat(64)).update(signed(8765, "q".repeat(32))).digest("hex");
  assert.equal(answer, "cd53b36fbb3a0acbd1ef40c6cbd985622cbd9b50c5a8b01bf0aedc2d4b0bd617");
});

test("a server is ours only with the right answer to a new question", async (t) => {
  const home = folder();
  const key = "k".repeat(64);
  let mode: "ours" | "passed on" | "wrong" = "ours";
  const asked: string[] = [];
  const web = createWeb((request, reply) => {
    let body = "";
    request.on("data", (part) => (body += part)).on("end", () => {
      asked.push(`${request.url} ${body}`);
      const { question } = JSON.parse(body) as { question: string };
      const told = mode === "passed on" ? `[::1]:${port}` : `127.0.0.1:${port}`;
      const answer = mode === "wrong" ? "00" : createHmac("sha256", key).update(`worker-proof 2\n${told}\n${question}`).digest("hex");
      reply.end(JSON.stringify({ answer }));
    });
  });
  await new Promise<void>((r) => web.listen(0, "127.0.0.1", r));
  t.after(() => web.close());
  const { port } = web.address() as AddressInfo;
  assert.equal(await provenPid(home, port), null);
  assert.equal(asked.length, 0, "without the file nothing is sent");
  mkdirSync(join(home, "serving"));
  writeFileSync(join(home, "serving", `${port}.json`), JSON.stringify({ pid: 77, port, key }));
  assert.equal(await provenPid(home, port), 77);
  assert.equal(await provenPid(home, port), 77);
  assert.notEqual(asked[0], asked[1], "a question is used once");
  assert.ok(asked.every((a) => a.startsWith("/api/proof ") && !a.includes(key)));
  mode = "passed on";
  assert.equal(await provenPid(home, port), null, "an answer that was passed on is refused");
  mode = "wrong";
  assert.equal(await provenPid(home, port), null);
});
