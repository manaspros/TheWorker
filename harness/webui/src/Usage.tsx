import { useState } from "react";
import { get } from "./api";
import { cost, count } from "./format";
import { useLoad } from "./hooks";
import { State } from "./Pages";

interface Amount {
  runs: number;
  tokens: number;
  unreported: number;
  running: number;
  microusd: number;
}
interface Spent {
  days: (Amount & { date: string })[];
  rows: (Amount & { name: string })[];
  total: Amount;
}
interface Week {
  wont_fit: string[];
  uses_most: string;
  limits: string[];
  tokens: [number, number] | null;
  rests_on: number;
  not_counted: number;
  schedules: {
    id: string;
    title: string;
    kind: string;
    starts: number;
    rests_on: number;
    tokens: { low: number; high: number } | null;
  }[];
}

const BY = ["purpose", "schedule", "task", "engine", "model", "folder"];

function Money({ row }: { row: Amount }) {
  return <>{row.microusd ? cost(row.microusd) : ""}</>;
}

const planned = (p: Week["schedules"][number]) => {
  if (p.kind === "job") return "0 tokens (a job)";
  if (!p.tokens) return `not enough yet (${String(p.rests_on)} of 5 runs)`;
  return `${count(Math.round(p.tokens.low))} to ${count(Math.round(p.tokens.high))}, from ${String(p.rests_on)} runs`;
};

export function UsagePage({ version, hosted }: { version: number; hosted: boolean }) {
  const [days, setDays] = useState(7);
  const [by, setBy] = useState("purpose");
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const spent = useLoad(
    `usage:${String(days)}:${by}`,
    () => get<Spent>(`/api/usage?days=${String(days)}&by=${by}&tz=${encodeURIComponent(zone)}`),
    version,
  );
  const week = useLoad("usage:week", () => get<Week>("/api/usage/week"), version);
  const most = Math.max(1, ...(spent.data?.days.map((d) => d.tokens) ?? []));
  const w = week.data;
  return (
    <div className="page usage">
      <h1>Usage</h1>
      <State loaded={week} what="the week" />
      {w && (
        <section aria-label="The next 7 days">
          <h2>The next 7 days</h2>
          {[...w.wont_fit, ...w.limits].map((line) => (
            <p key={line} className="verdict">
              {line}
            </p>
          ))}
          {w.uses_most && <p>{w.uses_most}</p>}
          {w.schedules.length === 0 ? (
            <p className="muted">No schedule is on, so nothing is planned.</p>
          ) : (
            <table>
              <tbody>
                {w.schedules.map((p) => (
                  <tr key={p.id}>
                    <td>
                      <a href={`#/task/${p.id}`}>{p.title}</a>
                    </td>
                    <td>
                      {p.starts} {p.starts === 1 ? "start" : "starts"}
                    </td>
                    <td>{planned(p)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {w.tokens && (
            <p className="muted">
              All counted: {count(w.tokens[0])} to {count(w.tokens[1])} tokens, from {w.rests_on} runs.
              {w.not_counted > 0 && ` ${String(w.not_counted)} without enough runs is left out.`}
            </p>
          )}
        </section>
      )}
      <section aria-label="What was used">
        <h2>What was used</h2>
        <div className="actions">
          <label>
            Days
            <select aria-label="Days" value={days} onChange={(e) => { setDays(Number(e.target.value)); }}>
              {[1, 7, 30, 90].map((n) => (
                <option key={n}>{n}</option>
              ))}
            </select>
          </label>
          <label>
            By
            <select aria-label="Group by" value={by} onChange={(e) => { setBy(e.target.value); }}>
              {BY.filter((b) => !hosted || b !== "folder").map((b) => (
                <option key={b}>{b}</option>
              ))}
            </select>
          </label>
        </div>
        <State loaded={spent} what="the usage" />
        {spent.data && (
          <>
            <ul className="bars" aria-label="Tokens by day">
              {spent.data.days.map((d) => (
                <li key={d.date}>
                  <span>{d.date.slice(5)}</span>
                  <i style={{ width: `${String((d.tokens / most) * 100)}%` }} />
                  <span>
                    {count(d.tokens)}
                    {d.unreported > 0 && `, ${String(d.unreported)} not reported`}
                    {d.running > 0 && `, ${String(d.running)} running`}
                  </span>
                </li>
              ))}
            </ul>
            <table>
              <thead>
                <tr>
                  <th>{by}</th>
                  <th>Tokens</th>
                  <th>Runs</th>
                  <th>Not reported</th>
                  <th>Money known</th>
                </tr>
              </thead>
              <tbody>
                {[...spent.data.rows, { ...spent.data.total, name: "total" }].map((r) => (
                  <tr key={r.name}>
                    <td>{r.name}</td>
                    <td>{count(r.tokens)}</td>
                    <td>
                      {r.runs || ""}
                      {r.running > 0 && ` (${String(r.running)} running)`}
                    </td>
                    <td>{r.unreported || ""}</td>
                    <td>
                      <Money row={r} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </section>
    </div>
  );
}
