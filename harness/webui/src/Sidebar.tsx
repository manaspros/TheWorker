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

/** The server counts every ended task as done. Only a proven one is shown as done. */
function section(task: TaskRow): Section {
  return task.group === "done" && task.status !== "done" ? "closed" : task.group;
}

const PAGES = [
  ["/schedules", "Schedules"],
  ["/bots", "Bots"],
  ["/signins", "My sign-ins"],
  ["/calendar", "Calendar"],
  ["/engines", "Engines"],
  ["/skills", "Skills"],
] as const;

const NEEDS: Record<string, string> = { person: "Answer", approval: "Approve", budget: "Limit", connection: "Sign in" };

/** The few words at the right of a row. Beside a time, what happens then is only read out. */
function short(task: TaskRow, group: Section): ReactNode {
  if (group === "needs_you") return NEEDS[task.waiting_kind ?? ""] ?? "Look";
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

function TaskLink({ task, current }: { task: TaskRow; current: boolean }) {
  const group = section(task);
  const checks = `${String(task.checks_passed)} of ${String(task.checks_total)} checks`;
  return (
    <li>
      <a
        href={`#/task/${task.id}`}
        aria-current={current ? "page" : undefined}
        className="row"
        title={`${task.title}. ${next(task) ?? state(task)}. ${checks}.`}
      >
        <span className="row-title">{task.title}</span>
        <span className="row-meta">
          {short(task, group)}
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
  theme,
  onTheme,
  large,
  onLarge,
  onSignOut,
  cards,
  onCard,
  serverAdmin,
}: {
  overview: Overview | null;
  route: string;
  error: string | null;
  theme: string;
  onTheme: (theme: string) => void;
  large: boolean;
  onLarge: (large: boolean) => void;
  onSignOut: () => void;
  cards: Card[];
  onCard: (card: string) => void;
  serverAdmin: boolean;
}) {
  const tasks = overview?.tasks ?? [];
  const chats = overview?.chats ?? [];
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
        {overview && tasks.length === 0 && chats.length === 0 && (
          <p className="muted pad">
            Nothing here yet. Start a chat, or make it a task with checks that prove it is done.
          </p>
        )}
        {cards.length > 0 && (
          <section data-group="needs_you">
            <h2>
              Sign-ins and approvals <span className="muted">{cards.length}</span>
            </h2>
            <ul>
              {cards.map((c) => (
                <li key={c.id}>
                  <button
                    type="button"
                    className="row card-row"
                    title={`${cardTitle(c)}. ${c.bot}${c.mode === "shared" && c.asked_by ? `, asked by ${c.asked_by}` : ""}.`}
                    onClick={() => { onCard(c.id); }}
                  >
                    <span className="row-title">{cardTitle(c)}</span>
                    <span className="row-meta">
                      {c.bot}
                      {c.mode === "shared" && c.asked_by ? `, asked by ${c.asked_by}` : ""}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
        {GROUPS.map(([group, label]) => {
          const found = tasks.filter((t) => section(t) === group);
          if (found.length === 0) return null;
          // Soonest first where a time matters.
          if (group !== "done" && group !== "closed")
            found.sort((a, b) => (a.wake?.due_at ?? "").localeCompare(b.wake?.due_at ?? ""));
          return (
            <section key={group} data-group={group}>
              <h2>
                {label} <span className="muted">{found.length}</span>
              </h2>
              <ul>
                {found.map((t) => (
                  <TaskLink key={t.id} task={t} current={route === `/task/${t.id}`} />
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
      <div className="foot">
        <nav aria-label="Pages">
          {(serverAdmin ? [...PAGES, ["/people", "People"] as const] : PAGES).map(([path, label]) => (
            <a key={path} href={`#${path}`} aria-current={route === path ? "page" : undefined}>
              {label}
            </a>
          ))}
        </nav>
        <div className="foot-row">
          <label>
            Theme
            <select
              value={theme}
              onChange={(e) => {
                onTheme(e.target.value);
              }}
            >
              <option value="system">As the system</option>
              <option value="light">Light</option>
              <option value="dark">Dark</option>
            </select>
          </label>
          <button type="button" className="link" aria-pressed={large} onClick={() => { onLarge(!large); }}>
            Larger text
          </button>
          <button type="button" className="link" onClick={onSignOut}>
            Sign out
          </button>
        </div>
      </div>
    </div>
  );
}
