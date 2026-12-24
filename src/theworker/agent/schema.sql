-- One citizen's agent. Safe to apply again.
-- Business times (due_at, expires_at, at) follow the lab clock. Lease times are real time.

CREATE SEQUENCE IF NOT EXISTS fence_seq;

CREATE TABLE IF NOT EXISTS leases (
    resource text PRIMARY KEY,
    owner text NOT NULL,
    pid integer NOT NULL,
    fence bigint NOT NULL UNIQUE,
    until timestamptz NOT NULL
);

-- A worker's transaction names its lease in tw.resource and tw.fence. Every row it writes is
-- stamped with the fence, and a lease that has ended or moved on refuses the write (I10).
-- The API writes with no lease and leaves the stamp empty.
CREATE OR REPLACE FUNCTION stamp_fence() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    f bigint := nullif(current_setting('tw.fence', true), '')::bigint;
BEGIN
    IF f IS NOT NULL THEN
        PERFORM 1 FROM leases
            WHERE resource = current_setting('tw.resource', true) AND fence = f
              AND until > clock_timestamp()
            FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'stale fence' USING ERRCODE = 'TW001';
        END IF;
    END IF;
    NEW.fence := f;
    RETURN NEW;
END $$;

CREATE OR REPLACE FUNCTION refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% is append-only', TG_TABLE_NAME USING ERRCODE = 'TW002';
END $$;

CREATE OR REPLACE FUNCTION sha256_text(body text) RETURNS text LANGUAGE sql IMMUTABLE AS $$
    SELECT encode(sha256(convert_to(body, 'UTF8')), 'hex')
$$;

CREATE TABLE IF NOT EXISTS papers (
    paper_id text PRIMARY KEY,
    kind text NOT NULL,
    mime text NOT NULL,
    sha256 text NOT NULL,
    data bytea NOT NULL,
    fields jsonb NOT NULL,
    issued_on date,
    read_by text NOT NULL,
    added_at timestamptz NOT NULL,
    UNIQUE (kind, sha256)
);

CREATE TABLE IF NOT EXISTS cases (
    case_id text PRIMARY KEY,
    task text NOT NULL,
    lang text NOT NULL,
    brain text NOT NULL,
    heard text NOT NULL,
    said jsonb NOT NULL DEFAULT '{}',
    state text NOT NULL CHECK (state IN ('INTAKE', 'READING', 'NEEDS_INPUT', 'AWAITING_APPROVAL',
        'SENDING', 'UNCLEAR', 'FILED', 'REFUSED', 'FIXING', 'RULE_CHANGED', 'DONE', 'CANCELLED')),
    -- what the draft is for
    next_action text NOT NULL DEFAULT 'FILE' CHECK (next_action IN ('FILE', 'REFILE', 'AMEND')),
    draft jsonb,
    draft_complete boolean NOT NULL DEFAULT false,
    first_draft jsonb,
    field_sources jsonb NOT NULL DEFAULT '{}',
    warnings jsonb NOT NULL DEFAULT '[]',
    -- [{check, moves}] taken from this case's refusal letter
    fix_checks jsonb NOT NULL DEFAULT '[]',
    skips jsonb NOT NULL DEFAULT '[]',
    -- the send whose filing the office is looking at now
    filed_send_id text,
    filing_id text,
    receipt_decision_id text,
    receipt_outcome text CHECK (receipt_outcome = 'ACCEPTED'),
    rev bigint NOT NULL DEFAULT 0,
    fence bigint,
    created_at timestamptz NOT NULL,
    -- I5: no signed ACCEPTED decision, no DONE
    CHECK ((state = 'DONE') = (receipt_decision_id IS NOT NULL)),
    CHECK ((receipt_decision_id IS NULL) = (receipt_outcome IS NULL)),
    CHECK (state <> 'FILED' OR filing_id IS NOT NULL),
    CHECK (state <> 'AWAITING_APPROVAL' OR draft_complete)
);

CREATE OR REPLACE FUNCTION guard_case() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.state IN ('DONE', 'CANCELLED') AND NEW.state <> OLD.state THEN
        RAISE EXCEPTION 'case is closed' USING ERRCODE = 'TW003';
    END IF;
    NEW.rev := OLD.rev + 1;
    RETURN NEW;
END $$;

