import { useState } from "react";

import { explain, type Api, type AskResponse, type Citation } from "../api";
import { Clauses } from "../components/Clauses";
import { Notice } from "../components/Status";
import { today, usd, withCitations } from "../format";

interface Exchange {
  question: string;
  response: AskResponse;
}

export function Ask({ api, onSpent }: { api: Api; onSpent: () => void }) {
  const [question, setQuestion] = useState("");
  const [asOf, setAsOf] = useState(today());
  const [history, setHistory] = useState<Exchange[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<Citation | null>(null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const response = await api.ask(question.trim(), asOf);
      setHistory((h) => [{ question: question.trim(), response }, ...h]);
      setQuestion("");
      setOpen(response.citations[0] ?? null);
    } catch (e) {
      setError(explain(e));
    } finally {
      setBusy(false);
      onSpent();
    }
  }

  function citationOf(r: AskResponse, doc: string, version: number, sections: string[]): Citation {
    return (
      r.citations.find((c) => c.doc_id === doc && c.version === version) ?? {
        doc_id: doc,
        version,
        sections,
        title: "",
      }
    );
  }

  return (
    <>
      <header className="page-head">
        <h1>Ask about the policies</h1>
        <p>
          Answers come only from BankB's accounting policies in force on the date you choose, with
          the clause behind every statement. When the policies do not cover a question, the
          assistant says so.
        </p>
      </header>
      <div className="ask-layout">
        <div>
          <form className="sheet" onSubmit={submit}>
            <label className="field">
              Question
              <textarea
                rows={3}
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder="How is a cash withdrawal above UAH 50,000 approved?"
                required
                minLength={3}
                maxLength={2000}
              />
            </label>
            <div className="row" style={{ marginTop: "0.75rem" }}>
              <label className="field">
                Policies in force on
                <input type="date" value={asOf} onChange={(e) => setAsOf(e.target.value)} />
              </label>
              <button className="button" type="submit" disabled={busy || question.trim().length < 3}>
                {busy ? "Looking it up…" : "Ask"}
              </button>
            </div>
          </form>
          {error ? <Notice kind="error">{error}</Notice> : null}
          {history.length === 0 ? (
            <p className="muted" style={{ marginTop: "1.5rem" }}>
              Your questions and answers from this session appear here.
            </p>
          ) : null}
          {history.map(({ question: q, response: r }) => (
            <article className="qa" key={r.request_id}>
              <p className="question">{q}</p>
              <p className={`prose${r.refused ? " muted" : ""}`}>
                {withCitations(r.answer).map((part, i) =>
                  "text" in part ? (
                    <span key={i}>{part.text}</span>
                  ) : (
                    <button
                      key={i}
                      type="button"
                      className="cite"
                      aria-expanded={
                        open?.doc_id === part.doc && open.version === part.version
                      }
                      onClick={() =>
                        setOpen({ ...citationOf(r, part.doc, part.version, part.sections), sections: part.sections })
                      }
                    >
                      {part.label}
                    </button>
                  ),
                )}
              </p>
              <p className="muted small">
                {r.refused ? "Not covered by the policies. " : ""}
                As of {r.as_of}, answered in {(r.latency_ms / 1000).toFixed(1)} s for {usd(r.cost_usd)}
              </p>
            </article>
          ))}
        </div>
        <aside className="side sheet">
          <Clauses api={api} citation={open} />
        </aside>
      </div>
    </>
  );
}
