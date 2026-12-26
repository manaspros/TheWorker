/* One box to add a service: a name, or whatever a person was given. The server reads it and says
   what it found. Nothing is added before the person says so, and the mark of what was shown goes
   back with it. */

import { useEffect, useState, type SyntheticEvent } from "react";
import {
  get,
  post,
  type Added,
  type Candidate,
  type Connection,
  type Found,
  type Mode,
  type Other,
  type Preset,
  type Reading,
  type Search,
} from "./api";
import { useLoad, useSend } from "./hooks";
import { MODES, Problem, sentence } from "./words";

/** What the server says about these on a hosted server. */
const NOT_ON_A_SERVER = [
  "Programs are not possible on a server. They run only on a person's own computer.",
  "A server does not read the settings of other programs. Do this on your own computer.",
];

interface Ways {
  botId: string;
  connections: Connection[];
  onAdded: (made: { connection_id: string; next: Added["next"] | null; card: string | null }) => void;
}

/** Where a candidate came from, to be named again when it is added. */
interface From {
  source: "text" | "registry" | "settings";
  what: string;
}

export function AddService({ botId, connections, hosted, presets, onAdded }: Ways & { hosted: boolean; presets: Preset[] }) {
  const [text, setText] = useState("");
  const [read, setRead] = useState<(Reading & { what: string }) | null>(null);
  const [preset, setPreset] = useState<Preset | null>(null);
  const [others, setOthers] = useState<Other[] | null>(null);
  const { send, busy, error } = useSend(() => {});
  const added: Ways["onAdded"] = (made) => {
    setText("");
    setRead(null);
    setPreset(null);
    setOthers(null);
    onAdded(made);
  };
  const ways = { botId, connections, onAdded: added };
  const find = (event?: SyntheticEvent) => {
    event?.preventDefault();
    setPreset(null);
    setOthers(null);
    void send(() => post<Reading>("/api/services/read", { text })).then((found) => {
      setRead(found && { ...found, what: text });
    });
  };
  const bringIn = () => {
    setRead(null);
    setPreset(null);
    void send(() => get<Other[]>("/api/services/others")).then(setOthers);
  };
  return (
    <div className="add-service">
      <form onSubmit={find} aria-label="Add a service">
        <label>
          Add a service: type its name, or paste what you were given
          <textarea
            rows={2}
            className="mono"
            spellCheck={false}
            value={text}
            onChange={(e) => { setText(e.target.value); }}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                if (text.trim()) find();
              }
            }}
          />
        </label>
        <div className="actions">
          <button type="submit" disabled={busy || !text.trim()}>
            Look
          </button>
          {!hosted && (
            <button type="button" className="quiet" disabled={busy} onClick={bringIn}>
              Bring in from Claude Code and other programs
            </button>
          )}
        </div>
      </form>
      {hosted && NOT_ON_A_SERVER.map((line) => <p key={line} className="muted">{line}</p>)}
      {presets.length > 0 && (
        <details>
          <summary>Well-known services</summary>
          <p className="presets">
            {presets.map((p) => (
              <button key={p.name} type="button" className="quiet" aria-pressed={preset?.name === p.name} onClick={() => { setRead(null); setOthers(null); setPreset(p); }}>
                {p.title}
                {p.tried ? "" : " (not tried with a real account)"}
              </button>
            ))}
          </p>
        </details>
      )}
      <Problem text={error} />
      {preset && (
        <section className="found" aria-label={preset.title}>
          <h3>{preset.title}</h3>
          <p className="muted">
            What you need: {preset.needs} {preset.note}
          </p>
          <SignInWay key={preset.name} ways={ways} name={preset.name} url={preset.url} scopes={preset.scopes} />
        </section>
      )}
      {read && (
        <div role="region" aria-label="What was found">
          {read.unread.map((line) => (
            <p key={line} className="error">
              {sentence(line)}
            </p>
          ))}
          {read.candidates.map((c) => (
            <Choice key={c.mark} ways={ways} candidate={c} from={{ source: "text", what: read.what }} />
          ))}
          {read.search !== null && <Hits key={read.search} words={read.search} ways={ways} />}
        </div>
      )}
      {others && <Others others={others} ways={ways} />}
    </div>
  );
}

function Others({ others, ways }: { others: Other[]; ways: Ways }) {
  const found = others.filter((o) => o.found);
  const missing = others.filter((o) => !o.found);
  return (
    <div role="region" aria-label="From other programs">
      <p className="muted">They keep their own. Nothing there is changed, and nothing in them is started.</p>
      {found.map((o) => (
        <section key={o.id} aria-label={`From ${o.name}`}>
          <h3>From {o.name}</h3>
          {o.unread.map((line) => (
            <p key={line} className="error">
              {sentence(line)}
            </p>
          ))}
          {o.candidates.length === 0 && o.unread.length === 0 && <p className="muted">No service is set up there.</p>}
          {o.candidates.map((c) => (
            <Choice key={c.mark} ways={ways} candidate={c} from={{ source: "settings", what: o.id }} />
          ))}
        </section>
      ))}
      {found.length === 0 && <p>No settings of another program were found on this computer.</p>}
      {missing.length > 0 && <p className="muted">Not on this computer: {missing.map((o) => o.name).join(", ")}.</p>}
    </div>
  );
}

