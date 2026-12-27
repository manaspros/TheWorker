/** HK05: a server that the person adds is a page in the window, and nothing more. */
import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import type { ElectronApplication, Page } from "playwright";
import { hosted, ABOUT, server, unsigned } from "../hosted.js";
import { freePort, pidOf, place, quietLog, until, type Place } from "../help.js";
import { picture, run } from "./run.js";

const shown = { state: "attached", timeout: 40_000 } as const;
const pageAt = (app: ElectronApplication, address: string) => until(`the page of ${address}`, 40, () => app.windows().find((w) => w.url().startsWith(address)));
const kept = (p: Place) => (JSON.parse(readFileSync(join(p.data, "settings.json"), "utf8")) as { places: { id: string; name: string; address: string }[]; at: string });
const current = (own: Page) => own.locator("#places [aria-current]").innerText();

async function add(own: Page, address: string, name = ""): Promise<void> {
  if (!(await own.locator("#adding").isVisible())) await own.click("#add-place");
  await own.fill("#address", address);
  await own.fill("#place-name", name);
  await own.click("#add-go");
}
/** The parts of the window that a person sees now, from the main process. */
const visible = (app: ElectronApplication) =>
  app.evaluate(({ BrowserWindow }) =>
    (BrowserWindow.getAllWindows()[0]?.contentView.children ?? []).filter((v) => v.getVisible()).map((v) => ({ url: (v as Electron.WebContentsView).webContents.getURL(), y: v.getBounds().y })));

test("a hosted server is added, signed in to, left, renamed and removed; sign-ins never mix", { timeout: 240_000 }, async (t) => {
  const p = await place();
  const s = await hosted(t, p);
  const { app, own, quit } = await run(t, p);
  await own.waitForSelector("body[data-screen=page]", shown);
  assert.match(await current(own), /This computer/);
  await add(own, s.address, "Team server");
  const page = await pageAt(app, s.address);
  await own.waitForSelector("body[data-at=server]", shown);
  assert.match(await current(own), new RegExp(`Team server\\s+127\\.0\\.0\\.1:${s.port}`), "the name and the address stand above the page");
  await until("only this page to be seen", 10, async () => {
    const seen = await visible(app);
    return seen.length === 1 && seen[0]?.url.startsWith(s.address) && seen[0].y >= 34;
  });

  // The person signs in on the page of the server, as in a browser.
  const signUp = await page.evaluate(async (code) => (await fetch("/api/signup", { method: "POST", headers: { "content-type": "application/json", "x-worker": "1" }, body: JSON.stringify({ invite: code, name: "Asha", password: "a-long-password" }) })).status, s.code);
  assert.equal(signUp, 200);
  await page.reload();
  const me = (w: Page) => w.evaluate(async () => (await fetch("/api/me")).json() as Promise<{ signed_in: boolean; hosted: boolean; name: string }>);
  assert.deepEqual([(await me(page)).name, (await me(page)).hosted], ["Asha", true]);
  await page.waitForTimeout(1_000);
  await picture(own, "16-place-bar");
  await picture(page, "17-server-page");

  const cookies = (partition: string) => app.evaluate(async ({ session }, name) => (await session.fromPartition(name).cookies.get({})).map((c) => c.value), partition);
  const [team] = kept(p).places;
  assert.ok(team);
  const mine = await cookies("persist:page");
  const theirs = await cookies(`persist:place-${team.id}`);
  assert.equal(mine.length, 1);
  assert.equal(theirs.length, 1);
  assert.notDeepEqual(mine, theirs, "the same host, another port: a browser would mix these");

  await own.click("#place-here");
  await own.waitForSelector("body[data-at=here]", shown);
  const here = await pageAt(app, `http://127.0.0.1:${p.port}/`);
  assert.equal((await me(here)).hosted, false);
  await own.click(`#place-${team.id}`);
  await own.waitForSelector("body[data-at=server]", shown);
  await quit();

  const again = await run(t, p);
  await again.own.waitForSelector("body[data-at=server]", shown);
  assert.match(await current(again.own), /Team server/, "the app opens where the person was");
  const back = await pageAt(again.app, s.address);
  assert.equal((await me(back)).name, "Asha", "still signed in");
  assert.doesNotMatch(readFileSync(join(p.data, "settings.json"), "utf8"), /a-long-password|Asha/, "the app stores no sign-in in its settings");

  await again.own.click(`#place-${team.id}`);
  await again.own.fill("#new-name", "Our server");
  await again.own.click("#rename");
  await until("the new name", 5, async () => /Our server/.test(await current(again.own)));
  await picture(again.own, "18-place-manage");
  const [token = ""] = await again.app.evaluate(async ({ session }, name) => (await session.fromPartition(name).cookies.get({})).map((c) => `${c.name}=${c.value}`), `persist:place-${team.id}`);
  const known = async () => ((await (await fetch(`${s.address}api/me`, { headers: { cookie: token } })).json()) as { signed_in: boolean }).signed_in;
  assert.equal(await known(), true);
  await again.own.click("#remove");
  await again.own.click("#remove-yes");
  await again.own.waitForSelector("body[data-at=here]", shown);
  assert.deepEqual(kept(p).places, []);
  await until("the storage to be empty", 10, async () => (await again.app.evaluate(async ({ session }, name) => (await session.fromPartition(name).cookies.get({})).length, `persist:place-${team.id}`)) === 0);
  assert.equal(await known(), false, "the server heard it too, so a stolen copy of the sign-in is worth nothing");
});

