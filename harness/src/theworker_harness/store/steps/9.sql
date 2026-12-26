-- From data version 8 to 9: which model did what, and trying a cheaper one first.

-- "Try this model first, and that one when its checks fail", for one kind of work in one folder. The
-- yes covers exactly what stands here, so another model or address is another row.
CREATE TABLE model_choices (
  id TEXT PRIMARY KEY,
  owner TEXT NOT NULL REFERENCES people(id),
  task_class TEXT NOT NULL,
  folder TEXT NOT NULL,
  first TEXT NOT NULL,                      -- core/models.py Known: engine, name, id, address
  usual TEXT NOT NULL,                      -- the same, of the model that goes on after a failure
  first_version TEXT,                       -- what each said it is; NULL until it has answered
  usual_version TEXT,
  limit_unit TEXT NOT NULL CHECK (limit_unit IN ('money','tokens','tries')), -- money: micro-dollars
  limit_value INTEGER NOT NULL CHECK (limit_value > 0),
  drawn_every INTEGER NOT NULL CHECK (drawn_every > 1), -- one task in so many starts with the usual
  status TEXT NOT NULL CHECK (status IN ('suggested','yes','no','stopped')),
  why TEXT NOT NULL,
  created_at TEXT NOT NULL,
  decided_by TEXT REFERENCES people(id),
  decided_at TEXT,
  ended_at TEXT,
  CHECK ((status = 'suggested') = (decided_by IS NULL)),
  CHECK ((status = 'stopped') = (ended_at IS NOT NULL))
) STRICT;
CREATE UNIQUE INDEX one_model_choice ON model_choices(owner, task_class, folder)
  WHERE status IN ('suggested','yes');
-- R3: what the person said yes to does not change, and what has ended does not come back.
CREATE TRIGGER model_choice_fixed BEFORE UPDATE ON model_choices
WHEN NEW.owner <> OLD.owner OR NEW.task_class <> OLD.task_class OR NEW.folder <> OLD.folder
  OR NEW.first <> OLD.first OR NEW.usual <> OLD.usual OR NEW.limit_unit <> OLD.limit_unit
  OR NEW.limit_value <> OLD.limit_value OR NEW.drawn_every <> OLD.drawn_every
  OR OLD.status IN ('no','stopped') OR (OLD.status = 'yes' AND NEW.status NOT IN ('yes','stopped'))
BEGIN SELECT RAISE(ABORT, 'R3: a model choice is as the person saw it'); END;

-- What was asked for. `runs.model` is what the engine said about itself, once it has started.
CREATE TABLE run_models (
  run_id TEXT PRIMARY KEY REFERENCES runs(id),
  asked TEXT,                               -- NULL: the engine's own default
  mixed INTEGER NOT NULL DEFAULT 0 CHECK (mixed IN (0,1)), -- two models answered: no evidence
  pick TEXT NOT NULL DEFAULT 'usual' CHECK (pick IN ('usual','first','drawn','after')),
  choice_id TEXT REFERENCES model_choices(id),
  CHECK ((pick = 'usual') = (choice_id IS NULL))
) STRICT;
CREATE INDEX runs_of_task ON runs(task_id);  -- to find the first try of a task

-- Models that the person knows of, for the engines whose config names only one. They can be
-- suggested, and none of them starts by itself. Prices: US dollars per million tokens, as typed.
CREATE TABLE model_list (
  engine TEXT NOT NULL,
  model TEXT NOT NULL,
  input REAL CHECK (input >= 0),
  cached REAL CHECK (cached >= 0),
  output REAL CHECK (output >= 0),
  added_at TEXT NOT NULL,
  PRIMARY KEY (engine, model),
  CHECK ((input IS NULL) = (cached IS NULL) AND (input IS NULL) = (output IS NULL))
) STRICT;

-- The commit a task began from, if its folder had no other changes, or why there is none. It says
-- which tasks could be done again as a test. No file is copied.
CREATE TABLE task_starts (
  task_id TEXT PRIMARY KEY REFERENCES tasks(id),
  commit_id TEXT,
  why_not TEXT,
  CHECK ((commit_id IS NULL) = (why_not IS NOT NULL))
) STRICT;
