/* Bots: what a team talks to and gives tasks, who is in it, and what it is connected to. */

import { useCallback, useEffect, useRef, useState, type SyntheticEvent } from "react";
import {
  get,
  post,
  type Bot,
  type BotDetail,
  type Connection,
  type ConnectionTool,
  type Effects,
  type EngineRow,
  type Found,
  type Mode,
  type Policy,
} from "./api";
import { AddService } from "./AddService";
import { OpenBot, SaveBot } from "./BotFile";
import { CodeMode } from "./CodeMode";
import { Modal, NO_NAME } from "./Connect";
import { Listing, useDesk, type Sheet } from "./Desk";
import { go, useLoad, useSend } from "./hooks";
import { Program } from "./Program";
import { useSkills } from "./Skills";
import { Trying } from "./Trying";
import { MODES, Problem, NotReady } from "./words";

const POLICIES: [Policy, string][] = [
  ["allow", "Allow"],
  ["ask", "Ask first"],
  ["off", "Off"],
];

function EngineSelect({ value, onChange }: { value: string; onChange: (engine: string) => void }) {
  const engines = useLoad("bot-engines", () => get<EngineRow[]>("/api/engines"));
  const names = engines.data?.map((e) => e.name) ?? [];
  return (
    <label>
      Agent that does the thinking
      <select value={value} onChange={(e) => { onChange(e.target.value); }}>
        {["auto", ...names, ...(value === "auto" || names.includes(value) ? [] : [value])].map((n) => (
          <option key={n} value={n}>
            {n === "auto" ? "Choose for me" : n}
          </option>
        ))}
      </select>
    </label>
  );
}

export function BotsPage({ version }: { version: number }) {
  const loaded = useLoad("bots", () => get<{ can_create: boolean; bots: Bot[] }>("/api/bots"), version);
  const [name, setName] = useState("");
  const [instructions, setInstructions] = useState("");
  const [engine, setEngine] = useState("auto");
  const { send, busy, error } = useSend(loaded.reload);
  const create = (event: SyntheticEvent) => {
    event.preventDefault();
    void send(() => post<{ id: string }>("/api/bots", { name, instructions, engine })).then((made) => {
      if (made) go(`/bot/${made.id}`);
    });
  };
  return (
    <div className="page">
      <h1>Bots</h1>
      <p>
        A bot is something you and your team can talk to and give tasks: instructions, an engine, members and
        connections to other services.
      </p>
      <Problem text={loaded.error} />
      {loaded.data?.bots.length === 0 && <p className="muted">You are not in a bot yet.</p>}
      <ul className="records">
        {loaded.data?.bots.map((b) => (
          <li key={b.id}>
            <h2>
              <a href={`#/bot/${b.id}`}>{b.name}</a>
              {!b.enabled && <span className="tag">Off</span>}
              {b.role === "admin" && <span className="tag">You are an admin</span>}
            </h2>
            <p className="muted">{b.instructions.split("\n")[0]?.slice(0, 160) ?? ""}</p>
          </li>
        ))}
      </ul>
      {loaded.data && !loaded.data.can_create && (
        <p className="muted">An admin of a bot can add you to it. The server's operator makes the first bot.</p>
      )}
      {loaded.data?.can_create && (
        <form className="task-form" onSubmit={create}>
          <h2>New bot</h2>
          <label>
            Name
            <input value={name} maxLength={60} required onChange={(e) => { setName(e.target.value); }} />
          </label>
          <label>
            Instructions
            <textarea rows={4} value={instructions} onChange={(e) => { setInstructions(e.target.value); }} />
          </label>
          <EngineSelect value={engine} onChange={setEngine} />
          <Problem text={error} />
          <button type="submit" disabled={busy || !name.trim()}>
            Create the bot
          </button>
        </form>
      )}
      {loaded.data?.can_create && <OpenBot onOpened={loaded.reload} />}
    </div>
  );
}

