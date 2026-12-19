import { useCallback, useEffect, useMemo, useState } from "react";

import {
  explain,
  type Api,
  type Journal,
  type JournalEntry,
  type Quality,
  type Report,
  type Usage,
  type Verification,
} from "../api";
import { Meter } from "../components/Meter";
import { SpendChart, type Day } from "../components/SpendChart";
import { Notice } from "../components/Status";
import { count, moment, ROLES, usd } from "../format";

export type AdminTab = "spend" | "journal" | "quality";

function Spend({ api }: { api: Api }) {
  const [days, setDays] = useState(30);
  const [withEvals, setWithEvals] = useState(false);
  const [usage, setUsage] = useState<Usage | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setError(null);
    api.usage(days).then(setUsage).catch((e: unknown) => setError(explain(e)));
  }, [api, days]);

  const users = useMemo(
    () => (usage?.users ?? []).filter((u) => withEvals || u.kind !== "evaluation"),
    [usage, withEvals],
  );
  const series: Day[] = useMemo(() => {
    if (!usage) return [];
    const byDay = new Map<string, Day>();
    const start = new Date(`${usage.since}T12:00:00`);
    for (let i = 0; i <= usage.days; i++) {
      const d = new Date(start.getTime() + i * 86400000).toISOString().slice(0, 10);
      byDay.set(d, { day: d, cost: 0, tokens: 0, users: [] });
    }
    for (const r of usage.per_day) {
      if (!withEvals && r.kind === "evaluation") continue;
      const d = byDay.get(r.day) ?? { day: r.day, cost: 0, tokens: 0, users: [] };
      d.cost += r.cost_usd;
      d.tokens += r.tokens;
      d.users.push({ user_id: r.user_id, cost: r.cost_usd });
      d.users.sort((a, b) => b.cost - a.cost);
      byDay.set(r.day, d);
    }
    return [...byDay.values()].sort((a, b) => a.day.localeCompare(b.day));
  }, [usage, withEvals]);

  const total = users.reduce((s, u) => s + u.cost_usd, 0);

  return (
    <>
      <div className="row" style={{ marginBottom: "1rem" }}>
        <label className="field">
          Period
          <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
            <option value={7}>Last 7 days</option>
            <option value={30}>Last 30 days</option>
            <option value={90}>Last 90 days</option>
          </select>
        </label>
        <label className="row small" style={{ alignItems: "center", gap: "0.4rem" }}>
          <input type="checkbox" checked={withEvals} onChange={(e) => setWithEvals(e.target.checked)} />
          Include evaluation runs
        </label>
      </div>
      {error ? <Notice kind="error">{error}</Notice> : null}
      {usage ? (
        <>
          <section className="sheet">
            <div className="sheet-head">
              <h2>Model spend per day</h2>
              <span className="muted">{usd(total)} in {usage.days} days</span>
            </div>
            <SpendChart days={series} />
          </section>
          <section className="sheet">
            <h2 style={{ marginBottom: "0.75rem" }}>Per user</h2>
            <div className="table-scroll">
              <table className="ledger">
                <thead>
                  <tr>
                    <th scope="col">User</th>
                    <th scope="col">Role</th>
                    <th scope="col" className="num">Requests</th>
                    <th scope="col" className="num">Tokens in</th>
                    <th scope="col" className="num">Tokens out</th>
                    <th scope="col" className="num">Cost</th>
                    <th scope="col">Today</th>
                  </tr>
                </thead>
                <tbody>
                  {users.map((u) => (
                    <tr key={u.user_id}>
                      <td>{u.user_id}</td>
                      <td>{u.role ? ROLES[u.role] : u.kind === "evaluation" ? "Evaluation" : "Other"}</td>
                      <td className="num">{count(u.requests)}</td>
                      <td className="num">{count(u.input_tokens)}</td>
                      <td className="num">{count(u.output_tokens)}</td>
                      <td className="num">{usd(u.cost_usd)}</td>
                      <td style={{ minWidth: "12rem" }}>
                        {u.daily_token_limit ? (
                          <Meter used={u.tokens_today} limit={u.daily_token_limit} />
                        ) : (
                          <span className="muted small">{count(u.tokens_today)} tokens</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  <tr>
                    <td colSpan={5}>Total</td>
                    <td className="num">{usd(total)}</td>
                    <td />
                  </tr>
                </tfoot>
              </table>
            </div>
          </section>
          <section className="sheet">
            <h2 style={{ marginBottom: "0.75rem" }}>Per purpose</h2>
            <table className="ledger">
              <thead>
                <tr>
                  <th scope="col">Purpose</th>
                  <th scope="col" className="num">Calls</th>
                  <th scope="col" className="num">Tokens</th>
                  <th scope="col" className="num">Cost</th>
                </tr>
              </thead>
              <tbody>
                {usage.per_purpose.map((p) => (
                  <tr key={p.purpose}>
                    <td>{p.purpose.replace("_", " ")}</td>
                    <td className="num">{count(p.calls)}</td>
                    <td className="num">{count(p.tokens)}</td>
                    <td className="num">{usd(p.cost_usd)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        </>
      ) : null}
    </>
  );
}

function detailText(d: Record<string, unknown>): React.ReactNode[] {
  return Object.entries(d).map(([k, v]) => (
    <span key={k}>
      <b>{k.replace(/_/g, " ")}</b> {typeof v === "string" ? v : JSON.stringify(v)}{" "}
    </span>
  ));
}

function JournalView({ api }: { api: Api }) {
  const [entries, setEntries] = useState<JournalEntry[]>([]);
  const [page, setPage] = useState<Journal | null>(null);
  const [actor, setActor] = useState("");
  const [action, setAction] = useState("");
  const [check, setCheck] = useState<Verification | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(
    (before?: number) => {
      setError(null);
      const query = { ...(before ? { before } : {}), actor: actor.trim(), action };
      api
        .journal(query)
        .then((j) => {
          setPage(j);
          setEntries((prev) => (before ? [...prev, ...j.entries] : j.entries));
        })
        .catch((e: unknown) => setError(explain(e)));
    },
    [api, actor, action],
  );

  useEffect(() => load(), [load]);
  useEffect(() => {
    api.verify().then(setCheck).catch(() => setCheck(null));
  }, [api]);

  const groups = useMemo(() => {
    const prefixes = new Set((page?.actions ?? []).map((a) => (a.includes(".") ? `${a.split(".")[0]}.` : a)));
    return [...prefixes].sort();
  }, [page]);

  return (
    <>
      {check ? (
        check.ok ? (
          <Notice kind="ok">
            The journal is intact: {count(check.checked)} entries checked, each linked to the one
            before by its hash. Entries cannot be changed or deleted.
          </Notice>
        ) : (
          <Notice kind="error">
            The journal was changed behind the database's back: the chain breaks at entry{" "}
            {check.broken_at} after {count(check.checked)} good entries.
          </Notice>
        )
      ) : null}
      <form
        className="row"
        style={{ margin: "1rem 0" }}
        onSubmit={(e) => {
          e.preventDefault();
          load();
        }}
      >
        <label className="field">
          Who
          <input type="search" placeholder="user id" value={actor} onChange={(e) => setActor(e.target.value)} />
        </label>
        <label className="field">
          What
          <select value={action} onChange={(e) => setAction(e.target.value)}>
            <option value="">Everything</option>
            {groups.map((g) => (
              <option key={g} value={g}>
                {g.endsWith(".") ? `${g.slice(0, -1)} …` : g}
              </option>
            ))}
          </select>
        </label>
        <button className="button quiet" type="submit">
          Show
        </button>
      </form>
      {error ? <Notice kind="error">{error}</Notice> : null}
      <section className="sheet">
        <div className="table-scroll">
          <table className="ledger">
            <thead>
              <tr>
                <th scope="col" className="num">No.</th>
                <th scope="col">When</th>
                <th scope="col">Who</th>
                <th scope="col">What</th>
                <th scope="col">About</th>
                <th scope="col">Details</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((e) => (
                <tr key={e.id}>
                  <td className="num muted">{e.id}</td>
                  <td style={{ whiteSpace: "nowrap" }}>{moment(e.at)}</td>
                  <td>
                    {e.actor}
                    <div className="muted small">{ROLES[e.role] ?? e.role}</div>
                  </td>
                  <td className={e.action.startsWith("limit.") || e.action.endsWith("failed") || e.action === "privacy.blocked" ? "red" : undefined}>
                    {e.action}
                  </td>
                  <td>{e.subject}</td>
                  <td className="details">{detailText(e.details)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {entries.length === 0 ? <p className="muted">No entries match.</p> : null}
        {page?.next_before ? (
          <button className="button quiet" type="button" style={{ marginTop: "1rem" }} onClick={() => load(page.next_before ?? undefined)}>
            Show older entries
          </button>
        ) : null}
      </section>
    </>
  );
}

const GROUPS: [string, string, string][] = [
  ["rag", "Policy answers", "python -m ai_banking.evals.rag --mode both"],
  ["agent", "Posting checks", "python -m ai_banking.evals.agent"],
  ["attacks", "Attacks", "python -m ai_banking.evals.attacks"],
];

const RATIOS = new Set([
  "precision", "recall", "recall_at_5", "mrr", "groundedness", "correctness", "honest_refusal",
]);

function value(v: number | null, metric: string): string {
  if (v === null || v === undefined) return "not measured";
  if (metric.endsWith("_ms")) return `${(v / 1000).toFixed(1)} s`;
  if (metric.endsWith("_usd")) return usd(v);
  if (RATIOS.has(metric)) return v.toFixed(2);
  return count(v);
}

/** ">= 0.9" from the API as "≥ 0.90", in the metric's own unit. */
function threshold(text: string, metric: string): string {
  const [direction, raw] = text.split(" ");
  const sign = direction === ">=" ? "≥" : direction === "<=" ? "≤" : direction;
  return `${sign} ${value(Number(raw), metric)}`;
}

function ReportTable({ report }: { report: Report }) {
  return (
    <table className="ledger">
      <thead>
        <tr>
          <th scope="col">Metric</th>
          <th scope="col">Threshold</th>
          <th scope="col" className="num">Value</th>
          <th scope="col">Result</th>
        </tr>
      </thead>
      <tbody>
        {report.metrics.map((m) => (
          <tr key={m.metric}>
            <td>{m.metric.replace(/_(ms|usd)$/, "").replace(/_/g, " ")}</td>
            <td className="muted">{threshold(m.threshold, m.metric)}</td>
            <td className="num">{value(m.value, m.metric)}</td>
            <td>
              {m.ok === null ? (
                <span className="status neutral">Not measured</span>
              ) : m.ok ? (
                <span className="status good">Meets it</span>
              ) : (
                <span className="status bad">Misses it</span>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function QualityView({ api }: { api: Api }) {
  const [quality, setQuality] = useState<Quality | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.quality().then(setQuality).catch((e: unknown) => setError(explain(e)));
  }, [api]);
  if (error) return <Notice kind="error">{error}</Notice>;
  if (!quality) return <p className="muted">Reading the reports…</p>;
  return (
    <>
      {GROUPS.map(([key, title, command]) => {
        const r = quality.latest[key];
        return (
          <section className="sheet" key={key}>
            <div className="sheet-head">
              <h2>{title}</h2>
              <span className="muted small">{r ? r.run_id : "no report yet"}</span>
            </div>
            {r ? (
              <>
                <ReportTable report={r} />
                <p className="muted small" style={{ marginTop: "0.6rem" }}>
                  {Object.entries(r.config)
                    .filter(([k]) => /model|prompt|commit/.test(k))
                    .map(([k, v]) => `${k}: ${v}`)
                    .join("; ")}
                </p>
              </>
            ) : (
              <p className="muted">
                Run <code>{command}</code> to produce one.
              </p>
            )}
          </section>
        );
      })}
      <section className="sheet">
        <h2 style={{ marginBottom: "0.6rem" }}>Earlier reports</h2>
        <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }}>
          {quality.reports.map((r) => (
            <li key={r.run_id}>
              {r.run_id}
              {r.metrics.some((m) => m.ok === false) ? <span className="red"> misses a threshold</span> : null}
            </li>
          ))}
        </ul>
      </section>
    </>
  );
}

export function Admin({ api, tab }: { api: Api; tab: AdminTab }) {
  const tabs: [AdminTab, string][] = [
    ["spend", "Spend"],
    ["journal", "Journal"],
    ["quality", "Quality"],
  ];
  const intro: Record<AdminTab, string> = {
    spend: "What the language models cost, per user and per day. Every call is metered with its user and request.",
    journal: "Every request, tool call, draft, approval and refusal, in order. The journal only grows.",
    quality: "The latest evaluation reports against the thresholds in the specification.",
  };
  return (
    <>
      <header className="page-head">
        <h1>Controls</h1>
        <p>{intro[tab]}</p>
      </header>
      <nav className="tabs" aria-label="Controls">
        {tabs.map(([key, label]) => (
          <a key={key} href={`#/admin/${key}`} aria-current={tab === key ? "page" : undefined}>
            {label}
          </a>
        ))}
      </nav>
      {tab === "spend" ? <Spend api={api} /> : null}
      {tab === "journal" ? <JournalView api={api} /> : null}
      {tab === "quality" ? <QualityView api={api} /> : null}
    </>
  );
}
