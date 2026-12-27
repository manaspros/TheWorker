import assert from "node:assert/strict";
import { test } from "node:test";
import { mayCall, mayLoad, maySave, mayUse, readLink, Touch, wayFor, wayOut, withPolicy } from "../../src/rules.js";

const BASE = "http://127.0.0.1:8865/";

test("HK05 only the local server stays in the window", () => {
  assert.equal(wayFor(`${BASE}connect/abc`, BASE), "stay");
  for (const outside of [
    "https://example.com/",
    "http://127.0.0.1:8868/",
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

const SERVER = "https://worker.example.com/";

test("HK05 a page from a server cannot send the browser to a port of this computer", () => {
  assert.equal(wayFor(`${SERVER}connect/abc`, SERVER, true), "stay");
  assert.equal(wayFor("https://example.com/", SERVER, true), "browser");
  for (const here of ["http://127.0.0.1:8868/", "http://localhost:8868/", "http://a.localhost/", "http://[::1]:8868/", "http://2130706433/", "http://127.9.9.9/", "http://0.0.0.0:8868/", "http://[::]/", "http://[::ffff:127.0.0.1]/", "http://localhost.:8868/"])
    assert.equal(wayFor(here, SERVER, true), "refuse", here);
  assert.equal(wayFor("http://127.0.0.1:9001/", "http://127.0.0.1:9000/", true), "refuse", "also when the server is on this computer");
  assert.equal(wayFor("http://127.0.0.1:9000/a", "http://127.0.0.1:9000/", true), "stay");
});

test("HK05 a page from a server saves only plain files", () => {
  for (const name of ["helper.json", "notes.md", "a.TXT", "table.csv", "dates.ics"]) assert.ok(maySave(`blob:${SERVER}0f5e`, SERVER, name), name);
  for (const name of ["a.exe", "a.json.exe", "a.lnk", "a.html", "a.json ", "a.json.", "json", ""]) assert.ok(!maySave(`blob:${SERVER}0f5e`, SERVER, name), name);
  assert.ok(!maySave("blob:https://example.com/0f5e", SERVER, "a.json"));
});

test("HK05 one press of the person allows one thing, for a short time", () => {
  let now = 0;
  const touch = new Touch(() => now);
  assert.ok(!touch.take(), "nothing was pressed yet");
  touch.now();
  assert.ok(touch.take());
  assert.ok(!touch.take(), "the second one needs a second press");
  touch.now();
  now += 6_000;
  assert.ok(!touch.take(), "too long ago");
  touch.now();
  touch.seen(false);
  assert.ok(!touch.take(), "the person went to another place after the press");
  touch.now();
  touch.seen(true);
  assert.ok(!touch.take(), "nobody presses in a page that is not shown");
  touch.now();
  assert.ok(touch.take());
});

test("HK05 the app adds its own policy to that of the server", () => {
  const added = withPolicy({ "Content-Security-Policy": ["default-src *"], other: ["1"] });
  assert.deepEqual(added.other, ["1"]);
  assert.equal(added["Content-Security-Policy"]?.[0], "default-src *");
  assert.match(added["Content-Security-Policy"]?.[1] ?? "", /connect-src 'self'/);
  assert.match(Object.values(withPolicy(undefined)).flat().join(), /frame-src 'self'/);
  assert.match(Object.values(withPolicy(undefined)).flat().join(), /worker-src 'none'/, "a service worker would stay after the server is repaired");
});

test("HK05 the page of a server has a way to that server only", () => {
  assert.deepEqual(wayOut(SERVER, "DIRECT"), { mode: "fixed_servers", proxyRules: "http://nobody.invalid:1", proxyBypassRules: "<-loopback>;worker.example.com:443" });
  assert.equal(wayOut("http://[::1]:9000/", "").proxyBypassRules, "<-loopback>;[::1]:9000");
  const through = wayOut(SERVER, "PROXY proxy.example.com:8080; SOCKS5 10.0.0.1:1080; DIRECT");
  assert.deepEqual([through.proxyRules, through.proxyBypassRules], ["http://proxy.example.com:8080,socks5://10.0.0.1:1080", "<-loopback>"]);
});
