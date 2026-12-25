/* The cards a person acts on: sign in, allow, type a key, approve one call. The same card shows
   in the conversation, in a dialog that opens by itself, and on the /connect page. */

import { useCallback, useEffect, useRef, useState } from "react";
import { get, post, type Card, type WaitingCall } from "./api";
import { message, useLoad } from "./hooks";
import { when } from "./time";

/** What the window that ends a sign-in tells the other windows of this page. */
export interface SignInNews {
  ok: boolean;
  text: string;
  /** Something to act on, so it is not taken away after a few seconds. */
  stays?: boolean;
}
const CHANNEL = "worker-sign-in";

export function tellOtherWindows(news: SignInNews) {
  const channel = new BroadcastChannel(CHANNEL);
  channel.postMessage(news);
  channel.close();
}

/** A sign-in that worked, and why the tools could not be read after it, if they could not. */
export function signedIn(connection: string, account: string | null, toolsError: string | null): SignInNews {
  const as = account ? ` as ${account}` : "";
  const unread = toolsError
    ? ` Its tools could not be read: ${toolsError} Press "Read the tools again" on the bot's page.`
    : "";
  return { ok: true, text: `Signed in to ${connection}${as}.${unread}`, stays: toolsError !== null };
}

export function useSignInNews(heard: (news: SignInNews) => void) {
  const latest = useRef(heard);
  useEffect(() => {
    latest.current = heard;
  });
  useEffect(() => {
    const channel = new BroadcastChannel(CHANNEL);
    channel.onmessage = (event: MessageEvent<SignInNews>) => {
      latest.current(event.data);
    };
    return () => {
      channel.close();
    };
  }, []);
}

/** What waits for this person. Asked again often: an admin hears of another person's call here. */
export function useCards(version: number, asked: string | null) {
  const [again, setAgain] = useState(0);
  const path = asked ? `/api/cards?also=${encodeURIComponent(asked)}` : "/api/cards";
  const [last, setLast] = useState<Card[]>([]);
  const loaded = useLoad(path, () => get<Card[]>(path), version + again);
  if (loaded.data && loaded.data !== last) setLast(loaded.data);
  const reload = useCallback(() => {
    setAgain((n) => n + 1);
  }, []);
  useEffect(() => {
    const timer = window.setInterval(reload, 3000);
    window.addEventListener("focus", reload);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("focus", reload);
    };
  }, [reload]);
  // The last list stays while another is loaded, so that an open dialog does not blink.
  return { cards: loaded.data ?? last, reload };
}



export function cardTitle(card: Card): string {
  if (card.kind === "approve") return `Approve ${card.tool ?? "a call"} on ${card.connection}`;
  if (card.kind === "allow") return `Let ${card.bot} use your ${card.connection} sign-in`;
  if (card.kind === "key") return `Give a key for ${card.connection}`;
  return `Sign in to ${card.connection}`;
}

/** Two accounts cannot be told apart then, so nobody is asked when one replaces the other. */
export const NO_NAME = "The service does not tell which account this is.";

export function CardFacts({ card }: { card: Card }) {
  return (
    <>
      <p>{card.why}</p>
      <dl className="facts">
        <dt>Bot</dt>
        <dd>{card.bot}</dd>
        <dt>Service</dt>
        <dd>
          {card.connection} <span className="muted">at {card.server}</span>
        </dd>
        <dt>Account</dt>
        <dd>
          <strong>{card.account_words}</strong>
          {card.account ? `: ${card.account}` : ""}
          {card.sign_in_id !== null && !card.account && <span>. {NO_NAME}</span>}
        </dd>
        {card.kind === "sign_in" && (
          <>
            <dt>Sign-in page</dt>
            <dd>{card.issuer ?? card.server}</dd>
            <dt>Asks for</dt>
            <dd>{card.scopes.length ? card.scopes.join(", ") : "What the service asks for"}</dd>
          </>
        )}
        {card.mode === "shared" && card.asked_by && (
          <>
            <dt>Asked by</dt>
            <dd>{card.asked_by}</dd>
          </>
        )}
        <dt>Open until</dt>
        <dd>{when(card.expires_at)}</dd>
      </dl>
      {card.tool && (
        <>
          <p className="runs-label">
            {card.kind === "approve" ? "What will run" : "What will run after this"}: <code>{card.tool}</code>
          </p>
          <pre tabIndex={0} aria-label={`Exact arguments of ${card.tool}`}>
            {card.arguments}
          </pre>
          {card.hidden && <p className="muted">Part of the arguments looked like a key and is not shown here.</p>}
        </>
      )}
    </>
  );
}

type Phase =
  | { at: "idle" }
  | { at: "opening" }
  | { at: "waiting" }
  | { at: "blocked" }
  | { at: "closed" }
  | { at: "failed"; why: string };

