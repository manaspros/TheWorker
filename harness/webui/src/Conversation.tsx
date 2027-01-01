import { useState, type ReactNode, type SyntheticEvent } from "react";
import {
  get,
  post,
  type Approval,
  type Card,
  type ChatDetail,
  type KeptMessages,
  type EngineRow,
  type Me,
  type StoredEvent,
  type TaskDetail,
  type TaskRow,
  type Bot,
  type BotRef,
  type WaitingCall,
  type Check,
} from "./api";
import { timeline, type Item, type Kept, type Said, type Tool } from "./events";
import { when } from "./time";
import { count, state } from "./format";
import { go, useLoad } from "./hooks";
import { Markdown } from "./Markdown";
import { Undo } from "./Undo";
import { ApprovalCard, approvalWords, ProofPanel, RunsAsYou, useAction } from "./ProofPanel";
import { TaskForm } from "./TaskForm";
import { CardBox, cardTitle, OthersTurn, othersAsk } from "./Connect";
import { brightness, Flow, Point, Ref } from "./Line";
import { useDesk, type Sheet } from "./Desk";
import { needsBox, WaitingBox } from "./WaysOut";

/** Stored events from the last load, plus those that arrived on the stream since. */
export function merged(stored: StoredEvent[], live: StoredEvent[]): StoredEvent[] {
  const last = stored.at(-1)?.seq ?? 0;
  return [...stored, ...live.filter((e) => e.seq > last)];
}

const calls = (tools: Tool[]) => `${String(tools.length)} tool ${tools.length === 1 ? "call" : "calls"}`;
const names = (tools: Tool[]) => [...new Set(tools.map((t) => t.name))].join(", ");

/** The one line for a run of tool calls. What failed stays red. */
function ToolWords({ tools }: { tools: Tool[] }) {
  const running = tools.find((t) => t.ok === null);
  if (running) return <>{`Running ${running.name} ${running.input}`}</>;
  const failed = tools.filter((t) => t.ok === false).length;
  return (
    <>
      {calls(tools)}
      {failed > 0 && (
        <>
          , <span className="verdict">{failed} failed</span>
        </>
      )}
      : {names(tools)}
    </>
  );
}

const str = (v: unknown) => (typeof v === "string" ? v : null);
const lines = (mark: string, text: string) => text.split("\n").map((l) => `${mark} ${l}`).join("\n");

/** One call as it is stored: what was sent in, and the start of what came back. Nothing is guessed. */
function Call({ tool }: { tool: Tool }) {
  const { args } = tool;
  const path = str(args.file_path) ?? str(args.path);
  const before = str(args.old_string);
  const after = str(args.new_string);
  const sent =
    before !== null && after !== null
      ? `${lines("-", before)}\n${lines("+", after)}`
      : (str(args.command) ?? str(args.content) ?? (Object.keys(args).length ? JSON.stringify(args, null, 2) : ""));
  return (
    <li>
      <p className="call">
        <code>
          {tool.name}
          {path ? ` ${path}` : ""}
        </code>
        <span className={tool.ok === false ? "verdict" : "muted"}>
          {tool.ok === null ? "Running" : tool.ok ? "Done" : "Failed"}
        </span>
      </p>
      {sent && (
        <pre tabIndex={0} aria-label={`What ${tool.name} was given`}>
          {sent}
        </pre>
      )}
      {tool.output && (
        <pre className="out" tabIndex={0} aria-label={`What ${tool.name} answered`}>
          {tool.output}
        </pre>
      )}
    </li>
  );
}

