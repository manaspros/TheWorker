import type { Run, TaskRow } from "./api";
import { isDue, when } from "./time";

export const count = (n: number) => n.toLocaleString();

export function tokens(run: Run): string {
  if (run.usage?.input_tokens === undefined && run.usage?.output_tokens === undefined) return "unknown";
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
  connection: "Waiting for a sign-in or an approval",
};

export function state(task: TaskRow): string {
  if (task.status === "running") return "Working now";
  if (task.waiting_kind) return WAITING_ON[task.waiting_kind] ?? "Waiting";
  return CLOSED[task.status] ?? "Waiting for its next run";
}

/** The line that says when the harness picks the task up again, or null when it will not. */
export function next(task: TaskRow): string | null {
  if (!task.wake) return null;
  const verb = task.waiting_kind ? "checks back" : task.wake.kind === "start" ? "starts" : "continues";
  return isDue(task.wake.due_at) ? `${verb} now` : `${verb} ${when(task.wake.due_at)}`;
}
