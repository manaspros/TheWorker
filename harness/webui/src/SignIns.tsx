/* What a person is signed in to, which bots may use it, and the record of calls. */

import { useState } from "react";
import { get, type Bot, type CallRecord, type SignIn } from "./api";
import { useLoad } from "./hooks";
import { useAction } from "./ProofPanel";
import { when } from "./time";

const CALL: Record<string, string> = {
  asked: "Being made",
  needs_sign_in: "Waits for a sign-in",
  needs_approval: "Waits for approval",
  ready: "About to be sent",
  sent: "Sent, no answer yet",
  ok: "Done",
  error: "Failed",
  unknown: "Outcome not known",
  cancelled: "Not made",
};

export function SignInsPage({ version }: { version: number }) {
  const signins = useLoad("signins", () => get<SignIn[]>("/api/signins"), version);
  const bots = useLoad("record-bots", () => get<{ bots: Bot[] }>("/api/bots"), version);
  const { run, busy, error } = useAction(signins.reload);
  const [removing, setRemoving] = useState<string | null>(null);
  const [picked, setPicked] = useState("");
  const bot = bots.data?.bots.find((b) => b.id === picked) ?? bots.data?.bots[0];
  return (
    <div className="page">
      <h1>My sign-ins</h1>
      {(signins.error ?? error) && (
        <p className="error" role="alert">
          {signins.error ?? error}
        </p>
      )}
      {signins.data?.length === 0 && (
        <p className="muted">You are not signed in to any service. You are asked when a call needs it.</p>
      )}
      <ul className="records">
        {signins.data?.map((s) => (
          <li key={s.id}>
            <h2>
              {new URL(s.url).host}
              <span className="tag">{s.shared ? "A bot's account" : "Your own account"}</span>
            </h2>
            <dl className="facts">
              <dt>Account</dt>
              <dd>{s.account ?? "The service gave no name for it"}</dd>
              <dt>Used by</dt>
              <dd>{s.used_by.join(", ") || "No bot"}</dd>
              <dt>Scopes</dt>
              <dd>{s.scopes.join(", ") || "What the service gave"}</dd>
              <dt>Signed in</dt>
              <dd>
                {when(s.made_at)} by {s.made_by}
              </dd>
            </dl>
            {removing === s.id ? (
              <div className="actions">
                <span>Calls that need it wait until somebody signs in again.</span>
                <button type="button" disabled={busy} onClick={() => { run(`/api/signins/${s.id}/remove`); }}>
                  Yes, remove it
                </button>
                <button type="button" className="secondary" onClick={() => { setRemoving(null); }}>
                  Keep it
                </button>
              </div>
            ) : (
              <button type="button" className="secondary" onClick={() => { setRemoving(s.id); }}>
                Remove
              </button>
            )}
          </li>
        ))}
      </ul>
      <h2>Record of calls</h2>
      {!bot ? (
        <p className="muted">You are not in a bot, so there are no calls.</p>
      ) : (
        <>
          <label>
            Bot
            <select value={bot.id} onChange={(e) => { setPicked(e.target.value); }}>
              {bots.data?.bots.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))}
            </select>
          </label>
          <p className="muted">
            {bot.role === "admin" ? "Every member's calls. Results are never in the record." : "Your own calls."}
          </p>
          <Record key={bot.id} botId={bot.id} version={version} />
        </>
      )}
    </div>
  );
}

function Record({ botId, version }: { botId: string; version: number }) {
  const calls = useLoad(`calls:${botId}`, () => get<CallRecord[]>(`/api/bots/${botId}/calls`), version);
  if (calls.error) return <p className="error">{calls.error}</p>;
  if (calls.data?.length === 0) return <p className="muted">No call was made yet.</p>;
  return (
    <ul className="records">
      {calls.data?.map((c) => (
        <li key={c.id}>
          <p>
            <code>
              {c.connection} {c.tool}
            </code>
            <span className={c.status === "ok" ? "tag pass" : c.status === "error" || c.status === "unknown" ? "tag fail" : "tag"}>
              {CALL[c.status] ?? c.status}
            </span>
          </p>
          <p className="muted">
            {when(c.at)}, asked by {c.actor_name}, with {c.mode === "shared" ? "the bot's account" : "their own account"}
            {c.account ? ` (${c.account})` : ""}
            {c.decided_by ? `, approved by ${c.decided_by}` : ""}
          </p>
          <pre tabIndex={0} aria-label={`Arguments of ${c.tool}`}>
            {c.arguments}
          </pre>
          {c.detail && c.status !== "ok" && <p className="muted">{c.detail}</p>}
        </li>
      ))}
    </ul>
  );
}