/** The official list of services, from the copy on this server, which may still be coming. */
function Hits({ words, ways }: { words: string; ways: Ways }) {
  const [round, setRound] = useState(0);
  const loaded = useLoad(`search:${words}`, () => get<Search>(`/api/services/search?q=${encodeURIComponent(words.slice(0, 200))}`), round);
  const [kept, setKept] = useState<Search | null>(null);
  if (loaded.data && loaded.data !== kept) setKept(loaded.data);
  const found = loaded.data ?? kept;
  // The reason a fetch failed is said once by the server, so it is kept here.
  const [problem, setProblem] = useState<string | null>(null);
  if (found?.problem && found.problem !== problem) setProblem(found.problem);
  const loading = found?.loading === true;
  useEffect(() => {
    if (!loading) return;
    const timer = window.setTimeout(() => { setRound((n) => n + 1); }, 3000);
    return () => {
      window.clearTimeout(timer);
    };
  }, [loading, found]);
  return (
    <section aria-label="In the list of services">
      <h3>In the public list of services</h3>
      <p className="muted">
        The list is searched on this computer: what you type stays here. Anybody can put a service in it.
      </p>
      <Problem text={loaded.error} />
      <Problem text={problem} />
      <p role="status" className="muted">
        {!found && !loaded.error && "Looking…"}
        {loading && "The list is still being fetched. The first time this takes some minutes, and results appear as they come."}
      </p>
      {found && !loading && found.hits.length === 0 && (
        <p>Nothing in the list is called that. If you were given an address or a command, paste it above.</p>
      )}
      <ul className="records">
        {found?.hits.slice(0, 8).map((hit) => (
          <li key={hit.id}>
            <h4>{hit.title || hit.id}</h4>
            <p>{hit.description}</p>
            <p className="muted">
              Listed as <code>{hit.id}</code>
              {hit.website && (
                <>
                  , website <code>{hit.website}</code>
                </>
              )}
            </p>
            {hit.candidates.map((c) => (
              <Choice key={c.mark} ways={ways} candidate={c} from={{ source: "registry", what: hit.id }} under={hit.title || hit.id} />
            ))}
          </li>
        ))}
      </ul>
      {(found?.hits.length ?? 0) > 8 && <p className="muted">There are more. Type more of the name.</p>}
    </section>
  );
}

const hostOf = (url: string) => /^[a-z]+:\/\/([^/?#]+)/i.exec(url)?.[1] ?? url;

/** One thing that can be added. */
function Choice({ ways, candidate: c, from, under }: { ways: Ways; candidate: Candidate; from: From; under?: string }) {
  const [name, setName] = useState(c.name);
  const [keep, setKeep] = useState<Set<string>>(new Set());
  const [fill, setFill] = useState<Record<string, string>>({});
  const [mode, setMode] = useState<Mode>("shared");
  const [refused, setRefused] = useState(false);
  const { send, busy, error } = useSend(() => {});
  const program = c.kind === "program";
  const here = ways.connections.some((x) => x.name === name || (c.url !== null && x.url === c.url));
  const title = c.title || c.name;
  const add = (asWritten: boolean) => {
    void send(() =>
      post<Added>(`/api/bots/${ways.botId}/services`, {
        ...from,
        mark: c.mark,
        name,
        keep: [...keep],
        fill,
        mode,
        as_written: asWritten,
      }),
    ).then((made) => {
      if (made) ways.onAdded(made);
      else if (program) setRefused(true);
    });
  };
  const nameField = (
    <label>
      Name in this bot's list
      <input value={name} required maxLength={30} pattern="[a-z0-9]([a-z0-9\-]{0,28}[a-z0-9])?" title="Small letters, digits and dashes" onChange={(e) => { setName(e.target.value); }} />
    </label>
  );
  return (
    <section className="found" aria-label={`${title}: ${program ? "a program" : "a service"}`}>
      {title !== under && <h4>{title}</h4>}
      {program ? (
        <>
          <p>A program that would run on this computer, started by the bot.</p>
          <pre tabIndex={0} aria-label={`Command of ${title}`}>
            {c.line}
          </pre>
        </>
      ) : (
        <p>
          A service on the internet at <strong>{c.url ? hostOf(c.url) : ""}</strong>
          <span className="muted address">{c.url}</span>
        </p>
      )}
      {c.proved && <p>{sentence(c.proved)}</p>}
      {c.notes.map((note) => (
        <p key={note} className="muted">
          {sentence(note)}
        </p>
      ))}
      {here && <p className="muted">This bot already has one with this name or address.</p>}
      {c.problem ? (
        <p className="error">{sentence(c.problem)}</p>
      ) : !program && c.key_in === null && c.url ? (
        <SignInWay ways={ways} name={c.name} url={c.url} scopes={[]} />
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            add(false);
          }}
        >
          {nameField}
          {c.asks.map((ask) => (
            <label key={ask}>
              Fill in {ask}
              <input value={fill[ask] ?? ""} required onChange={(e) => { setFill({ ...fill, [ask]: e.target.value }); }} />
            </label>
          ))}
          {c.variables.map((v) => (
            <div key={v.name}>
              {v.given ? (
                <label className="choice">
                  <input
                    type="checkbox"
                    checked={keep.has(v.name)}
                    onChange={(e) => {
                      const next = new Set(keep);
                      if (e.target.checked) next.add(v.name);
                      else next.delete(v.name);
                      setKeep(next);
                    }}
                  />
                  <span>
                    <strong>Keep the value of {v.name} that came with this</strong>
                    <span className="muted">It is locked away and not shown again. Not ticked: you type it later.</span>
                  </span>
                </label>
              ) : (
                <p className="muted">
                  It needs a value for <code>{v.name}</code>. You type it after adding. {v.about}
                </p>
              )}
            </div>
          ))}
          {!program && <Whose name={`whose-${c.mark}`} mode={mode} onChange={setMode} />}
          <button type="submit" disabled={busy}>
            {program ? "Add it and read the exact command" : "Add it"}
          </button>
          {busy && program && (
            <p role="status" className="muted">
              Getting it ready. A package can take a moment. Nothing of it is fetched or run before your yes.
            </p>
          )}
        </form>
      )}
      <Problem text={error && sentence(error)} />
      {refused && (
        <>
          <p className="muted">You can also add the command as it is written, without fixing a version first.</p>
          <button type="button" className="secondary" disabled={busy} onClick={() => { add(true); }}>
            Add it as written
          </button>
        </>
      )}
    </section>
  );
}