/** One sign-in in its own window, from the press of the button to the answer. */
function SignInButton({ card, onChanged }: { card: Card; onChanged: () => void }) {
  const [phase, setPhase] = useState<Phase>({ at: "idle" });
  const popup = useRef<Window | null>(null);

  useSignInNews((news) => {
    if (!popup.current) return;
    if (news.ok) popup.current.close();
    else setPhase({ at: "failed", why: news.text });
    popup.current = null;
    onChanged();
  });

  useEffect(() => {
    if (phase.at !== "waiting") return;
    let grace = 0;
    const timer = window.setInterval(() => {
      if (!popup.current?.closed || grace) return;
      // The window that finishes also closes. Give its news a moment before calling it given up.
      onChanged();
      grace = window.setTimeout(() => {
        setPhase({ at: "closed" });
      }, 1500);
    }, 400);
    return () => {
      window.clearInterval(timer);
      window.clearTimeout(grace);
    };
  }, [phase.at, onChanged]);

  const open = () => {
    // Opened in the click itself, or the browser blocks it.
    const made = window.open("", `sign-in-${card.id}`, "popup,width=520,height=720");
    if (!made) {
      setPhase({ at: "blocked" });
      return;
    }
    made.opener = null; // the service's page gets no handle on this one
    popup.current = made;
    setPhase({ at: "opening" });
    post<{ url: string }>(`/api/cards/${card.id}/start`).then(
      ({ url }) => {
        made.location.replace(url);
        setPhase({ at: "waiting" });
      },
      (e: unknown) => {
        made.close();
        popup.current = null;
        setPhase({ at: "failed", why: message(e) });
      },
    );
  };

  return (
    <div>
      <button type="button" disabled={phase.at === "opening"} onClick={open}>
        {phase.at === "idle" || phase.at === "opening" ? `Sign in at ${card.issuer ?? card.server}` : "Open the sign-in again"}
      </button>
      <div role="status">
        {phase.at === "waiting" && <p>Finish in the window that opened. This closes by itself when you have.</p>}
        {phase.at === "closed" && (
          <p>
            The sign-in window was closed before it finished, and nothing was stored. If it is still open, finish
            there.
          </p>
        )}
        {phase.at === "blocked" && (
          <p>
            Your browser blocked the new window.{" "}
            <a href={`/connect/${card.id}`} target="_blank" rel="noopener">
              Open the sign-in in a new tab
            </a>
          </p>
        )}
      </div>
      {phase.at === "failed" && (
        <p className="error" role="alert">
          {phase.why}
        </p>
      )}
    </div>
  );
}

/** The sign-in in this same tab, for the /connect page. */
function SignInHere({ card }: { card: Card }) {
  const [error, setError] = useState<string | null>(null);
  return (
    <div>
      <button
        type="button"
        onClick={() => {
          post<{ url: string }>(`/api/cards/${card.id}/start`).then(
            ({ url }) => {
              window.location.assign(url);
            },
            (e: unknown) => {
              setError(message(e));
            },
          );
        }}
      >
        Sign in at {card.issuer ?? card.server}
      </button>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

export function CardActions({ card, onChanged, here = false }: { card: Card; onChanged: () => void; here?: boolean }) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [key, setKey] = useState("");
  // The account the person has looked at. A yes is sent for that one, also if the card moved on.
  const now = { kind: card.kind, id: card.sign_in_id, account: card.account };
  const [seen, setSeen] = useState(now);
  // A card that asks for something else now is read anew. The same question about another account is not.
  if (seen.kind !== card.kind) setSeen(now);
  const moved =
    seen.kind === card.kind && seen.id !== card.sign_in_id && (card.kind === "approve" || card.kind === "allow");
  const send = (path: string, body: unknown = {}) => {
    setBusy(true);
    setError(null);
    post<{ tools_error?: string | null }>(path, body)
      .then((done) => {
        if (done.tools_error) tellOtherWindows(signedIn(card.connection, null, done.tools_error));
        onChanged();
      })
      .catch((e: unknown) => {
        setError(message(e));
        onChanged();
      })
      .finally(() => {
        setBusy(false);
      });
  };
  const goOn = card.tool !== null && (
    <button type="button" className="quiet" disabled={busy} onClick={() => { send(`/api/calls/${card.id}/cancel`); }}>
      Go on without it
    </button>
  );
  return (
    <div className="card-actions">
      {card.kind === "sign_in" && (here ? <SignInHere card={card} /> : <SignInButton card={card} onChanged={onChanged} />)}
      {moved && (
        <div role="alert">
          <p className="error">
            {card.account === seen.account
              ? "The sign-in for this was made again."
              : `The account for this is another one now: ${card.account ?? "one without a name"}, not ${seen.account ?? "the one before"}.`}{" "}
            Nothing was approved.
          </p>
          <button type="button" onClick={() => { setError(null); setSeen(now); }}>
            Look at it again
          </button>
        </div>
      )}
      {card.kind === "allow" && !moved && (
        <button type="button" disabled={busy} onClick={() => { send(`/api/cards/${card.id}/allow`, { sign_in_id: seen.id }); }}>
          Allow {card.bot} to use it
        </button>
      )}
      {card.kind === "key" && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            send(`/api/cards/${card.id}/key`, { key });
            setKey("");
          }}
        >
          <label>
            Key from {card.connection}
            <input type="password" autoComplete="off" value={key} onChange={(e) => { setKey(e.target.value); }} />
          </label>
          <button type="submit" disabled={busy || !key.trim()}>
            Save the key
          </button>
        </form>
      )}
      {card.kind === "approve" && (
        <div className="actions">
          {!moved && (
            <button type="button" disabled={busy} onClick={() => { send(`/api/cards/${card.id}/decide`, { yes: true, sign_in_id: seen.id }); }}>
              Approve exactly this
            </button>
          )}
          <button type="button" className="secondary" disabled={busy} onClick={() => { send(`/api/cards/${card.id}/decide`, { yes: false, sign_in_id: seen.id }); }}>
            Say no
          </button>
        </div>
      )}
      {card.kind !== "approve" && goOn}
      {error && !moved && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

export function CardBox({ card, onChanged }: { card: Card; onChanged: () => void }) {
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    // It arrives under what was read last, where it can be out of sight.
    ref.current?.scrollIntoView({ block: "start" });
  }, [card.kind]);
  return (
    <section ref={ref} className="approval open" data-card={card.kind} aria-label={cardTitle(card)}>
      <h2>{cardTitle(card)}</h2>
      <CardFacts card={card} />
      <CardActions card={card} onChanged={onChanged} />
    </section>
  );
}

