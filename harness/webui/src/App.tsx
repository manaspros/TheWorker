import { useCallback, useEffect, useState } from "react";
import { get, post, type Me, type Overview, type StoredEvent, type TaskDetail } from "./api";
import { BotPage, BotsPage } from "./Bots";
import { PeoplePage } from "./People";
import { CardDialog, useCards, usePopup, useSignInNews } from "./Connect";
import { ProgramNotices, type ProgramNotice } from "./ProgramNotices";
import { ChatView, TaskView } from "./Conversation";
import { Drawer } from "./Drawer";
import { go, useLoad, useMedia, useMinute, useRoute } from "./hooks";
import { Login } from "./Login";
import { ModelsPage } from "./Models";
import { CalendarPage, EnginesPage, SettingsPage } from "./Pages";
import { SkillsPage } from "./Registry";
import { SchedulesPage } from "./Schedules";
import { SearchPage } from "./Search";
import { looseCards, Sidebar } from "./Sidebar";
import { SignInsPage } from "./SignIns";
import { UsagePage } from "./Usage";
import { CallbackPage, ConnectPage } from "./SignPages";

/** "Larger text" is a remembered choice. The denser size is the usual one. */
function useSize() {
  const [large, setLarge] = useState(() => localStorage.getItem("size") === "large");
  useEffect(() => {
    localStorage.setItem("size", large ? "large" : "dense");
    if (large) document.documentElement.dataset.size = "large";
    else delete document.documentElement.dataset.size;
  }, [large]);
  return [large, setLarge] as const;
}

function useTheme() {
  // Dark until the person chooses. Only a choice is stored.
  const [theme, setTheme] = useState(() => localStorage.getItem("theme.choice") ?? "dark");
  const systemDark = useMedia("(prefers-color-scheme: dark)");
  useEffect(() => {
    document.documentElement.dataset.theme = theme === "system" ? (systemDark ? "dark" : "light") : theme;
  }, [theme, systemDark]);
  const choose = useCallback((chosen: string) => {
    localStorage.setItem("theme.choice", chosen);
    setTheme(chosen);
  }, []);
  return [theme, choose] as const;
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
  const [large, setLarge] = useSize();

  const check = useCallback(() => {
    void enter().then(async (failed) => {
      try {
        setMe(await get<Me>("/api/me"));
        setProblem(failed);
      } catch (e) {
        setProblem(e instanceof Error ? e.message : "TheWorker did not answer.");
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
          <p className="muted">Connecting to TheWorker…</p>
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
      large={large}
      onLarge={setLarge}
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
  // Kept apart from `live`, which drops old events.
  const [programs, setPrograms] = useState<ProgramNotice[]>([]);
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
    let opened = false;
    const open = () => {
      source = new EventSource(`/api/events?after=${String(last)}`);
      source.onopen = () => {
        setLost(false);
        // The stream starts where the overview ended, which can be after what a page shows
        // was read. Read it all once more, so that nothing falls between the two.
        if (!opened) setVersion((v) => v + 1);
        opened = true;
      };
      source.onmessage = (message: MessageEvent<string>) => {
        const event = JSON.parse(message.data) as StoredEvent;
        last = event.seq;
        setLive((all) => [...all.slice(-2000), event]);
        const told = ["program", "skill", "ask", "model", "forget", "name", "schedule"].includes(String(event.data.about));
        const said = event.type === "notice" && told ? event.data.text : null;
        if (typeof said === "string") setPrograms((all) => [...all, { seq: event.seq, at: event.at, text: said }]);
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
  return { live, version, lost, changed, programs };
}

function Shell({
  me,
  theme,
  onTheme,
  large,
  onLarge,
  onSignOut,
}: {
  me: Me;
  theme: string;
  onTheme: (theme: string) => void;
  large: boolean;
  onLarge: (large: boolean) => void;
  onSignOut: () => void;
}) {
  useMinute();
  const route = useRoute();
  const narrow = useMedia("(max-width: 78em)");
  const [seq, setSeq] = useState<number | null>(null);
  const stream = useStream(seq);
  const overview = useLoad("overview", () => get<Overview>("/api/overview"), stream.version);
  if (seq === null && overview.data) setSeq(overview.data.seq);

  const [, section, id, part] = route.split("/");
  const taskId = section === "task" ? (id ?? null) : null;
  const task = useLoad(
    `task:${taskId ?? ""}`,
    () => (taskId ? get<TaskDetail>(`/api/tasks/${taskId}`) : Promise.resolve(null)),
    stream.version,
  );

  const tasks = overview.data?.tasks ?? [];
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

  const popup = usePopup(cards, asked, setAsked);
  const popped = popup.card?.id ?? null;
  const [menu, setMenu] = useState(false);
  const [shownRoute, setShownRoute] = useState(route);
  if (route !== shownRoute) {
    setShownRoute(route);
    setMenu(false);
  }

  const sidebar = (
    <Sidebar
      overview={overview.data}
      route={route}
      error={overview.error}
      cards={cards}
      onCard={(card) => {
        setMenu(false);
        openCard(card);
      }}
    />
  );
  const needing = tasks.filter((t) => t.group === "needs_you");
  const needs = needing.length + looseCards(tasks, cards).length;

  return (
    <div className="shell">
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
          <span className="word">TheWorker</span>
          <button type="button" className="link" aria-expanded={menu} onClick={() => { setMenu(true); }}>
            Menu
            {needs > 0 && <span className="count"> ({needs} {needs === 1 ? "needs" : "need"} you)</span>}
          </button>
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
        {/* In the flow of the page: over it, it would lie on the buttons of a sheet. */}
        <ProgramNotices person={me.name ?? ""} live={stream.programs} />
        {section === "task" ? (
          <TaskView
            key={taskId}
            task={task.data}
            error={task.error}
            live={stream.live}
            cards={cards}
            popped={popped}
            hosted={me.hosted}
            onChanged={changed}
          />
        ) : section === "schedules" ? (
          <SchedulesPage me={me} version={stream.version} onChanged={changed} />
        ) : section === "usage" ? (
          <UsagePage version={stream.version} hosted={me.hosted} />
        ) : section === "search" ? (
          <SearchPage version={stream.version} />
        ) : section === "calendar" ? (
          <CalendarPage version={stream.version} />
        ) : section === "engines" ? (
          <EnginesPage version={stream.version} />
        ) : section === "skills" ? (
          <SkillsPage version={stream.version} />
        ) : section === "models" && !me.hosted ? (
          <ModelsPage version={stream.version} />
        ) : section === "bots" ? (
          <BotsPage version={stream.version} />
        ) : section === "bot" && id ? (
          <BotPage key={id} id={id} part={part ?? ""} version={stream.version} onSignIn={openCard} />
        ) : section === "people" && me.server_admin ? (
          <PeoplePage />
        ) : section === "settings" ? (
          <SettingsPage
            theme={theme}
            onTheme={onTheme}
            large={large}
            onLarge={onLarge}
            serverAdmin={me.server_admin === true}
            hosted={me.hosted}
            onSignOut={onSignOut}
          />
        ) : section === "signins" ? (
          <SignInsPage version={stream.version} />
        ) : (
          <ChatView
            me={me}
            id={section === "chat" ? (id ?? null) : null}
            version={stream.version}
            live={stream.live}
            cards={cards}
            popped={popped}
            needing={needing}
            onChanged={changed}
          />
        )}
      </main>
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
      {popup.card && <CardDialog card={popup.card} onClose={popup.close} onChanged={changed} />}
    </div>
  );
}
