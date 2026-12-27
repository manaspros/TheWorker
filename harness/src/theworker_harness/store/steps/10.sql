-- From data version 9 to 10: a searchable record of what was said, and forgetting (docs/MEMORY.md).

-- One row for each text that can be found again. The words themselves are in one text index per
-- person (context/records.py), whose rowid is `seq`. Triggers write these rows, so nothing that is
-- stored or deleted anywhere can pass the index by.
CREATE TABLE records (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,    -- never given twice
  owner TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('goal','person','agent','run','note','finding','kept')),
  ref TEXT NOT NULL,                        -- of the task, message, run, blob, finding or note
  work TEXT NOT NULL,                       -- the task or chat it belongs to
  said_by TEXT NOT NULL DEFAULT '',         -- the engine whose words these are; '': the person's
  at TEXT NOT NULL,
  bot_id TEXT NOT NULL DEFAULT '',
  project TEXT                              -- NULL until its words are in the index
) STRICT;
CREATE INDEX records_ref ON records(ref);
CREATE INDEX records_new ON records(owner, seq) WHERE project IS NULL;
CREATE INDEX records_owner ON records(owner, seq);
CREATE INDEX runs_of_chat ON runs(chat_id) WHERE chat_id IS NOT NULL;
CREATE TABLE records_gone (                 -- still in the index of this person, and shown to nobody
  seq INTEGER PRIMARY KEY,
  owner TEXT NOT NULL
) STRICT;
CREATE TRIGGER record_gone AFTER DELETE ON records WHEN OLD.project IS NOT NULL
BEGIN INSERT INTO records_gone(seq, owner) VALUES (OLD.seq, OLD.owner); END;

-- What an engine said is marked with the engine, and the built-in one with its model too: whoever
-- reads it later may be another provider.
CREATE TRIGGER record_goal AFTER INSERT ON tasks WHEN NEW.parent_id IS NULL
BEGIN
  INSERT INTO records(owner, kind, ref, work, at, bot_id)
  VALUES (NEW.owner, 'goal', NEW.id, NEW.id, NEW.created_at, coalesce(NEW.bot_id, ''));
END;
CREATE TRIGGER record_task_message AFTER INSERT ON messages
WHEN NEW.task_id IS NOT NULL AND NEW.role <> 'harness'
BEGIN
  INSERT INTO records(owner, kind, ref, work, said_by, at, bot_id)
  SELECT t.owner, NEW.role, NEW.id, t.id, CASE NEW.role WHEN 'person' THEN '' ELSE coalesce(
      (SELECT r.engine || CASE r.engine WHEN 'native' THEN '/' || coalesce(r.model, '') ELSE '' END
       FROM runs r WHERE r.task_id = t.id ORDER BY r.rowid DESC LIMIT 1), 'unknown') END,
    NEW.created_at, coalesce(t.bot_id, '')
  FROM tasks t WHERE t.id = NEW.task_id;
END;
CREATE TRIGGER record_chat_message AFTER INSERT ON messages
WHEN NEW.chat_id IS NOT NULL AND NEW.role <> 'harness'
BEGIN
  INSERT INTO records(owner, kind, ref, work, said_by, at, bot_id)
  SELECT c.owner, NEW.role, NEW.id, c.id, CASE NEW.role WHEN 'person' THEN ''
      ELSE coalesce(
      (SELECT r.engine || CASE r.engine WHEN 'native' THEN '/' || coalesce(r.model, '') ELSE '' END
       FROM runs r WHERE r.chat_id = c.id ORDER BY r.rowid DESC LIMIT 1), 'unknown') END,
    NEW.created_at, coalesce(c.bot_id, '')
  FROM chats c WHERE c.id = NEW.chat_id;
END;
-- The last words of a run of a task. In a chat they are a message already.
CREATE TRIGGER record_run AFTER UPDATE OF summary ON runs
WHEN NEW.task_id IS NOT NULL AND NEW.status = 'ok' AND trim(coalesce(NEW.summary, '')) <> ''
  AND NEW.summary IS NOT OLD.summary
BEGIN
  DELETE FROM records WHERE ref = NEW.id AND kind = 'run';
  INSERT INTO records(owner, kind, ref, work, said_by, at, bot_id)
  SELECT t.owner, 'run', NEW.id, t.id,
    NEW.engine || CASE NEW.engine WHEN 'native' THEN '/' || coalesce(NEW.model, '') ELSE '' END,
    coalesce(NEW.ended_at, NEW.started_at), coalesce(t.bot_id, '')
  FROM tasks t WHERE t.id = NEW.task_id;