export function BotPage({
  id,
  version,
  onSignIn,
  part,
}: {
  id: string;
  /** Which of the four parts, from the address. */
  part: string;
  version: number;
  /** Opens the card with this id. */
  onSignIn: (card: string) => void;
}) {
  const loaded = useLoad(`bot:${id}`, () => get<BotDetail>(`/api/bots/${id}`), version);
  const data = loaded.data;
  const shown = PARTS.find(([key]) => key === part)?.[0] ?? "services";
  // The one that was added just now: it comes to the front once the list has it.
  const [added, setAdded] = useState<{ id: string; test: boolean; key: boolean } | null>(null);
  const tested = useCallback(() => {
    setAdded((old) => old && { ...old, test: false });
  }, []);
  const skills = useSkills(id, data?.bot.name ?? "", version);
  // Of a service that was removed: its sheet is gone, so the list says it.
  const [left, setLeft] = useState<string | null>(null);
  const services: Sheet[] = (data?.connections ?? []).map((c) => ({
    key: c.id,
    title: c.name,
    status: accountState(c),
    needs: c.kind === "program" && !c.approved && data?.bot.role === "admin",
    body: data && (
      <ConnectionCard
        connection={c}
        data={data}
        version={version}
        testNow={added?.id === c.id && added.test}
        onTested={tested}
        onLeft={setLeft}
        onChanged={loaded.reload}
        onSignIn={onSignIn}
      />
    ),
  }));
  const sheets = shown === "services" ? services : shown === "skills" ? skills.sheets : [];
  const desk = useDesk(
    sheets,
    shown === "skills" ? "The skill you opened" : "The service you opened",
    sheets[0]?.key,
    "Back to the list",
  );
  const { front, show, choose, beside } = desk;
  const newest = shown === "skills" ? skills.newest : added && services.some((s) => s.key === added.id) ? added.id : null;
  // When a key is asked for, its card is in front of everything, so nothing else comes up.
  useBroughtForward(newest, shown === "services" && added?.key ? choose : show, skills.shown);
  if (!data)
    return (
      <div className="page">
        {loaded.error ? (
          <>
            <Problem text={loaded.error} />
            <p>
              <a href="#/bots">Go to your bots</a>
            </p>
          </>
        ) : (
          <p className="muted">Loading the bot…</p>
        )}
      </div>
    );
  const admin = data.bot.role === "admin";
  return (
    <Listing
      title={
        <>
          {data.bot.name}
          {!data.bot.enabled && <span className="tag">Off</span>}
        </>
      }
      note={admin ? "You are an admin" : "You are a member"}
      desk={desk.desk}
      beside={beside}
    >
      <p>
        <a href="#/bots">All bots</a>
      </p>
      <nav className="parts" aria-label="Parts of this bot">
        {PARTS.map(([key, label]) => (
          <a key={key} href={`#/bot/${id}${key === "services" ? "" : `/${key}`}`} aria-current={shown === key ? "page" : undefined}>
            {label}
          </a>
        ))}
      </nav>
      {shown === "services" && (
        <section aria-label="Services">
          {admin && (
            <AddService
              botId={id}
              connections={data.connections}
              hosted={data.hosted}
              presets={data.presets}
              onAdded={(made) => {
                setAdded({ id: made.connection_id, test: made.next === "check", key: made.next === "key" });
                loaded.reload();
                if (made.next === "key" && made.card) onSignIn(made.card);
              }}
            />
          )}
          <h2>{data.bot.name} can use</h2>
          <p role="status" className="left-over">
            {left && `Its program or somebody else left files, so this folder stays: ${left}`}
          </p>
          {data.connections.length === 0 && (
            <p className="muted">
              No service yet. {admin ? "Add one above to give this bot things it can do." : "An admin can add one."}
            </p>
          )}
          <ul className="items">
            {data.connections.map((c) => (
              <li key={c.id}>
                <button type="button" className="item" aria-current={front === c.id || undefined} onClick={() => { show(c.id); }}>
                  <b>{c.name}</b>
                  <span>{accountState(c)}</span>
                  <span>
                    {placeOf(c)}
                    {c.kind === "program" || c.auth === "none" ? "" : c.mode === "shared" ? ", the bot's account" : ", each person's own account"}
                  </span>
                  <span>
                    {c.tools.length} {c.tools.length === 1 ? "tool" : "tools"}
                  </span>
                </button>
              </li>
            ))}
          </ul>
          <p>
            <a href="#/signins">Record of calls and sign-ins</a>
          </p>
        </section>
      )}
      {shown === "skills" && skills.body(front, show)}
      {shown === "how" &&
        (admin ? (
          <>
            <About key={data.bot.id} bot={data.bot} onChanged={loaded.reload} />
            <CodeMode key={`code:${data.bot.id}`} botId={data.bot.id} />
            <SaveBot key={`file:${data.bot.id}`} botId={data.bot.id} />
          </>
        ) : (
          <section aria-label="How it works">
            <h2>What it should know and do</h2>
            <p className="instructions">{data.bot.instructions || "This bot has no instructions."}</p>
          </section>
        ))}
      {shown === "people" && <Members data={data} onChanged={loaded.reload} />}
    </Listing>
  );
}