CREATE TABLE IF NOT EXISTS events (
    seq bigserial PRIMARY KEY,
    case_id text REFERENCES cases,
    at timestamptz NOT NULL,
    code text NOT NULL CHECK (code ~ '^[A-Z][A-Z0-9_]*$'),
    data jsonb NOT NULL DEFAULT '{}',
    fence bigint
);
CREATE INDEX IF NOT EXISTS events_by_case ON events (case_id, seq);

-- What the person changed on a draft, and the draft on both sides of the change.
CREATE TABLE IF NOT EXISTS case_edits (
    edit_id bigserial PRIMARY KEY,
    case_id text NOT NULL REFERENCES cases,
    move jsonb NOT NULL,
    via text NOT NULL CHECK (via IN ('MOVE', 'ANSWER')),
    at timestamptz NOT NULL
);

CREATE TABLE IF NOT EXISTS questions (
    question_id text PRIMARY KEY,
    case_id text NOT NULL REFERENCES cases,
    code text NOT NULL,
    field text,
    declaration text,
    doc text,
    status text NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'ANSWERED', 'VOID')),
    asked_at timestamptz NOT NULL,
    fence bigint
);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_question ON questions
    (case_id, code, coalesce(field, ''), coalesce(declaration, ''), coalesce(doc, ''))
    WHERE status = 'OPEN';

CREATE TABLE IF NOT EXISTS skills (
    skill_id text NOT NULL,
    version integer NOT NULL,
    body jsonb NOT NULL,
    status text NOT NULL CHECK (status IN
        ('draft', 'candidate', 'supported', 'expired', 'suspended', 'revoked')),
    origin text NOT NULL CHECK (origin IN ('learned', 'self_proposed', 'borrowed')),
    -- the peer's claim, kept apart from what was seen here
    claimed jsonb,
    author_key text NOT NULL,
    source_case text REFERENCES cases,
    created_at timestamptz NOT NULL,
    fence bigint,
    PRIMARY KEY (skill_id, version),
    CHECK ((origin = 'borrowed') = (claimed IS NOT NULL))
);

CREATE TABLE IF NOT EXISTS skill_pointers (
    skill_id text PRIMARY KEY,
    active_version integer NOT NULL,
    published_version integer,
    fence bigint,
    FOREIGN KEY (skill_id, active_version) REFERENCES skills (skill_id, version),
    FOREIGN KEY (skill_id, published_version) REFERENCES skills (skill_id, version)
);
-- The counts that the person saw when they agreed to share. Newer ones would show strangers the
-- day on which the office accepted something.
ALTER TABLE skill_pointers ADD COLUMN IF NOT EXISTS published_evidence jsonb NOT NULL DEFAULT '{}';

