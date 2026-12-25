import { useEffect, useRef, useState, type SyntheticEvent } from "react";
import {
  get,
  post,
  type ChatDetail,
  type KeptMessages,
  type EngineRow,
  type Me,
  type StoredEvent,
  type TaskDetail,
  type Bot,
  type BotRef,
  type Card,
} from "./api";
import { timeline, type Item, type Kept, type Tool } from "./events";
import { when } from "./time";
import { count, next, state } from "./format";
import { go, useLoad } from "./hooks";
import { Markdown } from "./Markdown";
import { ApprovalCard, RunsAsYou, useAction } from "./ProofPanel";
import { TaskForm } from "./TaskForm";
import { Waiting } from "./Connect";
import { needsBox, WaitingBox } from "./WaysOut";

/** Stored events from the last load, plus those that arrived on the stream since. */
export function merged(stored: StoredEvent[], live: StoredEvent[]): StoredEvent[] {
  const last = stored.at(-1)?.seq ?? 0;
  return [...stored, ...live.filter((e) => e.seq > last)];
}

function Activity({ tools }: { tools: Tool[] }) {
  const running = tools.find((t) => t.ok === null);
  const failed = tools.filter((t) => t.ok === false).length;
  return (
    <details className="activity">
      <summary>
        {running
          ? `Running ${running.name} ${running.input}`
          : `${tools.length} tool ${tools.length === 1 ? "call" : "calls"}${failed ? `, ${failed} failed` : ""}: ${[...new Set(tools.map((t) => t.name))].join(", ")}`}
      </summary>
      <ul>
        {tools.map((t) => (
          <li key={t.id}>
            <code>
              {t.name} {t.input}
            </code>
            {t.ok === false && <span className="error"> failed: {t.output.slice(0, 200)}</span>}
            {t.ok === null && <span> running</span>}
          </li>
        ))}
      </ul>
    </details>
  );
}

/** What is left of a search: the finding and its quotes, and what was taken out of the conversation. */
function KeptMarker({ kept }: { kept: Kept }) {
  const looks = kept.findings.reduce((sum, f) => sum + f.looks, 0);
  const n = kept.findings.length;
  const parts = [
    looks ? `Searched and read ${count(looks)} ${looks === 1 ? "time" : "times"}` : "Searched",
    `kept ${count(n)} ${n === 1 ? "finding" : "findings"}`,
    kept.removed === null ? "" : `removed about ${count(kept.removed)} tokens`,
  ].filter(Boolean);
  return (
    <details className="cut">
      <summary>{parts.join(", ")}</summary>
      {kept.findings.map((f, i) => (
        <div key={i}>
          <p>
            <strong>{f.question}</strong>
          </p>
          <p>{f.answer}</p>
          {f.status === "absent" && <p className="muted">Not present in the files searched.</p>}
          {f.quotes.map((q, at) => (
            <blockquote key={at}>
              <code>
                {q.path} line {q.start}
              </code>
              <pre tabIndex={0}>{q.quote}</pre>
            </blockquote>
          ))}
        </div>
      ))}
    </details>
  );
}

const SPEAKER = { person: "You", agent: "Agent", harness: "TheWorker" };

function Entry({ item, unanswered }: { item: Item; unanswered: string[] }) {
  if (item.kind === "tools") return <Activity tools={item.tools} />;
  if (item.kind === "kept") return <KeptMarker kept={item.kept} />;
  if (item.kind === "notice") return <p className={item.bad ? "error" : "muted"}>{item.text}</p>;
  return (
    <article className="message" data-role={item.role}>
      <p className={item.role === "person" ? "sr-only" : "speaker"}>{SPEAKER[item.role]}</p>
      {item.role === "person" ? item.text : <Markdown text={item.text} />}
      {unanswered.includes(item.id) && <span className="tag">Kept, not answered yet</span>}
    </article>
  );
}

