/** The app: one window, a sign beside the clock, and the harness behind both. */
import { app, ipcMain, Menu, protocol, safeStorage, Tray, type IpcMainInvokeEvent, type MenuItemConstructorOptions } from "electron";
import { randomBytes, randomUUID } from "node:crypto";
import { appendFileSync, existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { delimiter, dirname, isAbsolute, join } from "node:path";
import { ask, call, type TaskRow, type Work } from "./client.js";
import { askFolder, askUpdate, loginItems, openOutside, quiet, readMachine, startSignIn } from "./computer.js";
import { answerOf, deskFor, EXAMPLES, MOST_TEXT, offerNow, provesNothing, readList, readProof, readyExample, repeat, stageOf, startFirst, type First, type TaskDetail } from "./first.js";
import { Harness, homesInTerminals } from "./harness.js";
import { readKind } from "./kind.js";
import { onlyOne } from "./lock.js";
import { startAtLogin } from "./login.js";
import { look, pathForHarness, type Name, type Program } from "./programs.js";
import { HERE, readPlaces, type Place } from "./places.js";
import { mayCall } from "./rules.js";
import { detached } from "./starter.js";
import { stateOf, type State } from "./state.js";
import { iconFor } from "./tray-icon.js";
import { Updates } from "./updates.js";
import { ACTIONS, SCREENS, UPDATE, type Action, type AgentView, type Draft, type ExampleId, type Proof, type Stage, type TaskView, type View } from "./view.js";
import { Visits } from "./visits.js";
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

// Each kind of build keeps to its own folder, so that a trial never touches the data of a real harness.
const kind = readKind();
app.setName(kind.name);
app.setAppUserModelId(kind.name);
app.setPath("userData", process.env.WORKER_APP_DATA || join(app.getPath("appData"), kind.data));
const data = app.getPath("userData");
mkdirSync(data, { recursive: true });
/** The setup or the uninstaller asks the app to end, with all that runs. It is started again later. */
const END = "--end-for-setup";
const option = (name: string) => process.argv.find((a) => a.startsWith(`--${name}=`))?.slice(name.length + 3);

/** Times for the measurements, and what went wrong. Never a token or a text of the person. */
const note = (what: string) => appendFileSync(join(data, "app.log"), `${Date.now()} ${what}\n`);
note("main");

// --- Settings -----------------------------------------------------------------------------------

interface Settings {
  folder: string;
  startAtLogin: boolean;
  /** Where Claude Code and Codex worked the last time. */
  programs: Partial<Record<Name, string>>;
  /** The first start is over: a task was started, or the person skipped it. */
  begun: boolean;
  /** Kept from the first letter, so that a crash or a restart does not lose it. */
  draft: Draft | null;
  /** The first task, from the moment the person started it. `first` is null until the server has it. `key` keeps it single. */
  sent: (Draft & { at: string; key: string; first: First | null; daily?: string | null; keep?: boolean }) | null;
  /** The person has seen its result and went on. */
  over: boolean;
  /** Without it, work ends when the window is closed. */
  keepRunning: boolean;
  /** The app held the work only because its window was closed, or for an update. The next start goes on. */
  closing: boolean;
  /** The servers that the person added, and where the person is. */
  places: Place[];
  at: string;
  /** An update was started, and this start of the app is to say what came of it. */
  updating: { from: string; to: string } | null;
}

const settingsFile = join(data, "settings.json");
const settings: Settings = {
  folder: process.env.WORKER_APP_FOLDER || join(app.getPath("documents"), "worker"),
  startAtLogin: false,
  programs: {},
  begun: false,
  draft: null,
  sent: null,
  over: false,
  keepRunning: true,
  closing: false,
  places: [],
  at: HERE,
  updating: null,
  ...(existsSync(settingsFile) ? (JSON.parse(readFileSync(settingsFile, "utf8")) as Partial<Settings>) : {}),
};
settings.places = readPlaces(settings.places);
function change(part: Partial<Settings>): void {
  Object.assign(settings, part);
  writeFileSync(settingsFile, JSON.stringify(settings, null, 2), { mode: 0o600 });
}

// --- State --------------------------------------------------------------------------------------

function findPython(): string {
  const file = process.platform === "win32" ? "python.exe" : "bin/python3";
  const own = [join(process.resourcesPath, "runtime", file), join(__dirname, "..", "..", "var", "runtime-4", "runtime", file)];
  return process.env.WORKER_APP_PYTHON || (own.find(existsSync) ?? "python-is-missing");
}

const python = findPython();
const downloads = process.env.WORKER_APP_DOWNLOADS || app.getPath("downloads");
const desk = (example: ExampleId) => deskFor(example, data, python, downloads, process.env.WORKER_APP_STARTS ?? "");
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

// Last, so that a uv of the person's own is used before the one that comes with the app.
const path = async () => [pathForHarness(await readMachine(settings.programs)), join(dirname(python), process.platform === "win32" ? "" : "..", "tools", "bin")].join(delimiter);
const harness = new Harness({
  data,
  home: option("home") || process.env.WORKER_APP_HOME || join(data, "harness"),
  otherHomes: homesInTerminals(process.env, process.platform, quiet ? null : homedir()),
  port: Number(process.env.WORKER_APP_PORT) || kind.port,
  starter: detached(python, startFolder, path),
  keep: {
    make: () => (quiet && process.env.WORKER_APP_TOKEN) || randomBytes(32).toString("base64url"),
    seal: (token) => (safeStorage.isEncryptionAvailable() ? safeStorage.encryptString(token).toString("base64") : null),
    open(sealed) {
      try {
        return sealed && safeStorage.decryptString(Buffer.from(sealed, "base64"));
      } catch {
        // From another account or computer. Or the app was killed in the first seconds of its very first start,
        // before Chromium wrote its key. Then the harness is ended and started again, and its work tried again.
        return null;
      }
    },
  },
});

let window: Window | null = null;
let tray: Tray | null = null;
let screen: View["screen"] = settings.sent && !settings.over ? "task" : settings.begun ? "starting" : "first";
let phase: View["phase"] = "starting";
let details = "";
let problem: string | null = null;
let rows: TaskRow[] | null = null;
let detail: TaskDetail | null = null; // of the first task
let proof: Proof | null = null; // the next look at the list removes its file
let work: Work | null = null;
let quitting = false; // the app ends, and the work goes on
let leaving = false; // the window was closed, and the app ends when nothing runs any more
let stopping = false;
let found: Program[] | null = null;
const opened = new Map<Name, number>(); // when an install page or a sign-in was opened
let told: string | null = null; // the agents that the harness knows to be ready
let restarts: number[] = [];
let busy: Promise<unknown> = Promise.resolve();

const visits = new Visits(settings, () => change({}), () => draw(), () => window);
const updates = new Updates(
  {
    data,
    build: { app: "TheWorker", version: kind.version, platform: `${process.platform}-${process.arch}` },
    key: kind.updateKey,
    program: process.execPath,
    quiet,
    work: { hold: holdWork, goOn: goOnWithWork, running: runningNow, end: (cut) => inTurn(() => endWork(cut), true) },
    changed: () => draw(),
    remember: (updating) => change({ updating }),
    quit: () => app.quit(),
    note,
  },
  settings.updating,
);
if (settings.updating) change({ updating: null });
/** null: a harness of ours is there or on its way, and has not said yet what runs. */
function runningNow(): number | null {
  if (phase === "starting" || phase === "slow") return null;
  return harness.session && harness.ours ? (work?.running ?? null) : 0;
}
const ready = () => NAMES.filter((n) => found?.some((p) => p.name === n && p.signedIn === "yes"));
function state(): State {
  if (phase === "starting" || phase === "slow") return { kind: "starting", working: 0, needsYou: 0, text: "Getting ready." };
  return stateOf(phase === "ready" ? work : null, rows ?? []);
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
  if (detail && phase !== "off") return stageOf(detail);
  if (phase === "off") return as("off");
  if (settings.sent?.first) return as("running"); // started, and not asked about yet
  if (phase === "failed") return as("unstarted");
  return as(found && !ready().length ? "need" : "soon");
}

/** The app's own proof counts only as long as the server does not call it one of an earlier run. */
function proofNow(example: ExampleId): Proof | null {
  proof = readProof(desk(example)) ?? proof;
  const why = detail && provesNothing(detail);
  return why ? { ok: false, why } : proof;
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
    proof: sent.example && over ? proofNow(sent.example) : null,
    answer: detail && over ? answerOf(detail) : "",
    offer: sent.first && offerNow(sent.first, stage, { daily: sent.daily, keep: sent.keep }),
    daily: sent.daily,
    keep: sent.keep,
    confirm: stage === "unchecked" && !!detail?.checks.some((c) => c.status === "needs_person"),
  };
}

