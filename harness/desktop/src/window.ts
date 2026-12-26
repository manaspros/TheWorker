/** The one window: the app's own screen, and over it the page of the harness, each with its own rules. */
import { app, BrowserWindow, nativeTheme, net, session, WebContentsView, type WebContents } from "electron";
import { basename, join } from "node:path";
import { pathToFileURL } from "node:url";
import type { Session } from "./client.js";
import { openOutside, quiet } from "./computer.js";
import { mayLoad, maySave, mayUse, wayFor } from "./rules.js";
import type { View } from "./view.js";

export const OWN = "app://worker/";
const ROOT = join(__dirname, "..", "..");
const SAFE = { sandbox: true, contextIsolation: true, nodeIntegration: false, webviewTag: false } as const;
const FILES: Record<string, string> = {
  "/": "app/index.html",
  "/app.css": "app/app.css",
  "/ui.js": "out/src/ui.js",
  "/fonts/hanken-grotesk-latin-wght-normal.woff2": "app/fonts/hanken-grotesk-latin-wght-normal.woff2",
  "/fonts/geist-mono-latin-wght-normal.woff2": "app/fonts/geist-mono-latin-wght-normal.woff2",
};

/** Everything that leads out of `base()` opens in the normal browser, or nowhere. */
function fence(contents: WebContents, base: () => string): void {
  const leave = (address: string) => {
    if (wayFor(address, base()) === "browser") openOutside(address);
  };
  const guard = (event: { preventDefault(): void; url: string; isMainFrame: boolean }) => {
    if (wayFor(event.url, base()) === "stay") return;
    event.preventDefault();
    if (event.isMainFrame) leave(event.url);
  };
  contents.on("will-frame-navigate", guard);
  contents.on("will-redirect", guard);
  contents.on("will-attach-webview", (event) => event.preventDefault());
  contents.setWindowOpenHandler(({ url }) => {
    if (wayFor(url, base()) === "stay") void contents.loadURL(url);
    else leave(url);
    return { action: "deny" };
  });
}

function rules(partition: string, base: () => string) {
  const kept = session.fromPartition(partition);
  kept.setPermissionRequestHandler((_, permission, answer, details) =>
    answer(mayUse(permission, details.requestingUrl, base())),
  );
  kept.setPermissionCheckHandler((_, permission, origin) => mayUse(permission, origin, base()));
  kept.setDevicePermissionHandler(() => false);
  kept.webRequest.onBeforeRequest((details, answer) => answer({ cancel: !mayLoad(details.url, base()) }));
  // Only what the page made itself, such as a bot as a file. The person is asked where to put it.
  kept.on("will-download", (event, item) => {
    if (!maySave(item.getURL(), base())) return event.preventDefault();
    const name = basename(item.getFilename());
    if (quiet) item.setSavePath(join(app.getPath("userData"), name));
    else item.setSaveDialogOptions({ defaultPath: join(app.getPath("downloads"), name) });
  });
  return kept;
}

export class Window {
  readonly it: BrowserWindow;
  readonly #page: WebContentsView;
  readonly #note: (what: string) => void;
  #base = "http://127.0.0.1:1/";
  #loaded = false;

  constructor(note: (what: string) => void) {
    this.#note = note;
    const dark = nativeTheme.shouldUseDarkColors;
    const backgroundColor = dark ? "#000000" : "#ffffff";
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
    this.it.on("closed", () => this.#page.webContents.close());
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

  show(view: View): void {
    if (this.it.isDestroyed()) return;
    this.own.send("view", view);
    const over = view.screen === "page" && this.#loaded;
    const [width = 0, height = 0] = this.it.getContentSize();
    this.#page.setBounds({ x: 0, y: 0, width, height });
    if (over === this.#page.getVisible()) return;
    this.#page.setVisible(over);
    (over ? this.#page.webContents : this.own).focus();
    if (over) this.#note("page-visible");
  }

  toFront(): void {
    if (quiet) return;
    if (this.it.isMinimized()) this.it.restore();
    this.it.show();
    this.it.focus();
  }
}

if (quiet) app.commandLine.appendSwitch("disable-features", "CalculateNativeWinOcclusion");
