-- Stage 5: the audit journal, accounting per request and per-user limits.

-- Who did what, when and with which data (FR-12). Rows are only ever added: the triggers below
-- refuse UPDATE, DELETE and TRUNCATE, and every row carries the hash of the one before it, so a
-- change made with the triggers switched off still shows (`python -m ai_banking.audit verify`).
-- Details hold masked data only: ids, counts and labels, never a name, IBAN or tax number.
CREATE TABLE audit_log (
    id         bigserial PRIMARY KEY,
    at         timestamptz NOT NULL,
    actor      text NOT NULL,              -- a user_id, "system", or "-" when nobody signed in
    role       text NOT NULL,
    action     text NOT NULL,              -- e.g. ask, agent.run, tool.check_postings
    subject    text NOT NULL DEFAULT '',   -- the run, draft or posting the action is about
    request_id text,                       -- ties the row to model_calls of the same request
    details    jsonb NOT NULL DEFAULT '{}',
    prev_hash  text NOT NULL,
    hash       text NOT NULL UNIQUE
);

CREATE INDEX audit_log_actor_time ON audit_log (actor, at);
CREATE INDEX audit_log_action_time ON audit_log (action, at);
CREATE INDEX audit_log_subject ON audit_log (subject) WHERE subject <> '';

CREATE FUNCTION audit_log_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'audit_log is append-only: % is not allowed', TG_OP;
END
$$;

CREATE TRIGGER audit_log_no_change BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION audit_log_append_only();
CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON audit_log
    FOR EACH STATEMENT EXECUTE FUNCTION audit_log_append_only();

-- FR-11: cost per request as well as per user.
ALTER TABLE model_calls ADD COLUMN request_id text;
CREATE INDEX model_calls_request ON model_calls (request_id) WHERE request_id IS NOT NULL;

-- A user's own daily token budget; NULL means the default from the settings.
ALTER TABLE users ADD COLUMN daily_token_limit integer CHECK (daily_token_limit > 0);
