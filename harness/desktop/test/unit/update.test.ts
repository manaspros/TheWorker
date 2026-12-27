import assert from "node:assert/strict";
import { generateKeyPairSync } from "node:crypto";
import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test, type TestContext } from "node:test";
import { isNewer, prove, signedFor, takeUpdate, type Build } from "../../src/update.js";

const keys = generateKeyPairSync("ed25519");
const pem = keys.publicKey.export({ type: "spki", format: "pem" }).toString();
const mine: Build = { app: "TheWorker", version: "0.1.0", platform: "win32-x64" };

function files(t: TestContext) {
  const root = mkdtempSync(join(tmpdir(), "worker-update-"));
  t.after(() => rmSync(root, { recursive: true }));
  const setup = join(root, "TheWorker-Setup-0.2.0.exe");
  writeFileSync(setup, "the whole installer");
  const proof = async (more: Partial<Build> = {}, key = keys.privateKey) => writeFileSync(`${setup}.proof`, JSON.stringify(await prove(setup, { ...mine, version: "0.2.0", ...more }, key)));
  return { root, setup, into: join(root, "updates"), proof };
}
const refusal = (work: Promise<unknown>) => work.then(() => assert.fail("it was taken"), (error: Error) => error.message);

test("HK06 a newer version with a proof is taken, as a copy of the app's own", async (t) => {
  const f = files(t);
  await f.proof();
  const taken = await takeUpdate(f.setup, f.into, pem, mine);
  assert.equal(taken.version, "0.2.0");
  assert.notEqual(taken.file, f.setup);
  assert.equal(readFileSync(taken.file, "utf8"), "the whole installer");
  writeFileSync(f.setup, "something else"); // after the look
  assert.equal(readFileSync(taken.file, "utf8"), "the whole installer");
});

test("HK06 a file that does not prove itself is refused, and nothing of it is kept", async (t) => {
  const f = files(t);
  const no = async (words: RegExp, key: string | null = pem) => {
    assert.match(await refusal(takeUpdate(f.setup, f.into, key, mine)), words);
    assert.deepEqual(existsSync(f.into) ? readdirSync(f.into) : [], []);
  };
  await no(/no proof/);
  writeFileSync(`${f.setup}.proof`, "not json");
  await no(/does not hold/);
  await f.proof({}, generateKeyPairSync("ed25519").privateKey);
  await no(/does not hold/);
  await f.proof();
  writeFileSync(f.setup, "The whole installer");
  await no(/does not hold/);
  writeFileSync(f.setup, "the whole installer, and more");
  await no(/does not hold/);
  writeFileSync(f.setup, "the whole installer");
  const right = JSON.parse(readFileSync(`${f.setup}.proof`, "utf8")) as Build;
  writeFileSync(`${f.setup}.proof`, JSON.stringify({ ...right, version: "9.0.0" }));
  await no(/does not hold/);
  await f.proof();
  await no(/cannot check/, null);
  await no(/cannot check/, "not a key");
});

test("HK06 an old, a same, or another kind of program is refused even with a right proof", async (t) => {
  const f = files(t);
  for (const [more, words] of [[{ version: "0.1.0" }, /same version/], [{ version: "0.0.9" }, /older/], [{ app: "Another" }, /another program/], [{ platform: "darwin-arm64" }, /another kind of computer/]] as const) {
    await f.proof(more);
    assert.match(await refusal(takeUpdate(f.setup, f.into, pem, mine)), words);
  }
});

test("versions are compared as numbers", () => {
  assert.ok(isNewer("0.10.0", "0.9.9"));
  assert.ok(isNewer("1.0.0", "0.9.9"));
  assert.ok(!isNewer("0.9.9", "0.10.0"));
  assert.ok(!isNewer("0.1.0", "0.1.0"));
  for (const odd of ["1.0", "1.0.0-beta", "v1.0.0", "1.0.0.0", "", "1e9.0.0"]) assert.ok(!isNewer(odd, "0.1.0"), odd);
});

test("what is signed names every part once", () => {
  assert.equal(signedFor({ ...mine, size: 3, sha256: "ab" }), "worker-update 1\nTheWorker\n0.1.0\nwin32-x64\n3\nab\n");
});
