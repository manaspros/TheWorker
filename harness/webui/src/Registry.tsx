/* The Skills page: what is installed, what the places offer, and whether a skill helps.
   Names and texts can come from another person, so they are only ever shown as text. */

import { useState } from "react";
import {
  get,
  post,
  type MeasurePlan,
  type MeasureResult,
  type Registry,
  type Skill,
  type SkillOffer,
  type SkillPreview,
  type SkillText,
  type SkillUpdate,
} from "./api";
import { Problem, sentence } from "./words";
import { useLoad, useSend } from "./hooks";
import { State } from "./Pages";

/** The exact state is under "Which copy this is". */
const SKILL_STATE: Record<string, string> = {
  draft: "New",
  candidate: "Not proven yet",
  supported: "Proven",
  suspended: "Paused",
  revoked: "Withdrawn",
  expired: "Out of date",
};

const finding = (f: Skill["findings"][number]) =>
  `${f.severity}: ${f.message} (${f.path}${f.line ? ` line ${f.line}` : ""})`;

const number = (n: number) => n.toLocaleString("en-US");

export function SkillsPage({ version }: { version: number }) {
  const loaded = useLoad("skills", () => get<{ can_change: boolean; skills: Skill[] }>("/api/skills"), version);
  const change = loaded.data?.can_change === true;
  const [words, setWords] = useState("");
  const asked = words.trim().toLowerCase();
  const skills = loaded.data?.skills.filter((s) => `${s.name} ${s.description}`.toLowerCase().includes(asked));
  return (
    <div className="page">
      <h1>Skills</h1>
      <p>A skill is a written guide an agent follows. It is used only after you approve it, and any change to it needs your approval again.</p>
      <State loaded={loaded} what="skills" />
      {loaded.data && !change && (
        <p className="muted">
          Whoever runs this server approves and suspends skills, and adds places, publishes, updates and measures at the command line. You can
          read them here.
        </p>
      )}
      {loaded.data?.skills.length === 0 && (
        <p className="muted">
          No skill is installed. Add one with <code>worker skills add FOLDER</code>.
        </p>
      )}
      {change ? (
        <Places version={version} words={words} onWords={setWords} skills={skills ?? []} onChanged={loaded.reload} />
      ) : (
        <List skills={skills ?? []} change={false} registry={null} onChanged={loaded.reload} />
      )}
    </div>
  );
}

/** Everything that only the person at this computer can do. */
function Places({
  version,
  words,
  onWords,
  skills,
  onChanged,
}: {
  version: number;
  words: string;
  onWords: (words: string) => void;
  skills: Skill[];
  onChanged: () => void;
}) {
  const registry = useLoad("registry", () => get<Registry>("/api/registry"), version);
  const reload = () => {
    registry.reload();
    onChanged();
  };
  const { send, busy, error } = useSend(reload);
  const [offers, setOffers] = useState<{ offers: SkillOffer[]; problems: string[] } | null>(null);
  const [updates, setUpdates] = useState<{ updates: SkillUpdate[]; revoked: string[]; problems: string[] } | null>(null);
  const search = async () => {
    const found = await send(() => get<{ offers: SkillOffer[]; problems: string[] }>(`/api/registry/search?q=${encodeURIComponent(words)}`));
    if (found) setOffers(found);
  };
  const look = async () => {
    const found = await send(() => get<{ updates: SkillUpdate[]; revoked: string[]; problems: string[] }>("/api/registry/updates"));
    if (found) setUpdates(found);
  };
  return (
    <>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void search();
        }}
      >
        <label>
          Find a skill, here and in your places
          <input value={words} onChange={(e) => { onWords(e.target.value); }} />
        </label>
        <div className="actions">
          <button type="submit" className="secondary" disabled={busy}>
            Search my places
          </button>
          <button type="button" className="secondary" disabled={busy} onClick={() => { void look(); }}>
            Look for updates
          </button>
        </div>
      </form>
      <Problem text={error} />
      {offers && (
        <section aria-label="Offered by your places">
          {offers.problems.map((p) => (
            <p key={p} className="error">
              Not read: {p}
            </p>
          ))}
          {offers.offers.filter((o) => !o.here).length === 0 && <p className="muted">Your places have nothing more that matches.</p>}
          <ul className="records">
            {offers.offers
              .filter((o) => !o.here)
              .map((o) => (
                <li key={`${o.place}/${o.name}/${o.version}`}>
                  <h2>
                    {o.name} <span className="muted">{o.version_shown}, from {o.place}</span>
                  </h2>
                  <p>{o.description}</p>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => {
                      void send(() => post("/api/registry/install", { place: o.place, name: o.name, version: o.version })).then(search);
                    }}
                  >
                    Install {o.name}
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
                "It waits below: read it, then approve it."
              ) : (
                <button type="button" disabled={busy} onClick={() => { void send(() => post("/api/registry/update", { name: u.name })).then(look); }}>
                  Get {u.name} {u.version}
                </button>
              )}
            </p>
          ))}
        </section>
      )}
      <List skills={skills} change registry={registry.data} onChanged={reload} />
      <State loaded={registry} what="places" />
      {registry.data && <Settings registry={registry.data} onChanged={reload} />}
    </>
  );
}

