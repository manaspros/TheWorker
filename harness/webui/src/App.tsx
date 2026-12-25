import { useCallback, useEffect, useState } from "react";
import { get, post, type Me, type Overview, type StoredEvent, type TaskDetail } from "./api";
import { BotPage, BotsPage } from "./Bots";
import { PeoplePage } from "./People";
import { CardDialog, useCards, useSignInNews } from "./Connect";
import { ChatView, TaskView } from "./Conversation";
import { Drawer } from "./Drawer";
import { go, useLoad, useMedia, useMinute, useRoute } from "./hooks";
import { Login } from "./Login";
import { CalendarPage, EnginesPage, SkillsPage } from "./Pages";
import { ProofPanel } from "./ProofPanel";
import { SchedulesPage } from "./Schedules";
import { Sidebar } from "./Sidebar";
import { SignInsPage } from "./SignIns";
import { CallbackPage, ConnectPage } from "./SignPages";

function useTheme() {
  const [theme, setTheme] = useState(() => localStorage.getItem("theme") ?? "system");
  const systemDark = useMedia("(prefers-color-scheme: dark)");
  useEffect(() => {
    localStorage.setItem("theme", theme);
    document.documentElement.dataset.theme = theme === "system" ? (systemDark ? "dark" : "light") : theme;
  }, [theme, systemDark]);
  return [theme, setTheme] as const;
}

/** The start token arrives in the fragment. It is traded for a cookie and taken out of the bar. */
let entering: Promise<string | null> | null = null;
function enter(): Promise<string | null> {
  entering ??= (async () => {
    const token = /^#token=([\w-]+)$/.exec(window.location.hash)?.[1];
    if (!token) return null;
    window.history.replaceState(null, "", "/");
    try {
      await post("/api/login", { token });
      return null;
    } catch (e) {
      return e instanceof Error ? e.message : "The link did not work.";
    }
  })();
  return entering;
}

export function App() {
  const [me, setMe] = useState<Me | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [theme, setTheme] = useTheme();

  const check = useCallback(() => {
    void enter().then(async (failed) => {
      try {
        setMe(await get<Me>("/api/me"));
        setProblem(failed);
      } catch (e) {
        setProblem(e instanceof Error ? e.message : "The harness did not answer.");
      }
    });
  }, []);
  useEffect(() => {
    check();
    window.addEventListener("signed-out", check);
    window.addEventListener("hashchange", retry);
    function retry() {
      // A new start link opened in the same tab.
      if (window.location.hash.startsWith("#token=")) {
        entering = null;
        check();
      }
    }
    return () => {
      window.removeEventListener("signed-out", check);
      window.removeEventListener("hashchange", retry);
    };
  }, [check]);

  if (!me)
    return (
      <main className="gate">
        {problem ? (
          <>
            <p className="error" role="alert">
              {problem}
            </p>
            <button type="button" onClick={check}>
              Try again
            </button>
          </>
        ) : (
          <p className="muted">Connecting to the harness…</p>
        )}
      </main>
    );
  if (!me.signed_in) return <Login hosted={me.hosted} message={problem} onIn={check} />;
  const [, page, pageId] = window.location.pathname.split("/");
  if (page === "connect" && pageId) return <ConnectPage id={pageId} />;
  if (page === "oauth") return <CallbackPage />;
  return (
    <Shell
      me={me}
      theme={theme}
      onTheme={setTheme}
      onSignOut={() => {
        void post("/api/logout").then(() => {
          entering = null;
          go("/");
          check();
        }, check);
      }}
    />
  );
}

/** Follows everything of this person. Each event is kept, and lists are loaded again shortly after. */
function useStream(since: number | null) {
  const [live, setLive] = useState<StoredEvent[]>([]);
  const [version, setVersion] = useState(0);
  const [lost, setLost] = useState(false);
  const [start, setStart] = useState<number | null>(null);
  if (start === null && since !== null) setStart(since);
  const changed = useCallback(() => {
    setVersion((v) => v + 1);
  }, []);

  useEffect(() => {
    if (start === null) return;
    let last = start;
    let source: EventSource | null = null;
    let reload = 0;
    let retry = 0;
    const open = () => {
      source = new EventSource(`/api/events?after=${String(last)}`);
      source.onopen = () => {
        setLost(false);
      };
      source.onmessage = (message: MessageEvent<string>) => {
        const event = JSON.parse(message.data) as StoredEvent;
        last = event.seq;
        setLive((all) => [...all.slice(-2000), event]);
        if (event.type !== "text" && !reload)
          reload = window.setTimeout(() => {
            reload = 0;
            setVersion((v) => v + 1);
          }, 200);
      };
      source.onerror = () => {
        // The browser reconnects by itself, except after a refusal such as too many views.
        if (source?.readyState === EventSource.CLOSED) {
          setLost(true);
          retry = window.setTimeout(open, 5000);
        }
      };
    };
    open();
    return () => {
      source?.close();
      window.clearTimeout(reload);
      window.clearTimeout(retry);
    };
  }, [start]);
  return { live, version, lost, changed };
}