CREATE TABLE IF NOT EXISTS approvals (
    approval_id text PRIMARY KEY,
    action text NOT NULL CHECK (action IN
        ('FILE', 'REFILE', 'AMEND', 'ACTIVATE_SKILL', 'PUBLISH_SKILL')),
    -- canonical JSON, exactly what was shown and what would be sent
    payload text NOT NULL,
    payload_hash text NOT NULL CHECK (payload_hash = sha256_text(payload)),
    case_id text REFERENCES cases,
    skill_id text,
    skill_version integer,
    status text NOT NULL DEFAULT 'PENDING' CHECK (status IN
        ('PENDING', 'GRANTED', 'CONSUMED', 'DENIED', 'EXPIRED', 'SUPERSEDED')),
    created_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    granted_at timestamptz,
    consumed_at timestamptz,
    fence bigint,
    UNIQUE (approval_id, action, payload_hash),
    FOREIGN KEY (skill_id, skill_version) REFERENCES skills (skill_id, version),
    CHECK ((status = 'CONSUMED') = (consumed_at IS NOT NULL)),
    CHECK (status <> 'CONSUMED' OR (granted_at IS NOT NULL AND consumed_at < expires_at)),
    CHECK ((action IN ('FILE', 'REFILE', 'AMEND')) = (skill_id IS NULL)),
    CHECK (skill_id IS NOT NULL OR case_id IS NOT NULL)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_live_case_approval ON approvals (case_id)
    WHERE skill_id IS NULL AND status IN ('PENDING', 'GRANTED');
CREATE UNIQUE INDEX IF NOT EXISTS one_live_skill_approval
    ON approvals (skill_id, skill_version, action)
    WHERE skill_id IS NOT NULL AND status IN ('PENDING', 'GRANTED');

-- An approval moves forward once. What it names never changes (I2).
CREATE OR REPLACE FUNCTION guard_approval() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (NEW.approval_id, NEW.action, NEW.payload, NEW.payload_hash, NEW.expires_at)
       IS DISTINCT FROM (OLD.approval_id, OLD.action, OLD.payload, OLD.payload_hash, OLD.expires_at)
       OR NOT (NEW.status = OLD.status
            OR (OLD.status = 'PENDING' AND NEW.status IN
                ('GRANTED', 'DENIED', 'EXPIRED', 'SUPERSEDED'))
            OR (OLD.status = 'GRANTED' AND NEW.status IN ('CONSUMED', 'EXPIRED', 'SUPERSEDED')))
    THEN
        RAISE EXCEPTION 'approval cannot change like this' USING ERRCODE = 'TW004';
    END IF;
    RETURN NEW;
END $$;

CREATE TABLE IF NOT EXISTS peers (
    name text PRIMARY KEY,
    url text NOT NULL,
    public_key text NOT NULL
);

-- Requests this agent makes.
CREATE TABLE IF NOT EXISTS skill_requests (
    request_id text PRIMARY KEY,
    peer text NOT NULL REFERENCES peers,
    task text NOT NULL,
    status text NOT NULL DEFAULT 'QUEUED' CHECK (status IN
        ('QUEUED', 'ANSWERED', 'UNCLEAR', 'REJECTED')),
    outcome jsonb NOT NULL DEFAULT '[]',
    created_at timestamptz NOT NULL,
    fence bigint
);

-- Requests this agent has answered. A repeat gets the same bytes.
CREATE TABLE IF NOT EXISTS peer_log (
    request_id text PRIMARY KEY,
    requester_key text NOT NULL,
    request_hash text NOT NULL,
    response text NOT NULL,
    answered_at timestamptz NOT NULL
);

CREATE TABLE IF NOT EXISTS sends (
    send_id text PRIMARY KEY,
    kind text NOT NULL CHECK (kind IN ('FILE', 'REFILE', 'AMEND', 'REMIND', 'SKILL_REQUEST')),
    idempotency_key text NOT NULL UNIQUE,
    approval_id text UNIQUE,
    case_id text REFERENCES cases,
    request_id text UNIQUE REFERENCES skill_requests,
    target_filing_id text,
    -- canonical JSON; these bytes go on the wire
    body text NOT NULL,
    payload_hash text NOT NULL CHECK (payload_hash = sha256_text(body)),
    state text NOT NULL DEFAULT 'INTENT' CHECK (state IN
        ('INTENT', 'IN_FLIGHT', 'RECORDED', 'UNCLEAR', 'REJECTED', 'CANCELLED')),
    lookup_tries integer NOT NULL DEFAULT 0,
    connect_tries integer NOT NULL DEFAULT 0,
    ack jsonb,
    created_at timestamptz NOT NULL,
    fence bigint,
    -- the send is for the very action and bytes that were approved
    FOREIGN KEY (approval_id, kind, payload_hash)
        REFERENCES approvals (approval_id, action, payload_hash),
    CHECK ((kind IN ('FILE', 'REFILE', 'AMEND')) = (approval_id IS NOT NULL)),
    CHECK ((kind = 'SKILL_REQUEST') = (request_id IS NOT NULL)),
    CHECK ((kind = 'SKILL_REQUEST') = (case_id IS NULL)),
    CHECK ((kind IN ('AMEND', 'REMIND')) = (target_filing_id IS NOT NULL)),
    CHECK ((state = 'RECORDED') = (ack IS NOT NULL))
);
-- The person chose to send again without a clear lookup. Spent by the next request.
ALTER TABLE sends ADD COLUMN IF NOT EXISTS skip_lookup boolean NOT NULL DEFAULT false;
CREATE UNIQUE INDEX IF NOT EXISTS one_open_send ON sends (case_id)
    WHERE state IN ('INTENT', 'IN_FLIGHT', 'UNCLEAR');

CREATE OR REPLACE FUNCTION guard_send() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        -- I3: the approval is spent before the intent exists, in the same transaction
        IF NEW.approval_id IS NOT NULL AND NOT EXISTS
            (SELECT 1 FROM approvals WHERE approval_id = NEW.approval_id AND status = 'CONSUMED')
        THEN
            RAISE EXCEPTION 'approval is not spent' USING ERRCODE = 'TW005';
        END IF;
    ELSIF (NEW.send_id, NEW.kind, NEW.idempotency_key, NEW.approval_id, NEW.body,
           NEW.target_filing_id)
          IS DISTINCT FROM (OLD.send_id, OLD.kind, OLD.idempotency_key, OLD.approval_id, OLD.body,
           OLD.target_filing_id)
          OR (OLD.state IN ('RECORDED', 'REJECTED', 'CANCELLED') AND NEW.state <> OLD.state)
    THEN
        RAISE EXCEPTION 'send cannot change like this' USING ERRCODE = 'TW005';
    END IF;
    RETURN NEW;
END $$;

-- Only decisions whose signature, filing, key and payload hash were checked get here.
CREATE TABLE IF NOT EXISTS decisions (
    decision_id text PRIMARY KEY,
    case_id text NOT NULL REFERENCES cases,
    filing_id text NOT NULL UNIQUE,
    outcome text NOT NULL CHECK (outcome IN ('ACCEPTED', 'REFUSED')),
    signed jsonb NOT NULL,
    received_at timestamptz NOT NULL,
    fence bigint,
    UNIQUE (decision_id, case_id, outcome),
    CHECK (signed -> 'decision' ->> 'decision_id' = decision_id),
    CHECK (signed -> 'decision' ->> 'outcome' = outcome),
    CHECK (signed -> 'decision' ->> 'filing_id' = filing_id)
);

-- An office letter in the person's language, only to be shown. Nothing decides from it.
CREATE TABLE IF NOT EXISTS translations (
    decision_id text PRIMARY KEY REFERENCES decisions,
    lang text NOT NULL,
    text text NOT NULL,
    translated_by text NOT NULL,
    fence bigint
);

DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint
        WHERE conname = 'cases_receipt' AND conrelid = 'cases'::regclass) THEN
        ALTER TABLE cases ADD CONSTRAINT cases_receipt
            FOREIGN KEY (receipt_decision_id, case_id, receipt_outcome)
            REFERENCES decisions (decision_id, case_id, outcome);
        ALTER TABLE cases ADD CONSTRAINT cases_filed_send
            FOREIGN KEY (filed_send_id) REFERENCES sends (send_id);
    END IF;
