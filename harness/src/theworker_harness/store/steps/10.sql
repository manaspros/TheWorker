-- From data version 9 to 10: a searchable record of what was said, and forgetting (docs/MEMORY.md).

-- One row for each text that can be found again. The words themselves are in one text index per
-- person (context/records.py), whose rowid is `seq`. Triggers write these rows, so nothing that is
-- stored or deleted anywhere can pass the index by.
CREATE TABLE records (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,    -- never given twice
  owner TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('goal','person','agent','run','note','finding')),
  ref TEXT NOT NULL,                        -- of the task, message, run, blob or finding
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

-- A notebook of decisions: single values that a person said, with what replaced them.
CREATE TABLE facts (
  id TEXT PRIMARY KEY,
  owner TEXT NOT NULL,
  project TEXT NOT NULL DEFAULT '',         -- a folder; '': everywhere. Never NULL, as two NULLs differ
  bot_id TEXT NOT NULL DEFAULT '',          -- a bot that others use too; '': the person's own work
  name TEXT NOT NULL,                       -- as the person wrote it
  key TEXT NOT NULL,                        -- the same in one spelling
  relation TEXT NOT NULL CHECK (relation IN ('is','decided','depends_on')),
  value TEXT NOT NULL,
  source_ref TEXT NOT NULL DEFAULT '',      -- the message or task that it was said in, if any
  true_from TEXT,
  true_to TEXT,                             -- it has an end, so it is past
  learned_at TEXT NOT NULL,
  closed_at TEXT,
  closed_why TEXT CHECK (closed_why IN ('replaced','wrong')),
  closed_by TEXT REFERENCES facts(id) DEFERRABLE INITIALLY DEFERRED, -- NULL: that one was forgotten
  CHECK ((closed_at IS NULL) = (closed_why IS NULL)),
  CHECK (closed_at IS NOT NULL OR closed_by IS NULL)
) STRICT;
CREATE UNIQUE INDEX facts_present ON facts(owner, project, bot_id, key, relation)
  WHERE closed_at IS NULL AND true_to IS NULL;
CREATE INDEX facts_source ON facts(source_ref) WHERE source_ref <> '';
CREATE TRIGGER facts_fixed BEFORE UPDATE ON facts
WHEN NEW.id <> OLD.id OR NEW.owner <> OLD.owner OR NEW.project <> OLD.project
  OR NEW.bot_id <> OLD.bot_id OR NEW.name <> OLD.name OR NEW.key <> OLD.key
  OR NEW.relation <> OLD.relation OR NEW.value <> OLD.value OR NEW.source_ref <> OLD.source_ref
  OR NEW.true_from IS NOT OLD.true_from OR NEW.true_to IS NOT OLD.true_to
  OR NEW.learned_at <> OLD.learned_at
BEGIN SELECT RAISE(ABORT, 'a fact is replaced, never changed'); END;
-- A fact goes with its source. What it had replaced stays closed: nobody said that it holds again.
CREATE TRIGGER fact_deleted BEFORE DELETE ON facts
BEGIN UPDATE facts SET closed_by = NULL WHERE closed_by = OLD.id; END;
CREATE TRIGGER fact_message_deleted AFTER DELETE ON messages
BEGIN DELETE FROM facts WHERE source_ref = OLD.id; END;
CREATE TRIGGER fact_task_deleted AFTER DELETE ON tasks
BEGIN DELETE FROM facts WHERE source_ref = OLD.id; END;
