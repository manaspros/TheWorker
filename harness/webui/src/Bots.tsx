/* Bots: what a team talks to and gives tasks, who is in it, and what it is connected to. */

import { useState, type SyntheticEvent } from "react";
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
  type Preset,
  type Skill,
} from "./api";
import { Modal, NO_NAME } from "./Connect";
import { Listing, useDesk, type Sheet } from "./Desk";
import { go, useLoad, useSend } from "./hooks";

const MODES: [Mode, string, string][] = [
  ["shared", "The bot's account", "An admin signs in once. Everybody who uses this bot acts with that account."],
  [
    "per_person",
    "Each person's own account",
    "Everybody signs in themselves. A call only ever uses the account of the person who asked.",
  ],
];

const POLICIES: [Policy, string][] = [
  ["allow", "Allow"],
  ["ask", "Ask first"],
  ["off", "Off"],
];

const Problem = ({ text }: { text: string | null }) =>
  text ? (
    <p className="error" role="alert">
      {text}
    </p>
  ) : null;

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
  const sheets: Sheet[] = (data?.connections ?? []).map((c) => ({
    key: c.id,
    title: c.name,
    status: accountState(c),
    body: data && <ConnectionCard connection={c} data={data} onChanged={loaded.reload} onSignIn={onSignIn} />,
  }));
  const { front, show, desk, beside } = useDesk(sheets, "The service you opened", sheets[0]?.key, "Back to the list");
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
  const shown = PARTS.find(([key]) => key === part)?.[0] ?? "services";
  return (
    <Listing
      title={
        <>
          {data.bot.name}
          {!data.bot.enabled && <span className="tag">Off</span>}
        </>
      }
      note={admin ? "You are an admin" : "You are a member"}
      desk={shown === "services" ? desk : null}
      beside={shown === "services" && beside}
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
          <h2>{data.bot.name} can use</h2>
          {data.connections.length === 0 && (
            <p className="muted">
              No service yet. {admin ? "Add one below to give this bot tools." : "An admin can add one."}
            </p>
          )}
          <ul className="items">
            {data.connections.map((c) => (
              <li key={c.id}>
                <button type="button" className="item" aria-current={front === c.id || undefined} onClick={() => { show(c.id); }}>
                  <b>{c.name}</b>
                  <span>{accountState(c)}</span>
                  <span>{c.auth === "none" ? "No sign-in" : c.mode === "shared" ? "The bot's account" : "Each person's own account"}</span>
                  <span>
                    {c.tools.length} {c.tools.length === 1 ? "tool" : "tools"}
                  </span>
                </button>
              </li>
            ))}
          </ul>
          {admin && <AddConnection botId={id} presets={data.presets} onChanged={loaded.reload} />}
          <p>
            <a href="#/signins">Record of calls and sign-ins</a>
          </p>
        </section>
      )}
      {shown === "skills" && <BotSkills version={version} />}
      {shown === "how" &&
        (admin ? (
          <About key={data.bot.id} bot={data.bot} onChanged={loaded.reload} />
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

const PARTS = [
  ["services", "Services"],
  ["skills", "Skills"],
  ["how", "How it works"],
  ["people", "People"],
] as const;

/** Skills are approved for the whole installation, so every bot here has the same ones. */
function BotSkills({ version }: { version: number }) {
  const loaded = useLoad("bot-skills", () => get<{ skills: Skill[] }>("/api/skills"), version);
  const used = loaded.data?.skills.filter((s) => s.approved && s.active) ?? [];
  return (
    <section aria-label="Skills">
      <p>A skill is a written guide that the bot follows for one kind of work.</p>
      <Problem text={loaded.error} />
      {!loaded.data && !loaded.error && <p className="muted">Loading the skills…</p>}
      {loaded.data && used.length === 0 && <p className="muted">No skill is in use yet.</p>}
      <ul className="records">
        {used.map((s) => (
          <li key={s.digest}>
            <h2>{s.name}</h2>
            <p className="muted">{s.description}</p>
          </li>
        ))}
      </ul>
      {used.length > 0 && <p className="muted">These are used by every bot here.</p>}
      <p>
        <a href="#/skills">Look at all skills and approve them</a>
      </p>
    </section>
  );
}

const accountState = (c: Connection) =>
  !c.enabled ? "Off" : c.auth === "none" ? "On" : c.signed_in ? "Signed in" : "Not signed in";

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
  onClose,
  onChanged,
  onSignIn,
}: {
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
      if (ending.kind === "remove") return post(`/api/connections/${connection.id}/remove`);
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
  onChanged,
  onSignIn,
}: {
  connection: Connection;
  data: BotDetail;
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
        {connection.name} <span className="muted">at {new URL(connection.url).host}</span>
        {!connection.enabled && <span className="tag">Off</span>}
      </h3>
      {connection.warnings.map((w) => (
        <p key={w} className="error">
          {w}
        </p>
      ))}
      {connection.auth === "none" ? (
        <p className="muted">This server asks for no sign-in.</p>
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
            {connection.signed_in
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
            {connection.signed_in ? "Sign in again" : "Sign in"}
          </button>
        )}
        {admin && (
          <>
            <button type="button" className="secondary" disabled={busy} onClick={read}>
              Read the tools again
            </button>
            <button type="button" className="secondary" disabled={busy} onClick={() => { void send(() => post(`${path}/turn`, { on: !connection.enabled })); }}>
              {connection.enabled ? "Turn off" : "Turn on"}
            </button>
            <button type="button" className="secondary" aria-expanded={editing} onClick={() => { setEditing(!editing); }}>
              Change address or scopes
            </button>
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
      <Tools connection={connection} admin={admin} onChanged={onChanged} />
      {ending && (
        <ConfirmEnding
          connection={connection}
          ending={ending}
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
        MCP server address
        <input type="url" className="mono" value={url} required onChange={(e) => { setUrl(e.target.value); setFound(null); }} />
      </label>
      {connection.auth === "oauth" && (
        <label>
          Scopes to ask for, separated by spaces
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
        No tools known yet. {admin ? "Sign in, then read the tools." : "An admin reads them after signing in."}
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

const BY_ADDRESS = "address";

function AddConnection({ botId, presets, onChanged }: { botId: string; presets: Preset[]; onChanged: () => void }) {
  const [preset, setPreset] = useState(BY_ADDRESS);
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [mode, setMode] = useState<Mode>("shared");
  const [scopes, setScopes] = useState("");
  const [clientId, setClientId] = useState("");
  const [secret, setSecret] = useState("");
  const [found, setFound] = useState<Found | null>(null);
  const { send, busy, error } = useSend(onChanged);
  const chosen = presets.find((p) => p.name === preset);
  const choose = (value: string) => {
    const next = presets.find((p) => p.name === value);
    setPreset(value);
    setName(next?.name ?? "");
    setUrl(next?.url ?? "");
    setScopes(next?.scopes.join(" ") ?? "");
    setFound(null);
  };
  const look = (event: SyntheticEvent) => {
    event.preventDefault();
    setFound(null);
    void send(() => post<Found>(`/api/bots/${botId}/look`, { url })).then((answer) => {
      if (!answer) return;
      setFound(answer);
      if (!scopes) setScopes(answer.scopes.join(" "));
      if (answer.auth === "none") setMode("shared");
    });
  };
  const add = () => {
    if (!found) return;
    const body = {
      name,
      url: found.url,
      auth: found.auth,
      mode,
      scopes: found.auth === "none" ? [] : scopes.split(/\s+/).filter(Boolean),
      issuer: found.issuer,
      ...(clientId ? { client_id: clientId, client_secret: secret } : {}),
    };
    void send(() => post(`/api/bots/${botId}/connections`, body)).then((made) => {
      if (made) {
        choose(BY_ADDRESS);
        setClientId("");
        setSecret("");
      }
    });
  };
  return (
    <form className="task-form" onSubmit={look} aria-label="Add a connection">
      <h3>Add a connection</h3>
      <label>
        Service
        <select value={preset} onChange={(e) => { choose(e.target.value); }}>
          <option value={BY_ADDRESS}>Another server, by its address</option>
          {presets.map((p) => (
            <option key={p.name} value={p.name}>
              {p.title}
              {p.tried ? "" : " (not tried with a real account)"}
            </option>
          ))}
        </select>
      </label>
      {chosen && (
        <p className="muted">
          What you need: {chosen.needs} {chosen.note}
        </p>
      )}
      <label>
        Short name, used in the names of its tools
        <input value={name} required pattern="[a-z0-9]([a-z0-9\-]{0,28}[a-z0-9])?" title="Small letters, digits and dashes" onChange={(e) => { setName(e.target.value); }} />
      </label>
      <label>
        MCP server address
        <input type="url" className="mono" value={url} required onChange={(e) => { setUrl(e.target.value); setFound(null); }} />
      </label>
      <button type="submit" className={found ? "secondary" : ""} disabled={busy || !url.trim()}>
        Check the address
      </button>
      <Problem text={error} />
      {found && (
        <div className="found" role="status">
          {found.auth === "oauth" && (
            <p>
              People will sign in at <strong>{found.issuer}</strong>. Go on only if that is the service you mean.
            </p>
          )}
          {found.auth === "key" && <p>This server takes a key. It is typed where the sign-in is asked for.</p>}
          {found.auth === "none" && <p>This server asks for no sign-in: anybody who knows the address may call it.</p>}
          {found.auth === "oauth" && !found.self_register && (
            <>
              <p>
                This service needs an app that you register there first, with the return address{" "}
                <code>{found.redirect_uri}</code>.
              </p>
              <label>
                Client id of the app
                <input value={clientId} onChange={(e) => { setClientId(e.target.value); }} />
              </label>
              <label>
                Client secret of the app
                <input type="password" autoComplete="off" value={secret} onChange={(e) => { setSecret(e.target.value); }} />
              </label>
            </>
          )}
          {found.auth === "oauth" && (
            <label>
              Scopes to ask for, separated by spaces
              <input className="mono" value={scopes} onChange={(e) => { setScopes(e.target.value); }} />
            </label>
          )}
          {found.auth !== "none" && (
            <fieldset className="modes">
              <legend>Whose account it uses</legend>
              {MODES.map(([value, label, meaning]) => (
                <label key={value} className="choice">
                  <input type="radio" name="new-mode" checked={mode === value} onChange={() => { setMode(value); }} />
                  <span>
                    <strong>{label}</strong>
                    <span className="muted">{meaning}</span>
                  </span>
                </label>
              ))}
            </fieldset>
          )}
          <button
            type="button"
            disabled={busy || !name.trim() || (found.auth === "oauth" && !found.self_register && !clientId)}
            onClick={add}
          >
            Add the connection
          </button>
        </div>
      )}
    </form>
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