function Findings({ kept }: { kept: Kept }) {
  return (
    <>
      {kept.findings.map((f, i) => (
        <div key={i} className="finding">
          <p>
            <strong>{f.question}</strong>
          </p>
          <p>{f.answer}</p>
          {f.status === "found" && (
            <p className="muted">
              The quoted lines were in the file. The answer is a model&apos;s reading of them, which nobody checked.
            </p>
          )}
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
      {kept.findings.length === 0 && <p className="muted">No finding was stored with this.</p>}
    </>
  );
}

/** What is left of a search, and what was taken out of the conversation. */
function keptWords(kept: Kept): string {
  const looks = kept.findings.reduce((sum, f) => sum + f.looks, 0);
  const n = kept.findings.length;
  return [
    looks ? `Searched and read ${count(looks)} ${looks === 1 ? "time" : "times"}` : "Searched",
    `kept ${count(n)} ${n === 1 ? "finding" : "findings"}`,
    kept.removed === null ? "" : `removed about ${count(kept.removed)} tokens`,
  ]
    .filter(Boolean)
    .join(", ");
}

/** A request for a decision, or what became of it. */
interface Ask {
  key: string;
  words: string;
  open: boolean;
}

interface Line {
  id: string;
  at?: string | undefined;
  kind: string;
  sheet?: string | undefined;
  className?: string | undefined;
  role?: string | undefined;
  body: ReactNode;
}

const SPEAKER = { person: "You", agent: "Agent", harness: "TheWorker" };
const sheetKey = (item: Item) => `${item.kind}-${String(item.seq)}`;

function pileOf(items: Item[]): Sheet[] {
  return items.flatMap((item): Sheet[] => {
    if (item.kind === "tools")
      return [
        {
          key: sheetKey(item),
          at: item.at,
          title: names(item.tools),
          status: `${String(item.tools.length)} ${item.tools.length === 1 ? "call" : "calls"}`,
          body: (
            <ul className="calls">
              {item.tools.map((t) => (
                <Call key={t.id} tool={t} />
              ))}
            </ul>
          ),
        },
      ];
    if (item.kind === "kept")
      return [
        {
          key: sheetKey(item),
          at: item.at,
          title: item.kept.removed === null ? "What was kept" : "What the rewind kept",
          status: `${String(item.kept.findings.length)} ${item.kept.findings.length === 1 ? "finding" : "findings"}`,
          body: <Findings kept={item.kept} />,
        },
      ];
    return [];
  });
}

function said(
  item: Item,
  front: string | null,
  show: (key: string) => void,
  unanswered: string[],
): Line {
  const id = `${item.kind}-${String(item.seq)}`;
  const at = item.at || undefined;
  if (item.kind === "tools") {
    const key = sheetKey(item);
    return {
      id,
      at,
      kind: "tools",
      sheet: key,
      body: (
        <Ref current={front === key} onPick={() => { show(key); }}>
          <ToolWords tools={item.tools} />
        </Ref>
      ),
    };
  }
  if (item.kind === "kept") {
    const key = sheetKey(item);
    return {
      id,
      at,
      kind: item.kept.removed === null ? "tools" : "tools rewind",
      sheet: key,
      body: (
        <Ref current={front === key} onPick={() => { show(key); }}>
          {keptWords(item.kept)}
        </Ref>
      ),
    };
  }
  if (item.kind === "approval") return { id, at, kind: "tools", body: null };
  if (item.kind === "report") return { id, at, kind: "tools", body: <Report claims={item.claims} touched={item.touched} /> };
  if (item.kind === "notice")
    return { id, at, kind: "tools", body: <p className={item.bad ? "error" : "muted"}>{item.text}</p> };
  return {
    id,
    at,
    kind: item.role === "person" ? "you" : "say",
    className: "message",
    role: item.role,
    body: (
      <>
        <p className={item.role === "harness" ? "speaker" : "sr-only"}>{SPEAKER[item.role]}</p>
        {item.role === "person" ? <p className="words">{item.text}</p> : <Markdown text={item.text} />}
        {unanswered.includes(item.id) && <span className="tag">Kept, not answered yet</span>}
      </>
    ),
  };
}

function decision(ask: Ask, front: string | null, show: (key: string) => void, at?: string): Line {
  return {
    id: `ask-${ask.key}`,
    at,
    kind: ask.open ? "end" : "end settled",
    sheet: ask.key,
    body: (
      <Ref current={front === ask.key} onPick={() => { show(ask.key); }}>
        {ask.words}
      </Ref>
    ),
  };
}

/** The lines of a chat or task, with each decision at the place where it was asked. */
function linesOf(
  items: Item[],
  asks: Map<string, Ask>,
  front: string | null,
  show: (key: string) => void,
  unanswered: string[] = [],
  notChecked: string | null = null,
): Line[] {
  const left = new Map(asks);
  // A card can be told of more than once. Its decision is at the newest of them.
  const newest = new Map<string, number>();
  for (const item of items) if (item.kind === "notice" && item.card) newest.set(item.card, item.seq);
  const lastProof = items.findLast((i) => i.kind === "notice" && i.proof)?.seq;
  const out = items.flatMap((item): Line[] => {
    const key =
      item.kind === "approval"
        ? `approval-${item.approval}`
        : item.kind === "notice" && item.card && newest.get(item.card) === item.seq
          ? `card-${item.card}`
          : null;
    const ask = key === null ? undefined : left.get(key);
    if (key !== null && ask) {
      left.delete(key);
      return [decision(ask, front, show, item.at)];
    }
    if (item.kind === "approval") return [];
    if (item.kind === "notice" && item.seq === lastProof) {
      // A pass that shows nothing is not said as a pass.
      const words = notChecked ?? item.text;
      return [
        {
          ...said({ ...item, text: words }, front, show, unanswered),
          sheet: "proof",
          body: (
            <Ref current={front === "proof"} onPick={() => { show("proof"); }}>
              <span className={item.bad && !notChecked ? "verdict" : undefined}>{words}</span>
            </Ref>
          ),
        },
      ];
    }
    return [said(item, front, show, unanswered)];
  });
  // What was decided before the oldest event that the server sends has a sheet, but no place here.
  const unplaced = [...left.values()].filter((ask) => ask.open || ask.key.startsWith("other-"));
  return [...out, ...unplaced.map((ask) => decision(ask, front, show))];
}

function Lines({
  lines: all,
  front,
  show,
}: {
  lines: Line[];
  front: string | null;
  show: (key: string) => void;
}) {
  return (
    <>
      {all.map((line, i) => {
        const sheet = line.sheet;
        const next = all[i + 1];
        return (
          <Point
            key={line.id}
            kind={line.kind}
            at={line.at}
            n={brightness(i, all.length)}
            sheet={sheet}
            current={sheet !== undefined && front === sheet}
            onPick={sheet === undefined ? undefined : () => { show(sheet); }}
            className={`${line.className ?? ""}${next?.kind === "end" ? " to" : ""}`}
            data-role={line.role}
          >
            {line.body}
          </Point>
        );
      })}
    </>
  );
}

/** The report of a run against its log: a line for each statement that the log does not show. */
function Report({ claims, touched }: { claims: Said[]; touched: string[] }) {
  return (
    <ul className="report" aria-label="The report against the log">
      {claims.map((c, i) => (
        <li key={i}>
          <span className={c.verdict === "contradicted" ? "verdict" : "muted"}>
            {c.verdict === "contradicted" ? "Contradicted" : "Not shown"}
          </span>{" "}
          &ldquo;{c.said}&rdquo;{" "}
          <span className="muted">
            {c.why}
            {c.verdict === "contradicted" && c.step ? <> (<code>{c.step}</code>)</> : null}
          </span>
        </li>
      ))}
      {touched.length > 0 && (
        <li className="muted">
          Changed, and not protected: <code>{touched.join(", ")}</code>
        </li>
      )}
    </ul>
  );
}

/** The messages and steps of one set of events. */
function read(events: StoredEvent[], extra: Item[], waiting: KeptMessages | null) {
  const { items, streaming } = timeline(events);
  // The box under the conversation says why they are kept, so that is not said twice.
  // Also the notice from when fewer messages were kept: it begins with the same sentence.
  const reason = waiting?.text.split(". ")[0];
  const all = [...extra, ...items].filter(
    (i) => !(reason && i.kind === "message" && i.role === "harness" && i.text.startsWith(reason)),
  );
  return { items: all, streaming };
}

function Streaming({ text }: { text: string }) {
  return (
    <Point kind="say" className="message" data-role="agent">
      <p className="sr-only">Agent</p>
      <Markdown text={text} />
      <span className="caret" aria-hidden="true" />
    </Point>
  );
}

/** The sheets and lines for what waits in this chat or task: cards, and another person's turn. */
function waits(
  cards: Card[],
  calls_: WaitingCall[],
  scope: string | null,
  popped: string | null,
  onChanged: () => void,
): { sheets: Sheet[]; asks: Ask[] } {
  const mine = cards.filter((c) => scope !== null && (c.task_id === scope || c.chat_id === scope));
  const others = calls_.filter((c) => !c.yours);
  return {
    sheets: [
      // The one in the pop-up is that sheet lifted to the middle, so it is not on the pile too.
      ...mine
        .filter((c) => c.id !== popped)
        .map((c) => ({ key: `card-${c.id}`, title: cardTitle(c), status: "Needs you", needs: true, body: <CardBox card={c} onChanged={onChanged} /> })),
      ...others.map((c) => ({ key: `other-${c.id}`, title: c.connection, status: "An admin's turn", body: <OthersTurn call={c} onChanged={onChanged} /> })),
    ],
    asks: [
      ...mine.map((c) => ({ key: `card-${c.id}`, words: cardTitle(c), open: true })),
      ...others.map((c) => ({ key: `other-${c.id}`, words: othersAsk(c), open: false })),
    ],
  };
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
    <section className="kept" aria-label="Kept messages">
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
      <div className="box">
        <label className="sr-only" htmlFor="message">
          Message
        </label>
        <textarea
          id="message"
          rows={1}
          value={text}
          placeholder={chat ? "Add something, or change course" : "Ask, or say what should get done"}
          onChange={(e) => { setText(e.target.value); }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              submit();
            }
          }}
        />
        <div className="bar">
          {!chat && (
            <span className="picks">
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
                  <option value="auto">Choose for me</option>
                  {engines.data?.map((e) => (
                    <option key={e.name} value={e.name} disabled={!e.available}>
                      {e.name}
                      {e.available ? "" : " (not available)"}
                    </option>
                  ))}
                </select>
              </label>
              {!me.hosted && (
                <label className="folder">
                  Folder
                  <input className="mono" value={workspace} onChange={(e) => { setWorkspace(e.target.value); }} />
                </label>
              )}
            </span>
          )}
          <button type="button" className="link" onClick={() => { initialGoalSetter(text, engine, workspace, bot); }}>
            Make it a task
          </button>
          <span className="gap" />
          {busy && (
            <button type="button" className="ico stop" aria-label="Stop" title="Stop" onClick={onStop}>
              <svg viewBox="0 0 20 20" aria-hidden="true">
                <rect x="5.5" y="5.5" width="9" height="9" rx="1.5" />
              </svg>
            </button>
          )}
          <SendButton label="Send" disabled={busy || sending || !text.trim()} />
        </div>
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {!chat && !me.hosted && <RunsAsYou />}
    </form>
  );
}

