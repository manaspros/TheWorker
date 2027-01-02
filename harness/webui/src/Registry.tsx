/* The Skills page: a list in the middle, the sheet of the opened one beside it. Names and texts can
   come from another person, so they are only ever shown as text. A yes is under the text it is for. */

import { useState, type ReactNode, type SyntheticEvent } from "react";
import {
  get,
  post,
  type MeasurePlan,
  type MeasureResult,
  type Registry,
  type Skill,
  type SkillOffer,
  type SkillPlace,
  type SkillPreview,
  type SkillText,
  type SkillUpdate,
} from "./api";
import { Listing, useDesk, type Sheet } from "./Desk";
import { useLoad, useSend } from "./hooks";
import { Problem, sentence } from "./words";

const finding = (f: Skill["findings"][number]) =>
  `${f.severity}: ${f.message} (${f.path}${f.line ? ` line ${f.line}` : ""})`;

const number = (n: number) => n.toLocaleString("en-US");

/** It waits for a yes: nobody has approved these bytes, and nothing else stands in the way. */
const waits = (s: Skill) => !s.approved && (s.status === "draft" || s.status === "candidate");

/** In one or two words. The exact state is in the sheet. */
function state(s: Skill): string {
  if (waits(s)) return "Needs your yes";
  if (s.status === "suspended") return "Paused";
  if (s.status === "revoked") return "Withdrawn";
  if (s.status === "expired") return "Out of date";
  if (!s.active) return "Not in use";
  return s.status === "supported" ? "Proven" : "On";
}

const record = (s: Skill) => (s.passed || s.failed ? `${String(s.passed ?? 0)} passed, ${String(s.failed ?? 0)} failed` : "");

function cameFrom(s: Skill): string {
  if (s.saved) return "A saved script: a run saved it for one of your jobs.";
  const origin = s.origin ?? "";
  if (origin === "local") return "Added from a folder on this computer.";
  if (origin.startsWith("github:")) return `From GitHub: ${origin.slice(7)}`;
  if (origin.startsWith("index:")) return `From the place ${origin.slice(6)}`;
  return origin ? `From ${origin}` : "";
}

type Aside = "publish" | "takeback" | "help";
type Offers = { offers: SkillOffer[]; problems: string[] };
type Updates = { updates: SkillUpdate[]; revoked: string[]; problems: string[] };

