import { useCallback, useEffect, useState } from "react";

import { explain, type Api, type Approval, type Decision, type Entry } from "../api";
import { Journal } from "../components/Journal";
import { Notice } from "../components/Status";
import { amount, BRANCHES, day, moment, type JournalLine } from "../format";

function line(e: Entry): JournalLine {
  return {
    debit: e.debit,
    credit: e.credit,
    amount: e.amount,
    currency: e.currency,
    operation: e.operation,
  };
}

function Item({ api, item, onDone }: { api: Api; item: Approval; onDone: () => void }) {
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState<"approve" | "reject" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<Decision | null>(null);
  const o = item.original;

  async function decide(approve: boolean) {
    setBusy(approve ? "approve" : "reject");
    setError(null);
    try {
      setResult(await api.decide(item.draft_id, approve, comment.trim()));
      onDone();
    } catch (e) {
      setError(explain(e));
    } finally {
      setBusy(null);
    }
  }

  return (
    <article className="sheet">
      <div className="sheet-head">
        <h2>
          Correction of {item.original_posting_id}
        </h2>
        <span className="muted small">
          Draft {item.draft_id}, prepared by {item.created_by} on {moment(item.created_at)}
        </span>
      </div>
      {o ? (
        <dl className="dl" style={{ marginBottom: "1rem" }}>
          <dt>Posted</dt>
          <dd>
            {day(o.date)}, {o.branch} {BRANCHES[o.branch]}, document {o.document_number || "missing"}
          </dd>
          <dt>Operation</dt>
          <dd>{o.operation}</dd>
          <dt>Amount</dt>
          <dd>
            {amount(o.amount)} {o.currency}
          </dd>
          <dt>Counterparty</dt>
          <dd>
            {o.counterparty || "none"}
            {o.iban ? <span className="muted">, IBAN {o.iban}</span> : null}
          </dd>
          <dt>Purpose</dt>
          <dd>{o.purpose}</dd>
          <dt>Entered by</dt>
          <dd>{o.created_by}</dd>
        </dl>
      ) : (
        <Notice kind="error">The core banking system did not return the original posting.</Notice>
      )}
      <Journal
        caption={`Correction of ${item.original_posting_id}`}
        original={o ? { debit: o.debit, credit: o.credit, amount: o.amount, currency: o.currency } : null}
        reversal={line(item.reversal)}
        corrections={item.corrections.map(line)}
      />
      <p className="muted small" style={{ marginTop: "0.6rem" }}>
        Note: {item.note}
      </p>

      {result ? (
        <div className="decision">
          {result.draft.status === "posted" ? (
            <Notice kind="ok">
              Approved and posted as {result.draft.posted_ids.join(", ")}.
            </Notice>
          ) : (
            <Notice>Rejected. The draft stays in the journal; nothing was posted.</Notice>
          )}
          {result.run?.answer ? <p className="prose">{result.run.answer}</p> : null}
        </div>
      ) : item.self_authored ? (
        <div className="decision">
          <Notice>
            You prepared this correction, so you cannot decide on it: another person must approve
            it (POL-029, 2.1).
          </Notice>
        </div>
      ) : (
        <div className="decision">
          <label className="field">
            Comment for the journal
            <textarea rows={2} maxLength={1000} value={comment} onChange={(e) => setComment(e.target.value)} />
          </label>
          {error ? <Notice kind="error">{error}</Notice> : null}
          <div className="row">
            <button className="button" type="button" disabled={busy !== null} onClick={() => void decide(true)}>
              {busy === "approve" ? "Posting…" : "Approve and post"}
            </button>
            <button
              className="button danger"
              type="button"
              disabled={busy !== null}
              onClick={() => void decide(false)}
            >
              {busy === "reject" ? "Rejecting…" : "Reject"}
            </button>
          </div>
        </div>
      )}
    </article>
  );
}

export function Approvals({ api, onCount }: { api: Api; onCount: (n: number) => void }) {
  const [items, setItems] = useState<Approval[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api
      .approvals()
      .then((list) => {
        setItems(list);
        onCount(list.length);
      })
      .catch((e: unknown) => setError(explain(e)));
  }, [api, onCount]);

  useEffect(load, [load]);

  return (
    <>
      <header className="page-head">
        <h1>Corrections to approve</h1>
        <p>
          Each correction is a red reversal of the wrong posting and the correct entry, computed by
          code from the posting rules (POL-024). Approving posts them to the core banking system
          under your name; rejecting leaves the ledger as it is.
        </p>
      </header>
      {error ? <Notice kind="error">{error}</Notice> : null}
      {items === null && !error ? <p className="muted">Loading the queue…</p> : null}
      {items?.length === 0 ? (
        <p className="muted">Nothing is waiting for you. New corrections appear here when an accountant sends one.</p>
      ) : null}
      {items?.map((item) => (
        <Item key={item.draft_id} api={api} item={item} onDone={() => onCount(Math.max(0, items.length - 1))} />
      ))}
    </>
  );
}