function view(): View {
  return {
    places: visits.view(),
    update: updates.view(),
    screen, phase, details, agents: agents(), examples: Object.values(EXAMPLES), problem, stopping,
    folder: settings.folder,
    draft: settings.draft ?? (settings.draft = firstDraft()),
    task: taskView(),
    keepRunning: settings.keepRunning,
    state: state(),
    keepAwake: work?.awake.on ?? false,
    awakeNow: work?.awake.holding ?? false,
    awakeProblem: work?.awake.problem ?? null,
    startAtLogin: settings.startAtLogin,
  };
}

let drawn = "";
function draw(): void {
  const now = view();
  window?.show(now);
  const key = JSON.stringify([now.state, now.places]);
  if (key === drawn) return;
  drawn = key;
  Menu.setApplicationMenu(Menu.buildFromTemplate([{ label: "worker", submenu: menu() }, { label: "Places", submenu: places() }, { role: "editMenu" }, { role: "viewMenu" }]));
  if (!tray) return;
  tray.setImage(iconFor(now.state.kind));
  tray.setToolTip(`worker. ${now.state.text}`);
  tray.setContextMenu(Menu.buildFromTemplate(menu()));
}

/** Every place, also from the sign beside the clock: a page cannot take these away. */
function places(): MenuItemConstructorOptions[] {
  const to = (work: () => unknown) => () => void openWindow().then(work);
  const { list, at } = visits.view();
  return [
    ...list.map((p, i): MenuItemConstructorOptions => ({
      label: p.address && p.address !== p.name ? `${p.name} (${p.address})` : p.name,
      type: "radio",
      checked: p.id === at,
      ...(i < 9 ? { accelerator: `CommandOrControl+${i + 1}` } : {}),
      click: to(() => visits.go(p.id)),
    })),
    { type: "separator" },
    { label: "Add a server", click: to(() => visits.show("add")) },
    { label: "Go to the list of places", accelerator: "F6", click: to(() => window?.toBar()) },
  ];
}

