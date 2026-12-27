/**
 * The one window: the app's own screen, and under its bar the page of the harness or of a server that
 * the person added, each with its own rules. No page can draw on the bar, so it always says where one is.
 */
import { app, BrowserWindow, nativeTheme, net, session, WebContentsView, type WebContents } from "electron";
import { basename, join } from "node:path";
import { pathToFileURL } from "node:url";
import type { Session } from "./client.js";
import { openOutside, quiet } from "./computer.js";
import { HERE, inWords, type Place } from "./places.js";
import { mayLoad, maySave, mayUse, Touch, wayFor, wayOut, withPolicy } from "./rules.js";
import type { View } from "./view.js";

export const OWN = "app://worker/";
/** The height of the bar in app.css (--bar), in pixels. */
const BAR = 34;
const ROOT = join(__dirname, "..", "..");
const SAFE = { sandbox: true, contextIsolation: true, nodeIntegration: false, webviewTag: false } as const;
const FILES: Record<string, string> = {
  "/": "app/index.html",
  "/app.css": "app/app.css",
  "/ui.js": "out/src/ui.js",
  "/fonts/hanken-grotesk-latin-wght-normal.woff2": "app/fonts/hanken-grotesk-latin-wght-normal.woff2",
  "/fonts/geist-mono-latin-wght-normal.woff2": "app/fonts/geist-mono-latin-wght-normal.woff2",
};

/**
 * Everything that leads out of `base()` opens in the normal browser, or nowhere. With a `touch`, the page
 * comes from a server that the person added, and it opens the browser only right after a press.
 */
function fence(contents: WebContents, base: () => string, touch?: Touch): void {
  const wayOf = (address: string) => wayFor(address, base(), touch !== undefined);
  const leave = (address: string) => {
    if (wayOf(address) === "browser" && (!touch || touch.take())) openOutside(address);
  };
  const guard = (event: { preventDefault(): void; url: string; isMainFrame: boolean }) => {
    if (wayOf(event.url) === "stay") return;
    event.preventDefault();
    if (event.isMainFrame) leave(event.url);
  };
  contents.on("will-frame-navigate", guard);
  contents.on("will-redirect", guard);
  contents.on("will-attach-webview", (event) => event.preventDefault());
  contents.setWindowOpenHandler(({ url }) => {
    if (wayOf(url) === "stay") void contents.loadURL(url).catch(() => undefined);
    else leave(url);
    return { action: "deny" };
  });
  if (!touch) return;
  contents.on("input-event", (_, input) => {
    if (input.type === "mouseUp" || input.type === "keyDown" || input.type === "rawKeyDown") touch.now();
  });
  contents.on("will-prevent-unload", (event) => event.preventDefault()); // it cannot keep the person there
  // Without an answer Electron takes the first device that it finds.
  contents.on("select-bluetooth-device", (event, _, choose) => (event.preventDefault(), choose("")));
  contents.setWebRTCIPHandlingPolicy("disable_non_proxied_udp");
}

function rules(partition: string, base: () => string, touch?: Touch) {
  const kept = session.fromPartition(partition);
  const may = (permission: string, asking: string) => mayUse(permission, asking, base());
  kept.setPermissionRequestHandler((_, permission, answer, details) => answer(may(permission, details.requestingUrl) && (!touch || touch.take())));
  kept.setPermissionCheckHandler((_, permission, origin) => may(permission, origin) && !touch);
  kept.setDevicePermissionHandler(() => false);
  kept.webRequest.onBeforeRequest((details, answer) => answer({ cancel: !mayLoad(details.url, base()) }));
  if (touch) {
    kept.webRequest.onHeadersReceived((details, answer) => answer({ responseHeaders: withPolicy(details.responseHeaders) }));
    // Windows would send the name and a proof of the password to a server with a short name by itself.
    kept.allowNTLMCredentialsForDomains("nobody.invalid");
  }
  // Only what the page made itself, such as a bot as a file. The person is asked where to put it.
  kept.on("will-download", (event, item) => {
    const name = basename(item.getFilename());
    if (!maySave(item.getURL(), base(), touch && name) || (touch && !touch.take())) return event.preventDefault();
    if (quiet) item.setSavePath(join(app.getPath("userData"), name));
    else item.setSaveDialogOptions({ defaultPath: join(app.getPath("downloads"), name) });
  });
  return kept;
}