/** Brings a sheet to the front once, when it first appears. */
function useBroughtForward(key: string | null, show: (key: string) => void, done: () => void) {
  const last = useRef<string | null>(null);
  const bring = useRef({ show, done });
  useEffect(() => {
    bring.current = { show, done };
  });
  useEffect(() => {
    if (key === null || key === last.current) return;
    last.current = key;
    bring.current.show(key);
    bring.current.done();
  }, [key]);
}

const PARTS = [
  ["services", "Services"],
  ["skills", "Skills"],
  ["how", "How it works"],
  ["people", "People"],
] as const;

const accountState = (c: Connection) =>
  c.kind === "program"
    ? c.state.word
    : !c.enabled
      ? "Off"
      : c.auth === "none"
        ? "On"
        : c.auth === "key"
          ? c.signed_in
            ? "Has a key"
            : "No key yet"
          : c.signed_in
          ? "Signed in"
          : "Not signed in";

const placeOf = (c: Connection) => (c.kind === "program" ? "Program on this computer" : new URL(c.url).host);

function About({ bot, onChanged }: { bot: Bot; onChanged: () => void }) {
  const [name, setName] = useState(bot.name);
  const [instructions, setInstructions] = useState(bot.instructions);
  const [engine, setEngine] = useState(bot.engine);
  const [saved, setSaved] = useState(false);
  const { send, busy, error } = useSend(onChanged);
  const change = (body: Record<string, unknown>) => send(() => post(`/api/bots/${bot.id}`, body));
  return (
    <section aria-label="How it works">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void change({ name, instructions, engine }).then((ok) => { setSaved(ok !== null); });
        }}
      >
        <label>
          Name
          <input value={name} maxLength={60} onChange={(e) => { setName(e.target.value); setSaved(false); }} />
        </label>
        <label>
          What it should know and do
          <textarea rows={4} value={instructions} onChange={(e) => { setInstructions(e.target.value); setSaved(false); }} />
        </label>
        <EngineSelect value={engine} onChange={(v) => { setEngine(v); setSaved(false); }} />
        <Problem text={error} />
        <div className="actions">
          <button type="submit" disabled={busy}>
            Save
          </button>
          <button type="button" className="secondary" disabled={busy} onClick={() => { void change({ enabled: !bot.enabled }); }}>
            {bot.enabled ? "Turn the bot off" : "Turn the bot on"}
          </button>
          <span role="status">{saved ? "Saved." : ""}</span>
        </div>
      </form>
    </section>
  );
}

