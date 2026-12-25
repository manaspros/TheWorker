import type { Group, Overview, TaskRow } from "./api";
import { next, state } from "./format";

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
  ["/calendar", "Calendar"],
  ["/engines", "Engines"],
  ["/skills", "Skills"],
] as const;

function TaskLink({ task, current }: { task: TaskRow; current: boolean }) {
  const time = next(task);
  return (
    <li>
      <a href={`#/task/${task.id}`} aria-current={current ? "page" : undefined} className="row">
        <span className="row-title">{task.title}</span>
        <span className="row-meta">
          {time ? <span className="time">{time}</span> : <span>{state(task)}</span>}
          <span className="tally">
            {task.checks_passed} of {task.checks_total} checks
          </span>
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
  onSignOut,
}: {
  overview: Overview | null;
  route: string;
  error: string | null;
  theme: string;
  onTheme: (theme: string) => void;
  onSignOut: () => void;
}) {
  const tasks = overview?.tasks ?? [];
  const chats = overview?.chats ?? [];
  return (
    <div className="sidebar">
      <div className="brand">
        <span>TheWorker</span>
        <a href="#/" className="button">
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
          {PAGES.map(([path, label]) => (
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
          <button type="button" className="quiet" onClick={onSignOut}>
            Sign out
          </button>
        </div>
      </div>
    </div>
  );
}