END;
CREATE TRIGGER record_note AFTER INSERT ON blob_refs WHEN NEW.tool = 'note'
BEGIN
  INSERT INTO records(owner, kind, ref, work, said_by, at, bot_id)
  VALUES (NEW.owner, 'note', NEW.blob_id, NEW.scope, coalesce(
      (SELECT r.engine || CASE r.engine WHEN 'native' THEN '/' || coalesce(r.model, '') ELSE '' END
       FROM runs r WHERE r.task_id = NEW.scope OR r.chat_id = NEW.scope ORDER BY r.rowid DESC LIMIT 1),
      'unknown'),
    NEW.created_at, coalesce((SELECT bot_id FROM tasks WHERE id = NEW.scope),
      (SELECT bot_id FROM chats WHERE id = NEW.scope), ''));
END;
CREATE TRIGGER record_finding AFTER INSERT ON findings
BEGIN
  INSERT INTO records(owner, kind, ref, work, said_by, at, bot_id)
  VALUES (NEW.owner, 'finding', NEW.id, NEW.scope, 'any', NEW.created_at,
    coalesce((SELECT bot_id FROM tasks WHERE id = NEW.scope),
      (SELECT bot_id FROM chats WHERE id = NEW.scope), ''));
END;
CREATE TRIGGER record_task_deleted AFTER DELETE ON tasks
BEGIN DELETE FROM records WHERE ref = OLD.id AND kind = 'goal'; END;
CREATE TRIGGER record_message_deleted AFTER DELETE ON messages
BEGIN DELETE FROM records WHERE ref = OLD.id; END;
CREATE TRIGGER record_run_deleted AFTER DELETE ON runs
BEGIN DELETE FROM records WHERE ref = OLD.id; END;
CREATE TRIGGER record_note_deleted AFTER DELETE ON blob_refs WHEN OLD.tool = 'note'
BEGIN DELETE FROM records WHERE ref = OLD.blob_id AND work = OLD.scope AND kind = 'note'; END;
CREATE TRIGGER record_finding_deleted AFTER DELETE ON findings
BEGIN DELETE FROM records WHERE ref = OLD.id; END;

-- What was said before this version, in the order in which it was said.
INSERT INTO records(owner, kind, ref, work, said_by, at, bot_id)
SELECT * FROM (
  SELECT owner, 'goal', id, id, '', created_at AS at, coalesce(bot_id, '')
    FROM tasks WHERE parent_id IS NULL
  UNION ALL
  SELECT t.owner, m.role, m.id, t.id, CASE m.role WHEN 'person' THEN '' ELSE coalesce(
      (SELECT r.engine || CASE r.engine WHEN 'native' THEN '/' || coalesce(r.model, '') ELSE '' END
       FROM runs r WHERE r.task_id = t.id ORDER BY r.rowid DESC LIMIT 1), 'unknown') END,
    m.created_at, coalesce(t.bot_id, '')
    FROM messages m JOIN tasks t ON t.id = m.task_id WHERE m.role <> 'harness'
  UNION ALL
  SELECT c.owner, m.role, m.id, c.id, CASE m.role WHEN 'person' THEN ''
      ELSE coalesce(
      (SELECT r.engine || CASE r.engine WHEN 'native' THEN '/' || coalesce(r.model, '') ELSE '' END
       FROM runs r WHERE r.chat_id = c.id ORDER BY r.rowid DESC LIMIT 1), 'unknown') END,
    m.created_at, coalesce(c.bot_id, '')
    FROM messages m JOIN chats c ON c.id = m.chat_id WHERE m.role <> 'harness'
  UNION ALL
  SELECT t.owner, 'run', r.id, t.id,
    r.engine || CASE r.engine WHEN 'native' THEN '/' || coalesce(r.model, '') ELSE '' END,
    coalesce(r.ended_at, r.started_at), coalesce(t.bot_id, '')
    FROM runs r JOIN tasks t ON t.id = r.task_id
    WHERE r.status = 'ok' AND trim(coalesce(r.summary, '')) <> ''
  UNION ALL
  SELECT b.owner, 'note', b.blob_id, b.scope, coalesce(
      (SELECT r.engine || CASE r.engine WHEN 'native' THEN '/' || coalesce(r.model, '') ELSE '' END
       FROM runs r WHERE r.task_id = b.scope OR r.chat_id = b.scope ORDER BY r.rowid DESC LIMIT 1),
      'unknown'),
    b.created_at, coalesce((SELECT bot_id FROM tasks WHERE id = b.scope),
      (SELECT bot_id FROM chats WHERE id = b.scope), '')
    FROM blob_refs b WHERE b.tool = 'note'
  UNION ALL
  SELECT f.owner, 'finding', f.id, f.scope, 'any', f.created_at,
    coalesce((SELECT bot_id FROM tasks WHERE id = f.scope),
      (SELECT bot_id FROM chats WHERE id = f.scope), '')
    FROM findings f
) ORDER BY at;

