-- Stage 2: reference data, customers and the ledger the assistant reads.
-- The ground truth of the evaluations (planted errors, expected answers) never goes here.

CREATE TABLE branches (
    branch text PRIMARY KEY,
    name   text NOT NULL
);

CREATE TABLE chart_of_accounts (
    code   text PRIMARY KEY CHECK (code ~ '^[1-7][0-9]{0,3}$'),
    level  text NOT NULL CHECK (level IN ('class', 'section', 'group', 'account')),
    name   text NOT NULL,
    type   text CHECK (type IN ('A', 'P', 'AP')),
    parent text REFERENCES chart_of_accounts (code),
    CHECK ((level = 'account') = (type IS NOT NULL))
);

-- The posting rules register (POL-003), loaded from data/posting_rules.toml.
CREATE TABLE operations (
    code            text PRIMARY KEY,
    family          text NOT NULL,
    policy          text NOT NULL,
    required_fields text[] NOT NULL
);

CREATE TABLE allowed_correspondences (
    operation      text NOT NULL REFERENCES operations (code),
    debit_account  text NOT NULL REFERENCES chart_of_accounts (code),
    credit_account text NOT NULL REFERENCES chart_of_accounts (code),
    PRIMARY KEY (operation, debit_account, credit_account)
);

CREATE TABLE approval_limits (
    operation      text NOT NULL REFERENCES operations (code),
    threshold_uah  numeric(18, 2) NOT NULL CHECK (threshold_uah > 0),
    effective_from date NOT NULL,
    effective_to   date CHECK (effective_to IS NULL OR effective_to >= effective_from),
    policy         text NOT NULL,
    PRIMARY KEY (operation, effective_from)
);

CREATE TABLE fx_rates (
    currency     char(3) PRIMARY KEY,
    uah_per_unit numeric(12, 4) NOT NULL CHECK (uah_per_unit > 0)
);

CREATE TABLE customers (
    customer_id text PRIMARY KEY,
    kind        text NOT NULL CHECK (kind IN ('individual', 'business')),
    name        text NOT NULL,
    tax_number  text NOT NULL UNIQUE,
    branch      text NOT NULL REFERENCES branches (branch),
    phone       text NOT NULL
);

CREATE TABLE employees (
    employee_id text PRIMARY KEY,
    name        text NOT NULL,
    branch      text NOT NULL REFERENCES branches (branch),
    role        text NOT NULL
        CHECK (role IN ('accountant', 'cashier', 'cash_supervisor', 'chief_accountant'))
);

-- Analytical accounts (POL-002): 14 digits, the first four are the balance account.
CREATE TABLE accounts (
    account_number  char(14) PRIMARY KEY CHECK (account_number ~ '^[0-9]{14}$'),
    balance_account text NOT NULL REFERENCES chart_of_accounts (code),
    branch          text NOT NULL REFERENCES branches (branch),
    currency        char(3) NOT NULL,
    owner_id        text,  -- a customer or an employee; NULL for the bank's own accounts
    iban            char(29) UNIQUE,
    CHECK (left(account_number, 4) = balance_account)
);

CREATE TABLE postings (
    posting_id        text PRIMARY KEY,
    posting_date      date NOT NULL,
    branch            text NOT NULL REFERENCES branches (branch),
    document_number   text,
    operation         text NOT NULL REFERENCES operations (code),
    debit_account     text NOT NULL REFERENCES chart_of_accounts (code),
    debit_analytical  char(14) NOT NULL REFERENCES accounts (account_number),
    credit_account    text NOT NULL REFERENCES chart_of_accounts (code),
    credit_analytical char(14) NOT NULL REFERENCES accounts (account_number),
    -- Negative amounts are red reversals (POL-024).
    amount            numeric(18, 2) NOT NULL CHECK (amount <> 0),
    currency          char(3) NOT NULL,
    payment_purpose   text,
    counterparty_name text,
    counterparty_iban text,
    created_by        text NOT NULL REFERENCES employees (employee_id),
    approved_by       text REFERENCES employees (employee_id),
    CHECK (left(debit_analytical, 4) = debit_account),
    CHECK (left(credit_analytical, 4) = credit_account)
);

CREATE INDEX postings_date_branch ON postings (posting_date, branch);
CREATE INDEX postings_debit ON postings (debit_account, posting_date);
CREATE INDEX postings_credit ON postings (credit_account, posting_date);

-- Policy documents: metadata only; their text is ingested for search in stage 3.
CREATE TABLE documents (
    doc_id         text NOT NULL,
    version        integer NOT NULL CHECK (version > 0),
    title          text NOT NULL,
    effective_from date NOT NULL,
    effective_to   date,
    status         text NOT NULL CHECK (status IN ('current', 'superseded', 'memo')),
    format         text NOT NULL CHECK (format IN ('md', 'pdf')),
    supersedes     text,
    superseded_by  text,
    file_name      text NOT NULL,
    PRIMARY KEY (doc_id, version)
);
