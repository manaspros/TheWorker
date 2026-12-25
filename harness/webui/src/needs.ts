/* What waits for the person: one answer for the list, the phone's top bar and the start page. */

import { useEffect, useRef, useState } from "react";
import { get, type Card, type StoredEvent, type TaskDetail, type TaskRow } from "./api";

/** As many open tasks as are asked about their own requests. */
const ASKED_ABOUT = 50;

const openUntil = (task: TaskDetail) =>
  task.approvals
    .filter((a) => a.status === "asked" && !a.expired)
    .map((a) => a.expires_at)
    .sort()
    .at(-1) ?? "";

/** The server's row says that a task waits for a yes only once its run has ended. Until then the
    task's own record is asked, once, and again when a request is made or answered. */
export function useAsked(tasks: TaskRow[], live: StoredEvent[]): TaskRow[] {
  const [until, setUntil] = useState<Record<string, string>>({});
  const read = useRef(new Map<string, number>());
  useEffect(() => {
    const changed = new Map<string, number>();
    for (const e of live) if (e.task_id && e.type.startsWith("approval.")) changed.set(e.task_id, e.seq);
    const open = tasks.filter((t) => t.group === "working" || t.group === "waiting").slice(0, ASKED_ABOUT);
    for (const { id } of open) {
      const mark = changed.get(id) ?? 0;
      if ((read.current.get(id) ?? -1) >= mark) continue;
      read.current.set(id, mark);
      get<TaskDetail>(`/api/tasks/${id}`).then(
        (task) => {
          setUntil((old) => ({ ...old, [id]: openUntil(task) }));
        },
        () => read.current.delete(id),
      );
    }
  }, [tasks, live]);
  const now = new Date().toISOString();
  return tasks.map((t) =>
    (t.group === "working" || t.group === "waiting") && Date.parse(until[t.id] ?? "") > Date.parse(now)
      ? { ...t, group: "needs_you", waiting_kind: "approval" }
      : t,
  );
}

const CARD = { sign_in: "Sign in", allow: "Allow", key: "Give key", approve: "Approve" } as const;

export const cardNeeds = (card: Card) => CARD[card.kind];

export function taskNeeds(task: TaskRow, cards: Card[]): string {
  const card = cards.find((c) => c.task_id === task.id);
  if (card) return cardNeeds(card);
  // A paused schedule is here only because a change to it was proposed.
  if (task.paused) return "Approve";
  if (task.waiting_kind === "person") return "Answer";
  if (task.waiting_kind === "budget") return "Raise limit";
  return task.waiting_kind === "connection" ? "Sign in" : "Approve";
}

/** The cards with no row of their own: a task that is already listed is one thing to do, not two. */
export function looseCards(tasks: TaskRow[], cards: Card[]): Card[] {
  const listed = new Set(tasks.filter((t) => t.group === "needs_you").map((t) => t.id));
  return cards.filter((c) => !c.task_id || !listed.has(c.task_id));
}