/** What a change of setting or a removal ends, in sentences. */
function Consequences({ effects, connection }: { effects: Effects; connection: string }) {
  const gone = effects.sign_ins.filter((s) => !s.kept);
  const kept = effects.sign_ins.filter((s) => s.kept);
  const whose = (s: Effects["sign_ins"][number]) =>
    `${s.of === null ? "The bot's sign-in" : `${s.of}'s sign-in`}${s.account ? ` (${s.account})` : ""}`;
  return (
    <ul className="consequences">
      {gone.map((s) => (
        <li key={whose(s)}>{whose(s)} is revoked at the service where it can be, and deleted here.</li>
      ))}
      {kept.map((s) => (
        <li key={whose(s)}>{whose(s)} stays for the other bot that uses it, and stops working here.</li>
      ))}
      {gone.length + kept.length === 0 && <li>Nobody is signed in, so no sign-in is deleted.</li>}
      {effects.waiting_calls > 0 && (
        <li>
          {effects.waiting_calls} waiting {effects.waiting_calls === 1 ? "call or approval is" : "calls or approvals are"}{" "}
          cancelled.
        </li>
      )}
      {effects.tasks > 0 && (
        <li>
          {effects.tasks} open {effects.tasks === 1 ? "task that used" : "tasks that used"} {connection} wake and start
          again with a fresh context.
        </li>
      )}
      {effects.chats > 0 && (
        <li>
          {effects.chats} {effects.chats === 1 ? "chat that used it starts" : "chats that used it start"} a new engine
          session.
        </li>
      )}
      <li>
        {effects.waiting_calls + effects.tasks + effects.chats === 0 ? "No task, chat or call is using it now. " : ""}
        Results fetched with the old setting can no longer be recalled.
      </li>
    </ul>
  );
}

type Ending = { kind: "mode"; mode: Mode } | { kind: "remove" };

function ConfirmEnding({
  connection,
  ending,
  onLeft,
  onClose,
  onChanged,
  onSignIn,
}: {
  onLeft: (folder: string | null) => void;
  connection: Connection;
  ending: Ending;
  onClose: () => void;
  onChanged: () => void;
  onSignIn: (card: string) => void;
}) {
  const effects = useLoad(`effects:${connection.id}`, () => get<Effects>(`/api/connections/${connection.id}/effects`));
  const { send, busy, error } = useSend(onChanged);
  const shared = ending.kind === "mode" && ending.mode === "shared";
  const title =
    ending.kind === "remove"
      ? `Remove ${connection.name}?`
      : `Use ${shared ? "the bot's account" : "each person's own account"} for ${connection.name}?`;
  const confirm = () => {
    void send(async () => {
      if (ending.kind === "remove") {
        const removed = await post<{ left: string | null }>(`/api/connections/${connection.id}/remove`);
        onLeft(removed.left);
        return removed;
      }
      const made = await post<{ card: string | null }>(`/api/connections/${connection.id}/mode`, { mode: ending.mode });
      if (made.card) onSignIn(made.card);
      return made;
    }).then((ok) => {
      if (ok !== null) onClose();
    });
  };
  return (
    <Modal label={title} onClose={onClose}>
      {shared && (
        <p>
          <strong>First you sign in the bot's account.</strong> Nothing changes until that has worked. Then:
        </p>
      )}
      {ending.kind === "mode" && !shared && <p>Each person is asked to sign in the first time a call needs it. At once:</p>}
      {effects.data ? (
        <Consequences effects={effects.data} connection={connection.name} />
      ) : (
        <p className="muted">{effects.error ?? "Looking at what this ends…"}</p>
      )}
      <Problem text={error} />
      <div className="actions">
        <button type="button" disabled={busy || !effects.data} onClick={confirm}>
          {ending.kind === "remove" ? "Remove it" : shared ? "Sign in the bot's account" : "Change the setting"}
        </button>
        <button type="button" className="secondary" onClick={onClose}>
          Keep it as it is
        </button>
      </div>
    </Modal>
  );
}

