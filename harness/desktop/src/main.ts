/** The app: one window, a sign beside the clock, and the harness behind both. */
import { app, ipcMain, Menu, protocol, Tray, type IpcMainInvokeEvent, type MenuItemConstructorOptions } from "electron";
import { appendFileSync, existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { isAbsolute, join } from "node:path";
import { call, type TaskRow } from "./client.js";
import { askFolder, blocker, loginItems, openOutside, quiet, readMachine, startSignIn } from "./computer.js";
import { answerOf, deskFor, EXAMPLES, MOST_TEXT, offerNow, readList, readProof, readyExample, repeat, stageOf, startFirst, type First, type TaskDetail } from "./first.js";
import { Harness } from "./harness.js";
import { Awake, startAtLogin } from "./power.js";
import { look, pathForHarness, type Name, type Program } from "./programs.js";
import { mayCall } from "./rules.js";
import { detached, type Mode } from "./starter.js";
import { stateOf, workIsDue, type State } from "./state.js";
import { iconFor } from "./tray-icon.js";
import { ACTIONS, SCREENS, type Action, type AgentView, type Draft, type ExampleId, type Stage, type TaskView, type View } from "./view.js";
import { OWN, Window } from "./window.js";

const POLL_MS = 1_000;
const LOOK_MS = 2_500;
const SLOW_MS = 12_000;
const WAIT_MS = 120_000; // an install or a sign-in; after that its button comes back
const RESTARTS = 3; // in ten minutes; after that a person should look

const AGENTS: Record<Name, { label: string; maker: string; page: string; signIn: string[] }> = {
  claude: { label: "Claude Code", maker: "Anthropic", page: "https://code.claude.com/docs/en/setup", signIn: ["auth", "login"] },
  codex: { label: "Codex", maker: "OpenAI", page: "https://developers.openai.com/codex/cli", signIn: ["login"] },
};
const NAMES = Object.keys(AGENTS) as Name[];

// A trial keeps to its own folder, so that it never touches the data of a real harness.
app.setPath("userData", process.env.WORKER_APP_DATA || join(app.getPath("appData"), "TheWorker trial"));
const data = app.getPath("userData");
mkdirSync(data, { recursive: true });
const option = (name: string) => process.argv.find((a) => a.startsWith(`--${name}=`))?.slice(name.length + 3);

/** Times for the measurements, and what went wrong. Never a token or a text of the person. */
const note = (what: string) => appendFileSync(join(data, "app.log"), `${Date.now()} ${what}\n`);
note("main");

// --- Settings -----------------------------------------------------------------------------------

interface Settings {
  folder: string;
  keepAwake: boolean;
  startAtLogin: boolean;
  /** Where Claude Code and Codex worked the last time. */
  programs: Partial<Record<Name, string>>;
  /** The first start is over: a task was started, or the person skipped it. */
  begun: boolean;
  /** Kept from the first letter, so that a crash or a restart does not lose it. */
  draft: Draft | null;
  /** The first task, from the moment the person started it. `first` is null until the server has it. */
  sent: (Draft & { at: string; first: First | null; daily?: string | null; keep?: boolean }) | null;
  /** The person has seen its result and went on. */
  over: boolean;
  /** Without it, work ends when the window is closed. */
  keepRunning: boolean;
}

const settingsFile = join(data, "settings.json");
const settings: Settings = {
  folder: process.env.WORKER_APP_FOLDER || join(app.getPath("documents"), "worker"),
  keepAwake: false,
  startAtLogin: false,
  programs: {},
  begun: false,
  draft: null,
  sent: null,
  over: false,
  keepRunning: true,
  ...(existsSync(settingsFile) ? (JSON.parse(readFileSync(settingsFile, "utf8")) as Partial<Settings>) : {}),
};
function change(part: Partial<Settings>): void {
  Object.assign(settings, part);
  writeFileSync(settingsFile, JSON.stringify(settings, null, 2), { mode: 0o600 });
}

// --- State --------------------------------------------------------------------------------------

function findPython(): string {
  const file = process.platform === "win32" ? "python.exe" : "bin/python3";
  const own = [join(process.resourcesPath, "runtime", file), join(__dirname, "..", "..", "var", "runtime", file)];
  return process.env.WORKER_APP_PYTHON || (own.find(existsSync) ?? "python-is-missing");
}

const python = findPython();
const downloads = process.env.WORKER_APP_DOWNLOADS || app.getPath("downloads");
const desk = (kind: ExampleId) => deskFor(kind, data, python, downloads, process.env.WORKER_APP_STARTS ?? "");
const firstDraft = (): Draft => {
  const example = readyExample(downloads);
  return { text: EXAMPLES[example].text, example };
};

/** Where the harness starts. The person's folder is made with the first task, not before. */
function startFolder(): string {
  if (existsSync(settings.folder)) return settings.folder;
  const empty = join(data, "empty");
  mkdirSync(empty, { recursive: true });
  return empty;
}

const path = async () => pathForHarness(await readMachine(settings.programs));
const harness = new Harness({
  data,
  home: option("home") || process.env.WORKER_APP_HOME || join(data, "harness"),
  port: Number(process.env.WORKER_APP_PORT) || 8865,
  starter: detached(python, startFolder, path),
});
const awake = new Awake(blocker);

let window: Window | null = null;
let tray: Tray | null = null;
let screen: View["screen"] = settings.sent && !settings.over ? "task" : settings.begun ? "starting" : "first";
let phase: View["phase"] = "starting";
let details = "";
let problem: string | null = null;
let rows: TaskRow[] | null = null;
let detail: TaskDetail | null = null; // of the first task
let pausing = false;
let stopping = false;
let found: Program[] | null = null;
const opened = new Map<Name, number>(); // when an install page or a sign-in was opened
let startedWith = ""; // the agents that were ready when the harness started
let restarts: number[] = [];
let busy: Promise<unknown> = Promise.resolve();

const ready = () => NAMES.filter((n) => found?.some((p) => p.name === n && p.signedIn === "yes"));
function state(): State {
  if (phase === "starting" || phase === "slow") return { kind: "starting", working: 0, needsYou: 0, text: "Getting ready." };
  return stateOf(phase === "off" || phase === "failed" ? null : (rows ?? []), harness.mode, pausing);
}

function agents(): AgentView[] | null {
  return found && found.map((p) => ({
    id: p.name,
    label: AGENTS[p.name].label,
    maker: AGENTS[p.name].maker,
    version: p.version,
    state: p.signedIn === "yes" ? "ready" : p.version ? "signed_out" : p.path ? "broken" : "missing",
    waiting: Date.now() - (opened.get(p.name) ?? 0) < WAIT_MS,
  }));
}

function stageNow(): { stage: Stage; until: string | null } {
  const as = (stage: Stage) => ({ stage, until: null });
  if (detail) return stageOf(detail, Date.now());
  if (settings.sent?.first) return as("running"); // started, and not asked about yet
  if (phase === "failed" || phase === "off") return as("unstarted");
  return as(found && !ready().length ? "need" : "soon");
}

function taskView(): TaskView | null {
  const { sent } = settings;
  if (!sent) return null;
  const { stage, until } = stageNow();
  const over = stage === "checked" || stage === "unchecked";
  return {
    text: sent.text,
    title: sent.example ? EXAMPLES[sent.example].title : sent.text,
    example: sent.example,
    sentAt: sent.at,
    endedAt: detail?.runs[0]?.ended_at ?? null,
    stage, until,
    list: sent.example && sent.first ? readList(desk(sent.example)) : [],
    // Shown as proof only together with the server's own word that the check passed.
    proof: sent.example && over ? readProof(desk(sent.example)) : null,
    answer: detail && over ? answerOf(detail) : "",
    offer: sent.first && offerNow(sent.first, stage, { daily: sent.daily, keep: sent.keep }),
    daily: sent.daily,
    keep: sent.keep,
    confirm: stage === "unchecked" && !!detail?.checks.some((c) => c.status === "needs_person"),
  };
}

function view(): View {
  return {
    screen, phase, details, agents: agents(), examples: Object.values(EXAMPLES), problem, stopping,
    folder: settings.folder,
    draft: settings.draft ?? (settings.draft = firstDraft()),
    task: taskView(),
    keepRunning: settings.keepRunning,
    state: state(),
    ours: harness.ours,
    keepAwake: settings.keepAwake,
    awakeNow: awake.on,
    startAtLogin: settings.startAtLogin,
  };
}

let drawn = "";
function draw(): void {
  const now = view();
  window?.show(now);
  const key = JSON.stringify([now.state, now.ours]);
  if (key === drawn) return;
  drawn = key;
  Menu.setApplicationMenu(Menu.buildFromTemplate([{ label: "worker", submenu: menu() }, { role: "editMenu" }, { role: "viewMenu" }]));
  if (!tray) return;
  tray.setImage(iconFor(now.state.kind));
  tray.setToolTip(`worker. ${now.state.text}`);
  tray.setContextMenu(Menu.buildFromTemplate(menu()));
}

function menu(): MenuItemConstructorOptions[] {
  const now = state();
  const paused = now.kind === "paused" || now.kind === "pausing";
  const on = now.kind !== "off";
  const can = harness.ours && now.kind !== "starting";
  const show = (to: "page" | "settings") => () => void openWindow().then(() => go(to));
  return [
    { label: now.text, enabled: false },
    { type: "separator" },
    { label: "Open worker", click: settings.begun && settings.over ? show("page") : () => void openWindow() },
    { label: "Settings", accelerator: "CommandOrControl+,", click: show("settings") },
    { type: "separator" },
    ...(on
      ? [
          { label: paused ? "Go on" : "Pause: start no new task", enabled: can, click: () => void act(paused ? "resume" : "pause") },
          { label: "Stop everything", enabled: can, click: () => void openWindow().then(() => go("settings")).then(() => act("stop")) },
        ]
      : [{ label: "Start", click: () => void act("start") }]),
    { type: "separator" },
    { label: "Quit this app, keep working", click: () => app.quit() },
  ];
}

// --- The harness --------------------------------------------------------------------------------

/** Start, stop and pause run one after the other. */
function inTurn(work: () => Promise<void>): Promise<void> {
  const next = busy.then(work).catch((error: unknown) => {
    phase = "failed";
    details = [error instanceof Error ? error.message : String(error), harness.lastWords()].filter(Boolean).join("\n");
    note(`failed ${details.split("\n")[0]}`);
    if (screen === "page") screen = "starting";
  });
  busy = next;
  return next.then(refresh);
}

async function startNow(mode: Mode): Promise<void> {
  phase = "starting";
  details = "";
  draw();
  const slow = setTimeout(() => ((phase = "slow"), draw()), SLOW_MS);
  startedWith = ready().join();
  await harness.start(mode).finally(() => clearTimeout(slow));
  note(`harness-ready ${harness.pid}`);
  await connected();
}

async function connected(): Promise<void> {
  if (harness.session) await window?.load(harness.session);
  phase = "ready";
  if (screen === "starting") screen = "page";
}

const replace = (mode: Mode) => inTurn(async () => {
  await harness.stop();
  await startNow(mode);
});

async function refresh(): Promise<void> {
  // No answer is no news: a busy server keeps its last state.
  rows = (await harness.tasks()) ?? rows;
  if (!harness.session) rows = null;
  awake.update(settings.keepAwake, workIsDue(rows, harness.mode, Date.now()));
  const id = settings.sent?.first?.id;
  if (id && !settings.over && harness.session) detail = await call<TaskDetail>(harness.session, `api/tasks/${id}`).catch(() => detail);
  if (detail && stageNow().stage === "signin") await signedInAgain();
  draw();
}

/** Finishes a pause that waits, starts the harness again if it died, and starts a first task that waits. */
async function tick(): Promise<void> {
  await busy;
  await refresh();
  if (pausing && state().working === 0) {
    pausing = false;
    if (!window && !settings.keepRunning) return leave();
    // The harness has no pause of its own, so it is replaced by one that only serves the page.
    await replace("web");
  } else if (phase === "ready" && harness.gone) {
    restarts = restarts.filter((t) => t > Date.now() - 600_000);
    note("harness-gone");
    const mode = harness.mode;
    if (restarts.length < RESTARTS) {
      restarts.push(Date.now());
      await replace(mode);
    } else await inTurn(() => Promise.reject(new Error("It ended four times in ten minutes.")));
  }
  await begin();
}

/** The person chose that work ends with the window. What ran was finished first. */
const leave = () => inTurn(async () => {
  await harness.stop();
  phase = "off";
  app.quit();
});

/** Goes on with a task whose sign-in had ended. The server would try again only after an hour. */
let triedAt = 0;
async function signedInAgain(): Promise<void> {
  const engine = settings.sent?.first?.engine;
  const id = settings.sent?.first?.id;
  if (!engine || !id || !harness.session || !opened.has(engine) || Date.now() - triedAt < 5_000) return;
  if ((await look(engine, await readMachine(settings.programs))).signedIn !== "yes") return;
  triedAt = Date.now();
  await call(harness.session, `api/tasks/${id}/wake`, {}).catch((error: unknown) => note(`wake ${String(error)}`));
}

let beginning = false;
async function begin(): Promise<void> {
  const [engine] = ready();
  const { sent } = settings;
  if (beginning || !sent || sent.first || !engine || phase !== "ready") return;
  beginning = true;
  try {
    // The harness asks its agents only every five minutes, so it would not know this one yet.
    if (startedWith !== ready().join()) await replace("up");
    if (!harness.session) return;
    const first = await startFirst(harness.session, sent.text, sent.example, engine, settings.folder, sent.example && desk(sent.example));
    note("first-started");
    change({ sent: { ...sent, first }, begun: true });
  } catch (error) {
    problem = error instanceof Error ? error.message : String(error);
    change({ sent: null, draft: { text: sent.text, example: sent.example } });
    screen = "first";
  } finally {
    beginning = false;
  }
  await refresh();
}

// --- The agents ---------------------------------------------------------------------------------

let looking = false;
async function lookAround(): Promise<void> {
  if (looking || !window || screen === "page" || (screen === "task" && found && settings.sent?.first)) return;
  if (found && ready().length === NAMES.length) return;
  looking = true;
  try {
    // Read again each time: an installer changes PATH while the app runs.
    const machine = await readMachine(settings.programs);
    const known = (n: Name) => found?.find((p) => p.name === n && p.signedIn === "yes");
    const now = await Promise.all(NAMES.map(async (n) => known(n) ?? look(n, machine)));
    if (!found) note("agents-known");
    // Installed or signed in: what was waited for is there, and the next step has its own button.
    for (const p of now) {
      const was = found?.find((f) => f.name === p.name);
      if (was && (was.path !== p.path || was.signedIn !== p.signedIn)) opened.delete(p.name);
    }
    found = now;
    const places = Object.fromEntries(now.filter((p) => p.version).map((p) => [p.name, p.path]));
    if (JSON.stringify(places) !== JSON.stringify(settings.programs)) change({ programs: places });
  } finally {
    looking = false;
  }
  draw();
  await begin();
}

// --- What the own screen may ask for ------------------------------------------------------------

function go(to: (typeof SCREENS)[number]): void {
  if (to === "page") {
    // A task that has not started yet keeps its text in the field of the first start.
    change({ begun: true, over: true, ...(settings.sent?.first ? {} : { sent: null }) });
    screen = phase === "ready" ? "page" : "starting";
  } else if (to === "first") {
    change({ sent: null, over: false, draft: settings.sent ? { text: settings.sent.text, example: settings.sent.example } : settings.draft });
    detail = null;
    screen = "first";
  } else screen = to === "task" && !settings.sent ? "first" : to;
  stopping = false;
  draw();
  void lookAround();
}

async function act(action: Action): Promise<void> {
  if (action === "stop") stopping = true;
  if (action === "stop-no") stopping = false;
  if (action === "pause") pausing = true;
  if (action === "resume" && pausing) pausing = false;
  else if (action === "resume") return replace("up");
  if (action === "start") return inTurn(() => startNow("up"));
  const id = settings.sent?.first?.id;
  if (action === "cancel") {
    if (id && harness.session) await call(harness.session, `api/tasks/${id}/cancel`, {});
    go("first");
  }
  if (action === "confirm" && id && harness.session) await call(harness.session, `api/tasks/${id}/confirm`, { yes: true });
  if (action === "stop-yes" || (action === "stop" && state().working === 0)) {
    stopping = pausing = false;
    return inTurn(async () => {
      await harness.stop();
      phase = "off";
    });
  }
  return refresh();
}

/** An example is one only with its own words. A changed one is a task of the person. */
function exampleOf(text: string, example: unknown): ExampleId | null {
  const found = Object.values(EXAMPLES).find((e) => e.id === example);
  return found && found.text === text.trim() ? found.id : null;
}
const isName = (value: unknown): value is Name => NAMES.includes(value as Name);
const isText = (value: unknown, most: number): value is string => typeof value === "string" && value.trim() !== "" && value.length <= most;

/** Each argument is checked here. The screen names an agent or an action, never a path or a command. */
const calls: Record<string, (...args: unknown[]) => unknown> = {
  ready: () => draw(),
  draft(text, example) {
    if (typeof text === "string" && text.length <= MOST_TEXT) change({ draft: { text, example: exampleOf(text, example) } });
  },
  firstTask(text, example) {
    if (!isText(text, MOST_TEXT) || settings.sent) return; // a second Enter starts nothing
    const draft = { text: text.trim(), example: exampleOf(text, example) };
    change({ sent: { ...draft, at: new Date().toISOString(), first: null }, draft: null, over: false });
    note("sent");
    problem = null;
    detail = null;
    screen = "task";
    draw();
    return phase === "failed" ? act("start").then(begin) : begin();
  },
  async say(text) {
    const first = settings.sent?.first;
    if (!isText(text, MOST_TEXT) || !harness.session || !first) return;
    let route = `/task/${first.id}`;
    if (detail?.status !== "done") await call(harness.session, `api/tasks/${first.id}/answer`, { text });
    else {
      const chat = await call<{ id: string }>(harness.session, "api/chats", { engine: first.engine, workspace: startFolder() });
      await call(harness.session, `api/chats/${chat.id}/messages`, { text });
      route = `/chat/${chat.id}`;
    }
    await window?.open(route);
    go("page");
  },
  install(agent) {
    if (!isName(agent)) return;
    openOutside(AGENTS[agent].page);
    opened.set(agent, Date.now());
    draw();
  },
  async signIn(agent) {
    const at = isName(agent) && found?.find((p) => p.name === agent)?.path;
    if (!isName(agent) || !at) return;
    startSignIn(at, AGENTS[agent].signIn, await readMachine(settings.programs));
    opened.set(agent, Date.now());
    draw();
  },
  async chooseFolder() {
    const folder = window && (await askFolder(window.it));
    if (folder && isAbsolute(folder)) change({ folder });
    draw();
  },
  async answer(offer, yes, at) {
    const { sent } = settings;
    if (!sent?.first || offer !== taskView()?.offer) return; // a second click on an offer that is gone
    const time = typeof at === "string" && /^([01]\d|2[0-3]):[0-5]\d$/.test(at) ? at : "18:00";
    if (offer === "daily") {
      if (yes === true && harness.session && sent.example) await repeat(harness.session, sent.first, desk(sent.example), time);
      change({ sent: { ...sent, daily: yes === true ? time : null } });
    } else {
      change({ sent: { ...sent, keep: yes === true }, keepRunning: yes === true });
      if (yes === true) setAtLogin(true);
    }
    return refresh();
  },
  act: (action) => (ACTIONS.includes(action as Action) ? act(action as Action) : undefined),
  go: (to) => (SCREENS.includes(to as "page") ? go(to as "page") : undefined),
  set(name, on) {
    if (typeof on !== "boolean") return;
    if (name === "keepAwake") change({ keepAwake: on });
    if (name === "keepRunning") change({ keepRunning: on });
    if (name === "startAtLogin") setAtLogin(on);
    return refresh();
  },
  async connect(link) {
    problem = null;
    if (isText(link, 300) && (await harness.connect(link))) {
      await connected();
      screen = "page";
    } else problem = "Nothing answers at that link. Copy the whole last line that it printed.";
    return refresh();
  },
};
const setAtLogin = (on: boolean) => change({ startAtLogin: startAtLogin(loginItems, on, app.isPackaged ? [] : [app.getAppPath()]) });

for (const [channel, work] of Object.entries(calls))
  ipcMain.handle(channel, async (event: IpcMainInvokeEvent, ...args: unknown[]) => {
    const frame = event.senderFrame;
    if (!mayCall(frame && { url: frame.url, top: frame.parent === null }, OWN)) throw new Error("Refused.");
    await work(...args);
  });

// --- Start --------------------------------------------------------------------------------------

async function openWindow(): Promise<void> {
  if (window) return window.toFront();
  window = new Window(note);
  pausing &&= settings.keepRunning;
  window.it.on("closed", () => {
    window = null;
    if (!settings.keepRunning && harness.ours) pausing = true; // finishes what runs, and then ends
  });
  window.it.on("resize", draw);
  if (screen === "page" || screen === "settings") screen = "starting";
  draw();
  void lookAround();
  if (phase === "ready") {
    await connected();
    draw();
  }
}

async function main(): Promise<void> {
  await app.whenReady();
  note("ready");
  change({});
  if (!quiet) {
    tray = new Tray(iconFor("starting"));
    tray.on("click", () => void openWindow());
  } else Object.assign(globalThis, { workerMenu: () => Menu.buildFromTemplate(menu()) }); // a test cannot click on a tray
  if (!process.argv.includes("--hidden")) void openWindow();
  draw();
  await inTurn(() => startNow("up"));
  const again = (work: () => Promise<void>, ms: number): void =>
    void work().catch((error: unknown) => note(`error ${String(error)}`)).finally(() => setTimeout(() => again(work, ms), ms));
  again(tick, POLL_MS);
  again(lookAround, LOOK_MS);
}

protocol.registerSchemesAsPrivileged([{ scheme: "app", privileges: { standard: true, secure: true, supportFetchAPI: true } }]);
app.enableSandbox();
if (app.requestSingleInstanceLock()) {
  app.on("second-instance", () => void openWindow());
  app.on("window-all-closed", () => undefined); // the work goes on, and so does the sign beside the clock
  void main();
} else {
  note("already-open"); // the first one shows its window
  app.quit();
}