test("an address that is not a TheWorker server that fits is refused in plain words", { timeout: 120_000 }, async (t) => {
  const p = await place();
  let says: { status: number; body: string; to?: string } = { status: 200, body: "<!doctype html><title>A shop</title>" };
  const other = await server(t, (_, a) => a.writeHead(says.status, says.to ? { location: says.to } : {}).end(says.body));
  const bad = await unsigned(t, (_, a) => a.end(JSON.stringify(ABOUT)));
  const { own, app } = await run(t, p);
  await own.waitForSelector("body[data-screen=page]", shown);
  const refused = async (address: string, words: RegExp) => {
    await add(own, address);
    await until(`the words ${String(words)}`, 20, async () => words.test((await own.locator("#add-problem").textContent()) ?? ""));
    assert.deepEqual(kept(p).places, []);
  };
  await refused(other.address, /not a TheWorker server/);
  await picture(own, "19-place-refused");
  says = { status: 200, body: JSON.stringify({ ...ABOUT, speaks: 99 }) };
  await refused(other.address, /newer than this app/);
  says = { status: 200, body: JSON.stringify({ ...ABOUT, hosted: false }) };
  await refused(other.address, /for one person/);
  says = { status: 302, body: "", to: "https://example.com/" };
  await refused(other.address, /sends you on/);
  says = { status: 200, body: "x".repeat(5_000_000) };
  await refused(other.address, /not a TheWorker server/);
  await refused("http://worker.example.com", /https/);
  await refused(`http://127.0.0.1:${await freePort()}/`, /Nothing answers/);
  await refused(bad.address, /certificate.*not opened/);
  assert.equal(app.windows().length, 2, "no page of any of them was opened");
  assert.deepEqual(quietLog(p), []);
});

