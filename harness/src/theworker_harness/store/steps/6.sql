-- From data version 5 to 6: setting up a bot, and code mode.
-- `schema.sql` is version 5 and stays as it is. New data runs it and then every step, older data
-- only the steps it misses, so both end the same. One step per version, never changed once shipped.

-- A test of a connection is a call without a run (docs/BOT-SETUP.md, 4). SQLite cannot loosen a
-- column, so the table is made again. The rowid is kept: it is the order of the record.
CREATE TABLE calls_6 (                      -- every use of a connection, and its record
  id TEXT PRIMARY KEY,
  connection_id TEXT NOT NULL REFERENCES connections(id),
  epoch INTEGER NOT NULL,
  mode TEXT NOT NULL,
  actor TEXT NOT NULL REFERENCES people(id),
  run_id TEXT REFERENCES runs(id),
  task_id TEXT REFERENCES tasks(id),
  chat_id TEXT REFERENCES chats(id),
  tool TEXT NOT NULL,
  args_secret TEXT,                         -- in secrets, until the call has ended
  args_hash TEXT NOT NULL,
  args_shown TEXT NOT NULL,                 -- cleaned, for cards and the record
  status TEXT NOT NULL CHECK (status IN
    ('asked','needs_sign_in','needs_approval','ready','sent','ok','error','unknown','cancelled')),
  sign_in_id TEXT REFERENCES sign_ins(id),
  decided_by TEXT REFERENCES people(id),
  decided_at TEXT,
  detail TEXT,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  sent_at TEXT,
  ended_at TEXT,
  test INTEGER NOT NULL DEFAULT 0 CHECK (test IN (0,1)), -- asked by a person, not by a run
  CHECK (CASE test WHEN 1 THEN run_id IS NULL AND task_id IS NULL AND chat_id IS NULL
    ELSE run_id IS NOT NULL AND (task_id IS NULL) <> (chat_id IS NULL) END)
) STRICT;
INSERT INTO calls_6(rowid, id, connection_id, epoch, mode, actor, run_id, task_id, chat_id, tool,
  args_secret, args_hash, args_shown, status, sign_in_id, decided_by, decided_at, detail,
  created_at, expires_at, sent_at, ended_at)
SELECT rowid, id, connection_id, epoch, mode, actor, run_id, task_id, chat_id, tool,
  args_secret, args_hash, args_shown, status, sign_in_id, decided_by, decided_at, detail,
  created_at, expires_at, sent_at, ended_at FROM calls ORDER BY rowid;
DROP TABLE calls;
ALTER TABLE calls_6 RENAME TO calls;
CREATE INDEX calls_open ON calls(status) WHERE ended_at IS NULL;
-- R15: a call is sent once, as it was shown, and an ended call stays ended.
CREATE TRIGGER call_once BEFORE UPDATE ON calls
WHEN OLD.ended_at IS NOT NULL
  -- A call the server refused for lack of a sign-in never ran: it goes back with sent_at cleared.
  OR (OLD.sent_at IS NOT NULL AND NOT (NEW.status = 'needs_sign_in' AND NEW.sent_at IS NULL)
    AND (NEW.status IN ('asked','needs_sign_in','needs_approval','ready')
      OR NEW.sent_at IS NOT OLD.sent_at))
  OR NEW.args_hash <> OLD.args_hash OR NEW.tool <> OLD.tool OR NEW.actor <> OLD.actor
  OR NEW.connection_id <> OLD.connection_id OR NEW.epoch <> OLD.epoch OR NEW.test <> OLD.test
BEGIN SELECT RAISE(ABORT, 'R15: this call cannot be changed or sent again'); END;

-- Where a service takes its key: bearer, header:<Name>, or address, where {key} stands for it.
ALTER TABLE connections ADD COLUMN key_in TEXT NOT NULL DEFAULT 'bearer';