function ConnectionCard({
  connection,
  data,
  version,
  testNow,
  onTested,
  onLeft,
  onChanged,
  onSignIn,
}: {
  connection: Connection;
  data: BotDetail;
  version: number;
  testNow: boolean;
  onTested: () => void;
  onLeft: (folder: string | null) => void;
  onChanged: () => void;
  onSignIn: (card: string) => void;
}) {
  const admin = data.bot.role === "admin";
  const [ending, setEnding] = useState<Ending | null>(null);
  const [editing, setEditing] = useState(false);
  const [note, setNote] = useState("");
  const { send, busy, error } = useSend(onChanged);
  const path = `/api/connections/${connection.id}`;
  const only = data.members.length === 1 && !data.hosted;
  const program = connection.kind === "program";
  const mayAsk = connection.auth !== "none" && (admin || connection.mode === "per_person");
  const signIn = () => {
    void send(() => post<{ card: string }>(`${path}/signin`)).then((made) => {
      if (made) onSignIn(made.card);
    });
  };
  const read = () => {
    setNote("");
    void send(() => post<{ switched_off: string[] }>(`${path}/refresh`)).then((made) => {
      if (!made) return;
      setNote(
        made.switched_off.length
          ? `New or changed, and off until you have looked: ${made.switched_off.join(", ")}.`
          : "Read. Nothing changed.",
      );
    });
  };
  return (
    <article className="connection" aria-label={connection.name}>
      <h3 className="big">
        {connection.name} <span className="muted">{program ? "a program on this computer" : `at ${placeOf(connection)}`}</span>
        {connection.state.code === "not_ready" ? (
          <span className="tag">{connection.state.word}</span>
        ) : (
          !connection.enabled && connection.approved && <span className="tag">Off</span>
        )}
      </h3>
      {connection.warnings.map((w) => (
        <p key={w} className="error">
          {w}
        </p>
      ))}
      {program ? (
        admin ? (
          <Program connection={connection} version={version} onChanged={onChanged} />
        ) : (
          <>
            <p className="muted">
              {connection.approved ? "An admin approved its command." : "It waits for the yes of an admin."}
            </p>
            <NotReady state={connection.state} />
          </>
        )
      ) : connection.auth === "none" ? (
        <p className="muted">This service asks for no sign-in.</p>
      ) : (
        <>
          <fieldset className="modes" disabled={!admin}>
            <legend>Whose account it uses</legend>
            {MODES.map(([mode, label, meaning]) => (
              <label key={mode} className="choice">
                <input
                  type="radio"
                  name={`mode-${connection.id}`}
                  checked={connection.mode === mode}
                  onChange={() => { setEnding({ kind: "mode", mode }); }}
                />
                <span>
                  <strong>{label}</strong>
                  <span className="muted">{meaning}</span>
                </span>
              </label>
            ))}
          </fieldset>
          {only && (
            <p className="muted">
              You are the only person here, so both behave alike. They differ in what is deleted when you change the
              setting.
            </p>
          )}
          <p>
            {connection.auth === "key"
              ? connection.signed_in
                ? "It has a key, which is not shown again."
                : "No key yet."
              : connection.signed_in
                ? connection.account
                  ? `Signed in as ${connection.account}.`
                  : `Signed in. ${NO_NAME}`
              : connection.mode === "shared"
                ? "The bot's account is not signed in."
                : "You are not signed in."}
          </p>
        </>
      )}
      <div className="actions">
        {mayAsk && (
          <button type="button" className={connection.signed_in ? "secondary" : ""} disabled={busy} onClick={signIn}>
            {connection.auth === "key" ? (connection.signed_in ? "Give a new key" : "Give a key") : connection.signed_in ? "Sign in again" : "Sign in"}
          </button>
        )}
        {admin && (
          <>
            {!program && (
              <button type="button" className="secondary" disabled={busy} onClick={read}>
                Read the tools again
              </button>
            )}
            {(!program || connection.approved) && (
              <button type="button" className="secondary" disabled={busy} onClick={() => { void send(() => post(`${path}/turn`, { on: !connection.enabled })); }}>
                {connection.enabled ? "Turn off" : "Turn on"}
              </button>
            )}
            {!program && (
              <button type="button" className="secondary" aria-expanded={editing} onClick={() => { setEditing(!editing); }}>
                Change address or permissions
              </button>
            )}
            <button type="button" className="quiet danger" disabled={busy} onClick={() => { setEnding({ kind: "remove" }); }}>
              Remove
            </button>
          </>
        )}
      </div>
      <p role="status">{note}</p>
      <Problem text={error} />
      {admin && editing && (
        <EditConnection botId={data.bot.id} connection={connection} onClose={() => { setEditing(false); }} onChanged={onChanged} />
      )}
      <Trying connection={connection} admin={admin} atOnce={testNow} onStarted={onTested} onChanged={onChanged} />
      <Tools connection={connection} admin={admin} onChanged={onChanged} />
      {ending && (
        <ConfirmEnding
          connection={connection}
          ending={ending}
          onLeft={onLeft}
          onClose={() => { setEnding(null); }}
          onChanged={onChanged}
          onSignIn={onSignIn}
        />
      )}
    </article>
  );
}

