/** What the tray shows, and whether the computer has to stay awake. */
import type { TaskRow } from "./client.js";
import type { Mode } from "./starter.js";


export interface State {
  kind: "off" | "starting" | "idle" | "working" | "needs_you" | "pausing" | "paused";
  working: number;
  needsYou: number;
  text: string;
}

const SOON_MS = 15 * 60_000;
const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

export function stateOf(tasks: TaskRow[] | null, mode: Mode, pausing: boolean): State {
  const working = tasks?.filter((t) => t.group === "working").length ?? 0;
  const needsYou = tasks?.filter((t) => t.group === "needs_you").length ?? 0;
  const as = (kind: State["kind"], text: string): State => ({ kind, working, needsYou, text });
  if (!tasks) return as("off", "Off. No work runs.");
  if (mode === "web") return as("paused", "Paused. No task starts.");
  if (pausing) return as("pausing", `Pausing. ${count(working, "task still runs", "tasks still run")}.`);
  if (needsYou) return as("needs_you", `${count(needsYou, "task needs", "tasks need")} you.`);
  if (working) return as("working", `Working on ${count(working, "task", "tasks")}.`);
  return as("idle", "On. Nothing runs right now.");
}

/** A task runs, or one is due within 15 minutes. A paused harness starts nothing. */
export function workIsDue(tasks: TaskRow[] | null, mode: Mode, now: number): boolean {
  if (!tasks || mode === "web") return false;
  return tasks.some(
    (t) =>
      t.status === "running" ||
      (t.status === "waiting_wake" && t.wake !== null && Date.parse(t.wake.due_at) <= now + SOON_MS),
  );
}