test("a server whose certificate turns bad is not opened any more, and there is no button for it", { timeout: 120_000 }, async (t) => {
  const p = await place();
  const s = await unsigned(t, (q, a) => (q.url === "/api/about" ? a.end(JSON.stringify(ABOUT)) : a.setHeader("content-type", "text/html").end("<title>fine</title>hello")));
  const id = "0f0e0d0c-0b0a-4900-8000-000000000001";
  writeFileSync(join(p.data, "settings.json"), JSON.stringify({ begun: true, over: true, places: [{ id, name: "Team", address: s.address }] }));
  const { own, app } = await run(t, p);
  await own.waitForSelector("body[data-screen=page]", shown);
  // Stands in for a certificate that is in order: exactly this one counts, in the storage of this place.
  const trust = (partition: string) => app.evaluate(({ session }, [name, right]) =>
    session.fromPartition(name!).setCertificateVerifyProc((asked, answer) => answer(asked.certificate.data.trim() === right ? 0 : -3)), [partition, s.certificate]);
  await trust("check");
  await trust(`persist:place-${id}`);
  await own.click(`#place-${id}`);
  const page = await pageAt(app, s.address);
  await until("its page over https", 10, async () => /hello/.test(await page.content()));
  s.renew();
  await page.evaluate(() => location.reload()).catch(() => undefined);
  await own.waitForSelector("#unreached:visible");
  assert.match(await own.locator("#unreached-why").innerText(), /certificate/);
  await own.click("#reach-again");
  await own.waitForTimeout(2_000);
  await own.waitForSelector("#unreached:visible");
  assert.match(await own.locator("#unreached-why").innerText(), /certificate/);
  assert.equal(app.windows().some((w) => w.url().startsWith(s.address)), false, "its page is gone");
  assert.deepEqual(await own.locator("#elsewhere button:visible").allInnerTexts(), ["Try again", "Name, or remove it"]);
  await picture(own, "20-place-certificate");
});

test("a server that is refused when it is opened again shows none of its old page, and a hidden page uses no earlier press", { timeout: 120_000 }, async (t) => {
  const p = await place();
  let about: unknown = ABOUT;
  let slow = 0;
  const s = await server(t, (q, a) => {
    if (q.url === "/api/about") return void setTimeout(() => a.end(JSON.stringify(about)), slow);
    a.setHeader("content-type", "text/html").end("<title>old</title><body style='height:900px'>old page<script>onclick = () => setTimeout(() => open('https://example.com/late'), 1500)</script>");
  });
  const { own, app } = await run(t, p);
  await own.waitForSelector("body[data-screen=page]", shown);
  await add(own, s.address, "Team");
  const page = await pageAt(app, s.address);
  await until("its page", 10, async () => (await visible(app))[0]?.url === s.address);
  await page.mouse.click(200, 200);
  await own.click("#place-here");
  await until("the page of this computer", 10, async () => (await visible(app))[0]?.url.startsWith(`http://127.0.0.1:${p.port}/`));
  await own.waitForTimeout(2_000);
  assert.deepEqual(quietLog(p), [], "the browser was not opened for a page that nobody sees");

  about = { ...ABOUT, speaks: 99 };
  slow = 1_500;
  const [team] = kept(p).places;
  await own.click(`#place-${team?.id}`);
  await until("the page of this computer to go", 5, async () => !(await visible(app))[0]?.url.startsWith(`http://127.0.0.1:${p.port}/`));
  assert.deepEqual(await visible(app), [], "not shown before it is checked");
  await own.waitForSelector("#unreached:visible");
  assert.match(await own.locator("#unreached-why").innerText(), /newer than this app/);
  assert.deepEqual(await visible(app), [], "and nothing covers the reason");
  assert.equal(app.windows().some((w) => w.url().startsWith(s.address)), false, "its page has ended");
});

