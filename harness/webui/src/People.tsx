/* The accounts of a hosted server, for its admin: one thing can be done to another person's. */

import { useState } from "react";
import { get, post } from "./api";
import { Modal } from "./Connect";
import { useLoad, useSend } from "./hooks";

interface Account {
  id: string;
  name: string;
  disabled: boolean;
  you: boolean;
}

export function PeoplePage() {
  const [version, setVersion] = useState(0);
  const [asking, setAsking] = useState<Account | null>(null);
  const loaded = useLoad("people", () => get<Account[]>("/api/people"), version);
  const { send, busy, error } = useSend(() => {
    setAsking(null);
    setVersion((v) => v + 1);
  });
  return (
    <div className="page">
      <h1>People</h1>
      {loaded.error && (
        <p className="error" role="alert">
          {loaded.error}
        </p>
      )}
      <ul className="members">
        {loaded.data?.map((person) => (
          <li key={person.id}>
            <span>
              {person.name}
              {person.you && <span className="muted"> (you, this server's admin)</span>}
              {person.disabled && <span className="muted"> (disabled)</span>}
            </span>
            {!person.you && !person.disabled && (
              <button type="button" className="quiet danger" onClick={() => { setAsking(person); }}>
                Disable {person.name}
              </button>
            )}
          </li>
        ))}
      </ul>
      {asking && (
        <Modal label={`Disable ${asking.name}?`} onClose={() => { setAsking(null); }}>
          <p>At once, and this page cannot undo it:</p>
          <ul className="consequences">
            <li>They are signed out everywhere and cannot sign in again.</li>
            <li>Their open tasks and schedules are stopped.</li>
            <li>They leave every bot, and their own sign-ins to services are removed.</li>
            <li>Their calendar address stops working.</li>
            <li>A bot that only they managed is then managed from the server's command line.</li>
          </ul>
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          <p className="actions">
            <button
              type="button"
              disabled={busy}
              onClick={() => { void send(() => post(`/api/people/${asking.id}/disable`)); }}
            >
              Disable the account
            </button>
            <button type="button" className="quiet" onClick={() => { setAsking(null); }}>
              Keep it
            </button>
          </p>
        </Modal>
      )}
    </div>
  );
}
