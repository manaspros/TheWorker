CREATE TABLE IF NOT EXISTS filings (
    filing_id text PRIMARY KEY,
    citizen text NOT NULL,
    idempotency_key text NOT NULL,
    payload_hash text NOT NULL,
    task text NOT NULL,
    payload jsonb NOT NULL,
    amends text REFERENCES filings,
    received_at timestamptz NOT NULL,
    status text NOT NULL DEFAULT 'RECEIVED' CHECK (status IN ('RECEIVED', 'ACCEPTED', 'REFUSED'))
);

-- One row per acknowledged send. The primary key is what makes a repeat harmless.
CREATE TABLE IF NOT EXISTS sends (
    citizen text NOT NULL,
    idempotency_key text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('FILE', 'AMEND', 'REMIND')),
    payload_hash text NOT NULL,
    filing_id text NOT NULL REFERENCES filings DEFERRABLE INITIALLY DEFERRED,
    -- the filing an amendment or reminder was aimed at
    target_id text,
    received_at timestamptz NOT NULL,
    PRIMARY KEY (citizen, idempotency_key)
);

CREATE TABLE IF NOT EXISTS drafts (
    draft_id text PRIMARY KEY,
    filing_id text NOT NULL REFERENCES filings,
    proposed_outcome text NOT NULL,
    letter_text text NOT NULL,
    letter_lang text NOT NULL,
    reasons jsonb NOT NULL,
    drafted_by text NOT NULL,
    created_at timestamptz NOT NULL
);

-- At most one decision per filing, ever.
CREATE TABLE IF NOT EXISTS decisions (
    filing_id text PRIMARY KEY REFERENCES filings,
    signed jsonb NOT NULL,
    internal_note text
);

CREATE TABLE IF NOT EXISTS editions (
    task text PRIMARY KEY,
    edition text NOT NULL
);
INSERT INTO editions VALUES ('PF_WITHDRAWAL', '2026-A'), ('EXAM_FORM', '2026-A')
    ON CONFLICT DO NOTHING;

CREATE TABLE IF NOT EXISTS notices (
    notice_id text PRIMARY KEY,
    task text NOT NULL,
    new_edition text NOT NULL,
    published_at timestamptz NOT NULL,
    signed jsonb NOT NULL,
    UNIQUE (task, new_edition)
);

CREATE TABLE IF NOT EXISTS fault (
    name text PRIMARY KEY,
    times integer NOT NULL
);
