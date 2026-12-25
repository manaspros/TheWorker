/* The two addresses a sign-in has outside the app: the card a link leads to, and where the service
   sends the browser back. Both act only with the cookie of the person who is signed in. */

import { useEffect, useState } from "react";
import { get, post, type Card } from "./api";
import { CardActions, CardFacts, cardTitle, NO_NAME, signedIn, tellOtherWindows } from "./Connect";
import { message, useLoad } from "./hooks";

export function ConnectPage({ id }: { id: string }) {
  const [version, setVersion] = useState(0);
  const loaded = useLoad(`card:${id}`, () => get<Card>(`/api/cards/${encodeURIComponent(id)}`), version);
  const card = loaded.data;
  return (
    <main className="page lone">
      {loaded.error ? (
        <>
          <h1>Nothing to do here</h1>
          <p>{loaded.error}</p>
        </>
      ) : !card ? (
        <p className="muted">Loading…</p>
      ) : (
        <>
          <h1>{cardTitle(card)}</h1>
          <CardFacts card={card} />
          <CardActions card={card} here onChanged={() => { setVersion((v) => v + 1); }} />
        </>
      )}
      <p>
        <a href="/">Go to TheWorker</a>
      </p>
    </main>
  );
}

interface Finished {
  connection: string;
  account: string | null;
  task_id: string | null;
  chat_id: string | null;
  tools_error: string | null;
  /** Another account than the one in use: nothing has changed until the person says so. */
  other: { id: string; before: string | null; now: string | null } | null;
}

/* The code in the address is used once and leaves the address bar at once. */
let finishing: Promise<Finished> | null = null;
function finish(): Promise<Finished> {
  if (!finishing) {
    const { pathname, search } = window.location;
    window.history.replaceState(null, "", pathname);
    finishing = post<Finished>("/api/signin/finish", { path: pathname, query: search.slice(1) });
    finishing.then(
      (done) => {
        if (!done.other) tellOtherWindows(signedIn(done.connection, done.account, done.tools_error));
      },
      (e: unknown) => {
        tellOtherWindows({ ok: false, text: e instanceof Error ? e.message : "The sign-in did not work." });
      },
    );
  }
  return finishing;
}

export function CallbackPage() {
  const [done, setDone] = useState<Finished | null>(null);
  const [kept, setKept] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    finish().then(
      (found) => {
        setDone(found);
        if (!found.other) window.close(); // works for a window the app opened; a tab opened by hand stays
      },
      (e: unknown) => {
        setError(e instanceof Error ? e.message : "The sign-in did not work.");
      },
    );
  }, []);
  const back = done?.chat_id ? `/#/chat/${done.chat_id}` : done?.task_id ? `/#/task/${done.task_id}` : "/#/signins";
  const answer = (other: NonNullable<Finished["other"]>, yes: boolean) => {
    setBusy(true);
    post<Finished>("/api/signin/confirm", { other: other.id, yes }).then(
      (found) => {
        if (yes) {
          tellOtherWindows(signedIn(found.connection, found.account, found.tools_error));
          setDone(found);
        } else {
          const text = `Nothing was changed. ${found.connection} still uses ${other.before ?? "the account it had"}.`;
          tellOtherWindows({ ok: false, text });
          setKept(text);
        }
        window.close();
      },
      (e: unknown) => {
        setError(message(e));
      },
    );
  };
  return (
    <main className="page lone">
      {kept ? (
        <>
          <h1>Kept as it was</h1>
          <p>{kept}</p>
        </>
      ) : !error && done?.other ? (
        <>
          <h1>Use another account for {done.connection}?</h1>
          <p>
            It uses <strong>{done.other.before ?? "an account without a name"}</strong> now. You signed in as{" "}
            <strong>{done.other.now ?? "an account without a name"}</strong>. Nothing has changed yet.
          </p>
          <p className="actions">
            <button type="button" disabled={busy} onClick={() => { if (done.other) answer(done.other, true); }}>
              Use {done.other.now ?? "the new account"}
            </button>
            <button type="button" className="secondary" disabled={busy} onClick={() => { if (done.other) answer(done.other, false); }}>
              Keep {done.other.before ?? "the old account"}
            </button>
          </p>
        </>
      ) : error ? (
        <>
          <h1>Not signed in</h1>
          <p role="alert">{error}</p>
          <p>Close this window and open the sign-in again.</p>
        </>
      ) : done ? (
        <>
          <h1>Signed in to {done.connection}</h1>
          <p>{done.account ? `As ${done.account}.` : NO_NAME} You can close this window.</p>
          {done.tools_error && (
            <p className="error" role="alert">
              Its tools could not be read: {done.tools_error} Press "Read the tools again" on the bot's page.
            </p>
          )}
          <p className="muted">
            Not the account you meant? Remove it under My sign-ins, sign out at the service, and sign in again.
          </p>
        </>
      ) : (
        <p className="muted">Finishing the sign-in…</p>
      )}
      <p>
        <a href={back}>Go to TheWorker</a>
      </p>
    </main>
  );
}
