/** What the sign beside the clock and the settings say. */
import type { TaskRow, Work } from "./client.js";

export interface State {
  kind: "off" | "starting" | "idle" | "working" | "needs_you" | "pausing" | "paused";
  working: number;
  needsYou: number;
  text: string;
}

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** `work` is null when no server runs. */
export function stateOf(work: Work | null, tasks: TaskRow[]): State {
  const working = work?.running ?? 0;
  const needsYou = tasks.filter((t) => t.group === "needs_you").length;
  const as = (kind: State["kind"], text: string): State => ({ kind, working, needsYou, text });
  if (!work || work.state === "stopped") return as("off", "Off. No work runs.");
  if (work.state === "paused")
    return working ? as("pausing", `Pausing. ${count(working, "task still runs", "tasks still run")}.`) : as("paused", "Paused. No task starts.");
  if (needsYou) return as("needs_you", `${count(needsYou, "task needs", "tasks need")} you.`);
  if (working) return as("working", `Working on ${count(working, "task", "tasks")}.`);
  return as("idle", "On. Nothing runs right now.");
}
