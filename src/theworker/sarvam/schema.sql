-- The spending ledger. What was called, what it cost and when; never what was said.
CREATE TABLE IF NOT EXISTS ledger (
    entry_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    -- The patterns leave no room for a sentence, a name or a phone number.
    product text NOT NULL CHECK (product ~ '^[a-z][a-z_]{0,39}$'),
    model text NOT NULL CHECK (model ~ '^[a-z][a-z0-9.:_-]{0,59}$'),
    purpose text NOT NULL CHECK (purpose ~ '^[A-Z][A-Z_]{0,39}$'),
    -- UNKNOWN: no clear answer came back, so the worst case stays counted.
    status text NOT NULL CHECK (status IN ('RESERVED', 'SETTLED', 'REFUSED', 'UNKNOWN', 'SEED')),
    reserved_inr numeric(12, 6) NOT NULL CHECK (reserved_inr >= 0),
    cost_inr numeric(12, 6) CHECK (cost_inr >= 0),
    request_id text CHECK (request_id ~ '^[A-Za-z0-9_-]{1,80}$'),
    http_status integer,
    reserved_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    settled_at timestamptz,
    CHECK ((status = 'RESERVED') = (cost_inr IS NULL))
);

-- A line is closed once. After that nobody who spends can lower it, and the amount held
-- while a call is open cannot be lowered at all.
CREATE OR REPLACE FUNCTION ledger_keep() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.status <> 'RESERVED' OR NEW.reserved_inr <> OLD.reserved_inr THEN
        RAISE EXCEPTION 'a ledger line cannot be rewritten'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER ledger_keep BEFORE UPDATE ON ledger
    FOR EACH ROW EXECUTE FUNCTION ledger_keep();

-- Rs 2.32 went on the probes in docs/research/sarvam.md before this ledger existed.
CREATE UNIQUE INDEX IF NOT EXISTS ledger_one_seed ON ledger (status) WHERE status = 'SEED';
INSERT INTO ledger (product, model, purpose, status, reserved_inr, cost_inr, settled_at)
VALUES ('probes', 'various', 'PROBES_BEFORE_LEDGER', 'SEED', 2.32, 2.32, clock_timestamp())
ON CONFLICT DO NOTHING;