/** Keeps the newest text in view unless the reader has scrolled up. */
function useFollow(length: number) {
  const ref = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  useEffect(() => {
    const el = ref.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [length]);
  const onScroll = () => {
    const el = ref.current;
    if (el) stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
  };
  return { ref, onScroll };
}

function Stream({
  events,
  extra,
  waiting = null,
}: {
  events: StoredEvent[];
  extra?: Item[];
  waiting?: KeptMessages | null;
}) {
  const { items, streaming } = timeline(events);
  // The box under the conversation says why they are kept, so that is not said twice.
  // Also the notice from when fewer messages were kept: it begins with the same sentence.
  const reason = waiting?.text.split(". ")[0];
  const all = [...(extra ?? []), ...items].filter(
    (i) => !(reason && i.kind === "message" && i.role === "harness" && i.text.startsWith(reason)),
  );
  return (
    <>
      {all.map((item) => (
        <Entry key={`${item.kind}-${item.seq}`} item={item} unanswered={waiting?.messages ?? []} />
      ))}
      {streaming && (
        <article className="message" data-role="agent">
          <p className="speaker">Agent</p>
          <Markdown text={streaming} />
        </article>
      )}
    </>
  );
}

/** What is kept, why, when it is tried again, and the way to take it back. */
function KeptBox({ chat, onChanged }: { chat: ChatDetail; onChanged: () => void }) {
  const { run, busy, error } = useAction(onChanged);
  const kept = chat.waiting;
  if (!kept) return null;
  const many = kept.messages.length > 1;
  const said = (id: string) => chat.messages.find((m) => m.id === id)?.text ?? "";
  const withdraw = (message: string | null) => {
    run(`/api/chats/${chat.id}/withdraw`, { message });
  };
  const title = many ? `${String(kept.messages.length)} messages are kept` : "Your message is kept";
  return (
    <section className="approval open" aria-label="Kept messages">
      <h2>{title}</h2>
      <p>{kept.text}</p>
      <p>
        {kept.answering
          ? "It is being tried now."
          : kept.next_try
            ? `It is tried again ${when(kept.next_try)}.`
            : "It is tried again shortly."}{" "}
        <span className="muted">Not answered by itself after {when(kept.until)}.</span>
      </p>
      {many && (
        <ul className="records">
          {kept.messages.map((id) => (
            <li key={id}>
              <p className="clip">{said(id)}</p>
              <button type="button" className="secondary" disabled={busy} onClick={() => { withdraw(id); }}>
                Withdraw <span className="sr-only">{said(id)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      <button type="button" className="secondary" disabled={busy} onClick={() => { withdraw(null); }}>
        {many ? "Withdraw all" : "Withdraw it"}
      </button>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}

function Composer({
  me,
  chat,
  initialGoalSetter,
  onSend,
  busy,
  onStop,
}: {
  me: Me;
  chat: ChatDetail | null;
  initialGoalSetter: (draft: string, engine: string, workspace: string, bot: string) => void;
  onSend: (text: string, engine: string, workspace: string, bot: string) => Promise<void>;
  busy: boolean;
  onStop: () => void;
}) {
  const [text, setText] = useState("");
  const [engine, setEngine] = useState("auto");
  const [workspace, setWorkspace] = useState(me.default_workspace ?? "");
  const [error, setError] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const engines = useLoad("composer-engines", () => get<EngineRow[]>("/api/engines"));
  const bots = useLoad("composer-bots", () => get<{ bots: Bot[] }>("/api/bots"));
  const [bot, setBot] = useState("");
  const usable = bots.data?.bots.filter((b) => b.enabled) ?? [];

  const submit = (event?: SyntheticEvent) => {
    event?.preventDefault();
    if (!text.trim() || busy || sending) return;
    setSending(true);
    setError(null);
    onSend(text, engine, workspace, bot)
      .then(() => {
        setText("");
      })
      .catch((e: unknown) => {
        setError(e instanceof Error ? e.message : "The message was not sent. Try again.");
      })
      .finally(() => {
        setSending(false);
      });
  };

  return (
    <form className="composer" onSubmit={submit}>
      <div className="column">
        {!chat && (
          <div className="inline">
            {usable.length > 0 && (
              <label>
                Bot
                <select value={bot} onChange={(e) => { setBot(e.target.value); setEngine("auto"); }}>
                  <option value="">No bot</option>
                  {usable.map((b) => (
                    <option key={b.id} value={b.id}>
                      {b.name}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <label>
              Engine
              <select value={engine} onChange={(e) => { setEngine(e.target.value); }}>
                <option value="auto">auto</option>
                {engines.data?.map((e) => (
                  <option key={e.name} value={e.name} disabled={!e.available}>
                    {e.name}
                    {e.available ? "" : " (not available)"}
                  </option>
                ))}
              </select>
            </label>
            {!me.hosted && (
              <label>
                Folder
                <input className="mono" value={workspace} onChange={(e) => { setWorkspace(e.target.value); }} />
              </label>
            )}
          </div>
        )}
        {!chat && !me.hosted && <RunsAsYou />}
        <label className="sr-only" htmlFor="message">
          Message
        </label>
        <textarea
          id="message"
          rows={2}
          value={text}
          placeholder="Ask, or say what should get done"
          onChange={(e) => { setText(e.target.value); }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              submit();
            }
          }}
        />
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <div className="actions">
          <button type="button" className="secondary" onClick={() => { initialGoalSetter(text, engine, workspace, bot); }}>
            Make it a task
          </button>
          {busy ? (
            <button type="button" onClick={onStop}>
              Stop
            </button>
          ) : (
            <button type="submit" disabled={sending || !text.trim()}>
              Send
            </button>
          )}
        </div>
      </div>
    </form>
  );
}

export function ChatView({
  me,
  id,
  version,
  live,
  cards,
  onChanged,
}: {
  me: Me;
  id: string | null;
  version: number;
  live: StoredEvent[];
  cards: Card[];
  onChanged: () => void;
}) {
  const loaded = useLoad(
    `chat:${id ?? "new"}`,
    () => (id ? get<ChatDetail>(`/api/chats/${id}`) : Promise.resolve(null)),
    version,
  );
  const chat = loaded.data;
  // A task's events have no chat id, so a new chat must not match on null.
  const events = merged(chat?.events ?? [], id ? live.filter((e) => e.chat_id === id) : []);
  const [form, setForm] = useState<{ goal: string; engine: string; workspace: string; bot: string } | null>(null);
  const { ref: flow, onScroll } = useFollow(events.length);
  // An answer to kept messages runs in the background, so the server's "busy" does not cover it.
  const busy = (chat?.busy ?? false) || (chat?.waiting?.answering ?? false);
  const last = events.findLast((e) => e.type === "finished" || e.data.kind === "provider_paused");
  const slow = busy && last?.data.kind === "provider_paused";
  // Messages stored before events were kept still show.
  const inEvents = new Set(events.filter((e) => e.type === "message").map((e) => e.data.id));
  const older: Item[] = (chat?.messages ?? [])
    .filter((m) => !inEvents.has(m.id))
    .map((m, i) => ({ kind: "message", seq: -1000 + i, id: m.id, role: m.role, text: m.text }));

  const create = async (text: string, engine: string, workspace: string, bot: string) => {
    const made = await post<{ id: string }>("/api/chats", {
      engine,
      title: text.trim().split("\n")[0]?.slice(0, 60) ?? "",
      ...(bot ? { bot } : {}),
      ...(me.hosted || !workspace ? {} : { workspace }),
    });
    return made.id;
  };
  const send = async (text: string, engine: string, workspace: string, bot: string) => {
    const target = id ?? (await create(text, engine, workspace, bot));
    await post(`/api/chats/${target}/messages`, { text });
    if (!id) go(`/chat/${target}`);
    onChanged();
  };

  return (
    <>
      <header className="head">
        <h1>{chat?.title ?? (id ? "Chat" : "New chat")}</h1>
        {chat && (
          <p className="muted">
            {chat.bot && <BotLink bot={chat.bot} />}
            {chat.engine}
            {chat.workspace ? ` in ${chat.workspace}` : ""}
          </p>
        )}
      </header>
      <div className="flow" ref={flow} onScroll={onScroll} tabIndex={0} role="region" aria-label="Conversation">
        <div className="column">
          {loaded.error && (
            <div role="alert">
              <p className="error">{loaded.error}</p>
              <button type="button" className="secondary" onClick={loaded.reload}>
                Try again
              </button>
            </div>
          )}
          {id && !chat && !loaded.error && <p className="muted">Loading the chat…</p>}
          {!id && !form && (
            <div className="start">
              <h2>What should get done?</h2>
              <p>
                Chat to work something out. Make it a task when it should keep going by itself until checks you
                choose have passed.
              </p>
            </div>
          )}
          <Stream events={events} extra={older} waiting={chat?.waiting ?? null} />
          {chat && <KeptBox chat={chat} onChanged={onChanged} />}
          <Waiting cards={cards} calls={chat?.waiting_calls ?? []} scope={id} onChanged={onChanged} />
          {busy && !timeline(events).streaming && (
            <p className="thinking" role="status">
              {slow ? "It did not answer a moment ago. Trying now…" : "Working…"}
            </p>
          )}
          {form && (
            <TaskForm
              hosted={me.hosted}
              initialGoal={form.goal}
              onCancel={() => { setForm(null); }}
              onSubmit={async (body) => {
                const made = id
                  ? await post<{ id: string }>(`/api/chats/${id}/task`, body)
                  : await post<{ id: string }>("/api/tasks", {
                      ...body,
                      engine: form.engine,
                      ...(form.bot ? { bot: form.bot } : {}),
                      ...(me.hosted || !form.workspace ? {} : { workspace: form.workspace }),
                    });
                onChanged();
                go(`/task/${made.id}`);
              }}
            />
          )}
        </div>
      </div>
      {!form && (
        <Composer
          me={me}
          chat={chat}
          busy={busy}
          onSend={send}
          onStop={() => {
            if (id) void post(`/api/chats/${id}/stop`).then(onChanged, onChanged);
          }}
          initialGoalSetter={(goal, engine, workspace, bot) => {
            const lastAsked = chat?.messages.findLast((m) => m.role === "person")?.text ?? "";
            setForm({ goal: goal || lastAsked, engine, workspace, bot });
          }}
        />
      )}
    </>
  );
}

function BotLink({ bot }: { bot: BotRef }) {
  return (
    <>
      With <a href={`#/bot/${bot.id}`}>{bot.name}</a>.{" "}
    </>
  );
}

const RUN: Record<string, string> = {
  running: "working",
  ok: "finished",
  error: "failed",
  cancelled: "cancelled",
  timeout: "timed out",
  lost: "interrupted",
};

function RunLine({ task }: { task: TaskDetail }) {
  const runs = [...task.runs].reverse();
  const shown = runs.slice(-6);
  const time = next(task);
  return (
    <ol className="runline" aria-label="Attempts, next run and proof">
      {runs.length > shown.length && <li>{runs.length - shown.length} earlier</li>}
      {shown.map((r, i) => (
        <li key={r.id}>
          <span className="stop" data-status={r.status}>
            Run {runs.length - shown.length + i + 1} {RUN[r.status] ?? r.status}
          </span>
        </li>
      ))}
      {time && (
        <li>
          <mark>{time}</mark>
        </li>
      )}
      <li>
        <span className="gate-mark" data-passed={task.proof?.passed ?? false}>
          Proof {task.checks_passed} of {task.checks_total}
        </span>
      </li>
    </ol>
  );
}

export function TaskView({
  task,
  live,
  cards,
  error,
  onChanged,
  onProof,
}: {
  task: TaskDetail | null;
  live: StoredEvent[];
  cards: Card[];
  error: string | null;
  onChanged: () => void;
  onProof: (() => void) | null;
}) {
  const [answer, setAnswer] = useState("");
  const [note, setNote] = useState("");
  const action = useAction(() => {
    setAnswer("");
    onChanged();
  });
  const events = task ? merged(task.events, live.filter((e) => e.task_id === task.id)) : [];
  const { ref: flow, onScroll } = useFollow(events.length);
  if (!task)
    return (
      <div className="page">
        {error ? (
          <p className="error" role="alert">
            {error}
          </p>
        ) : (
          <p className="muted">Loading the task…</p>
        )}
      </div>
    );
  const closed = task.group === "done";
  // While a call waits, the work is not finished, so there is nothing to confirm yet.
  const asksPerson = task.waiting_kind !== "connection" && task.checks.some((c) => c.status === "needs_person");
  const openApprovals = task.approvals.filter((a) => a.status === "asked" && !a.expired);
  const answerForm = (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (answer.trim()) action.run(`/api/tasks/${task.id}/answer`, { text: answer });
      }}
    >
      <label>
        {task.waiting_kind === "person" ? "Your answer to the task" : "Message to the task"}
        <textarea rows={2} value={answer} onChange={(e) => { setAnswer(e.target.value); }} />
      </label>
      {action.error && (
        <p className="error" role="alert">
          {action.error}
        </p>
      )}
      <div className="actions">
        <span />
        <button type="submit" disabled={action.busy || !answer.trim()}>
          Send to task
        </button>
      </div>
    </form>
  );
  return (
    <>
      <header className="head">
        <div className="head-row">
          <h1>{task.title}</h1>
          {onProof && (
            <button type="button" className="secondary" onClick={onProof}>
              Proof and limits
            </button>
          )}
        </div>
        <p className="muted">
          {task.bot && <BotLink bot={task.bot} />}
          {state(task)}
        </p>
        <RunLine task={task} />
      </header>
      <div className="flow" ref={flow} onScroll={onScroll} tabIndex={0} role="region" aria-label="Task activity">
        <div className="column">
          <article className="message" data-role="person">
            <p className="sr-only">Goal</p>
            {task.goal}
          </article>
          {task.wake?.rule && (
            <p className="muted">
              This is a schedule. Each time it is due makes its own run. <a href="#/schedules">Pause, change or run it</a>.
            </p>
          )}
          {events.length === 0 && !task.wake?.rule && (
            <p className="muted">Nothing has run yet. What the agent does shows here.</p>
          )}
          <Stream events={events} />
          <Waiting cards={cards} calls={task.waiting_calls} scope={task.id} onChanged={onChanged} />
          {/* Beside the panel they would appear twice. */}
          {onProof && openApprovals.map((a) => (
            <ApprovalCard key={a.id} approval={a} onDone={onChanged} />
          ))}
        </div>
      </div>
      {/* A schedule takes no message: its runs do. */}
      {!closed && !task.wake?.rule && (
        <div className="composer">
          <div className="column">
            {asksPerson && (
              <div className="confirm">
                {task.checks
                  .filter((c) => c.status === "needs_person")
                  .map((c) => (
                    <p key={c.label + c.target}>
                      <strong>{c.target || c.detail}</strong>
                    </p>
                  ))}
                <label>
                  Note for the next run (used if you say not yet)
                  <input value={note} onChange={(e) => { setNote(e.target.value); }} />
                </label>
                <div className="actions start-actions">
                  <button type="button" disabled={action.busy} onClick={() => { action.run(`/api/tasks/${task.id}/confirm`, { yes: true, note }); }}>
                    Yes, it is done
                  </button>
                  <button type="button" className="secondary" disabled={action.busy} onClick={() => { action.run(`/api/tasks/${task.id}/confirm`, { yes: false, note }); }}>
                    Not yet
                  </button>
                </div>
              </div>
            )}
            {needsBox(task) && <WaitingBox key={task.id} task={task} onDone={onChanged} />}
            {asksPerson || task.waiting_kind === "budget" ? (
              <details>
                <summary>Tell the task something else</summary>
                {answerForm}
              </details>
            ) : (
              answerForm
            )}
          </div>
        </div>
      )}
    </>
  );
}
