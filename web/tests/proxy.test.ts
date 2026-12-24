import assert from "node:assert/strict";
import { test } from "node:test";
import { matchRoute, requestAllowed } from "../lib/server/policy.ts";
import { readSession, signSession } from "../lib/server/session.ts";

test("only listed paths and methods reach a service", () => {
  assert.equal(matchRoute("agent", "GET", ["cases"]), "owner");
  assert.equal(matchRoute("agent", "POST", ["approvals", "ap_abc", "grant"]), "owner");
  assert.equal(matchRoute("agent", "GET", ["public", "profile"]), "public");
  assert.equal(matchRoute("office", "POST", ["desk", "filings", "f1", "decision"]), "officer");
  assert.equal(matchRoute("office", "GET", ["desk", "queue"]), "desk");

  assert.equal(matchRoute("agent", "DELETE", ["consents"]), null);
  assert.equal(matchRoute("agent", "POST", ["cases"]), null);
  assert.equal(matchRoute("agent", "POST", ["peer", "skill-requests"]), null);
  assert.equal(matchRoute("office", "POST", ["filings"]), null);
  assert.equal(matchRoute("office", "GET", ["filings", "f1"]), null);
  assert.equal(matchRoute("agent", "GET", ["cases", "..", "approvals"]), null);
  assert.equal(matchRoute("agent", "GET", ["cases", "a%2F..%2Fpapers"]), null);
});

const headers = (h: Record<string, string>) => new Headers(h);
const HOSTS = ["127.0.0.1:3100", "localhost:3100"];

test("cross-origin writes are rejected", () => {
  const host = "127.0.0.1:3100";
  const same = { host, origin: `http://${host}` };
  assert.equal(requestAllowed("POST", headers(same), HOSTS), true);
  assert.equal(requestAllowed("POST", headers({ host, origin: "http://evil.example" }), HOSTS), false);
  assert.equal(requestAllowed("POST", headers({ host }), HOSTS), false);
  assert.equal(requestAllowed("POST", headers({ host, origin: "null" }), HOSTS), false);
  assert.equal(requestAllowed("POST", headers({ ...same, "sec-fetch-site": "cross-site" }), HOSTS), false);
  assert.equal(requestAllowed("GET", headers({ host }), HOSTS), true);
});

test("a rebound host name cannot read or write", () => {
  const evil = { host: "evil.example:3100", origin: "http://evil.example:3100" };
  assert.equal(requestAllowed("GET", headers(evil), HOSTS), false);
  assert.equal(requestAllowed("POST", headers(evil), HOSTS), false);
});

test("a desk session cannot be edited into another role", () => {
  const cookie = signSession("clerk");
  assert.equal(readSession(cookie), "clerk");
  assert.equal(readSession(cookie.replace("clerk", "officer")), null);
  assert.equal(readSession("officer"), null);
  assert.equal(readSession(undefined), null);
});
