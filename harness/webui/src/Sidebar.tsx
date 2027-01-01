import type { ReactNode } from "react";
import type { Card, Group, Overview, TaskRow } from "./api";
import { cardTitle } from "./Connect";
import { next, state } from "./format";
import { brief, isDue } from "./time";

type Section = Group | "closed";

const GROUPS: [Section, string][] = [
  ["needs_you", "Needs you"],
  ["working", "Working"],
  ["waiting", "Waiting"],
  ["done", "Done"],
  ["closed", "Closed"],
];

const CARD = { sign_in: "Sign in", allow: "Allow", key: "Give key", approve: "Approve" } as const;
const NEEDS = { approval: "Approve", person: "Answer", budget: "Raise limit", connection: "Sign in" } as const;

/** What a task needs: the request that waits for the person on a card, or what the server says. */
function taskNeeds(task: TaskRow, cards: Card[]): string {
  const card = cards.find((c) => c.task_id === task.id);
  if (card) return CARD[card.kind];
  return task.needs ? NEEDS[task.needs] : "Look";
}

/** The cards with no row of their own: a task that is already listed is one thing to do, not two. */
export function looseCards(tasks: TaskRow[], cards: Card[]): Card[] {
  const listed = new Set(tasks.filter((t) => t.group === "needs_you").map((t) => t.id));
  return cards.filter((c) => !c.task_id || !listed.has(c.task_id));
}

/** The server counts every ended task as done. Only a proven one is shown as done. */
function section(task: TaskRow): Section {
  return task.group === "done" && task.status !== "done" ? "closed" : task.group;
}

const PAGES = [
  ["/search", "Search"],
  ["/bots", "Bots"],
  ["/schedules", "Schedules"],
  ["/settings", "Settings"],
] as const;

/** The pages that are reached through another one keep that one marked. */
const UNDER: Record<string, string> = {
  "/bot": "/bots",
  "/calendar": "/schedules",
  "/usage": "/schedules",
  "/engines": "/settings",
  "/models": "/settings",
  "/skills": "/settings",
  "/signins": "/settings",
  "/people": "/settings",
};

/** The few words at the right of a row. Beside a time, what happens then is only read out. */
function short(task: TaskRow, group: Section, cards: Card[]): ReactNode {
  if (group === "needs_you") return taskNeeds(task, cards);
  if (task.not_checked && group !== "working") return "Not checked";
  if (group === "done" || group === "working") return `${String(task.checks_passed)} of ${String(task.checks_total)}`;
  const line = next(task);
  if (group === "waiting" && line && task.wake)
    return (
      <>
        <span className="sr-only">{task.waiting_kind ? "checks back" : line.split(" ")[0]} </span>
        {isDue(task.wake.due_at) ? "now" : brief(task.wake.due_at)}
      </>
    );
  return state(task);
}

function TaskLink({ task, current, cards }: { task: TaskRow; current: boolean; cards: Card[] }) {
  const group = section(task);
  // A count would read as success, so the server's sentence takes its place.
  const checks = task.not_checked ?? `${String(task.checks_passed)} of ${String(task.checks_total)} checks`;
  return (
    <li>
      <a
        href={`#/task/${task.id}`}
        aria-current={current ? "page" : undefined}
        className="row"
        data-unchecked={task.not_checked ? true : undefined}
        title={`${task.title}. ${next(task) ?? state(task)}. ${checks.replace(/[.?]$/, "")}.`}
      >
        <span className="row-title">{task.title}</span>
        <span className="row-meta">
          {short(task, group, cards)}
          <span className="sr-only">, {checks}</span>
        </span>
      </a>
    </li>
  );
}

export function Sidebar({
  overview,
  route,
  error,
  cards,
  onCard,
}: {
  overview: Overview | null;
  route: string;
  error: string | null;
  cards: Card[];
  onCard: (card: string) => void;
}) {
  const tasks = overview?.tasks ?? [];
  const chats = overview?.chats ?? [];
  const loose = looseCards(tasks, cards);
  const page = `/${route.split("/")[1] ?? ""}`;
  const here = UNDER[page] ?? page;
  return (
    <div className="sidebar">
      <div className="brand">
        <span className="word">TheWorker</span>
        <a href="#/" className="button secondary">
          New chat
        </a>
      </div>
      <nav aria-label="Tasks and chats" className="lists">
        {!overview && !error && <p className="muted pad">Loading your tasks…</p>}
        {error && (
          <p className="error pad" role="alert">
            {error}
          </p>
        )}
        {overview && tasks.length === 0 && chats.length === 0 && loose.length === 0 && (
          <p className="muted pad">
            Nothing here yet. Start a chat, or make it a task with checks that prove it is done.
          </p>
        )}
        {GROUPS.map(([group, label]) => {
          const found = tasks.filter((t) => section(t) === group);
          const waiting = group === "needs_you" ? loose : [];
          if (found.length === 0 && waiting.length === 0) return null;
          // Soonest first where a time matters.
          if (group !== "done" && group !== "closed")
            found.sort((a, b) => (a.wake?.due_at ?? "").localeCompare(b.wake?.due_at ?? ""));
          return (
            <section key={group} data-group={group}>
              <h2>
                {label} <span className="muted">{found.length + waiting.length}</span>
              </h2>
              <ul>
                {waiting.map((c) => {
                  const from = `${c.bot}${c.mode === "shared" && c.asked_by ? `, asked by ${c.asked_by}` : ""}`;
                  return (
                    <li key={c.id}>
                      <button
                        type="button"
                        className="row card-row"
                        title={`${cardTitle(c)}. ${from}.`}
                        onClick={() => { onCard(c.id); }}
                      >
                        <span className="row-title">{cardTitle(c)}</span>
                        <span className="row-meta">
                          {CARD[c.kind]}
                          <span className="sr-only">, {from}</span>
                        </span>
                      </button>
                    </li>
                  );
                })}
                {found.map((t) => (
                  <TaskLink key={t.id} task={t} current={route === `/task/${t.id}`} cards={cards} />
                ))}
              </ul>
            </section>
          );
        })}
        {chats.length > 0 && (
          <section>
            <h2>Chats</h2>
            <ul>
              {chats.map((c) => (
                <li key={c.id}>
                  <a
                    href={`#/chat/${c.id}`}
                    aria-current={route === `/chat/${c.id}` ? "page" : undefined}
                    className="row"
                  >
                    <span className="row-title">{c.title}</span>
                  </a>
                </li>
              ))}
            </ul>
          </section>
        )}
      </nav>
      <nav aria-label="Pages" className="foot">
        {PAGES.map(([path, label]) => (
          <a key={path} href={`#${path}`} aria-current={here === path ? "page" : undefined}>
            {label}
          </a>
        ))}
      </nav>
    </div>
  );
}