function Whose({ name, mode, onChange }: { name: string; mode: Mode; onChange: (mode: Mode) => void }) {
  return (
    <fieldset className="modes">
      <legend>Whose account it uses</legend>
      {MODES.map(([value, label, meaning]) => (
        <label key={value} className="choice">
          <input type="radio" name={name} checked={mode === value} onChange={() => { onChange(value); }} />
          <span>
            <strong>{label}</strong>
            <span className="muted">{meaning}</span>
          </span>
        </label>
      ))}
    </fieldset>
  );
}

/** A service that came without a key: it is asked how people sign in, and then added. */
function SignInWay({ ways, name: proposed, url, scopes: wanted }: { ways: Ways; name: string; url: string; scopes: string[] }) {
  const [name, setName] = useState(proposed);
  const [mode, setMode] = useState<Mode>("shared");
  const [scopes, setScopes] = useState(wanted.join(" "));
  const [clientId, setClientId] = useState("");
  const [secret, setSecret] = useState("");
  const [found, setFound] = useState<Found | null>(null);
  const { send, busy, error } = useSend(() => {});
  const look = () => {
    void send(() => post<Found>(`/api/bots/${ways.botId}/look`, { url })).then((answer) => {
      if (!answer) return;
      setFound(answer);
      if (!scopes) setScopes(answer.scopes.join(" "));
      if (answer.auth === "none") setMode("shared");
    });
  };
  const add = (event: SyntheticEvent) => {
    event.preventDefault();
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
    void send(() => post<{ id: string }>(`/api/bots/${ways.botId}/connections`, body)).then((made) => {
      if (made) ways.onAdded({ connection_id: made.id, next: null, card: null });
    });
  };
  if (!found)
    return (
      <>
        <button type="button" className="secondary" disabled={busy} onClick={look}>
          See how people sign in
        </button>
        <Problem text={error && sentence(error)} />
      </>
    );
  const app = found.auth === "oauth" && !found.self_register;
  return (
    <form onSubmit={add}>
      <div role="status">
        {found.auth === "oauth" && (
          <p>
            People will sign in at <strong>{found.issuer}</strong>. Go on only if that is the service you mean.
          </p>
        )}
        {found.auth === "key" && <p>This service takes a key. You are asked for it when a sign-in is needed.</p>}
        {found.auth === "none" && <p>This service asks for no sign-in: anybody who knows the address may use it.</p>}
      </div>
      <label>
        Name in this bot's list
        <input value={name} required maxLength={30} pattern="[a-z0-9]([a-z0-9\-]{0,28}[a-z0-9])?" title="Small letters, digits and dashes" onChange={(e) => { setName(e.target.value); }} />
      </label>
      {app && (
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
          Permissions to ask for, separated by spaces
          <input className="mono" value={scopes} onChange={(e) => { setScopes(e.target.value); }} />
        </label>
      )}
      {found.auth !== "none" && <Whose name={`whose-${url}`} mode={mode} onChange={setMode} />}
      <Problem text={error && sentence(error)} />
      <button type="submit" disabled={busy || !name.trim() || (app && !clientId)}>
        Add it
      </button>
    </form>
  );
}
