import { useEffect, useState } from "react";

import { explain, type Api, type Citation, type Clause } from "../api";
import { day } from "../format";
import { Notice } from "./Status";

/** The text of a cited clause, so the reader can check the answer against its source. */
export function Clauses({ api, citation }: { api: Api; citation: Citation | null }) {
  const [clauses, setClauses] = useState<Clause[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!citation) return;
    let live = true;
    setClauses(null);
    setError(null);
    api
      .clause(citation)
      .then((c) => live && setClauses(c))
      .catch((e: unknown) => live && setError(explain(e)));
    return () => {
      live = false;
    };
  }, [api, citation]);

  if (!citation) {
    return (
      <p className="muted small">
        Select a citation in an answer to read the clause it rests on.
      </p>
    );
  }
  return (
    <section aria-live="polite">
      <h2>
        {citation.doc_id} v{citation.version}
      </h2>
      <p className="muted small">{citation.title}</p>
      {error ? <Notice kind="error">{error}</Notice> : null}
      {clauses === null && !error ? <p className="muted small">Opening the clause…</p> : null}
      {clauses?.map((c) => (
        <article className="clause" key={c.sections.join(",")}>
          <h3>{c.heading}</h3>
          <p className="muted small">Clause {c.sections.join(", ")}</p>
          <p className="prose">{c.content}</p>
          <p className="muted small">
            In force from {day(c.effective_from)}
            {c.effective_to ? ` to ${day(c.effective_to)}` : ""}
          </p>
        </article>
      ))}
    </section>
  );
}
