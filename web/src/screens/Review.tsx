import { useCallback, useEffect, useState } from "react";

import { explain, type Api, type Run, type RunListItem } from "../api";
import { Journal } from "../components/Journal";
import { Notice, Status } from "../components/Status";
import { BRANCHES, FAMILIES, KINDS, moment, parseLine, today } from "../format";

const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

interface Scope {
  postingId: string;
  branch: string;
  period: "day" | "month";
  day: string;
  month: string;
  family: string;
  account: string;
}

/** The request in the words the agent is evaluated on (evals/golden/agent_tasks.jsonl). */
export function compose(s: Scope): string {
  if (s.postingId.trim()) return `Review posting ${s.postingId.trim().toUpperCase()}.`;
  const what = s.family ? `the ${FAMILIES[s.family]} postings` : "every posting";
  const account = s.account ? ` on account ${s.account}` : "";
  const where = s.branch ? ` of branch ${s.branch} (${BRANCHES[s.branch]})` : " at all branches";
  let when = "";
  if (s.period === "day" && s.day) {
    const [y, m, d] = s.day.split("-");
    when = ` for ${Number(d)} ${MONTHS[Number(m) - 1]} ${y}`;
  } else if (s.period === "month" && s.month) {
    const [y, m] = s.month.split("-");
    when = ` in ${MONTHS[Number(m) - 1]} ${y}`;
  }
  return (
    `Check ${what}${account}${where}${when} against the posting rules. ` +
    "List each posting that breaks a rule, with the rule it breaks."
  );
}

const START: Scope = {
  postingId: "",
  branch: "B03",
  period: "day",
  day: "2026-07-13",
  month: "2026-08",
  family: "transfers",
  account: "",
};

