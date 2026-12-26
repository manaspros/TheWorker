/* The skills of one bot: what it has, what waits for a yes, and adding one. A yes is for the text
   that was shown, and is sent with its digest. */

import { useCallback, useState, type SyntheticEvent } from "react";
import { get, MOST_BYTES, post, postZip, type BotSkill, type BotSkills, type SkillDetail } from "./api";
import type { Sheet } from "./Desk";
import { useLoad, useSend } from "./hooks";
import { Problem, sentence } from "./words";

const keyOf = (s: BotSkill) => `skill:${s.name}:${s.digest}`;

function cameFrom(origin: string): string {
  if (origin === "local") return "Added from a folder on this computer.";
  if (origin.startsWith("zip:")) return `Added from the file ${origin.slice(4)}.`;
  if (origin.startsWith("github:")) return `From GitHub: ${origin.slice(7)}`;
  return `From ${origin}`;
}

function status(skill: BotSkill, changed: boolean): string {
  if (skill.state === "waits") return changed ? "Changed" : "Look at it";
  return skill.problem ? "Cannot be used" : "On";
}

/** The list for the middle of the page, and the sheets that lie beside it. */
export function useSkills(botId: string, bot: string, version: number) {
  const base = `/api/bots/${botId}`;
  const loaded = useLoad(`skills:${botId}`, () => get<BotSkills>(`${base}/skills`), version);
  const data = loaded.data;
  const { send, busy, error } = useSend(loaded.reload);
  const [added, setAdded] = useState<string | null>(null);
  const listed = data?.skills ?? [];
  const changed = (s: BotSkill) => listed.some((o) => o.name === s.name && o.state === "on" && o.digest !== s.digest);
  const sheets: Sheet[] = listed.map((s) => ({
    key: keyOf(s),
    title: s.name,
    status: status(s, changed(s)),
    needs: s.state === "waits" && data?.can_change === true,
    body: <SkillCard key={s.digest} base={base} bot={bot} skill={s} may={data ?? null} onChanged={loaded.reload} />,
  }));
  // Once it is in the list, the one that was just added comes to the front.
  const found = added === null ? undefined : listed.find((s) => s.digest === added);
  const newest = found ? keyOf(found) : null;
  const shown = useCallback(() => {
    setAdded(null);
  }, []);
  const body = (front: string | null, show: (key: string) => void) => (
    <section aria-label="Skills">
      <p className="muted">A skill is a written guide that the bot follows for one kind of work.</p>
      <Problem text={loaded.error} />
      {!data && !loaded.error && <p className="muted">Loading the skills…</p>}
      {data && listed.length === 0 && <p className="muted">No skill yet.</p>}
      <ul className="items">
        {listed.map((s) => (
          <li key={keyOf(s)}>
            <button type="button" className="item" aria-current={front === keyOf(s) || undefined} onClick={() => { show(keyOf(s)); }}>
              <b>{s.name}</b>
              <span>{status(s, changed(s))}</span>
              <span>{s.description ?? (s.problem ? sentence(s.problem) : "Its files are not here yet")}</span>
              <span>{s.everywhere ? "Every bot here" : s.version && `Version ${s.version}`}</span>
            </button>
          </li>
        ))}
      </ul>
      {data?.can_change && (
        <>
          {data.available.length > 0 && (
            <section aria-label="Approved here already">
              <h3>Approved here already</h3>
              <ul className="records">
                {data.available.map((s) => (
                  <li key={s.digest}>
                    <h4>
                      {s.name} <span className="muted">{s.version}</span>
                    </h4>
                    <p className="muted">{s.description}</p>
                    <button
                      type="button"
                      className="secondary"
                      disabled={busy}
                      onClick={() => {
                        void send(() => post<{ digest: string }>(`${base}/skills`, { digest: s.digest })).then((made) => {
                          if (made) setAdded(made.digest);
                        });
                      }}
                    >
                      Add {s.name} to this bot
                    </button>
                  </li>
                ))}
              </ul>
              <Problem text={error && sentence(error)} />
            </section>
          )}
          {data.can_add ? (
            <AddSkill base={base} bot={bot} onAdded={(digest) => { setAdded(digest); loaded.reload(); }} />
          ) : (
            <p className="muted">Only the server's operator can add a new skill.</p>
          )}
        </>
      )}
    </section>
  );
  return { sheets, body, newest, shown };
}