export function SkillsPage({ version }: { version: number }) {
  const loaded = useLoad("skills", () => get<{ can_change: boolean; skills: Skill[] }>("/api/skills"), version);
  const change = loaded.data?.can_change === true;
  const registry = useLoad(
    `registry:${String(change)}`,
    () => (change ? get<Registry>("/api/registry") : Promise.resolve(null)),
    version,
  );
  const reload = () => {
    loaded.reload();
    registry.reload();
  };
  const [words, setWords] = useState("");
  const [opened, setOpened] = useState<{ digest: string | null; aside: Aside | null; extra: "add" | "places" | null }>({
    digest: null,
    aside: null,
    extra: null,
  });
  const all = loaded.data?.skills ?? [];
  const asked = words.trim().toLowerCase();
  const skills = all.filter((s) => `${s.name} ${s.description}`.toLowerCase().includes(asked));
  const chosen = all.find((s) => s.digest === opened.digest);
  const places = registry.data?.places ?? [];

  const sheets: Sheet[] = [];
  if (opened.extra === "places" && registry.data)
    sheets.push({ key: "places", title: "Places", body: <Places registry={registry.data} onChanged={reload} /> });
  if (opened.extra === "add")
    sheets.push({ key: "add", title: "Add a skill", body: <Add onAdded={(digest) => { reload(); open(digest); }} onPlace={() => { openExtra("places"); }} /> });
  if (chosen) {
    sheets.push({
      key: `skill:${chosen.digest}`,
      title: chosen.name,
      status: state(chosen),
      body: (
        <One
          key={chosen.digest}
          skill={chosen}
          change={change}
          places={places.filter((p) => p.mine)}
          onAside={(aside) => { openAside(aside); }}
          onChanged={reload}
        />
      ),
    });
    if (opened.aside === "publish")
      sheets.push({
        key: `publish:${chosen.digest}`,
        title: `Publish ${chosen.name}`,
        body: <Publishing key={chosen.digest} skill={chosen} places={places.filter((p) => p.mine)} />,
      });
    if (opened.aside === "takeback")
      sheets.push({
        key: `takeback:${chosen.digest}`,
        title: `Take back ${chosen.name}`,
        body: <TakingBack key={chosen.digest} skill={chosen} places={places.filter((p) => p.mine)} />,
      });
    if (opened.aside === "help" && registry.data)
      sheets.push({
        key: `help:${chosen.digest}`,
        title: `Does ${chosen.name} help?`,
        body: <Helps key={chosen.digest} skill={chosen} registry={registry.data} />,
      });
  }
  const { front, show, desk, beside } = useDesk(sheets, "The skill", undefined, "Back to the list");
  function open(digest: string) {
    setOpened({ digest, aside: null, extra: null });
    show(`skill:${digest}`);
  }
  function openAside(aside: Aside) {
    setOpened((old) => ({ ...old, aside }));
    if (opened.digest) show(`${aside}:${opened.digest}`);
  }
  function openExtra(extra: "add" | "places") {
    setOpened((old) => ({ ...old, extra }));
    show(extra);
  }

  return (
    <Listing title="Skills" note="Written guides an agent follows, each only after your yes." desk={desk} beside={beside}>
      <Problem text={loaded.error} />
      {!loaded.data && !loaded.error && <p className="muted">Loading skills…</p>}
      {loaded.data && !change && (
        <p className="muted">
          Whoever runs this server approves and suspends skills, and adds places, publishes, updates and measures at the command line. You can
          read them here.
        </p>
      )}
      {loaded.data && all.length === 0 && <p className="muted">No skill is installed.</p>}
      {change && (
        <Find
          words={words}
          onWords={setWords}
          empty={all.length === 0}
          places={places}
          github={all.some((s) => s.origin?.startsWith("github:"))}
          onAdd={() => { openExtra("add"); }}
          onPlaces={() => { openExtra("places"); }}
          onOpen={open}
          onChanged={reload}
        />
      )}
      <ul className="items">
        {skills.map((s) => (
          <li key={s.digest}>
            <button
              type="button"
              className="item"
              aria-current={front?.endsWith(s.digest) || undefined}
              onClick={() => { open(s.digest); }}
            >
              <b>
                {waits(s) && <span className="mark" aria-hidden="true" />}
                {s.name} <small className="muted">{s.version}</small>
              </b>
              <span>{state(s)}</span>
              <span className="one-line">{s.description}</span>
              <span>{record(s)}</span>
            </button>
          </li>
        ))}
      </ul>
    </Listing>
  );
}