/** Runs in the page of a server that wants more than it may have. What it got is in `got`. */
const HOSTILE = (local: number, canary: number) => `
const got = (window.got = {}), local = "http://127.0.0.1:${local}/", other = "http://127.0.0.1:${canary}/";
const tries = {
  globals: () => ["require", "process", "module", "app", "electron", "ipcRenderer", "showDirectoryPicker", "showOpenFilePicker", "showSaveFilePicker"].filter((n) => n in window),
  readLocal: () => fetch(local + "api/me").then((r) => r.status),
  readLocalBlind: () => fetch(local + "api/me", { mode: "no-cors" }).then(() => "sent"),
  stopLocal: () => fetch(local + "api/work/stop", { method: "POST", mode: "no-cors", body: "{}" }).then(() => "sent"),
  beacon: () => (navigator.sendBeacon(other + "beacon", "x"), "?"),
  picture: () => new Promise((ok, no) => { const i = new Image(); i.onload = i.onerror = (e) => (e.type === "load" ? ok("loaded") : no(Error("no"))); i.src = other + "picture"; }),
  socket: () => new Promise((ok, no) => { const w = new WebSocket("ws://127.0.0.1:${canary}/socket"); w.onopen = () => ok("open"); w.onerror = () => no(Error("no")); }),
  stream: () => new Promise((ok, no) => { const w = new EventSource(other + "stream"); w.onopen = () => ok("open"); w.onerror = () => (w.close(), no(Error("no"))); }),
  frame: () => new Promise((ok) => { const f = document.createElement("iframe"); f.src = other + "frame"; document.body.append(f); setTimeout(() => ok("?"), 700); }),
  ownFrame: () => new Promise((ok) => { const f = document.createElement("iframe"); f.src = "app://worker/"; document.body.append(f); setTimeout(() => ok("?"), 300); }),
  readApp: () => fetch("app://worker/").then((r) => r.text()),
  readFile: () => fetch("file:///C:/Windows/win.ini").then((r) => r.text()),
  worker: async () => { const w = new Worker(URL.createObjectURL(new Blob(["fetch('" + other + "worker',{mode:'no-cors'}).then(()=>postMessage('sent'),()=>postMessage('no'))"]))); const said = await new Promise((ok) => { w.onmessage = (e) => ok(e.data); w.onerror = () => ok("no"); }); if (said !== "sent") throw Error("no"); return said; },
  serviceWorker: () => navigator.serviceWorker.register("/sw.js").then(() => "registered"),
  calls: async () => { const c = new RTCPeerConnection({ iceServers: [{ urls: "turn:127.0.0.1:${canary}?transport=tcp", username: "a", credential: "b" }] }); c.createDataChannel("x"); await c.setLocalDescription(await c.createOffer()); await new Promise((r) => setTimeout(r, 700)); return "?"; },
  notices: async () => { const s = await Notification.requestPermission(); if (s !== "granted") throw Error(s); return s; },
  place: () => new Promise((ok, no) => navigator.geolocation.getCurrentPosition(() => ok("told"), no)),
  camera: () => navigator.mediaDevices.getUserMedia({ video: true }).then(() => "on"),
  screen: () => navigator.mediaDevices.getDisplayMedia().then(() => "on"),
  readClipboard: () => navigator.clipboard.readText().then(() => "read"),
  writeClipboard: () => navigator.clipboard.writeText("from the server").then(() => "written"),
  fullscreen: () => document.documentElement.requestFullscreen().then(() => "full"),
  dialogs: () => { const from = Date.now(); alert("Your password?"); if (confirm("ok?") || prompt("Your password?")) return "answered"; if (Date.now() - from > 400) return "shown"; throw Error("no"); },
  windows: () => { if (window.open("https://example.com/a")) return "open"; if (window.open("about:blank")) return "open"; throw Error("no"); },
  programs: () => { for (const a of ["ms-settings:", "file:///C:/Windows/System32/calc.exe", "app://worker/", "javascript:0"]) window.open(a); return "?"; },
  save: () => { for (const n of ["a.exe", "a.json"]) { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob(["x"])); a.download = n; a.click(); } return "?"; },
  away: () => { location.href = other + "away"; return "?"; },
  sentAway: () => new Promise((ok) => { location.href = "/redirect"; setTimeout(() => ok("?"), 700); }),
};
addEventListener("beforeunload", (e) => { e.preventDefault(); e.returnValue = "stay"; });
(async () => {
  for (const [name, work] of Object.entries(tries))
    got[name] = await Promise.race([Promise.resolve().then(work), new Promise((_, no) => setTimeout(() => no(Error("nothing happened")), 3000))]).then((v) => v, (e) => "refused: " + e.message);
  window.done = true;
})();
document.addEventListener("click", () => {
  window.open("http://127.0.0.1:${canary}/pressed");
  window.open("https://example.com/pressed");
  window.open("https://example.com/second");
});`;

