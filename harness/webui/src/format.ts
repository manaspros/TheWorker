import type { Run, TaskRow } from "./api";
import { isDue, when } from "./time";

export const count = (n: number) => n.toLocaleString();

export function tokens(run: Run): string {
  if (run.usage?.input_tokens === undefined && run.usage?.output_tokens === undefined) return "not reported";
  // Zeros from an engine that gave no count are not a measurement.
  if (run.usage.known === false) return "not reported";
  return `${count(run.usage.input_tokens ?? 0)} in, ${count(run.usage.output_tokens ?? 0)} out`;
}

export const cost = (microusd: number | null) =>
  microusd === null ? "unknown" : `$${(microusd / 1_000_000).toFixed(4)}`;

const CLOSED: Record<string, string> = {
  done: "Proven done",
  failed: "Failed",
  cancelled: "Cancelled",
  expired: "Expired",
};

const WAITING_ON: Record<string, string> = {
  person: "Waiting for your answer",
  approval: "Waiting for your approval",
  budget: "Limit reached, waiting for you",
  event: "Waiting for an event",
  subtasks: "Waiting for its subtasks",
  engine: "Waiting for the AI service to answer again",
  connection: "Waiting for a sign-in or an approval",
};

export function state(task: TaskRow): string {
  if (task.status === "running") return "Working now";
  if (task.not_checked && task.status === "done") return "Done, but not checked";
  if (task.not_judged) return "Not judged";
  if (task.paused) return "Paused";
  if (task.waiting_kind) return WAITING_ON[task.waiting_kind] ?? "Waiting";
  if (task.not_checked) return task.status === "waiting_wake" ? "Not checked, it will try again" : "Not checked";
  return CLOSED[task.status] ?? "Waiting for its next run";
}

/** The line that says when the harness picks the task up again, or null when it will not. */
export function next(task: TaskRow): string | null {
  // A schedule that is paused or only proposed does not come back by itself.
  if (!task.wake || task.paused || (task.wake.rule && task.waiting_kind === "approval")) return null;
  const verb = task.waiting_kind === "engine" ? "tries again" : task.waiting_kind ? "checks back" : task.wake.kind === "start" ? "starts" : "continues";
  return isDue(task.wake.due_at) ? `${verb} now` : `${verb} ${when(task.wake.due_at)}`;
}
