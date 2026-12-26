-- From data version 7 to 8: questions about a task or a session, which it never hears of
-- (docs/ASK.md). A question is no run: `runs` stays as it is, and what a question used is added
-- wherever runs are added up.
CREATE TABLE asks (
  id TEXT PRIMARY KEY,
  owner TEXT NOT NULL REFERENCES people(id),
  asked_by TEXT NOT NULL CHECK (asked_by IN ('person','agent')),
  run_id TEXT REFERENCES runs(id),          -- the run that asked; NULL: the person, or from outside
  task_id TEXT REFERENCES tasks(id),        -- that run's task, whose limits pay
  about_task TEXT REFERENCES tasks(id),
  about TEXT,                               -- a session outside: claude:ID, claude:ID/AGENT, codex:ID
  outside INTEGER NOT NULL DEFAULT 0 CHECK (outside IN (0,1)), -- paid from the limit for outside
  question TEXT NOT NULL,
  way TEXT CHECK (way IN ('state','finding','reader','copy','notice')),
  status TEXT NOT NULL CHECK (status IN ('asked','running','answered','not_said','refused','failed')),
  step INTEGER,                             -- of the one asked about, when it was asked
  step_at TEXT,
  answer TEXT NOT NULL DEFAULT '{}',        -- text, quotes, changed files, why
  engine TEXT,                              -- NULL: no model was started, so nothing was used
  engine_version TEXT,
  model TEXT,
  usage TEXT NOT NULL DEFAULT '{}',         -- types.Usage
  cost_microusd INTEGER,                    -- NULL means unknown
  created_at TEXT NOT NULL,
  until TEXT NOT NULL,                      -- still open after this: its process died
  ended_at TEXT,
  CHECK ((about_task IS NULL) <> (about IS NULL)),
  CHECK ((ended_at IS NULL) = (status IN ('asked','running')))
) STRICT;
CREATE INDEX asks_created ON asks(created_at);
CREATE INDEX asks_about ON asks(about_task) WHERE about_task IS NOT NULL;
CREATE INDEX asks_run ON asks(run_id) WHERE run_id IS NOT NULL;
CREATE TRIGGER asks_ended BEFORE UPDATE ON asks WHEN OLD.ended_at IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'an answered question is fixed'); END;
