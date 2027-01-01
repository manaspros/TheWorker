-- From data version 13 to 14: saved work (docs/SAVED-WORK.md).

-- One job that may have a script of its own. `digest` is the one the person said yes to, `waiting`
-- one that waits for a yes, and `pending` one that a run saved and that counts only when that run is
-- proven. No words of the person are here: title and folder are read from the task.
CREATE TABLE saved_jobs (
  key TEXT PRIMARY KEY,                     -- a hash of what makes it the same job (core/saved.py)
  owner TEXT NOT NULL REFERENCES people(id),
  task_id TEXT NOT NULL,                    -- the schedule, or the latest task of the job
  made_in TEXT,                             -- the task whose run made the newest script
  digest TEXT,
  waiting TEXT,
  pending TEXT,
  pending_run TEXT,
  stopped TEXT CHECK (stopped IN ('refused','suspended','expired')),
  reason TEXT NOT NULL DEFAULT '',          -- our words
  tries INTEGER NOT NULL DEFAULT 0,         -- to make a script that stayed
  tried_proven INTEGER NOT NULL DEFAULT 0,  -- proven runs at the last try
  recent TEXT NOT NULL DEFAULT '',          -- of the script in use: 1 passed, 0 failed, newest last
  made_at TEXT NOT NULL,
  used_at TEXT
) STRICT;
