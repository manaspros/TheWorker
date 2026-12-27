import assert from "node:assert/strict";
import { test } from "node:test";
import { inWords, judge, readAddress, readName, readPlaces, SPEAKS } from "../../src/places.js";

const address = (text: string) => {
  const found = readAddress(text);
  return "address" in found ? found.address : `no: ${found.problem}`;
};

test("an https address is taken, and only its server counts", () => {
  assert.equal(address("https://worker.example.com"), "https://worker.example.com/");
  assert.equal(address("  worker.example.com "), "https://worker.example.com/");
  assert.equal(address("Worker.Example.com:8443/#/task/a"), "https://worker.example.com:8443/");
  assert.equal(address("https://bücher.example/"), "https://xn--bcher-kva.example/", "a name that looks like another one is shown as it is");
});

test("plain http is only for this computer", () => {
  for (const [given, kept] of [["http://localhost:9000", "http://localhost:9000/"], ["http://127.0.0.1:9000/x", "http://127.0.0.1:9000/"], ["http://[::1]:9000", "http://[::1]:9000/"]] as const)
    assert.equal(address(given), kept);
  for (const bad of ["http://worker.example.com", "http://192.168.1.4:8765", "http://localhost.example.com", "http://127.0.0.1.example.com", "http://127.0.0.2:80"])
    assert.match(address(bad), /^no: .*https/, bad);
});

test("anything else is refused in words", () => {
  for (const bad of ["", "   ", "https://", "file:///C:/a", "app://worker/", "javascript:alert(1)", "ftp://example.com", "https://a b.example", "x".repeat(400)])
    assert.match(address(bad), /^no: /, bad);
  assert.match(address("https://me:secret@example.com/"), /^no: .*name or a password/);
  assert.match(address("http://127.0.0.1:8765/#token=aaaaaaaaaaaaaaaaaaaaaaaa"), /^no: .*Settings/, "a start link is a secret, and it is not kept as a place");
});

test("a name is short, has no hidden letters, and is not the one of this computer", () => {
  assert.equal(readName("  Team   server ", "https://worker.example.com/"), "Team server");
  assert.equal(readName("", "https://worker.example.com:8443/"), "worker.example.com:8443");
  assert.equal(readName("This computer", "https://worker.example.com/"), "worker.example.com");
  assert.equal(readName("this\u200b computer", "https://worker.example.com/"), "worker.example.com");
  assert.equal(readName("a\u202eb\nc", "https://worker.example.com/"), "ab c");
  assert.equal(readName("n".repeat(99), "https://worker.example.com/").length, 40);
});

test("only a shared TheWorker server of a version that fits is taken", () => {
  const says = (more: object, status = 200) => judge(status, JSON.stringify({ what: "theworker", speaks: SPEAKS.newest, hosted: true, ...more }));
  assert.equal(says({}), null);
  assert.match(says({ speaks: SPEAKS.newest + 1 }) ?? "", /newer than this app/);
  assert.match(says({ speaks: SPEAKS.oldest - 1 }) ?? "", /too old for this app/);
  assert.match(says({ hosted: false }) ?? "", /one person/);
  for (const other of [says({ what: "blog" }), says({ speaks: "1" }), says({}, 404), judge(200, "<!doctype html>"), judge(200, "null"), judge(200, "[]"), judge(500, "")])
    assert.match(other ?? "", /not a TheWorker server/);
});

test("a failed connection is said in plain words, and a certificate has no way around it", () => {
  assert.match(inWords(new Error("net::ERR_CERT_AUTHORITY_INVALID")), /certificate.*not opened/s);
  assert.match(inWords(new Error("ERR_CERT_DATE_INVALID (-201) loading 'https://a/'")), /certificate/);
  assert.match(inWords(new Error("net::ERR_NAME_NOT_RESOLVED")), /no server with this name/);
  assert.match(inWords(new Error("net::ERR_CONNECTION_REFUSED")), /Nothing answers/);
  assert.match(inWords(new Error("Attempted to redirect, but redirect policy was 'error'")), /sends you on/);
  assert.match(inWords(new Error("whatever")), /did not work/);
});

test("the kept list is checked again when it is read", () => {
  const good = { id: "0f0e0d0c-0b0a-4900-8000-000000000001", name: "Team", address: "https://worker.example.com/" };
  assert.deepEqual(readPlaces([good, good, { ...good, id: "../x" }, { ...good, id: good.id.replace("1", "2"), address: "http://example.com/" }, null, "x"]), [good]);
  assert.deepEqual(readPlaces({}), []);
});