/** A new address is looked at first, so that the admin sees where people will sign in. */
function EditConnection({
  botId,
  connection,
  onClose,
  onChanged,
}: {
  botId: string;
  connection: Connection;
  onClose: () => void;
  onChanged: () => void;
}) {
  const [url, setUrl] = useState(connection.url);
  const [scopes, setScopes] = useState(connection.scopes.join(" "));
  const [clientId, setClientId] = useState("");
  const [secret, setSecret] = useState("");
  const [found, setFound] = useState<Found | null>(null);
  const { send, busy, error } = useSend(onChanged);
  const moved = url.trim() !== connection.url;
  const app = connection.client_id !== null || (found !== null && found.auth === "oauth" && !found.self_register);
  const save = (event: SyntheticEvent) => {
    event.preventDefault();
    if (moved && !found) {
      void send(() => post<Found>(`/api/bots/${botId}/look`, { url })).then((answer) => {
        if (answer) setFound(answer);
      });
      return;
    }
    const body = {
      url: found?.url ?? connection.url,
      scopes: scopes.split(/\s+/).filter(Boolean),
      issuer: found?.issuer ?? null,
      ...(clientId ? { client_id: clientId, client_secret: secret } : {}),
    };
    void send(() => post(`/api/connections/${connection.id}/edit`, body)).then((made) => {
      if (made) onClose();
    });
  };
  return (
    <form className="task-form" aria-label={`Change ${connection.name}`} onSubmit={save}>
      <label>
        Address of the service
        <input type="url" className="mono" value={url} required onChange={(e) => { setUrl(e.target.value); setFound(null); }} />
      </label>
      {connection.auth === "oauth" && (
        <label>
          Permissions to ask for, separated by spaces
          <input className="mono" value={scopes} onChange={(e) => { setScopes(e.target.value); }} />
        </label>
      )}
      {found?.auth === "oauth" && (
        <p role="status">
          People will sign in at <strong>{found.issuer}</strong>. Go on only if that is the service you mean.
        </p>
      )}
      {moved && app && (
        <>
          <label>
            Client id of the app for this address
            <input value={clientId} onChange={(e) => { setClientId(e.target.value); }} />
          </label>
          <label>
            Client secret of the app
            <input type="password" autoComplete="off" value={secret} onChange={(e) => { setSecret(e.target.value); }} />
          </label>
        </>
      )}
      <p className="muted">
        Saving a change ends the sign-ins that only this connection uses, and calls that wait are not made.
        {moved ? " The tools of the new address are read again." : ""}
      </p>
      <Problem text={error} />
      <div className="actions">
        <button type="submit" disabled={busy || !url.trim()}>
          {moved && !found ? "Check the address" : "Save"}
        </button>
        <button type="button" className="secondary" onClick={onClose}>
          Keep it as it is
        </button>
      </div>
    </form>
  );
}