-- Forgetting (core/forget.py). What is named here goes in this very transaction, which leaves the
-- table empty. A proof and a wake go only with their task, never alone.
CREATE TABLE forgetting (
  kind TEXT NOT NULL,                       -- task, chat, run, call, connection, person and others
  id TEXT NOT NULL,
  PRIMARY KEY (kind, id)
) STRICT;
DROP TRIGGER proofs_kept;
CREATE TRIGGER proofs_kept BEFORE DELETE ON proofs
WHEN NOT EXISTS (SELECT 1 FROM forgetting WHERE kind = 'task' AND id = OLD.task_id)
BEGIN SELECT RAISE(ABORT, 'proofs are kept'); END;
DROP TRIGGER wake_delete;
CREATE TRIGGER wake_delete BEFORE DELETE ON wakes
WHEN NOT EXISTS (SELECT 1 FROM forgetting WHERE kind = 'task' AND id = OLD.task_id)
BEGIN SELECT RAISE(ABORT, 'wakes are kept'); END;

-- Who manages the accounts of a hosted server. Until now it was the oldest account, so the next one
-- would have become it as soon as that one was forgotten.
ALTER TABLE people ADD COLUMN server_admin INTEGER NOT NULL DEFAULT 0 CHECK (server_admin IN (0,1));
CREATE UNIQUE INDEX people_admin ON people(server_admin) WHERE server_admin = 1;
UPDATE people SET server_admin = 1 WHERE id =
  (SELECT id FROM people WHERE id <> 'local' ORDER BY created_at, rowid LIMIT 1);

-- What a forget still has to do, written with the deleting itself, so that it goes on after a crash.
CREATE TABLE forget_todo (
  id INTEGER PRIMARY KEY,
  what TEXT NOT NULL CHECK (what IN ('file','log','database','journal')),
  path TEXT,                                -- of the file or folder
  repo TEXT,                                -- where git knows this folder
  ids TEXT                                  -- a list of ids whose lines go from the logs
) STRICT;

-- What a person wrote down with `worker remember`. The record finds it like everything else.
CREATE TABLE notes (
  id TEXT PRIMARY KEY,
  owner TEXT NOT NULL,
  folder TEXT NOT NULL,
  text TEXT NOT NULL,
  created_at TEXT NOT NULL
) STRICT;
CREATE TRIGGER record_kept AFTER INSERT ON notes
BEGIN
  INSERT INTO records(owner, kind, ref, work, at)
  VALUES (NEW.owner, 'kept', NEW.id, NEW.id, NEW.created_at);
END;
CREATE TRIGGER record_kept_deleted AFTER DELETE ON notes
BEGIN DELETE FROM records WHERE ref = OLD.id; END;

-- Tasks and chats that used a service whose connection was forgotten, with its calls. What an agent
-- wrote there since then may repeat what the service showed, so it is still kept from others. It
-- does not say which service.
CREATE TABLE used_service (
  work TEXT PRIMARY KEY,                    -- the task or chat
  at TEXT NOT NULL                          -- the first time
) STRICT;

-- What forgotten work used, so that forgetting gives back no money and no tokens (core/used_up.py).
-- Bare amounts: no text, and no id of what was forgotten.
CREATE TABLE forgotten_use (
  what TEXT NOT NULL CHECK (what IN ('run','ask')),
  at TEXT NOT NULL,                         -- the midnight before it, or its time while task_id stands
  owner TEXT,                               -- NULL: forgotten too
  engine TEXT NOT NULL,
  tokens INTEGER NOT NULL,
  known INTEGER NOT NULL CHECK (known IN (0,1)), -- the tokens were counted
  cost_microusd INTEGER,                    -- NULL means unknown
  outside INTEGER NOT NULL DEFAULT 0 CHECK (outside IN (0,1)), -- paid from the limit for outside
  copy INTEGER NOT NULL DEFAULT 0 CHECK (copy IN (0,1)),       -- and from the one for copies
  most_tokens INTEGER,                      -- of a question: what it is charged if its use is unknown
  most INTEGER,                             -- the same, in micro-dollars
  task_id TEXT REFERENCES tasks(id)         -- a task that asked and is still here: its limits pay
) STRICT;
CREATE INDEX forgotten_use_at ON forgotten_use(at);
CREATE INDEX forgotten_use_task ON forgotten_use(task_id) WHERE task_id IS NOT NULL;
-- What forgotten tries of a trial that goes on used, for the limit on its loss.
CREATE TABLE forgotten_tries (
  choice_id TEXT NOT NULL REFERENCES model_choices(id),
  pick TEXT NOT NULL CHECK (pick IN ('first','drawn')),
  used INTEGER,                             -- in the unit of that limit; NULL means unknown
  judged INTEGER NOT NULL CHECK (judged IN (0,1)), -- by its checks, and it was the model of the trial
  proven INTEGER NOT NULL CHECK (proven IN (0,1)),
  cut_off INTEGER NOT NULL CHECK (cut_off IN (0,1))
) STRICT;
CREATE INDEX forgotten_tries_of ON forgotten_tries(choice_id);
