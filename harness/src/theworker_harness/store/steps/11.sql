-- From data version 10 to 11: names that mean the same (docs/MEMORY.md).

-- "invoices is also called billing", inside one folder of one person. It counts when a person said
-- so. What an agent proposed waits for that. A pair that the person refused or took back is kept, so
-- that no agent proposes it again.
CREATE TABLE same_names (
  id TEXT PRIMARY KEY,
  owner TEXT NOT NULL,
  folder TEXT NOT NULL,                     -- the project, as in `notes`
  bot_id TEXT NOT NULL DEFAULT '',          -- through which bot it was proposed. '': none
  name TEXT NOT NULL,
  other TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('proposed','yes','no')),
  work TEXT,                                -- the task or chat whose agent proposed it
  created_at TEXT NOT NULL,
  decided_at TEXT                           -- when the person said yes or no
) STRICT;
CREATE INDEX same_names_of ON same_names(owner, folder);
