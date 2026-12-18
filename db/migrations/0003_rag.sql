-- Stage 3: the search index over policy clauses, and the log of every model call.

CREATE TABLE chunks (
    chunk_id        text PRIMARY KEY,
    doc_id          text NOT NULL,
    version         integer NOT NULL,
    title           text NOT NULL,
    sections        text[] NOT NULL CHECK (cardinality(sections) > 0),
    heading         text NOT NULL,
    content         text NOT NULL,
    -- Copied from documents so that the date filter (FR-5) needs no join.
    effective_from  date NOT NULL,
    effective_to    date,
    status          text NOT NULL,
    embedding       vector(1536) NOT NULL,
    embedding_model text NOT NULL,
    chunking        text NOT NULL,  -- "size/overlap", e.g. "1/0"
    tsv             tsvector GENERATED ALWAYS AS (
        to_tsvector('english', title || ' ' || heading || ' ' || content)
    ) STORED,
    FOREIGN KEY (doc_id, version) REFERENCES documents (doc_id, version)
);

CREATE INDEX chunks_embedding ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX chunks_tsv ON chunks USING gin (tsv);
CREATE INDEX chunks_effective ON chunks (effective_from, effective_to);

-- Every model call, per user and purpose (non-negotiable 5, FR-11). Rows are only added.
CREATE TABLE model_calls (
    id            bigserial PRIMARY KEY,
    created_at    timestamptz NOT NULL DEFAULT now(),
    user_id       text NOT NULL,
    purpose       text NOT NULL,
    provider      text NOT NULL,
    model         text NOT NULL,
    input_tokens  integer NOT NULL CHECK (input_tokens >= 0),
    output_tokens integer NOT NULL CHECK (output_tokens >= 0),
    cost_usd      numeric(12, 6) NOT NULL CHECK (cost_usd >= 0),
    latency_ms    integer NOT NULL CHECK (latency_ms >= 0)
);

CREATE INDEX model_calls_user_time ON model_calls (user_id, created_at);