export function Review({ api, onSpent }: { api: Api; onSpent: () => void }) {
  const [scope, setScope] = useState<Scope>(START);
  const [request, setRequest] = useState(compose(START));
  const [edited, setEdited] = useState(false);
  const [runs, setRuns] = useState<RunListItem[]>([]);
  const [run, setRun] = useState<Run | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(() => {
    api.runs().then(setRuns).catch(() => undefined);
  }, [api]);

  useEffect(refresh, [refresh]);

  // A run waiting for the Chief Accountant finishes when she decides; check now and then.
  useEffect(() => {
    if (run?.status !== "awaiting_approval") return;
    const timer = window.setInterval(() => {
      api
        .run(run.thread_id)
        .then((r) => {
          if (r.status !== run.status) {
            setRun(r);
            refresh();
          }
        })
        .catch(() => undefined);
    }, 15000);
    return () => window.clearInterval(timer);
  }, [api, run, refresh]);

  function change(patch: Partial<Scope>) {
    const next = { ...scope, ...patch };
    setScope(next);
    if (!edited) setRequest(compose(next));
  }

  async function start(text: string, label: string) {
    setBusy(label);
    setError(null);
    try {
      const result = await api.startRun(text, today());
      setRun(result);
      refresh();
    } catch (e) {
      setError(explain(e));
    } finally {
      setBusy(null);
      onSpent();
    }
  }

  async function open(threadId: string) {
    setError(null);
    try {
      setRun(await api.run(threadId));
    } catch (e) {
      setError(explain(e));
    }
  }

  const draft = run?.pending?.draft;
  const reversal = draft ? parseLine(draft.reversal) : null;

  return (
    <>
      <header className="page-head">
        <h1>Check postings</h1>
        <p>
          The assistant reads the postings from the core banking system and checks them against
          the posting rules register. Whether a posting breaks a rule is decided by code; the
          assistant explains. A correction goes to the Chief Accountant and is posted only after
          her approval.
        </p>
      </header>
      <div className="review-layout">
        <div>
          <form
            className="sheet"
            onSubmit={(e) => {
              e.preventDefault();
              void start(request, "check");
            }}
          >
            <div className="scope">
              <label className="field">
                Branch
                <select value={scope.branch} onChange={(e) => change({ branch: e.target.value })}>
                  <option value="">All branches</option>
                  {Object.entries(BRANCHES).map(([code, name]) => (
                    <option key={code} value={code}>
                      {code} {name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                Period
                <select
                  value={scope.period}
                  onChange={(e) => change({ period: e.target.value as Scope["period"] })}
                >
                  <option value="day">One day</option>
                  <option value="month">A month</option>
                </select>
              </label>
              {scope.period === "day" ? (
                <label className="field">
                  Day
                  <input type="date" value={scope.day} onChange={(e) => change({ day: e.target.value })} />
                </label>
              ) : (
                <label className="field">
                  Month
                  <input
                    type="month"
                    value={scope.month}
                    onChange={(e) => change({ month: e.target.value })}
                  />
                </label>
              )}
              <label className="field">
                Operations
                <select value={scope.family} onChange={(e) => change({ family: e.target.value })}>
                  <option value="">All operations</option>
                  {Object.entries(FAMILIES).map(([code, name]) => (
                    <option key={code} value={code}>
                      {name[0]?.toUpperCase()}
                      {name.slice(1)}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                Account
                <input
                  type="text"
                  inputMode="numeric"
                  pattern="\d{4}"
                  placeholder="e.g. 2924"
                  value={scope.account}
                  onChange={(e) => change({ account: e.target.value.replace(/\D/g, "").slice(0, 4) })}
                />
              </label>
              <label className="field">
                Or one posting
                <input
                  type="text"
                  placeholder="P0003067"
                  value={scope.postingId}
                  onChange={(e) => change({ postingId: e.target.value })}
                />
              </label>
            </div>
            <label className="field">
              Request to the assistant
              <textarea
                rows={3}
                value={request}
                onChange={(e) => {
                  setRequest(e.target.value);
                  setEdited(true);
                }}
                maxLength={2000}
              />
            </label>
            <div className="row" style={{ marginTop: "0.75rem" }}>
              <button className="button" type="submit" disabled={busy !== null || request.trim().length < 3}>
                {busy === "check" ? "Checking…" : "Check postings"}
              </button>
              {edited ? (
                <button
                  type="button"
                  className="textlink"
                  onClick={() => {
                    setEdited(false);
                    setRequest(compose(scope));
                  }}
                >
                  Rewrite from the fields
                </button>
              ) : null}
            </div>
          </form>

          {error ? <Notice kind="error">{error}</Notice> : null}

          {run ? (
            <section className="sheet" aria-live="polite">
              <div className="sheet-head">
                <h2>Result</h2>
                <Status value={run.status} />
              </div>
              <p className="muted small" style={{ marginBottom: "0.75rem" }}>
                {run.request}
              </p>
              {run.answer ? <p className="prose">{run.answer}</p> : null}

              {draft && reversal ? (
                <>
                  <Notice>
                    Draft {draft.draft_id} for {draft.original_posting_id} is with the Chief
                    Accountant. Nothing is posted until she approves it; this page updates when
                    she decides.
                  </Notice>
                  <Journal
                    caption={`Correction of ${draft.original_posting_id}`}
                    original={{ ...reversal, amount: String(Math.abs(Number(reversal.amount))) }}
                    reversal={reversal}
                    corrections={draft.corrections.map(parseLine).filter((l) => l !== null)}
                  />
                </>
              ) : null}

              {run.findings.length > 0 ? (
                <div className="table-scroll" style={{ marginTop: "1rem" }}>
                  <table className="ledger">
                    <thead>
                      <tr>
                        <th scope="col">Posting</th>
                        <th scope="col">Problem</th>
                        <th scope="col">Rule</th>
                        <th scope="col">Why</th>
                        <th scope="col">
                          <span className="sr-only">Action</span>
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {run.findings.map((f) => (
                        <tr key={`${f.posting_id}-${f.kind}`}>
                          <td>{f.posting_id}</td>
                          <td className="red">{KINDS[f.kind] ?? f.kind}</td>
                          <td style={{ whiteSpace: "nowrap" }}>{f.rule}</td>
                          <td>
                            {f.explanation}
                            {f.source === "code" ? (
                              <span className="muted small"> Added by the rule check.</span>
                            ) : null}
                          </td>
                          <td>
                            {f.kind === "wrong_correspondence" ? (
                              <button
                                type="button"
                                className="button quiet"
                                disabled={busy !== null}
                                onClick={() =>
                                  void start(
                                    `Correct posting ${f.posting_id} and submit it for approval.`,
                                    f.posting_id,
                                  )
                                }
                              >
                                {busy === f.posting_id ? "Drafting…" : "Draft correction"}
                              </button>
                            ) : null}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : run.status === "done" && !draft ? (
                <p className="muted" style={{ marginTop: "0.75rem" }}>
                  No posting in this scope breaks a rule.
                </p>
              ) : null}
            </section>
          ) : null}
        </div>

        <aside>
          <h2 style={{ marginBottom: "0.6rem" }}>Your recent checks</h2>
          {runs.length === 0 ? (
            <p className="muted small">Checks you run appear here.</p>
          ) : (
            <ul className="runs">
              {runs.map((r) => (
                <li key={r.thread_id}>
                  <button
                    type="button"
                    aria-current={run?.thread_id === r.thread_id}
                    onClick={() => void open(r.thread_id)}
                  >
                    <span className="req">{r.request}</span>
                    <span className="row small muted" style={{ gap: "0.6rem" }}>
                      <Status value={r.status} />
                      {moment(r.started_at)}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </aside>
      </div>
    </>
  );
}