/** The storage of one server. No other place reads it, not even one at the same address with another port. */
export const storageOf = (place: Place) => `persist:place-${place.id}`;

/** What the page of a server has less than the page of this computer: no dialogs, no files, no devices. */
const LESS = { disableDialogs: true, disableBlinkFeatures: "FileSystemAccessLocal,WebBluetooth,WebUSB,WebHID,Serial,WebNFC" } as const;

interface Visit {
  view: WebContentsView;
  place: Place;
  loaded: boolean;
  touch: Touch;
}

export class Window {
  readonly it: BrowserWindow;
  readonly #page: WebContentsView;
  readonly #note: (what: string) => void;
  #base = "http://127.0.0.1:1/";
  #loaded = false;
  readonly #visits = new Map<string, Visit>();
  readonly #lost: (place: Place, why: string) => void;
  #over: WebContentsView | null = null;
  readonly #color: string;

  /** `lost`: the page of a server ended, or an address in it did not load. */
  constructor(note: (what: string) => void, lost: (place: Place, why: string) => void) {
    this.#note = note;
    this.#lost = lost;
    const dark = nativeTheme.shouldUseDarkColors;
    const backgroundColor = dark ? "#000000" : "#ffffff";
    this.#color = backgroundColor;
    const own = rules("own", () => OWN);
    if (!own.protocol.isProtocolHandled("app"))
      own.protocol.handle("app", (request) => {
        const file = FILES[new URL(request.url).pathname];
        return file ? net.fetch(pathToFileURL(join(ROOT, file)).href) : new Response(null, { status: 404 });
      });
    this.it = new BrowserWindow({
      width: 1280,
      height: 820,
      minWidth: 420,
      minHeight: 480,
      title: "worker",
      backgroundColor,
      autoHideMenuBar: true,
      show: !quiet,
      // Tests draw far outside the screen and take no focus.
      ...(quiet ? { x: -20_000, y: -20_000, skipTaskbar: true } : {}),
      webPreferences: { ...SAFE, session: own, preload: join(__dirname, "preload.js") },
    });
    if (quiet) this.it.showInactive();
    // "persist": the theme and the text size stay. The cookie has no end date, so it is not stored.
    const kept = rules("persist:page", () => this.#base);
    this.#page = new WebContentsView({ webPreferences: { ...SAFE, session: kept } });
    this.#page.setBackgroundColor(backgroundColor);
    this.#page.setVisible(false);
    this.it.contentView.addChildView(this.#page);
    fence(this.it.webContents, () => OWN);
    fence(this.#page.webContents, () => this.#base);
    this.it.on("closed", () => {
      for (const view of [this.#page, ...[...this.#visits.values()].map((v) => v.view)]) view.webContents?.close();
    });
    void this.it.loadURL(OWN);
    const typing = "new Promise(r=>{const f=()=>document.activeElement?.id==='task'?r(1):requestAnimationFrame(f);requestAnimationFrame(f)})";
    this.it.webContents.once("did-finish-load", () => {
      const seen = "new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r(1))))";
      void this.it.webContents.executeJavaScript(seen).then(() => note("screen-visible"), () => undefined);
      void this.it.webContents.executeJavaScript(typing).then(() => note("can-type"), () => undefined);
    });
  }

  get own(): WebContents {
    return this.it.webContents;
  }

  /** Loads the page out of sight, so that it is there at once when it is wanted. */
  async load(to: Session): Promise<void> {
    this.#base = to.base;
    this.#loaded = false;
    const contents = this.#page.webContents;
    // Without an end date the cookie stays in memory. The page never sees the start token.
    const cookie = { url: to.base, ...to.cookie, httpOnly: true, sameSite: "strict" as const };
    await contents.session.cookies.set(cookie);
    if (contents.isDestroyed()) return;
    await contents.loadURL(to.base).catch((error: unknown) => this.#note(`load ${String(error)}`));
    this.#loaded = true;
  }

  /** An address inside the page, such as `/task/…`. */
  async open(route: string): Promise<void> {
    await this.#page.webContents.executeJavaScript(`void (location.hash = ${JSON.stringify(route)})`);
  }

  /**
   * Shows the page of a server. It has no preload, so it has no way to the app. The answer is null, or
   * in words why it does not work.
   */
  async visit(place: Place): Promise<string | null> {
    if (this.#visits.get(place.id)?.loaded) return null;
    // Before the page is made, so that nothing of it runs with another way out.
    const kept = session.fromPartition(storageOf(place));
    await kept.setProxy(wayOut(place.address, await session.fromPartition("check").resolveProxy(place.address)));
    // What an earlier page left to answer in place of the server. The sign-in stays.
    await kept.clearStorageData({ storages: ["serviceworkers", "cachestorage"] });
    await kept.clearCache();
    if (this.it.isDestroyed()) return "It was closed.";
    this.leave(place);
    const touch = new Touch();
    const base = () => place.address;
    const view = new WebContentsView({ webPreferences: { ...SAFE, ...LESS, session: rules(storageOf(place), base, touch) } });
    const visit: Visit = { view, place, loaded: false, touch };
    this.#visits.set(place.id, visit);
    view.setBackgroundColor(this.#color);
    view.setVisible(false);
    this.it.contentView.addChildView(view);
    const contents = view.webContents;
    fence(contents, base, touch);
    const lose = (why: string) => {
      if (this.#visits.get(place.id) !== visit) return;
      this.leave(place);
      this.#lost(place, why);
    };
    contents.on("render-process-gone", () => lose("The page of this server ended by itself."));
    contents.on("did-fail-load", (_, code, what, __, main) => {
      if (main && code !== -3 && visit.loaded) lose(inWords(new Error(what))); // -3: another address came first
    });
    try {
      await contents.loadURL(place.address);
      visit.loaded = true;
      return this.#visits.get(place.id) === visit ? null : "It was closed.";
    } catch (error) {
      if (this.#visits.get(place.id) === visit) this.leave(place);
      this.#note(`visit ${String(error).split(" loading ")[0]}`);
      return inWords(error);
    }
  }

  /** Ends the page of a server. Its storage stays. */
  leave(place: Place): void {
    const visit = this.#visits.get(place.id);
    if (!visit) return;
    this.#visits.delete(place.id);
    if (this.#over === visit.view) this.#over = null;
    if (!this.it.isDestroyed()) this.it.contentView.removeChildView(visit.view);
    visit.view.webContents?.close();
  }

  show(view: View): void {
    if (this.it.isDestroyed()) return;
    this.own.send("view", view);
    const { at, panel, busy, problem } = view.places;
    const visit = this.#visits.get(at);
    // The page of a server is seen only after this visit's own check of it, and never over what is wrong.
    const server = visit?.loaded && !busy && !problem ? visit.view : null;
    const over = panel ? null : at === HERE ? (view.screen === "page" && this.#loaded ? this.#page : null) : server;
    const [width = 0, height = 0] = this.it.getContentSize();
    // The bar grows with the text size that the person chose.
    const bar = Math.ceil(BAR * this.own.getZoomFactor());
    over?.setBounds({ x: 0, y: bar, width, height: Math.max(0, height - bar) });
    if (over === this.#over) return;
    this.#over?.setVisible(false);
    this.#over = over;
    for (const one of this.#visits.values()) one.touch.seen(one.view === over);
    over?.setVisible(true);
    (over ? over.webContents : this.own).focus();
    if (over === this.#page) this.#note("page-visible");
  }

  /** The list of places, from wherever the keyboard is. */
  toBar(): void {
    this.own.focus();
    this.own.send("bar");
  }

  toFront(): void {
    if (quiet) return;
    if (this.it.isMinimized()) this.it.restore();
    this.it.show();
    this.it.focus();
  }
}

if (quiet) app.commandLine.appendSwitch("disable-features", "CalculateNativeWinOcclusion");
