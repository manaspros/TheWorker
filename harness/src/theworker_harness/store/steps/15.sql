-- From data version 14 to 15: does a skill help? (docs/SKILLS.md)

-- One measurement of one version of a skill. Numbers and our own words only.
CREATE TABLE skill_measures (
  id TEXT PRIMARY KEY,
  owner TEXT NOT NULL REFERENCES people(id),
  digest TEXT NOT NULL,                     -- the measured bytes; another version has none
  state TEXT NOT NULL CHECK (state IN ('running','done','stopped','failed')),
  why TEXT NOT NULL DEFAULT '',             -- our words
  planned INTEGER NOT NULL,                 -- runs
  limit_tokens INTEGER NOT NULL,
  made_at TEXT NOT NULL,
  ended_at TEXT
) STRICT;

-- One run in a copy that was thrown away, with or without the skill.
CREATE TABLE skill_trials (
  measure_id TEXT NOT NULL REFERENCES skill_measures(id),
  number INTEGER NOT NULL,                  -- in the order they ran
  task_id TEXT NOT NULL,
  model TEXT NOT NULL,                      -- engine, or engine:model
  pair INTEGER NOT NULL,                    -- the run with and the run without of one repetition
  with_skill INTEGER NOT NULL CHECK (with_skill IN (0,1)),
  passed INTEGER CHECK (passed IN (0,1)),   -- NULL: it does not count
  loaded INTEGER NOT NULL DEFAULT 0,        -- the skill's text was read
  tokens INTEGER NOT NULL DEFAULT 0,
  cached INTEGER NOT NULL DEFAULT 0,
  reported INTEGER NOT NULL DEFAULT 0,      -- 0: the engine gave no count
  microusd INTEGER,                         -- NULL: unknown
  seconds REAL NOT NULL DEFAULT 0,
  at TEXT NOT NULL,
  PRIMARY KEY (measure_id, number)
) STRICT;

-- A version that hurt with a model, and that the person agreed not to offer to it.
CREATE TABLE skill_left_out (
  digest TEXT NOT NULL,
  model TEXT NOT NULL,                      -- engine, or engine:model
  at TEXT NOT NULL,
  PRIMARY KEY (digest, model)
) STRICT;
