-- Stage 4: corrections through the core banking service, users with roles, drafts that wait
-- for the chief accountant.

-- A correction (POL-024) is two postings: a red reversal of the original and the correct entry.
ALTER TABLE postings
    ADD COLUMN entry_type text NOT NULL DEFAULT 'regular'
        CHECK (entry_type IN ('regular', 'reversal', 'correction')),
    ADD COLUMN corrects text REFERENCES postings (posting_id),
    ADD COLUMN approval_id text,
    ADD CONSTRAINT postings_correction_link
        CHECK ((entry_type = 'regular') = (corrects IS NULL)),
    ADD CONSTRAINT postings_correction_approved
        CHECK (entry_type = 'regular' OR approval_id IS NOT NULL);

CREATE INDEX postings_corrects ON postings (corrects) WHERE corrects IS NOT NULL;

-- Who may use the assistant. The token itself is never stored, only its SHA-256.
-- employee_id is checked by code, not by a foreign key, so that reloading the data keeps users.
CREATE TABLE users (
    user_id     text PRIMARY KEY CHECK (user_id ~ '^[a-z0-9_.-]{2,40}$'),
    employee_id text NOT NULL,
    role        text NOT NULL CHECK (role IN ('accountant', 'chief_accountant', 'admin')),
    token_hash  text NOT NULL UNIQUE,
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE correction_drafts (
    draft_id            text PRIMARY KEY,
    original_posting_id text NOT NULL REFERENCES postings (posting_id),
    reversal            jsonb NOT NULL,
    corrections         jsonb NOT NULL,  -- one entry, or two when a transit leg was skipped
    note                text NOT NULL,
    created_by          text NOT NULL REFERENCES users (user_id),
    thread_id           text,
    status              text NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'pending_approval', 'approved', 'rejected', 'posted')),
    decided_by          text REFERENCES users (user_id),
    decided_at          timestamptz,
    decision_comment    text,
    posted_ids          text[],
    created_at          timestamptz NOT NULL DEFAULT now(),
    -- Four eyes (POL-029, 2.1): whoever drafted it cannot decide on it.
    CHECK (decided_by IS NULL OR decided_by <> created_by)
);

CREATE INDEX correction_drafts_status ON correction_drafts (status);