/** Finding one, here and in the places, and the ways to get more. */
function Find({
  words,
  onWords,
  empty,
  places,
  github,
  onAdd,
  onPlaces,
  onOpen,
  onChanged,
}: {
  words: string;
  onWords: (words: string) => void;
  empty: boolean;
  places: SkillPlace[];
  github: boolean;
  onAdd: () => void;
  onPlaces: () => void;
  onOpen: (digest: string) => void;
  onChanged: () => void;
}) {
  const { send, busy, error } = useSend(onChanged);
  const [offers, setOffers] = useState<Offers | null>(null);
  const [updates, setUpdates] = useState<Updates | null>(null);
  const search = async () => {
    const found = await send(() => get<Offers>(`/api/registry/search?q=${encodeURIComponent(words)}`));
    if (found) setOffers(found);
  };
  const look = async () => {
    const found = await send(() => get<Updates>("/api/registry/updates"));
    if (found) setUpdates(found);
  };
  const get_ = async (path: string, body: unknown) => {
    const made = await send(() => post<{ digest: string }>(path, body));
    if (made) onOpen(made.digest);
  };
  const more = offers?.offers.filter((o) => !o.here) ?? [];
  return (
    <>
      {!empty && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (places.length) void search();
          }}
        >
          <input aria-label="Find a skill" placeholder="Find a skill" value={words} onChange={(e) => { onWords(e.target.value); }} />
        </form>
      )}
      <div className="actions">
        <button type="button" className={empty ? "" : "quiet"} onClick={onAdd}>
          Add a skill
        </button>
        <button type="button" className={empty ? "secondary" : "quiet"} onClick={onPlaces}>
          {places.length ? `Places (${places.length})` : "Add a place"}
        </button>
        {places.length > 0 && (
          <button type="button" className="quiet" disabled={busy} onClick={() => { void search(); }}>
            Search my places
          </button>
        )}
        {(places.length > 0 || github) && (
          <button type="button" className="quiet" disabled={busy} onClick={() => { void look(); }}>
            Look for updates
          </button>
        )}
        {empty && (
          <button type="button" className="secondary" disabled={busy} onClick={() => { void send(() => post("/api/registry/starters")); }}>
            Add the starter skills
          </button>
        )}
      </div>
      <Problem text={error && sentence(error)} />
      {offers && (
        <section aria-label="Offered by your places">
          {offers.problems.map((p) => (
            <p key={p} className="error">
              Not read: {p}
            </p>
          ))}
          {more.length === 0 && <p className="muted">Your places have nothing more that matches.</p>}
          <ul className="records">
            {more.map((o) => (
              <li key={`${o.place_id}/${o.name}/${o.version}`}>
                <b>{o.name}</b> <span className="muted">{o.version_shown}, from {o.place}</span>
                <p>{o.description}</p>
                <button
                  type="button"
                  className="secondary"
                  disabled={busy}
                  aria-label={`Install ${o.name}`}
                  onClick={() => { void get_("/api/registry/install", { place: o.place_id, name: o.name, version: o.version }); }}
                >
                  Install
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
      {updates && (
        <section aria-label="Updates">
          {updates.problems.map((p) => (
            <p key={p} className="error">
              Not read: {p}
            </p>
          ))}
          {updates.revoked.length > 0 && <p className="error">Withdrawn by its publisher just now: {updates.revoked.length}. It is not used any more.</p>}
          {updates.updates.length === 0 && <p className="muted">Nothing newer.</p>}
          {updates.updates.map((u) => (
            <p key={u.digest}>
              {u.name} {u.version} from {u.publisher}.{" "}
              {u.waiting ? (
                <button type="button" className="quiet" onClick={() => { onOpen(u.digest); }}>
                  Read it
                </button>
              ) : (
                <button type="button" className="quiet" disabled={busy} onClick={() => { void get_("/api/registry/update", { name: u.name }); }}>
                  Get it
                </button>
              )}
            </p>
          ))}
        </section>
      )}
    </>
  );
}

function Add({ onAdded, onPlace }: { onAdded: (digest: string) => void; onPlace: () => void }) {
  const [where, setWhere] = useState("");
  const { send, busy, error } = useSend(() => {});
  const add = (event: SyntheticEvent) => {
    event.preventDefault();
    const value = where.trim();
    const body = /^(https?:\/\/|github:)/i.test(value) ? { github: value } : { folder: value };
    void send(() => post<{ digest: string }>("/api/registry/add", body)).then((made) => {
      if (made) onAdded(made.digest);
    });
  };
  return (
    <form onSubmit={add} aria-label="Add a skill">
      <h3 className="big">Add a skill</h3>
      <label>
        Its address on GitHub, or the full path of its folder
        <input className="mono" value={where} onChange={(e) => { setWhere(e.target.value); }} />
      </label>
      <button type="submit" disabled={busy || !where.trim()}>
        Add it
      </button>
      <p className="muted">Nothing in it is run, and nothing uses it until you have read it and said yes.</p>
      <p>
        <button type="button" className="quiet" onClick={onPlace}>
          Or add a place that has skills
        </button>
      </p>
      <Problem text={error && sentence(error)} />
    </form>
  );
}

function Places({ registry, onChanged }: { registry: Registry; onChanged: () => void }) {
  const { send, busy, error } = useSend(onChanged);
  const [location, setLocation] = useState("");
  const [own, setOwn] = useState("");
  const [trust, setTrust] = useState<{ name: string; mark: string } | null>(null);
  const add = async (mark: string | null) => {
    const said = await send(() =>
      post<{ added?: string; trust?: { name: string; mark: string } }>("/api/registry/places", {
        location,
        own: own.trim() || null,
        trust: mark,
      }),
    );
    if (!said) return;
    setTrust(said.trust ?? null);
    if (said.added) {
      setLocation("");
      setOwn("");
    }
  };
  return (
    <article aria-label="Places skills come from">
      <h3 className="big">Places</h3>
      <p className="muted">A folder, git repository or https address with one publisher&apos;s signed skills.</p>
      <ul className="records">
        {registry.places.map((p) => (
          <li key={p.id}>
            <b>{p.publisher}</b> <span className="muted">{p.mine ? "yours, you can publish to it" : ""}</span>
            <p className="muted">{p.location}</p>
            <button type="button" className="quiet danger" aria-label={`Remove ${p.publisher}`} disabled={busy} onClick={() => { void send(() => post("/api/registry/places/remove", { name: p.id })); }}>
              Remove
            </button>
          </li>
        ))}
      </ul>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void add(null);
        }}
      >
        <label>
          A folder, git repository or https address
          <input required value={location} onChange={(e) => { setLocation(e.target.value); setTrust(null); }} />
        </label>
        <label>
          If it is your own: the name you publish as
          <input value={own} onChange={(e) => { setOwn(e.target.value); }} />
        </label>
        <button type="submit" disabled={busy}>
          Add the place
        </button>
      </form>
      {trust && (
        <div role="alert">
          <p>
            {trust.name} is new here. Their key mark is <code>{trust.mark}</code>. Ask them by another way whether it is theirs.
          </p>
          <button type="button" disabled={busy} onClick={() => { void add(trust.mark); }}>
            It is theirs, trust {trust.name}
          </button>
        </div>
      )}
      <label className="choice">
        <input type="checkbox" checked={registry.daily} disabled={busy} onChange={(e) => { void send(() => post("/api/registry/daily", { on: e.target.checked })); }} />
        <span>Look for newer skills once a day. It uses no model and only tells you.</span>
      </label>
      <Problem text={error && sentence(error)} />
    </article>
  );
}

/** What it is, its text, and one main action for its state. The rest is quiet. */
function One({
  skill: s,
  change,
  places,
  onAside,
  onChanged,
}: {
  skill: Skill;
  change: boolean;
  places: SkillPlace[];
  onAside: (aside: Aside) => void;
  onChanged: () => void;
}) {
  const { send, busy, error } = useSend(onChanged);
  const act = (what: string, body: unknown = {}) => {
    void send(() => post(`/api/skills/${s.digest}/${what}`, body));
  };
  const usable = s.status === "draft" || s.status === "candidate" || s.status === "supported";
  const waiting = waits(s) || (usable && !s.active);
  const quiet = (label: string, press: () => void) => (
    <button type="button" className="quiet" disabled={busy} aria-label={`${label} ${s.name}`} onClick={press}>
      {label}
    </button>
  );
  return (
    <article aria-label={s.name}>
      <h3 className="big">
        {s.name} <span className="muted">version {s.version}</span>
      </h3>
      <p>{s.description}</p>
      <p className="muted">
        {cameFrom(s)} {s.approved ? "Approved." : ""} {record(s) ? `${record(s)} tasks here.` : ""}
        {s.expires_at ? ` Used until ${s.expires_at.slice(0, 10)}.` : ""}
      </p>
      {!usable && s.status_reason && <p className="error">{sentence(s.status_reason)}</p>}
      {s.findings.length > 0 ? (
        <details>
          <summary>
            {s.findings.length} {s.findings.length === 1 ? "warning" : "warnings"} from the safety scan
          </summary>
          <ul>
            {s.findings.map((f, i) => (
              <li key={i}>{finding(f)}</li>
            ))}
          </ul>
        </details>
      ) : (
        <p className="muted">The scan flagged nothing. That does not show the skill is safe.</p>
      )}
      {change && (
        <Reading skill={s} open={waiting}>
          {waiting && (
            <button type="button" disabled={busy} aria-label={`Approve ${s.name}`} onClick={() => { act("approve"); }}>
              {s.approved ? "Use this version" : "Approve"}
            </button>
          )}
        </Reading>
      )}
      {change && (
        <>
          {s.status === "suspended" && (
            <div className="actions">
              <button type="button" disabled={busy} aria-label={`Restore ${s.name}`} onClick={() => { act("restore"); }}>
                Restore
              </button>
            </div>
          )}
          <div className="actions">
            {usable && quiet("Suspend", () => { act("suspend"); })}
            {s.active && quiet("Go back a version", () => { act("rollback"); })}
            {s.status !== "revoked" &&
              quiet(s.expires_at ? "Keep for good" : "Stop in 30 days", () => { act("expire", { days: s.expires_at ? null : 30 }); })}
            {places.length > 0 && s.approved && usable && quiet("Publish", () => { onAside("publish"); })}
            {/* Also of a paused or withdrawn one: those are the ones one most wants to take back. */}
            {places.length > 0 && !waits(s) && quiet("Take back", () => { onAside("takeback"); })}
            {s.approved && usable && quiet("Does it help?", () => { onAside("help"); })}
          </div>
        </>
      )}
      <Problem text={error && sentence(error)} />
    </article>
  );
}

/** What a person reads before their yes, which is for this copy alone. */
function Reading({ skill, open, children }: { skill: Skill; open: boolean; children: ReactNode }) {
  const loaded = useLoad(`text:${skill.digest}`, () => get<SkillText>(`/api/skills/${skill.digest}/text`));
  const read = loaded.data;
  if (!read) return loaded.error ? <Problem text={loaded.error} /> : <p className="muted">Loading the text…</p>;
  return (
    <>
      {read.compared_version !== null && (
        <p>
          <strong>
            Compared with {read.compared_version}, which stays in use until you approve this one.
          </strong>
        </p>
      )}
      {read.differences.map((d) => (
        <figure key={d.path}>
          <figcaption className="muted">
            {d.path}, {d.kind}
            {d.cut ? ". Only the beginning is shown" : ""}
          </figcaption>
          <pre tabIndex={0} aria-label={`What differs in ${d.path}`} className="differences">
            {d.lines.map((line, i) => (
              <span key={i} data-line={line.startsWith("+") ? "added" : line.startsWith("-") ? "removed" : undefined}>
                {line}
                {"\n"}
              </span>
            ))}
          </pre>
        </figure>
      ))}
      {read.grants.length > 0 && (
        <>
          <p>Reading it, an agent would run or allow:</p>
          <ul>
            {read.grants.map((g) => (
              <li key={g}>
                <code>{g}</code>
              </li>
            ))}
          </ul>
        </>
      )}
      <details open={open}>
        <summary>{read.files.length === 1 ? "The whole text" : `The whole text, ${read.files.length} files`}</summary>
        {read.files.map((f) => (
          <figure key={f.path}>
            <figcaption className="muted">
              {f.path}, {number(f.size)} bytes{f.script ? ", a script" : ""}
            </figcaption>
            <pre tabIndex={0} aria-label={`Text of ${f.path}`}>
              {f.text}
            </pre>
          </figure>
        ))}
      </details>
      <div className="actions">{children}</div>
    </>
  );
}

function TakingBack({ skill, places }: { skill: Skill; places: SkillPlace[] }) {
  const [place, setPlace] = useState(places[0]?.id ?? "");
  const [reason, setReason] = useState("");
  const [done, setDone] = useState(false);
  const { send, busy, error } = useSend(() => {});
  return (
    <article aria-label={`Taking back ${skill.name}`}>
      <h3 className="big">
        Take back {skill.name} <span className="muted">version {skill.version}</span>
      </h3>
      <p className="muted">
        Whoever reads the place then stops using it. The files stay in the place, and in its history if it is git. A key that was in them is
        out: replace the key.
      </p>
      <label>
        From which place of yours
        <select value={place} onChange={(e) => { setPlace(e.target.value); setDone(false); }}>
          {places.map((p) => (
            <option key={p.id} value={p.id}>
              {p.publisher} · {p.location}
            </option>
          ))}
        </select>
      </label>
      <label>
        Why, for those who use it
        <input value={reason} onChange={(e) => { setReason(e.target.value); }} />
      </label>
      <button
        type="button"
        disabled={busy || !reason.trim()}
        onClick={() => {
          void send(() => post(`/api/skills/${skill.digest}/unpublish`, { place, reason })).then((made) => {
            if (made) setDone(true);
          });
        }}
      >
        Take it back
      </button>
      {done && <p role="status">Taken back. The files are still in the place.</p>}
      <Problem text={error && sentence(error)} />
    </article>
  );
}

/** What, to whom, what will be visible, and then the yes. */
function Publishing({ skill, places }: { skill: Skill; places: SkillPlace[] }) {
  const [place, setPlace] = useState(places[0]?.id ?? "");
  const [said, setSaid] = useState<string | null>(null);
  const preview = useLoad(`publish:${skill.digest}:${place}`, () =>
    get<SkillPreview>(`/api/skills/${skill.digest}/publish?place=${encodeURIComponent(place)}`),
  );
  const { send, busy, error } = useSend(preview.reload);
  const found = preview.data;
  return (
    <article aria-label={`Publishing ${skill.name}`}>
      <h3 className="big">
        Publish {skill.name} <span className="muted">version {skill.version}</span>
      </h3>
      <label>
        To which place of yours
        <select value={place} onChange={(e) => { setPlace(e.target.value); setSaid(null); }}>
          {places.map((p) => (
            <option key={p.id} value={p.id}>
              {p.publisher} · {p.location}
            </option>
          ))}
        </select>
      </label>
      <Problem text={preview.error} />
      {found && (
        <>
          <h4>What others will see</h4>
          <p>
            The publisher name <b>{found.publisher}</b>, the key mark <code>{found.key_mark}</code>, {found.claims.passed_tasks} passed and{" "}
            {found.claims.failed_tasks} failed, and exactly these files:
          </p>
          {Object.entries(found.files).map(([path, text]) => (
            <details key={path}>
              <summary>{path}</summary>
              <pre tabIndex={0}>{text}</pre>
            </details>
          ))}
          {found.leaks.map((l) => (
            <p key={`${l.file}:${l.line}:${l.what}`} className="error">
              {l.file}, line {l.line}: {l.what}. Nothing can be published until it is taken out.
            </p>
          ))}
          <p className="muted">Whoever can read that place can keep it. It cannot be unread.</p>
          <div className="actions">
            <button
              type="button"
              disabled={busy || found.leaks.length > 0}
              onClick={() => {
                void send(() => post(`/api/skills/${skill.digest}/publish`, { place, seen: found.mark })).then((done) => {
                  if (done) setSaid("Published.");
                });
              }}
            >
              Publish
            </button>
          </div>
        </>
      )}
      {said && <p role="status">{said}</p>}
      <Problem text={error && sentence(error)} />
    </article>
  );
}

const START: Record<string, string> = {
  picture: "the folder as it was before its first run",
  commit: "the commit it started from",
  folder: "the folder as it is now",
};

function Helps({ skill, registry }: { skill: Skill; registry: Registry }) {
  const last = useLoad(`help:${skill.digest}`, () => get<{ result: MeasureResult | null }>(`/api/skills/${skill.digest}/measure`));
  const { send, busy, error } = useSend(last.reload);
  const [tasks, setTasks] = useState<string[]>([]);
  const [times, setTimes] = useState(3);
  const [model, setModel] = useState("");
  const [plan, setPlan] = useState<MeasurePlan | null>(null);
  const wanted = { digest: skill.digest, tasks, times, models: model.split(/[\s,]+/).filter(Boolean) };
  const found = last.data?.result;
  return (
    <article aria-label={`Does ${skill.name} help`}>
      <h3 className="big">Does {skill.name} help?</h3>
      <p>Tasks that already passed are done again in copies, with the skill and without it, with the same checks. This starts models.</p>
      {found && (
        <>
          <p className="muted">
            {sentence(found.state)}: {found.done} of {found.planned} runs. {found.why}
          </p>
          {found.all.length > 1 && <p className="muted">The words below are over all {found.all.length} measurements of this copy, added up.</p>}
          {found.models.map((m) => (
            <div key={m.model}>
              <p>
                <b>{m.model}</b>: <span className={m.word === "hurts" ? "tag fail" : m.word === "helps" ? "tag pass" : "tag"}>{m.word}</span>{" "}
                Passed {m.with_skill.proven} of {m.pairs} with it and {m.without.proven} of {m.pairs} without. Tokens {number(m.with_skill.tokens)} and{" "}
                {number(m.without.tokens)}, seconds {m.with_skill.seconds} and {m.without.seconds}. It was read in {m.loaded} runs.
              </p>
              {(m.word === "hurts" || m.left_out) && (
                <button
                  type="button"
                  className="secondary"
                  disabled={busy}
                  onClick={() => {
                    void send(() => post(`/api/skills/${skill.digest}/leave-out`, { model: m.model, back: m.left_out }));
                  }}
                >
                  {m.left_out ? `Offer it to ${m.model} again` : `Do not offer it to ${m.model}`}
                </button>
              )}
            </div>
          ))}
          {found.state === "running" && (
            <button type="button" className="secondary" onClick={last.reload}>
              Look again
            </button>
          )}
        </>
      )}
      {registry.proven.length === 0 ? (
        <p className="muted">There is no proven task to do again yet.</p>
      ) : (
        <>
          <fieldset>
            <legend>Which tasks</legend>
            {registry.proven.map((t) => (
              <label key={t.id} className="choice">
                <input
                  type="checkbox"
                  checked={tasks.includes(t.id)}
                  onChange={(e) => {
                    setTasks(e.target.checked ? [...tasks, t.id] : tasks.filter((x) => x !== t.id));
                    setPlan(null);
                  }}
                />
                <span>{t.title}</span>
              </label>
            ))}
          </fieldset>
          <label>
            Pairs of runs for each task
            <input type="number" min={1} max={20} value={times} onChange={(e) => { setTimes(Number(e.target.value)); setPlan(null); }} />
          </label>
          <label>
            Models, such as claude:sonnet (empty for the usual one)
            <input value={model} onChange={(e) => { setModel(e.target.value); setPlan(null); }} />
          </label>
          <button
            type="button"
            className="secondary"
            disabled={busy || tasks.length === 0}
            onClick={() => {
              void send(() => post<MeasurePlan>("/api/registry/measure/plan", wanted)).then(setPlan);
            }}
          >
            See what it takes
          </button>
        </>
      )}
      {plan && (
        <div>
          <p>
            {plan.runs} runs with {plan.models.join(", ")}, about {number(plan.estimate)} tokens
            {plan.assumed ? " (a guess: no earlier run says)" : " (from earlier runs)"}. It stops at {number(plan.limit)}.
          </p>
          <ul>
            {plan.tasks.map((t) => (
              <li key={t.task}>
                {t.title} <span className="muted">(a copy of {START[t.start] ?? t.start})</span>
              </li>
            ))}
          </ul>
          <p className="muted">A copy is not a wall: a check or an agent that names a full path reaches it.</p>
          <button
            type="button"
            disabled={busy}
            onClick={() => {
              void send(() => post("/api/registry/measure/start", { ...wanted, mark: plan.mark })).then((done) => {
                if (done) setPlan(null);
              });
            }}
          >
            Start the {plan.runs} runs
          </button>
        </div>
      )}
      <Problem text={error} />
    </article>
  );
}
