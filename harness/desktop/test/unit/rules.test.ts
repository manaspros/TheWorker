import assert from "node:assert/strict";
import { test } from "node:test";
import { mayCall, mayLoad, maySave, mayUse, readLink, wayFor } from "../../src/rules.js";

const BASE = "http://127.0.0.1:8865/";

test("HK05 only the local server stays in the window", () => {
  assert.equal(wayFor(`${BASE}connect/abc`, BASE), "stay");
  for (const outside of [
    "https://example.com/",
    "http://127.0.0.1:8867/",
    "http://localhost:8865/",
    "https://127.0.0.1:8865/",
    "http://127.0.0.1:8865@example.com/",
    "http://127.0.0.1.example.com:8865/",
    "http://someone@127.0.0.1:8865/",
  ])
    assert.equal(wayFor(outside, BASE), "browser", outside);
});

test("HK05 an address that could start a program opens nowhere", () => {
  for (const bad of ["file:///C:/Windows/System32/calc.exe", "javascript:alert(1)", "ms-settings:", "app://computer/", "about:blank", "", "//x"])
    assert.equal(wayFor(bad, BASE), "refuse", bad);
});

test("the page loads from the local server only", () => {
  assert.ok(mayLoad(`${BASE}assets/a.js`, BASE));
  assert.ok(mayLoad("data:image/png;base64,AA", BASE));
  assert.ok(!mayLoad("https://example.com/a.js", BASE));
  assert.ok(!mayLoad("file:///C:/a", BASE));
});

test("only a file that the page made itself is saved", () => {
  assert.ok(maySave(`blob:${BASE}0f5e`, BASE));
  for (const other of [`${BASE}api/bots`, "blob:https://example.com/0f5e", "blob:null/0f5e", "data:text/plain,a", "https://example.com/a.exe", ""])
    assert.ok(!maySave(other, BASE), other);
});

test("copying is the only permission", () => {
  assert.ok(mayUse("clipboard-sanitized-write", BASE, BASE));
  assert.ok(!mayUse("clipboard-sanitized-write", "https://example.com/", BASE));
  for (const other of ["clipboard-read", "media", "geolocation", "notifications", "openExternal", "fileSystem"])
    assert.ok(!mayUse(other, BASE, BASE), other);
});

test("HK05 only the top page of the right address may call the app", () => {
  assert.ok(mayCall({ url: BASE, top: true }, BASE));
  assert.ok(!mayCall({ url: BASE, top: false }, BASE));
  assert.ok(!mayCall({ url: "https://example.com/", top: true }, BASE));
  assert.ok(!mayCall(null, BASE));
  assert.ok(mayCall({ url: "app://computer/", top: true }, "app://computer/"));
  assert.ok(!mayCall({ url: BASE, top: true }, "app://computer/"));
  assert.ok(!mayCall({ url: "app://other/", top: true }, "app://computer/"));
});

test("only the link of a local harness is taken", () => {
  const token = "a".repeat(43);
  assert.deepEqual(readLink(` http://127.0.0.1:8765/#token=${token}\n`), { port: 8765, token });
  for (const bad of [`http://example.com:8765/#token=${token}`, `http://127.0.0.1:99999/#token=${token}`, "http://127.0.0.1:8765/", ""])
    assert.equal(readLink(bad), null, bad);
});