END $$;

-- Every wait is a row (I9). `nudge` counts wake-ups, so that one that arrives while the timer is
-- being served is not lost when it is finished.
CREATE TABLE IF NOT EXISTS timers (
    timer_id text PRIMARY KEY,
    resource text NOT NULL,
    kind text NOT NULL,
    case_id text REFERENCES cases,
    data jsonb NOT NULL DEFAULT '{}',
    due_at timestamptz NOT NULL,
    status text NOT NULL DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'DONE', 'CANCELLED')),
    nudge integer NOT NULL DEFAULT 0,
    failures integer NOT NULL DEFAULT 0,
    fence bigint
);
CREATE UNIQUE INDEX IF NOT EXISTS one_pending_timer ON timers (resource, kind)
    WHERE status = 'PENDING';
CREATE INDEX IF NOT EXISTS timers_due ON timers (due_at) WHERE status = 'PENDING';

-- What each skill said about each payload, before anyone knew the outcome.
CREATE TABLE IF NOT EXISTS skill_runs (
    case_id text NOT NULL REFERENCES cases,
    skill_id text NOT NULL,
    version integer NOT NULL,
    payload_hash text NOT NULL,
    result text NOT NULL CHECK (result IN ('PASS', 'FAIL', 'CANNOT_TELL')),
    at timestamptz NOT NULL,
    fence bigint,
    PRIMARY KEY (case_id, skill_id, version, payload_hash),
    FOREIGN KEY (skill_id, version) REFERENCES skills (skill_id, version)
);

-- Local evidence. Counts are always recounted from here, so they cannot be claimed.
CREATE TABLE IF NOT EXISTS skill_evidence (
    skill_id text NOT NULL,
    version integer NOT NULL,
    decision_id text NOT NULL REFERENCES decisions,
    kind text NOT NULL CHECK (kind IN
        ('ACCEPTED_AFTER_PASS', 'CAUGHT_BEFORE_FILING', 'CONTRADICTED')),
    fence bigint,
    PRIMARY KEY (skill_id, version, decision_id, kind),
    FOREIGN KEY (skill_id, version) REFERENCES skills (skill_id, version)
);