function AddSkill({ base, bot, onAdded }: { base: string; bot: string; onAdded: (digest: string) => void }) {
  const [where, setWhere] = useState("");
  const [large, setLarge] = useState<string | null>(null);
  const { send, busy, error } = useSend(() => {});
  const made = (answer: { digest: string } | null) => {
    if (answer) {
      setWhere("");
      onAdded(answer.digest);
    }
  };
  const add = (event: SyntheticEvent) => {
    event.preventDefault();
    const value = where.trim();
    const body = /^(https?:\/\/|github:)/i.test(value) ? { github: value } : { folder: value };
    void send(() => post<{ digest: string }>(`${base}/skills`, body)).then(made);
  };
  const zip = (file: File) => {
    setLarge(null);
    if (file.size > MOST_BYTES) {
      setLarge(`${file.name} is larger than 256 KB, the most this page can send. Add it at the command line: worker bots skill "${bot}" add ${file.name}`);
      return;
    }
    void send(() => postZip<{ digest: string }>(`${base}/skills-zip?name=${encodeURIComponent(file.name.slice(0, 200))}`, file)).then(made);
  };
  return (
    <form onSubmit={add} aria-label="Add a skill">
      <h3>Add a skill</h3>
      <label>
        Its address on GitHub, or the full path of its folder
        <input className="mono" value={where} onChange={(e) => { setWhere(e.target.value); }} />
      </label>
      <button type="submit" disabled={busy || !where.trim()}>
        Add it
      </button>
      <label>
        Or a zip file, up to 256 KB
        <input
          type="file"
          accept=".zip,application/zip"
          disabled={busy}
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = "";
            if (file) zip(file);
          }}
        />
      </label>
      <p className="muted">Nothing in it is run. You read it before the bot gets it.</p>
      <Problem text={large} />
      <Problem text={error && sentence(error)} />
    </form>
  );
}

function SkillCard({
  base,
  bot,
  skill,
  may,
  onChanged,
}: {
  base: string;
  bot: string;
  skill: BotSkill;
  may: BotSkills | null;
  onChanged: () => void;
}) {
  const { send, busy, error } = useSend(onChanged);
  const change = may?.can_change === true;
  return (
    <article aria-label={skill.name}>
      <h3 className="big">
        {skill.name} {skill.version && <span className="muted">version {skill.version}</span>}
      </h3>
      <p>{skill.description}</p>
      {skill.origin && <p className="muted">{cameFrom(skill.origin)}</p>}
      {skill.everywhere && <p className="muted">It is on for every bot here.</p>}
      {skill.problem && !(skill.state === "waits" && skill.here) && <p className="error">{sentence(skill.problem)}</p>}
      {skill.here ? (
        <Reading base={base} bot={bot} skill={skill} change={change} onChanged={onChanged} />
      ) : (
        <>
          {may?.can_add && skill.origin.startsWith("github:") && (
            <button type="button" disabled={busy} onClick={() => { void send(() => post(`${base}/skills/${skill.digest}/fetch`)); }}>
              Get its files from there
            </button>
          )}
          {skill.problem?.includes("files") && <p className="muted">It cannot be read or used until its files are here.</p>}
        </>
      )}
      {change && !skill.everywhere && (
        <div className="actions">
          <button type="button" className="quiet danger" disabled={busy} onClick={() => { void send(() => post(`${base}/skills-remove`, { name: skill.name })); }}>
            Remove {skill.name} from this bot
          </button>
        </div>
      )}
      <Problem text={error && sentence(error)} />
    </article>
  );
}

/** What a person reads before they decide, and the two answers. */
function Reading({ base, bot, skill, change, onChanged }: { base: string; bot: string; skill: BotSkill; change: boolean; onChanged: () => void }) {
  const loaded = useLoad(`skill:${base}:${skill.digest}`, () => get<SkillDetail>(`${base}/skills/${skill.digest}`));
  const { send, busy, error } = useSend(onChanged);
  const read = loaded.data;
  if (!read) return loaded.error ? <Problem text={loaded.error} /> : <p className="muted">Loading the text…</p>;
  const waits = skill.state === "waits";
  const old = read.compared_version;
  const decide = (yes: boolean) => {
    void send(() => post(`${base}/skills-decide`, { name: skill.name, digest: read.digest, yes }));
  };
  return (
    <>
      {waits && old !== null && (
        <p>
          <strong>
            {skill.name} has a new version. {bot} stays with {old} until you decide.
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
      <p>{read.words}</p>
      {read.findings.length > 0 && (
        <ul>
          {read.findings.map((f) => (
            <li key={`${f.path}:${String(f.line)}:${f.message}`}>
              {sentence(f.message)}{" "}
              <span className="muted">
                {f.path}, line {f.line}
              </span>
            </li>
          ))}
        </ul>
      )}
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
      <details open={waits && old === null}>
        <summary>The whole text</summary>
        <pre tabIndex={0} aria-label={`Text of ${skill.name}`}>
          {read.text}
        </pre>
      </details>
      {read.files.length > 1 && (
        <details>
          <summary>{read.files.length} files</summary>
          <ul>
            {read.files.map((f) => (
              <li key={f.path}>
                <code>{f.path}</code> <span className="muted">{f.size} bytes{f.script ? ", a script" : ""}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
      {waits && change && (
        <div className="actions">
          <button type="button" disabled={busy} onClick={() => { decide(true); }}>
            {old === null ? "Use it" : `Use ${read.version}`}
          </button>
          <button type="button" className="secondary" disabled={busy} onClick={() => { decide(false); }}>
            {old === null ? "Don't use it" : `Stay with ${old}`}
          </button>
        </div>
      )}
      <Problem text={error && sentence(error)} />
    </>
  );
}