function SendButton({ label, disabled }: { label: string; disabled: boolean }) {
  return (
    <button type="submit" className="ico" aria-label={label} title={label} disabled={disabled}>
      <svg viewBox="0 0 20 20" aria-hidden="true">
        <path d="M10 16V4.5M4.8 9.6 10 4.4l5.2 5.2" />
      </svg>
    </button>
  );
}

export function ChatView({
  me,
  id,
  version,
  live,
  cards,
  popped,
  needing,
  onChanged,
}: {
  me: Me;
  id: string | null;
  version: number;
  live: StoredEvent[];
  cards: Card[];
  /** The card that the pop-up shows now. */
  popped: string | null;
  /** The tasks that need the person, offered on a new chat. */
  needing: TaskRow[];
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
  // An answer to kept messages runs in the background, so the server's "busy" does not cover it.
  const busy = (chat?.busy ?? false) || (chat?.waiting?.answering ?? false);
  const last = events.findLast((e) => e.type === "finished" || e.data.kind === "provider_paused");
  const slow = busy && last?.data.kind === "provider_paused";
  // Messages stored before events were kept still show.
  const inEvents = new Set(events.filter((e) => e.type === "message").map((e) => e.data.id));
  const older: Item[] = (chat?.messages ?? [])
    .filter((m) => !inEvents.has(m.id))
    .map((m, i) => ({ kind: "message", seq: -1000 + i, at: m.at, id: m.id, role: m.role, text: m.text }));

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

  const { items, streaming } = read(events, older, chat?.waiting ?? null);
  const waiting = waits(cards, chat?.waiting_calls ?? [], id, popped, onChanged);
  const { front, show, desk, beside } = useDesk([...pileOf(items), ...waiting.sheets], "What goes with this chat");
  const asks = new Map(waiting.asks.map((a) => [a.key, a]));
  const empty = !id && !form;

  const composer = !form && (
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
  );
  if (empty)
    return (
      <div className="view empty">
        <div className="start">
          <h1 className="sr-only">New chat</h1>
          <h2>What should get done?</h2>
          <p className="muted">
            Chat to work something out. Make it a task when it should keep going by itself until checks you choose have
            passed.
          </p>
          {needing.length > 0 && (
            <ul className="behind" aria-label="Waiting for you">
              {needing.slice(0, 2).map((t) => (
                <li key={t.id}>
                  <a href={`#/task/${t.id}`}>
                    <b>{t.title}</b>
                    <span>Needs you</span>
                  </a>
                </li>
              ))}
            </ul>
          )}
          {composer}
        </div>
      </div>
    );
  return (
    <div className={beside ? "view has-desk" : "view"}>
      <header className="head">
        <h1>{chat?.title ?? (id ? "Chat" : "New chat")}</h1>
        {chat && (
          <p className="muted">
            {chat.bot && <BotLink bot={chat.bot} />}
            {chat.engine === "auto" ? "Engine chosen for you" : chat.engine}
            {chat.workspace ? <> in <code>{chat.workspace}</code></> : ""}
          </p>
        )}
      </header>
      <Flow label="Conversation">
        {loaded.error && (
          <div role="alert">
            <p className="error">{loaded.error}</p>
            <button type="button" className="secondary" onClick={loaded.reload}>
              Try again
            </button>
          </div>
        )}
        {id && !chat && !loaded.error && <p className="muted">Loading the chat…</p>}
        <Lines lines={linesOf(items, asks, front, show, chat?.waiting?.messages)} front={front} show={show} />
        {streaming && <Streaming text={streaming} />}
        {chat && <KeptBox chat={chat} onChanged={onChanged} />}
        {chat && !me.hosted && !busy && events.some((e) => e.type === "tool_started") && (
          <Undo key={chat.id} id={chat.id} version={events.length} onDone={onChanged} />
        )}
        {busy && !streaming && (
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
      </Flow>
      {composer}
      {desk}
    </div>
  );
}

function BotLink({ bot }: { bot: BotRef }) {
  return (
    <>
      With <a href={`#/bot/${bot.id}`}>{bot.name}</a>.{" "}
    </>
  );
}

const question = (c: Check) => (c.why === "left_over" ? c.detail : c.target || c.detail);

/** The person's own check: they say whether the work is done. */
function Confirm({ task, onDone }: { task: TaskDetail; onDone: () => void }) {
  const [note, setNote] = useState("");
  const { run, busy, error } = useAction(onDone);
  const answer = (yes: boolean) => {
    run(`/api/tasks/${task.id}/confirm`, { yes, note });
  };
  // A command passed on a file of an earlier run: the question is whether that result counts.
  const counts = task.checks.some((c) => c.status === "needs_person" && c.why === "left_over");
  return (
    <div className="confirm">
      {task.checks
        .filter((c) => c.status === "needs_person")
        .map((c) => (
          <p key={c.label + c.target} className="big">
            {question(c)}
          </p>
        ))}
      <label>
        Note for the next run (used if you say {counts ? "no" : "not yet"})
        <input value={note} onChange={(e) => { setNote(e.target.value); }} />
      </label>
      <div className="actions">
        <button type="button" disabled={busy} onClick={() => { answer(true); }}>
          {counts ? "Yes, it counts" : "Yes, it is done"}
        </button>
        <button type="button" className="secondary" disabled={busy} onClick={() => { answer(false); }}>
          {counts ? "No, it does not count" : "Not yet"}
        </button>
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

const statusWords = (a: Approval) => {
  if (a.status === "denied") return "Denied";
  if (a.status === "approved" || a.status === "used") return "Approved";
  return a.status === "expired" || a.expired ? "Expired" : "Needs you";
};

/** What the task is doing. A request that is open comes before the wait the server has on record. */
function headline(task: TaskDetail): string {
  if (task.needs !== "approval") return state(task);
  return task.status === "running" ? "Working now, and waiting for your approval" : "Waiting for your approval";
}

/** The sheets and lines of a task: its proof and limits, and every decision it asked for. */
function taskPile(task: TaskDetail, hosted: boolean, onDone: () => void) {
  // While a call waits, the work is not finished, so there is nothing to confirm yet.
  const asksPerson =
    task.group !== "done" && task.waiting_kind !== "connection" && task.checks.some((c) => c.status === "needs_person");
  const asked = task.approvals.filter((a) => a.status === "asked" && !a.expired);
  const mine = asksPerson || needsBox(task);
  const decide = (
    <>
      {asksPerson && <Confirm task={task} onDone={onDone} />}
      {needsBox(task) && <WaitingBox key={task.id} task={task} onDone={onDone} />}
    </>
  );
  const engine = task.engine === "auto" ? "The agent" : `The ${task.engine} agent`;
  const from = { who: task.bot ? `${task.bot.name}, a bot` : engine, task: task.title };
  const sheets: Sheet[] = [
    {
      key: "proof",
      title: "Proof and limits",
      status: task.not_checked ? "Not checked" : `${String(task.checks_passed)} of ${String(task.checks_total)} checks`,
      body: <ProofPanel key={task.id} task={task} hosted={hosted} onDone={onDone} />,
    },
    ...task.approvals.map((a) => ({
      key: `approval-${a.id}`,
      at: a.asked_at,
      title: a.lines ? "Schedule" : approvalWords(a),
      status: statusWords(a),
      needs: asked.includes(a),
      body: (
        <>
          <ApprovalCard approval={a} from={from} onDone={onDone} />
          {/* One decision, one place: what else waits on the person is under it. */}
          {a.id === asked[0]?.id && decide}
        </>
      ),
    })),
  ];
  const asks: Ask[] = task.approvals.map((a) => ({ key: `approval-${a.id}`, words: approvalWords(a), open: asked.includes(a) }));
  if (mine && asked.length === 0) {
    sheets.push({ key: "you", title: "Your decision", status: "Needs you", needs: true, body: decide });
    const check = task.checks.find((c) => c.status === "needs_person");
    const words = (asksPerson ? check && question(check) : task.waiting_on) || "This task waits for you";
    asks.push({ key: "you", words, open: true });
  }
  return { sheets, asks, asksPerson };
}

export function TaskView({
  task,
  live,
  cards,
  popped,
  hosted,
  error,
  onChanged,
}: {
  task: TaskDetail | null;
  live: StoredEvent[];
  cards: Card[];
  popped: string | null;
  hosted: boolean;
  error: string | null;
  onChanged: () => void;
}) {
  if (!task)
    return (
      <div className="page">
        {error ? (
          <>
            <p className="error" role="alert">
              {error}
            </p>
            <p>
              <a href="#/">Go to the start page</a>
            </p>
          </>
        ) : (
          <p className="muted">Loading the task…</p>
        )}
      </div>
    );
  return <Task task={task} live={live} cards={cards} popped={popped} hosted={hosted} onChanged={onChanged} />;
}

function Task({
  task,
  live,
  cards,
  popped,
  hosted,
  onChanged,
}: {
  task: TaskDetail;
  live: StoredEvent[];
  cards: Card[];
  popped: string | null;
  hosted: boolean;
  onChanged: () => void;
}) {
  const [answer, setAnswer] = useState("");
  const action = useAction(() => {
    setAnswer("");
    onChanged();
  });
  const events = merged(task.events, live.filter((e) => e.task_id === task.id));
  const { items, streaming } = read(events, [], null);
  const own = taskPile(task, hosted, onChanged);
  const waiting = waits(cards, task.waiting_calls, task.id, popped, onChanged);
  const [proof, ...decisions] = own.sheets;
  const sheets = [...(proof ? [proof] : []), ...pileOf(items), ...decisions, ...waiting.sheets];
  const { front, show, desk, narrow, beside } = useDesk(sheets, "Proof, next run and limits", "proof");
  const asks = new Map([...own.asks, ...waiting.asks].map((a) => [a.key, a]));
  const closed = task.group === "done";
  const answerLabel = task.waiting_kind === "person" ? "Your answer to the task" : "Message to the task";
  const answerForm = (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (answer.trim()) action.run(`/api/tasks/${task.id}/answer`, { text: answer });
      }}
    >
      <div className="box">
        <label className="sr-only" htmlFor="answer">
          {answerLabel}
        </label>
        <textarea
          id="answer"
          rows={1}
          value={answer}
          placeholder={answerLabel}
          onChange={(e) => { setAnswer(e.target.value); }}
        />
        <div className="bar">
          <span className="gap" />
          <SendButton label="Send to task" disabled={action.busy || !answer.trim()} />
        </div>
      </div>
      {action.error && (
        <p className="error" role="alert">
          {action.error}
        </p>
      )}
    </form>
  );
  const goal: Line = {
    id: "goal",
    kind: "you",
    className: "message",
    role: "person",
    body: (
      <>
        <p className="sr-only">Goal</p>
        <p className="words">{task.goal}</p>
      </>
    ),
  };
  return (
    <div className={beside ? "view has-desk" : "view"}>
      <header className="head">
        <div className="head-row">
          <h1>{task.title}</h1>
          {narrow && (
            <button type="button" className="link" onClick={() => { show("proof"); }}>
              Proof and limits
            </button>
          )}
        </div>
        <p className="muted">
          {task.bot && <BotLink bot={task.bot} />}
          {headline(task)}
        </p>
      </header>
      <Flow label="Task activity">
        <Lines
          // A question is asked once, at the decision itself.
          lines={[goal, ...linesOf(items, asks, front, show, [], task.checks.some((c) => c.status === "needs_person") ? null : task.not_checked)]}
          front={front}
          show={show}
        />
        {task.wake?.rule && (
          <p className="muted">
            This is a schedule. Each time it is due makes its own run. <a href="#/schedules">Pause, change or run it</a>.
          </p>
        )}
        {events.length === 0 && !task.wake?.rule && (
          <p className="muted">Nothing has run yet. What the agent does shows here.</p>
        )}
        {streaming && <Streaming text={streaming} />}
      </Flow>
      {/* A schedule takes no message: its runs do. */}
      {!closed && !task.wake?.rule && (
        <div className="composer">
          {own.asksPerson || task.waiting_kind === "budget" ? (
            <details>
              <summary>Tell the task something else</summary>
              {answerForm}
            </details>
          ) : (
            answerForm
          )}
        </div>
      )}
      {desk}
    </div>
  );
}
