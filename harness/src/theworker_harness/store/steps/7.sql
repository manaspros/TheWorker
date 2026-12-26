-- From data version 6 to 7: which model did what.

-- What was asked for. `runs.model` is what the engine said about itself, once it has started.
CREATE TABLE run_models (
  run_id TEXT PRIMARY KEY REFERENCES runs(id),
  asked TEXT,                               -- NULL: the engine's own default
  mixed INTEGER NOT NULL DEFAULT 0 CHECK (mixed IN (0,1)) -- two models answered: no evidence
) STRICT;
CREATE INDEX runs_of_task ON runs(task_id);  -- to find the first try of a task