function Settings({ registry, onChanged }: { registry: Registry; onChanged: () => void }) {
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
    <details>
      <summary>
        Places skills come from ({registry.places.length})
      </summary>
      <ul className="records">
        {registry.places.map((p) => (
          <li key={p.location}>
            <b>{p.publisher}</b> <span className="muted">{p.mine ? "yours, you can publish to it" : ""}</span>
            <p className="muted">{p.location}</p>
            <button type="button" className="secondary" disabled={busy} onClick={() => { void send(() => post("/api/registry/places/remove", { name: p.location })); }}>
              Remove {p.publisher}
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
      <Problem text={error} />
    </details>
  );
}

function List({ skills, change, registry, onChanged }: { skills: Skill[]; change: boolean; registry: Registry | null; onChanged: () => void }) {
  return (
    <ul className="records">
      {skills.map((s) => (
        <One key={s.digest} skill={s} change={change} registry={registry} onChanged={onChanged} />
      ))}
    </ul>
  );
}

function One({ skill: s, change, registry, onChanged }: { skill: Skill; change: boolean; registry: Registry | null; onChanged: () => void }) {
  const { send, busy, error } = useSend(onChanged);
  const [open, setOpen] = useState<"read" | "publish" | "help" | null>(null);
  const act = (what: string, body: unknown = {}) => {
    void send(() => post(`/api/skills/${s.digest}/${what}`, body));
  };
  // What came from somebody else is approved only from where its text is shown.
  const fromOthers = /^(index|github):/.test(s.origin ?? "");
  const mine = registry?.places.filter((p) => p.mine) ?? [];
  const toggle = (what: "read" | "publish" | "help") => (
    <button type="button" className="secondary" aria-expanded={open === what} onClick={() => { setOpen(open === what ? null : what); }}>
      {what === "read" ? "Read" : what === "publish" ? "Publish" : "Does it help?"} {what === "help" ? "" : s.name}
    </button>
  );
  const approve = (
    <button type="button" disabled={busy} onClick={() => { act("approve"); }}>
      Approve {s.name}
    </button>
  );
  const waits = !s.approved || !s.active;
  return (
    <li>
      <h2>
        {s.name} <span className="muted">{s.version}</span>{" "}
        <span className={s.status === "supported" ? "tag pass" : s.status === "suspended" || s.status === "revoked" ? "tag fail" : "tag"}>
          {SKILL_STATE[s.status] ?? s.status}
        </span>
        {s.saved && <span className="tag">A saved script</span>}
      </h2>
      <p>{s.description}</p>
      <p className="muted">
        {s.passed !== null && s.failed !== null ? `${s.passed} tasks passed, ${s.failed} failed with it. ` : ""}
        {s.approved ? "Approved." : "Not approved."} {s.active ? "In use." : ""} {s.status_reason ?? ""}
        {s.expires_at ? ` Used until ${s.expires_at.slice(0, 10)}.` : ""}
      </p>
      <details>
        <summary>Which copy this is</summary>
        <p className="muted">
          State: {s.status}. <code>{s.digest.slice(0, 19)}</code>
          {s.origin ? ` from ${s.origin}` : ""}
        </p>
      </details>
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
      <Problem text={error} />
      {change && (
        <div className="actions">
          {toggle("read")}
          {waits && !fromOthers && approve}
          {s.status !== "suspended" && s.status !== "revoked" && (
            <button type="button" className="secondary" disabled={busy} onClick={() => { act("suspend"); }}>
              Suspend {s.name}
            </button>
          )}
          {s.status === "suspended" && (
            <button type="button" disabled={busy} onClick={() => { act("restore"); }}>
              Restore {s.name}
            </button>
          )}
          {s.status !== "revoked" && (
            <button type="button" className="secondary" disabled={busy} onClick={() => { act("expire", { days: s.expires_at ? null : 30 }); }}>
              {s.expires_at ? `Keep ${s.name} for good` : `Stop using ${s.name} in 30 days`}
            </button>
          )}
          {s.active && (
            <button type="button" className="secondary" disabled={busy} onClick={() => { act("rollback"); }}>
              Go back a version of {s.name}
            </button>
          )}
          {mine.length > 0 && toggle("publish")}
          {toggle("help")}
        </div>
      )}
      {open === "read" && <Reading skill={s}>{waits && fromOthers && approve}</Reading>}
      {open === "publish" && <Publishing skill={s} places={mine.map((p) => p.publisher)} />}
      {open === "help" && registry && <Helps skill={s} registry={registry} />}
    </li>
  );
}

/** What a person reads before their yes, which is for this copy alone. */
function Reading({ skill, children }: { skill: Skill; children: React.ReactNode }) {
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
      {read.findings.map((f, i) => (
        <p key={i}>
          {sentence(f.message)}{" "}
          <span className="muted">
            {f.path}, line {f.line}
          </span>
        </p>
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
      <div className="actions">{children}</div>
    </>
  );
}

function Publishing({ skill, places }: { skill: Skill; places: string[] }) {
  const [place, setPlace] = useState(places[0] ?? "");
  const [reason, setReason] = useState("");
  const [said, setSaid] = useState<string | null>(null);
  const preview = useLoad(`publish:${skill.digest}:${place}`, () =>
    get<SkillPreview>(`/api/skills/${skill.digest}/publish?place=${encodeURIComponent(place)}`),
  );
  const { send, busy, error } = useSend(preview.reload);
  const found = preview.data;
  return (
    <section aria-label={`Publishing ${skill.name}`}>
      <label>
        To which place of yours
        <select value={place} onChange={(e) => { setPlace(e.target.value); setSaid(null); }}>
          {places.map((p) => (
            <option key={p}>{p}</option>
          ))}
        </select>
      </label>
      <Problem text={preview.error} />
      {found && (
        <>
          <p>
            Whoever can read <code>{found.location}</code> will see the publisher name <b>{found.publisher}</b>, the key mark{" "}
            <code>{found.key_mark}</code>, the counts {found.claims.passed_tasks} passed and {found.claims.failed_tasks} failed, and exactly these
            files. It cannot be unread.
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
              Publish these files
            </button>
          </div>
        </>
      )}
      <label>
        To take it back, say why. Whoever reads the place then stops using it.
        <input value={reason} onChange={(e) => { setReason(e.target.value); }} />
      </label>
      <button
        type="button"
        className="secondary"
        disabled={busy || !reason.trim()}
        onClick={() => {
          void send(() => post(`/api/skills/${skill.digest}/unpublish`, { place, reason })).then((done) => {
            if (done) setSaid("Taken back.");
          });
        }}
      >
        Take {skill.name} back
      </button>
      {said && <p role="status">{said}</p>}
      <Problem text={error} />
    </section>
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
    <section aria-label={`Does ${skill.name} help`}>
      <p>Tasks that already passed are done again in copies, with the skill and without it, with the same checks. This starts models.</p>
      {found && (
        <>
          <p className="muted">
            {sentence(found.state)}: {found.done} of {found.planned} runs. {found.why}
          </p>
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
    </section>
  );
}
