/** What the app's own screen shows, and what it may ask for. Types only: the preload cannot load files. */
import type { Name } from "./programs.js";
import type { State } from "./state.js";

export interface AgentView {
  id: Name;
  label: string;
  maker: string;
  version: string | null;
  state: "ready" | "signed_out" | "missing" | "broken";
  /** Its install page or its sign-in was opened a moment ago. */
  waiting: boolean;
}

export type Offer = "daily" | "keep";
export type ExampleId = "downloads" | "starts" | "dinners";

/** What the person reads about an example. `{who}` is Claude or ChatGPT. */
export interface ExampleView {
  id: ExampleId;
  chip: string;
  text: string;
  sees: string;
  title: string;
  ask: string;
  why: string;
  yes: string;
  when: string;
}

/**
 * soon: it waits for the app. need: it waits for an agent. checked: code looked at the result.
 * unchecked: there is a result that no code could confirm. asks: the agent asks something.
 * away: the maker does not answer. unstarted: the background program did not start. off: the person stopped everything.
 */
export type Stage =
  | "soon" | "need" | "unstarted" | "running" | "checked" | "unchecked" | "asks" | "signin" | "limit" | "away" | "stopped" | "off";

/** Written by app/examples.py, and by nothing else. */
export type Proof =
  | { ok: false; why: string }
  | { ok: true; proof: string; how: string; intro: string; rows: [string, string][]; after?: string; outro: string; facts: [string, string][] };

export interface TaskView {
  text: string;
  title: string;
  example: ExampleId | null;
  sentAt: string;
  endedAt: string | null;
  stage: Stage;
  /** When it goes on: at a limit only if the maker gave the time. */
  until: string | null;
  list: string[];
  proof: Proof | null;
  answer: string;
  offer: Offer | null;
  daily: string | null | undefined; // a time, null for a no
  keep: boolean | undefined;
  /** Only the person can say that it is right, and has not yet. */
  confirm: boolean;
}

export interface View {
  /** `task`: the first task, from its start to its result. `page`: the page of the harness. */
  screen: "first" | "task" | "starting" | "settings" | "page";
  phase: "starting" | "slow" | "ready" | "failed" | "off";
  details: string;
  /** null while the first look goes on. */
  agents: AgentView[] | null;
  folder: string;
  examples: ExampleView[];
  /** What stands in the field. Kept from the first letter. */
  draft: Draft;
  task: TaskView | null;
  problem: string | null;
  state: State;
  /** Stop everything waits for a yes. */
  stopping: boolean;
  keepRunning: boolean;
  keepAwake: boolean;
  awakeNow: boolean;
  awakeProblem: string | null;
  startAtLogin: boolean;
}

export interface Draft {
  text: string;
  example: ExampleId | null;
}

export const ACTIONS = ["start", "stop", "stop-yes", "stop-no", "pause", "resume", "cancel", "confirm"] as const;
export type Action = (typeof ACTIONS)[number];
export const SCREENS = ["first", "settings", "page", "task"] as const;

export interface Bridge {
  onView(show: (view: View) => void): void;
  ready(): Promise<void>;
  draft(text: string, example: ExampleId | null): Promise<void>;
  firstTask(text: string, example: ExampleId | null): Promise<void>;
  /** More for the first task, or the next thing after it. */
  say(text: string): Promise<void>;
  install(agent: Name): Promise<void>;
  signIn(agent: Name): Promise<void>;
  chooseFolder(): Promise<void>;
  answer(offer: Offer, yes: boolean, at: string): Promise<void>;
  act(action: Action): Promise<void>;
  go(screen: (typeof SCREENS)[number]): Promise<void>;
  set(name: "keepAwake" | "startAtLogin" | "keepRunning", on: boolean): Promise<void>;
  connect(link: string): Promise<void>;
}