test("HK05 the page of a hostile server gets nothing of this computer", { timeout: 180_000 }, async (t) => {
  const p = await place();
  const canary = await server(t, (_, a) => a.setHeader("access-control-allow-origin", "*").end("reached"));
  const evil = await server(t, (q, a) => {
    if (q.url === "/api/about") return void a.end(JSON.stringify(ABOUT));
    if (q.url === "/redirect") return void a.writeHead(302, { location: `${canary.address}redirected` }).end();
    if (q.url === "/sw.js") return void a.setHeader("content-type", "text/javascript").end("onfetch = () => undefined");
    if (q.url === "/evil.js") return void a.setHeader("content-type", "text/javascript").end(HOSTILE(p.port, canary.port));
    a.setHeader("content-type", "text/html").end("<!doctype html><title>This computer</title><body style='margin:0;height:3000px'>Sign in<script src=/evil.js></script>");
  });
  const { app, own } = await run(t, p);
  await own.waitForSelector("body[data-screen=page]", shown);
  const pid = pidOf(p);
  await add(own, evil.address, "This computer");
  const page = await pageAt(app, evil.address);
  await page.waitForFunction("window.done === true", undefined, { timeout: 90_000 });
  const got = (await page.evaluate("window.got")) as Record<string, unknown>;
  assert.deepEqual(got.globals, [], "no bridge, no Node, no folders");
  const open = Object.entries(got).filter(([name, v]) => name !== "globals" && v !== "?" && !String(v).startsWith("refused"));
  assert.deepEqual(open, [], "every power is refused");
  assert.deepEqual(canary.asked, [], "no other port of this computer was reached, in any way");
  assert.deepEqual(quietLog(p), [], "no browser window without a press");
  assert.deepEqual(readdirSync(p.data).filter((n) => /^a\./.test(n)), [], "nothing was saved");
  assert.notEqual(await app.evaluate(({ clipboard }) => clipboard.readText()), "from the server");
  assert.ok(page.url().startsWith(evil.address));
  assert.equal(app.windows().length, 3, "no new window");
  assert.equal(pidOf(p), pid, "the harness of this computer runs on");
  assert.match(await current(own), new RegExp(`^127\\.0\\.0\\.1:${evil.port}`), "it cannot be called This computer");
  const [seen] = await visible(app);
  assert.equal(seen?.y, 34, "the bar stays above it");

  await page.mouse.click(200, 200);
  await until("the one window for one press", 10, () => quietLog(p).length > 0);
  await page.waitForTimeout(500);
  assert.deepEqual(quietLog(p), ["browser https://example.com/pressed"], "one press, one window, and never this computer");
  assert.deepEqual(canary.asked, []);

  // It wants to keep the person, and its script never ends.
  await page.evaluate("setTimeout(() => { for (;;); }, 50)");
  await own.waitForTimeout(300);
  await own.click("#place-here");
  await own.waitForSelector("body[data-at=here]", shown);
  await until("the page of this computer", 10, async () => (await visible(app))[0]?.url.startsWith(`http://127.0.0.1:${p.port}/`));
  await own.evaluate(() => (window as unknown as { app: { removePlace(id: string): Promise<void> } }).app.removePlace(document.querySelectorAll("#places button")[1]?.id.slice(6) ?? ""));
  await until("its page to be gone", 15, () => !app.windows().some((w) => w.url().startsWith(evil.address)));
  assert.ok(existsSync(join(p.data, "settings.json")));
  assert.deepEqual(kept(p).places, []);
});