/** For a chat or task: what waits for this person here, and who else has to act. */
export function Waiting({
  cards,
  calls,
  scope,
  onChanged,
}: {
  cards: Card[];
  calls: WaitingCall[];
  scope: string | null;
  onChanged: () => void;
}) {
  const mine = cards.filter((c) => scope !== null && (c.task_id === scope || c.chat_id === scope));
  const others = calls.filter((c) => !c.yours);
  return (
    <>
      {mine.map((c) => (
        <CardBox key={c.id} card={c} onChanged={onChanged} />
      ))}
      {others.map((c) => (
        <OthersTurn key={c.id} call={c} onChanged={onChanged} />
      ))}
    </>
  );
}

function OthersTurn({ call, onChanged }: { call: WaitingCall; onChanged: () => void }) {
  const [error, setError] = useState<string | null>(null);
  const what = call.status === "needs_sign_in" ? `sign in the bot's account at ${call.connection}` : `approve ${call.tool} on ${call.connection}`;
  return (
    <section className="approval" aria-label={`Waiting for an admin: ${call.connection}`}>
      <p>
        <strong>Waiting for an admin of the bot.</strong> {call.who.join(" or ") || "An admin"} has to {what}. You do
        not need to do anything: this goes on by itself.
      </p>
      <button
        type="button"
        className="quiet"
        onClick={() => {
          post(`/api/calls/${call.id}/cancel`).then(onChanged, (e: unknown) => {
            setError(message(e));
          });
        }}
      >
        Go on without it
      </button>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}

/** A native modal dialog that is closed by the Escape key or its button. */
export function Modal({ label, onClose, children }: { label: string; onClose: () => void; children: React.ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (ref.current && !ref.current.open) ref.current.showModal();
  }, []);
  return (
    <dialog ref={ref} className="modal" aria-label={label} onClose={onClose}>
      <div className="modal-body">
        <h2>{label}</h2>
        {children}
      </div>
    </dialog>
  );
}

/** Opens by itself for the oldest card not put off, and goes away when that card is done. */
export function CardDialog({
  cards,
  asked,
  onAsked,
  onChanged,
}: {
  cards: Card[];
  asked: string | null;
  onAsked: (id: string | null) => void;
  onChanged: () => void;
}) {
  const [later, setLater] = useState<Set<string>>(new Set());
  const [shown, setShown] = useState<string | null>(null);
  const wanted =
    cards.find((c) => c.id === asked) ??
    cards.find((c) => c.id === shown && !later.has(c.id)) ??
    cards.find((c) => !later.has(c.id));
  if ((wanted?.id ?? null) !== shown) setShown(wanted?.id ?? null);
  if (!wanted) return null;
  const close = () => {
    setLater(new Set([...later, wanted.id]));
    onAsked(null);
  };
  return (
    <Modal key={wanted.id} label={cardTitle(wanted)} onClose={close}>
      <CardFacts card={wanted} />
      <CardActions card={wanted} onChanged={onChanged} />
      <div className="modal-foot">
        <button type="button" className="secondary" onClick={close}>
          Not now
        </button>
      </div>
    </Modal>
  );
}