-- A program as a service. Its connection has the url program:<digest>, so another command is
-- another address and needs a new epoch. It runs only while `approved` is that same digest.
CREATE TABLE commands (
  connection_id TEXT PRIMARY KEY REFERENCES connections(id),
  command TEXT NOT NULL,                    -- everything a person approves, as JSON
  digest TEXT NOT NULL,                     -- of `command`
  approved TEXT,
  approved_by TEXT REFERENCES people(id),
  approved_at TEXT
) STRICT;

CREATE TABLE connection_tests (             -- what a person tried, and what came of it
  id TEXT PRIMARY KEY,
  connection_id TEXT NOT NULL REFERENCES connections(id),
  epoch INTEGER NOT NULL,
  person TEXT NOT NULL REFERENCES people(id),
  tool TEXT,                                -- NULL: only whether it answers, and with what tools
  call_id TEXT REFERENCES calls(id),
  passed INTEGER NOT NULL CHECK (passed IN (0,1)),
  reason TEXT NOT NULL,                     -- one word for code; `said` and `next` for a person
  said TEXT NOT NULL,
  next TEXT,
  tools INTEGER,                            -- how many the service offers
  result TEXT,                              -- cleaned; only for the person who tried
  took_ms INTEGER NOT NULL,
  at TEXT NOT NULL
) STRICT;
CREATE INDEX tests_of ON connection_tests(connection_id);

CREATE TABLE bot_skills (                   -- beside the skills of the whole installation
  bot_id TEXT NOT NULL REFERENCES bots(id),
  name TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('on','waits')), -- waits: until an admin decides
  digest TEXT NOT NULL,                     -- of a bot file it may name one that is not here
  origin TEXT NOT NULL DEFAULT '',
  added_by TEXT NOT NULL REFERENCES people(id),
  added_at TEXT NOT NULL,
  PRIMARY KEY (bot_id, name, state)
) STRICT;

-- Who named `probe_at`: the provider, or our own steps between tries.
ALTER TABLE engine_pauses ADD COLUMN probe_by TEXT NOT NULL DEFAULT 'us'
  CHECK (probe_by IN ('us','provider'));

-- === Code mode (docs/CODE-MODE.md). Its builder owns what stands between these two marks. ===
ALTER TABLE bots ADD COLUMN code_mode INTEGER NOT NULL DEFAULT 0 CHECK (code_mode IN (0,1));
CREATE TABLE programs (                     -- a program of an engine; its saved state is in secrets
  id TEXT PRIMARY KEY,
  bot_id TEXT NOT NULL REFERENCES bots(id),
  actor TEXT NOT NULL REFERENCES people(id),
  run_id TEXT NOT NULL REFERENCES runs(id),
  task_id TEXT REFERENCES tasks(id),
  chat_id TEXT REFERENCES chats(id),
  code TEXT NOT NULL,                       -- cleaned, for the card
  status TEXT NOT NULL CHECK (status IN ('running','waiting','going','over')),
  call_id TEXT REFERENCES calls(id),        -- the call it is at
  links TEXT NOT NULL,                      -- connection id -> epoch, as at its start
  accounts TEXT NOT NULL DEFAULT '{}',      -- connection id -> the sign-in it has used
  log TEXT NOT NULL DEFAULT '[]',           -- cleaned: the calls it made
  cards INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  alive_at TEXT NOT NULL,
  ended_at TEXT,
  CHECK ((task_id IS NULL) <> (chat_id IS NULL)),
  CHECK ((status = 'over') = (ended_at IS NOT NULL))
) STRICT;
CREATE UNIQUE INDEX one_program ON programs(coalesce(task_id, chat_id)) WHERE ended_at IS NULL;
CREATE INDEX programs_call ON programs(call_id);
CREATE TRIGGER program_over BEFORE UPDATE ON programs WHEN OLD.ended_at IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'HM05: an ended program does not go on'); END;
-- === End of code mode ===