CREATE OR REPLACE FUNCTION guard_skill() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.body IS DISTINCT FROM OLD.body THEN
        RAISE EXCEPTION 'a skill version never changes' USING ERRCODE = 'TW006';
    END IF;
    IF NEW.status = 'supported' AND NOT EXISTS (
        SELECT 1 FROM skill_evidence e JOIN decisions d USING (decision_id)
        WHERE e.skill_id = NEW.skill_id AND e.version = NEW.version
          AND e.kind = 'ACCEPTED_AFTER_PASS' AND d.outcome = 'ACCEPTED')
    THEN
        RAISE EXCEPTION 'supported needs an accepted filing' USING ERRCODE = 'TW006';
    END IF;
    RETURN NEW;
END $$;

CREATE TABLE IF NOT EXISTS notices (
    doc_hash text PRIMARY KEY,
    -- NULL unless the signature was good, so a forgery cannot take a real notice's place
    notice_id text UNIQUE,
    status text NOT NULL CHECK (status IN ('VERIFIED', 'IGNORED')),
    task text,
    new_edition text,
    signed jsonb,
    -- [{check, moves}]; empty when the notice could not be turned into a check
    checks jsonb NOT NULL DEFAULT '[]',
    seen_at timestamptz NOT NULL,
    fence bigint,
    CHECK ((status = 'VERIFIED') = (notice_id IS NOT NULL AND signed IS NOT NULL))
);
-- True only if `checks` is known to be all that the notice asks for (G03)
ALTER TABLE notices ADD COLUMN IF NOT EXISTS covered boolean NOT NULL DEFAULT false;

CREATE TABLE IF NOT EXISTS consents (
    consent_id text PRIMARY KEY,
    phone text NOT NULL,
    given_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    withdrawn_at timestamptz
);
CREATE UNIQUE INDEX IF NOT EXISTS one_live_consent ON consents ((true)) WHERE withdrawn_at IS NULL;

CREATE TABLE IF NOT EXISTS worker_runs (
    run_id text PRIMARY KEY,
    pid integer NOT NULL,
    started_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE IF NOT EXISTS lab_kills (
    kill_id bigserial PRIMARY KEY,
    point text NOT NULL CHECK (point IN ('BEFORE_INTENT', 'AFTER_INTENT', 'AFTER_REQUEST_SENT',
        'AFTER_REPLY', 'AFTER_RECORD', 'NOW')),
    kind text,
    armed boolean NOT NULL DEFAULT true,
    fired_pid integer
);

CREATE OR REPLACE TRIGGER a_guard BEFORE UPDATE ON cases
    FOR EACH ROW EXECUTE FUNCTION guard_case();
CREATE OR REPLACE TRIGGER a_guard BEFORE UPDATE ON approvals
    FOR EACH ROW EXECUTE FUNCTION guard_approval();
CREATE OR REPLACE TRIGGER a_guard BEFORE INSERT OR UPDATE ON sends
    FOR EACH ROW EXECUTE FUNCTION guard_send();
CREATE OR REPLACE TRIGGER a_guard BEFORE INSERT OR UPDATE ON skills
    FOR EACH ROW EXECUTE FUNCTION guard_skill();
CREATE OR REPLACE TRIGGER a_guard BEFORE UPDATE OR DELETE ON events
    FOR EACH ROW EXECUTE FUNCTION refuse_change();
CREATE OR REPLACE TRIGGER a_guard_all BEFORE TRUNCATE ON events
    FOR EACH STATEMENT EXECUTE FUNCTION refuse_change();
CREATE OR REPLACE TRIGGER a_guard BEFORE UPDATE OR DELETE ON decisions
    FOR EACH ROW EXECUTE FUNCTION refuse_change();

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['cases', 'questions', 'skills', 'skill_pointers', 'approvals',
        'skill_requests', 'sends', 'decisions', 'translations', 'timers', 'skill_runs',
        'skill_evidence', 'notices']
    LOOP
        EXECUTE format('CREATE OR REPLACE TRIGGER z_fence BEFORE INSERT OR UPDATE ON %I
            FOR EACH ROW EXECUTE FUNCTION stamp_fence()', t);
    END LOOP;
    CREATE OR REPLACE TRIGGER z_fence BEFORE INSERT ON events
        FOR EACH ROW EXECUTE FUNCTION stamp_fence();
END $$;
