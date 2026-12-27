import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";

const HERE = join(__dirname, "..", "..", "..");

test("the private key for updates never lands in a git work tree, by no way", (t) => {
  const top = realpathSync.native(mkdtempSync(join(tmpdir(), "worker-key-")));
  t.after(() => rmSync(top, { recursive: true, force: true }));
  const at = (...parts: string[]) => join(top, ...parts);
  // A checkout, and in it a worktree, which has a file and not a folder with the name .git.
  const [main, tree, other, outside] = [at("main"), at("main", "var", "tree"), at("other"), at("outside")];
  const desktop = join(tree, "desktop");
  for (const one of [join(main, ".git"), join(desktop, "scripts"), join(desktop, "installer"), join(other, ".git"), join(other, "deep"), outside, join(main, "..keys")]) mkdirSync(one, { recursive: true });
  writeFileSync(join(tree, ".git"), "gitdir: somewhere");
  copyFileSync(join(HERE, "scripts", "update-key.mjs"), join(desktop, "scripts", "update-key.mjs"));
  symlinkSync(join(main, "var"), at("junction"), "junction");
  const make = (file: string) => spawnSync(process.execPath, [join(desktop, "scripts", "update-key.mjs"), file], { cwd: outside, encoding: "utf8" });
  const known = join(desktop, "installer", "update-key.pem");
  for (const [why, file] of Object.entries({
    "the worktree": join(tree, "my.update-key"),
    "the main checkout around the worktree": join(main, "my.update-key"),
    "a name with two dots": join(main, "..keys", "my.update-key"),
    "a junction": at("junction", "my.update-key"),
    "another repository": join(other, "deep", "my.update-key"),
    "the .git folder": join(main, ".git", "my.update-key"),
  })) {
    const done = make(file);
    assert.notEqual(done.status, 0, why);
    assert.match(done.stderr, /git/, why);
    assert.deepEqual([existsSync(file), existsSync(known)], [false, false], why);
  }
  assert.match(make(join(outside, "key.pem")).stderr, /\.update-key/, "the ending that .gitignore knows");
  const right = join(outside, "my.update-key");
  assert.equal(make(right).status, 0);
  assert.match(readFileSync(right, "utf8"), /PRIVATE KEY/);
  assert.match(readFileSync(known, "utf8"), /PUBLIC KEY/);
  const ignored = execFileSync("git", ["-C", HERE, "check-ignore", "installer/my.update-key", "../../my.update-key"], { encoding: "utf8" });
  assert.equal(ignored.trim().split("\n").length, 2, "and git leaves such a file alone in our repository");
});