function Shell({
  me,
  theme,
  onTheme,
  onSignOut,
}: {
  me: Me;
  theme: string;
  onTheme: (theme: string) => void;
  onSignOut: () => void;
}) {
  useMinute();
  const route = useRoute();
  const narrow = useMedia("(max-width: 759px)");
  const medium = useMedia("(max-width: 1099px)");
  const [seq, setSeq] = useState<number | null>(null);
  const stream = useStream(seq);
  const overview = useLoad("overview", () => get<Overview>("/api/overview"), stream.version);
  if (seq === null && overview.data) setSeq(overview.data.seq);

  const [, section, id] = route.split("/");
  const taskId = section === "task" ? (id ?? null) : null;
  const task = useLoad(
    `task:${taskId ?? ""}`,
    () => (taskId ? get<TaskDetail>(`/api/tasks/${taskId}`) : Promise.resolve(null)),
    stream.version,
  );

  const [asked, setAsked] = useState<string | null>(null);
  const { cards, reload: reloadCards } = useCards(stream.version, asked);
  const [news, setNews] = useState<{ text: string; stays?: boolean } | null>(null);
  const { changed: streamChanged } = stream;
  const changed = useCallback(() => {
    reloadCards();
    streamChanged();
  }, [reloadCards, streamChanged]);
  useSignInNews((found) => {
    if (found.ok) {
      setNews(found);
      changed();
    }
  });
  useEffect(() => {
    if (!news || news.stays) return;
    const timer = window.setTimeout(() => {
      setNews(null);
    }, 8000);
    return () => {
      window.clearTimeout(timer);
    };
  }, [news]);
  const openCard = (card: string) => {
    setAsked(card);
    changed();
  };

  const [menu, setMenu] = useState(false);
  const [proof, setProof] = useState(false);
  const [shownRoute, setShownRoute] = useState(route);
  if (route !== shownRoute) {
    setShownRoute(route);
    setMenu(false);
    setProof(false);
  }

  const sidebar = (
    <Sidebar
      overview={overview.data}
      route={route}
      error={overview.error}
      theme={theme}
      onTheme={onTheme}
      onSignOut={onSignOut}
      cards={cards}
      serverAdmin={me.server_admin === true}
      onCard={(card) => {
        setMenu(false);
        openCard(card);
      }}
    />
  );
  const panel = taskId && task.data ? <ProofPanel key={task.data.id} task={task.data} hosted={me.hosted} onDone={stream.changed} /> : null;
  // A card of a task that needs you is one thing to do, not two.
  const listed = new Set(overview.data?.tasks.filter((t) => t.group === "needs_you").map((t) => t.id));
  const needs = listed.size + cards.filter((c) => !c.task_id || !listed.has(c.task_id)).length;

  return (
    <div className={panel && !medium ? "shell with-panel" : "shell"}>
      <a
        className="skip"
        href="#content"
        onClick={(e) => {
          e.preventDefault();
          document.getElementById("content")?.focus();
        }}
      >
        Skip to the content
      </a>
      {narrow ? (
        <header className="topbar">
          <button type="button" className="secondary" aria-expanded={menu} onClick={() => { setMenu(true); }}>
            Menu{needs > 0 ? ` (${String(needs)} ${needs === 1 ? "needs" : "need"} you)` : ""}
          </button>
          <span>TheWorker</span>
          <Drawer open={menu} side="left" label="Tasks, chats and pages" onClose={() => { setMenu(false); }}>
            {sidebar}
          </Drawer>
        </header>
      ) : (
        <aside className="left">{sidebar}</aside>
      )}
      <main id="content" tabIndex={-1}>
        {stream.lost && (
          <p className="error pad" role="alert">
            Live updates stopped. Trying again.
          </p>
        )}
        {section === "task" ? (
          <TaskView
            key={taskId}
            task={task.data}
            error={task.error}
            live={stream.live}
            cards={cards}
            onChanged={changed}
            onProof={medium && panel ? () => { setProof(true); } : null}
          />
        ) : section === "schedules" ? (
          <SchedulesPage me={me} version={stream.version} onChanged={changed} />
        ) : section === "calendar" ? (
          <CalendarPage version={stream.version} />
        ) : section === "engines" ? (
          <EnginesPage version={stream.version} />
        ) : section === "skills" ? (
          <SkillsPage version={stream.version} />
        ) : section === "bots" ? (
          <BotsPage version={stream.version} />
        ) : section === "bot" && id ? (
          <BotPage key={id} id={id} version={stream.version} onSignIn={openCard} />
        ) : section === "people" && me.server_admin ? (
          <PeoplePage />
        ) : section === "signins" ? (
          <SignInsPage version={stream.version} />
        ) : (
          <ChatView
            me={me}
            id={section === "chat" ? (id ?? null) : null}
            version={stream.version}
            live={stream.live}
            cards={cards}
            onChanged={changed}
          />
        )}
      </main>
      {panel && !medium && (
        <aside className="right" aria-label="Proof, next run and limits">
          {panel}
        </aside>
      )}
      {medium && (
        <Drawer open={proof && panel !== null} side="right" label="Proof, next run and limits" onClose={() => { setProof(false); }}>
          {panel}
        </Drawer>
      )}
      <p className="news" role="status">
        {news && (
          <span>
            {news.text}{" "}
            <button type="button" className="quiet" onClick={() => { setNews(null); }}>
              Dismiss
            </button>
          </span>
        )}
      </p>
      <CardDialog cards={cards} asked={asked} onAsked={setAsked} onChanged={changed} />
    </div>
  );
}