function menu(): MenuItemConstructorOptions[] {
  const now = state();
  const paused = now.kind === "paused" || now.kind === "pausing";
  const on = now.kind !== "off";
  const can = now.kind !== "starting";
  const show = (to: "page" | "settings") => () => void openWindow().then(() => go(to));
  return [
    { label: now.text, enabled: false },
    { type: "separator" },
    { label: "Open worker", click: settings.begun && settings.over && visits.at === HERE ? show("page") : () => void openWindow() },
    { label: "Places", submenu: places() },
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

/** Start, stop and pause run one after the other. `mine`: who asked wants to know when it fails. */
function inTurn(work: () => Promise<void>, mine = false): Promise<void> {
  const next = busy.then(work).catch((error: unknown) => {
    if (mine) throw error;
    phase = "failed";
    details = [error instanceof Error ? error.message : String(error), harness.lastWords()].filter(Boolean).join("\n");
    note(`failed ${details.split("\n")[0]}`);
    if (screen === "page") screen = "starting";
  });
  busy = next.catch(() => undefined);
  return next.then(refresh);
}

/** `asked`: the person wants it to run. Without that, an earlier "Stop everything" still counts. */
async function startNow(asked: boolean): Promise<void> {
  phase = "starting";
  details = "";
  work = null; // what the last one said counts no more
  draw();
  const slow = setTimeout(() => ((phase = "slow"), draw()), SLOW_MS);
  // What the app itself held goes on. Only the person's own "Stop everything" stays.
  const now = await harness.start(asked || settings.closing).finally(() => clearTimeout(slow));
  if (now === "stopped") {
    note("stays-stopped");
    return off();
  }
  note(`harness-ready ${harness.pid}`);
  await connected();
}

async function connected(): Promise<void> {
  const { session } = harness;
  if (session) {
    if (settings.closing && !leaving && !updates.holds) {
      await call(session, "api/work/go-on", {});
      change({ closing: false });
    }
    work = await call<Work>(session, "api/work");
    await tellFolder();
    await window?.load(session);
  }
  phase = "ready";
  if (screen === "starting") screen = "page";
}

function off(): void {
  phase = "off";
  work = null;
  rows = null;
  if (screen === "page") screen = "starting";
}

/** New work on the page goes into the person's folder. One that runs in a terminal keeps its own. */
async function tellFolder(): Promise<void> {
  if (harness.session && harness.ours) await call(harness.session, "api/folder", { path: startFolder() });
}

/** What was installed or signed in since the harness looked. It looks by itself only every five minutes. */
async function tellAgents(): Promise<void> {
  const now = ready().join();
  if (phase !== "ready" || !harness.session || told === null || told === now) return;
  await call(harness.session, "api/engines/look", {});
  told = now;
}

async function refresh(): Promise<void> {
  const { session } = harness;
  if (session) {
    // No answer is no news: a busy server keeps its last state.
    [work, rows] = await Promise.all([ask<Work>(session, "api/work").then((w) => w ?? work), ask<TaskRow[]>(session, "api/tasks").then((r) => r ?? rows)]);
    const id = settings.sent?.first?.id;
    if (id && !settings.over) detail = (await ask<TaskDetail>(session, `api/tasks/${id}`)) ?? detail;
    await tryAgain();
  }
  draw();
}

/** Starts the harness again if it died, ends the app after its window, and starts a first task that waits. */
async function tick(): Promise<void> {
  await busy;
  await refresh();
  if (phase === "ready" && harness.gone) {
    restarts = restarts.filter((t) => t > Date.now() - 600_000);
    note("harness-gone");
    if (restarts.length < RESTARTS) {
      restarts.push(Date.now());
      await inTurn(() => startNow(false));
    } else await inTurn(() => Promise.reject(new Error("It ended four times in ten minutes.")));
  } else if (leaving && work?.running === 0) return leave();
  await updates.tick();
  await tellAgents();
  await begin();
}

/** No new work starts. The next start of the app ends that, so also a crash leaves nothing held. */
async function holdWork(): Promise<number | null> {
  const { session } = harness;
  if (phase === "starting" || phase === "slow") return null; // it can have begun with work already
  if (!session || !harness.ours) return 0;
  if ((await call<Work>(session, "api/work")).state === "on") {
    change({ closing: true }); // first, so that a crash right after the pause does not leave it paused
    await call(session, "api/work/pause", {});
  }
  work = await call<Work>(session, "api/work");
  return work.running;
}

async function goOnWithWork(): Promise<void> {
  if (!settings.closing) return;
  if (!harness.session) return startNow(true);
  await call(harness.session, "api/work/go-on", {});
  change({ closing: false });
  await refresh();
}

/** `cut`: also what runs. The harness stops it cleanly, and tries it again without counting that. */
async function endWork(cut: boolean): Promise<void> {
  if (!harness.ours) return;
  if (!cut && harness.session && (await call<Work>(harness.session, "api/work")).running > 0) throw new Error("work runs again");
  if (cut && harness.session && work?.state !== "stopped") {
    if (work?.state === "on") change({ closing: true });
    // One that hangs does not hear it. The person said yes to cutting it off, so `end` below ends it anyway.
    if (settings.closing) await harness.stop().catch((error: unknown) => note(`stop ${String(error)}`));
  }
  await harness.end();
  off();
}

/** For the setup and the uninstaller, when the person said yes there. */
async function endForSetup(): Promise<void> {
  note("end-for-setup");
  await inTurn(() => endWork(true));
  app.quit();
}

/** The person chose that work ends with the window. What runs is finished first. */
async function finish(): Promise<void> {
  if (!harness.session || !harness.ours) return;
  while (!window && (await holdWork()) === null) await new Promise((r) => setTimeout(r, POLL_MS));
  leaving = !window;
}
const leave = () => inTurn(async () => {
  await harness.end();
  off();
  app.quit();
});

/** Goes on with a first task that waits for its agent, as soon as the agent is there again. */
let triedAt = 0;
async function tryAgain(): Promise<void> {
  const why = settings.over ? null : detail?.stop?.why;
  const engine = settings.sent?.first?.engine;
  if (!harness.session || !engine || Date.now() - triedAt < 5_000) return;
  if (why !== "no_engine" && !(why === "key" && opened.has(engine))) return;
  if ((await look(engine, await readMachine(settings.programs))).signedIn !== "yes") return;
  triedAt = Date.now();
  await call(harness.session, "api/engines/look", {}).catch((error: unknown) => note(`look ${String(error)}`));
}

/** The server said nothing. It may have done what it was asked. */
const noAnswer = (error: unknown) => error instanceof Error && (error.name === "TimeoutError" || error.message === "fetch failed");

let beginning = false;
async function begin(): Promise<void> {
  const [engine] = ready();
  const { sent } = settings;
  if (beginning || !sent || sent.first || !engine || phase !== "ready") return;
  beginning = true;
  try {
    await tellAgents();
    if (!harness.session) return;
    const first = await startFirst(harness.session, sent.text, sent.example, engine, settings.folder, sent.example && desk(sent.example), sent.key);
    note("first-started");
    change({ sent: { ...sent, first }, begun: true });
    await tellFolder(); // the first task may have made it
  } catch (error) {
    if (noAnswer(error)) return note("no-answer"); // sent again in a second, with the same key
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
    told ??= ready().join(); // the harness looks at the same time, when it starts
    const places = Object.fromEntries(now.filter((p) => p.version).map((p) => [p.name, p.path]));
    if (JSON.stringify(places) !== JSON.stringify(settings.programs)) change({ programs: places });
  } finally {
    looking = false;
  }
  draw();
  await tellAgents();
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
  if (visits.at !== HERE || visits.panel) void visits.go(HERE); // all of these are of this computer
  draw();
  void lookAround();
}

async function act(action: Action): Promise<void> {
  if (action === "stop") stopping = true;
  if (action === "stop-no") stopping = false;
  if (action === "start") return inTurn(() => startNow(true));
  const { session } = harness;
  if (session && action === "pause") await call(session, "api/work/pause", {});
  if (session && action === "resume") await call(session, "api/work/go-on", {});
  const id = settings.sent?.first?.id;
  if (action === "cancel") {
    if (id && harness.session) await call(harness.session, `api/tasks/${id}/cancel`, {});
    go("first");
  }
  if (action === "confirm" && id && harness.session) await call(harness.session, `api/tasks/${id}/confirm`, { yes: true });
  if (action === "stop-yes" || (action === "stop" && state().working === 0)) {
    stopping = false;
    return inTurn(async () => {
      change({ closing: false }); // the person's own stop counts for more than what the app held for a while
      await harness.stop();
      off();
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
    change({ sent: { ...draft, at: new Date().toISOString(), key: randomUUID(), first: null }, draft: null, over: false });
    note("sent");
    problem = null;
    detail = proof = null;
    screen = "task";
    draw();
    return phase === "failed" || phase === "off" ? act("start").then(begin) : begin();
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
    if (folder && isAbsolute(folder)) {
      change({ folder });
      await tellFolder();
    }
    draw();
  },
  async answer(offer, yes, at) {
    const { sent } = settings;
    if (!sent?.first || offer !== taskView()?.offer) return; // a second click on an offer that is gone
    const time = typeof at === "string" && /^([01]\d|2[0-3]):[0-5]\d$/.test(at) ? at : "18:00";
    if (offer === "daily") {
      if (yes === true && harness.session && sent.example) await repeat(harness.session, sent.first, desk(sent.example), time, `${sent.key}-repeat`);
      change({ sent: { ...sent, daily: yes === true ? time : null } });
    } else {
      change({ sent: { ...sent, keep: yes === true }, keepRunning: yes === true });
      if (yes === true) setAtLogin(true);
    }
    return refresh();
  },
  act: (action) => (ACTIONS.includes(action as Action) ? act(action as Action) : undefined),
  go: (to) => (SCREENS.includes(to as "page") ? go(to as "page") : undefined),
  async set(name, on) {
    if (typeof on !== "boolean") return;
    if (name === "keepAwake" && harness.session) await call(harness.session, "api/awake", { on });
    if (name === "keepRunning") change({ keepRunning: on });
    if (name === "startAtLogin") setAtLogin(on);
    return refresh();
  },
  async connect(link) {
    problem = null;
    if (isText(link, 300) && (await harness.connect(link))) {
      await connected();
      screen = "page";
    } else problem = "No worker of yours answers at that link. Copy the whole last line that it printed.";
    return refresh();
  },
};
Object.assign(calls, {
  place: (id: unknown) => visits.go(id),
  panel: (which: unknown) => visits.show(which),
  addPlace: (address: unknown, name: unknown) => visits.add(address, name),
  renamePlace: (id: unknown, name: unknown) => visits.rename(id, name),
  removePlace: (id: unknown) => visits.remove(id),
});
calls.update = async (what: unknown) => {
  if (!UPDATE.includes(what as "choose")) return;
  if (what === "cancel") return updates.cancel();
  if (what !== "choose") return updates.install(what === "cut");
  const file = window && (await askUpdate(window.it));
  if (file && isAbsolute(file)) await updates.choose(file);
};
const setAtLogin = (on: boolean) => change({ startAtLogin: startAtLogin(loginItems, on, kind.name, app.isPackaged ? [] : [app.getAppPath()]) });

for (const [channel, work] of Object.entries(calls))
  ipcMain.handle(channel, async (event: IpcMainInvokeEvent, ...args: unknown[]) => {
    const frame = event.senderFrame;
    if (!mayCall(frame && { url: frame.url, top: frame.parent === null }, OWN)) throw new Error("Refused.");
    await work(...args);
  });

// --- Start --------------------------------------------------------------------------------------

async function openWindow(): Promise<void> {
  if (window) return window.toFront();
  window = new Window(note, (place, why) => visits.lost(place, why));
  leaving = false;
  window.it.on("closed", () => {
    window = null;
    if (!settings.keepRunning && !quitting) void finish().catch((error: unknown) => note(`finish ${String(error)}`));
  });
  window.it.on("resize", draw);
  if (screen === "page" || screen === "settings") screen = "starting";
  draw();
  void lookAround();
  if (visits.at !== HERE) void visits.go(visits.at);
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
  if (process.argv.includes(END)) {
    // Nobody else had the lock, so only a harness that an earlier app left running is here.
    await harness.attach();
    if (harness.session) work = await ask<Work>(harness.session, "api/work");
    return endForSetup();
  }
  if (!process.argv.includes("--hidden")) void openWindow();
  draw();
  await inTurn(() => startNow(false));
  const again = (work: () => Promise<void>, ms: number): void =>
    void work().catch((error: unknown) => note(`error ${String(error)}`)).finally(() => setTimeout(() => again(work, ms), ms));
  again(tick, POLL_MS);
  again(lookAround, LOOK_MS);
}

protocol.registerSchemesAsPrivileged([{ scheme: "app", privileges: { standard: true, secure: true, supportFetchAPI: true } }]);
app.enableSandbox();
app.on("second-instance", (_, words) => void (words.includes(END) ? endForSetup() : openWindow()));
// Without this Electron would show the first certificate of the person to any server that asks for one.
app.on("select-client-certificate", (event, _, __, ___, choose) => (event.preventDefault(), choose()));
app.on("before-quit", () => (quitting = true));
app.on("window-all-closed", () => undefined); // the work goes on, and so does the sign beside the clock
void onlyOne(() => app.requestSingleInstanceLock(), join(data, "app.json"), note).then((only) => {
  if (only) return main();
  note("already-open"); // the first one shows its window
  app.quit();
});