function Tools({ connection, admin, onChanged }: { connection: Connection; admin: boolean; onChanged: () => void }) {
  const { send, busy, error } = useSend(onChanged);
  const set = (tool: ConnectionTool, policy: Policy) => {
    void send(() => post(`/api/connections/${connection.id}/tools`, { tool: tool.tool, policy, pin: tool.pin }));
  };
  if (connection.tools.length === 0)
    return (
      <p className="muted">
        No tools known yet.{" "}
        {connection.kind === "program" || connection.auth === "key"
          ? "They are read when it is tested."
          : admin
            ? "Sign in, then read the tools."
            : "An admin reads them after signing in."}
      </p>
    );
  const off = connection.tools.filter((t) => t.policy === "off").length;
  const changed = connection.tools.filter((t) => t.changed).length;
  return (
    <details className="tools" open={off > 0}>
      <summary>
        {connection.tools.length} tools{off > 0 ? `, ${String(off)} off` : ""}
        {changed > 0 ? `, ${String(changed)} changed by the service` : ""}
      </summary>
      <p className="muted">
        A tool that is new or was changed by the service arrives off. Read what it does before you turn it on.
        Descriptions and the mark "only reads" are the service's own claims.
      </p>
      <ul>
        {connection.tools.map((t) => (
          <li key={t.tool} data-policy={t.policy}>
            <div>
              <code>{t.tool}</code>
              {t.read_only && <span className="tag">Says it only reads</span>}
              {t.changed && <span className="tag fail">Changed by the service</span>}
              <p className="muted">{t.description}</p>
              {t.wanted && <p className="muted">The bot's file asked for: {POLICIES.find(([p]) => p === t.wanted)?.[1]}</p>}
            </div>
            <label>
              <span className="sr-only">
                Policy for {t.tool} of {connection.name}
              </span>
              <select value={t.policy} disabled={!admin || busy} onChange={(e) => { set(t, e.target.value as Policy); }}>
                {POLICIES.map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
          </li>
        ))}
      </ul>
      <Problem text={error} />
    </details>
  );
}

function Members({ data, onChanged }: { data: BotDetail; onChanged: () => void }) {
  const [name, setName] = useState("");
  const [role, setRole] = useState<"admin" | "member">("member");
  const [code, setCode] = useState("");
  const { send, busy, error } = useSend(onChanged);
  const admin = data.bot.role === "admin";
  const path = `/api/bots/${data.bot.id}`;
  if (!data.hosted)
    return (
      <section aria-label="Members">
        <h2>Members</h2>
        <p>On your own computer there is one person, you, and you are the admin of every bot.</p>
      </section>
    );
  return (
    <section aria-label="Members">
      <h2>Members</h2>
      <ul className="members">
        {data.members.map((m) => (
          <li key={m.person}>
            <span>
              {m.name}
              {m.person === data.you ? " (you)" : ""} <span className="muted">{m.role}</span>
            </span>
            {admin && !m.operator && (
              <span className="actions">
                <button
                  type="button"
                  className="secondary"
                  disabled={busy}
                  onClick={() => {
                    void send(() => post(`${path}/members`, { name: m.name, role: m.role === "admin" ? "member" : "admin" }));
                  }}
                >
                  {m.role === "admin" ? "Make member" : "Make admin"}
                </button>
                <button type="button" className="quiet danger" disabled={busy} onClick={() => { void send(() => post(`${path}/members/${m.person}/remove`)); }}>
                  Remove
                </button>
              </span>
            )}
          </li>
        ))}
      </ul>
      {admin && (
        <>
          <p className="muted">
            Removing someone deletes what they signed in for this bot. Their next call fails and their schedules on it
            stop.
          </p>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void send(() => post(`${path}/members`, { name, role })).then((ok) => {
                if (ok) setName("");
              });
            }}
          >
            <div className="inline">
              <label>
                Name of a person on this server
                <input value={name} onChange={(e) => { setName(e.target.value); }} />
              </label>
              <label>
                Role
                <select value={role} onChange={(e) => { setRole(e.target.value === "admin" ? "admin" : "member"); }}>
                  <option value="member">Member</option>
                  <option value="admin">Admin</option>
                </select>
              </label>
              <button type="submit" disabled={busy || !name.trim()}>
                Add
              </button>
            </div>
          </form>
          <button
            type="button"
            className="secondary"
            disabled={busy}
            onClick={() => {
              void send(() => post<{ code: string }>(`${path}/invite`, { role })).then((made) => {
                if (made) setCode(made.code);
              });
            }}
          >
            Invite someone new as {role === "admin" ? "an admin" : "a member"}
          </button>
          {code && (
            <label>
              Invite code. It makes one account, shown only now. Send it to the person.
              <input readOnly className="mono" value={code} onFocus={(e) => { e.target.select(); }} />
            </label>
          )}
        </>
      )}
      <Problem text={error} />
    </section>
  );
}
