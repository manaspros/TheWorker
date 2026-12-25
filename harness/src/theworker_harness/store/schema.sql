-- Times are UTC ISO-8601 text with a trailing Z. Money is integer micro-USD. JSON is canonical text.

CREATE TABLE people (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  password_hash TEXT,                       -- hosted only
  created_at TEXT NOT NULL
) STRICT;

CREATE TABLE tasks (
  id TEXT PRIMARY KEY,
  owner TEXT NOT NULL REFERENCES people(id),
  parent_id TEXT REFERENCES tasks(id),
  title TEXT NOT NULL,
  goal TEXT NOT NULL,
  task_class TEXT NOT NULL DEFAULT 'general',
  workspace TEXT NOT NULL,
  bot_id TEXT REFERENCES bots(id),
  engine TEXT NOT NULL DEFAULT 'auto',
  model TEXT,
  access TEXT NOT NULL DEFAULT 'read_only' CHECK (access IN ('read_only','workspace_write','full')),
  contract TEXT NOT NULL,                   -- types.Contract
  contract_hash TEXT NOT NULL DEFAULT '',   -- of that text; a proof names the same hash
  limits TEXT NOT NULL,                     -- types.Limits
  status TEXT NOT NULL CHECK (status IN
    ('running','waiting_wake','waiting_on','done','failed','cancelled','expired')),
  waiting_kind TEXT CHECK (waiting_kind IN ('person','approval','budget','event','subtasks','connection','engine')),
  waiting_on TEXT,
  next_wake_id TEXT REFERENCES wakes(id) DEFERRABLE INITIALLY DEFERRED,
  proof_id TEXT REFERENCES proofs(id) DEFERRABLE INITIALLY DEFERRED,
  lease_owner TEXT,
  lease_until TEXT,
  fence INTEGER NOT NULL DEFAULT 0,
  attempts INTEGER NOT NULL DEFAULT 0,
  no_progress INTEGER NOT NULL DEFAULT 0,
  progress_hash TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  CHECK ((status IN ('waiting_wake','waiting_on')) = (next_wake_id IS NOT NULL)),
  CHECK ((status = 'waiting_on') = (waiting_kind IS NOT NULL)),
  CHECK ((status = 'running') = (lease_owner IS NOT NULL AND lease_until IS NOT NULL)),
  CHECK ((status = 'done') = (proof_id IS NOT NULL))
) STRICT;
CREATE INDEX tasks_owner ON tasks(owner, updated_at);

CREATE TABLE task_deps (
  task_id TEXT NOT NULL REFERENCES tasks(id),
  needs_id TEXT NOT NULL REFERENCES tasks(id),
  PRIMARY KEY (task_id, needs_id),
  CHECK (task_id <> needs_id)
) STRICT;

CREATE TABLE wakes (
  id TEXT PRIMARY KEY,
  task_id TEXT NOT NULL REFERENCES tasks(id) DEFERRABLE INITIALLY DEFERRED,
  occurrence_key TEXT NOT NULL UNIQUE,
  kind TEXT NOT NULL CHECK (kind IN ('start','retry','proposed','schedule','check_back','event','manual')),
  reason TEXT NOT NULL,
  rule TEXT,                                -- RFC 5545 RRULE for repeating work
  tz TEXT NOT NULL DEFAULT 'UTC',
  due_at TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','fired','cancelled')),
  created_at TEXT NOT NULL,
  fired_at TEXT
) STRICT;
CREATE UNIQUE INDEX one_pending_wake ON wakes(task_id) WHERE status = 'pending';
CREATE INDEX wakes_due ON wakes(due_at) WHERE status = 'pending';

CREATE TABLE runs (
  id TEXT PRIMARY KEY,
  task_id TEXT REFERENCES tasks(id),
  chat_id TEXT REFERENCES chats(id),
  fence INTEGER NOT NULL DEFAULT 0,
  engine TEXT NOT NULL,
  engine_version TEXT,
  model TEXT,
  engine_session TEXT,
  status TEXT NOT NULL CHECK (status IN ('running','ok','error','cancelled','timeout','lost')),
  exit_code INTEGER,
  summary TEXT,
  usage TEXT NOT NULL DEFAULT '{}',         -- types.Usage
  cost_microusd INTEGER,                    -- NULL means unknown
  started_at TEXT NOT NULL,
  ended_at TEXT,
  CHECK ((task_id IS NULL) <> (chat_id IS NULL))
) STRICT;

CREATE TABLE proofs (
  id TEXT PRIMARY KEY,
  task_id TEXT NOT NULL REFERENCES tasks(id),
  run_id TEXT REFERENCES runs(id),
  contract_hash TEXT NOT NULL,
  passed INTEGER NOT NULL CHECK (passed IN (0,1)),
  results TEXT NOT NULL,                    -- list of types.CheckResult
  created_at TEXT NOT NULL
) STRICT;

CREATE TABLE approvals (
  id TEXT PRIMARY KEY,
  task_id TEXT NOT NULL REFERENCES tasks(id),
  action TEXT NOT NULL,
  payload TEXT NOT NULL,
  payload_hash TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('asked','approved','denied','used','expired')),
  asked_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  decided_by TEXT REFERENCES people(id),
  decided_at TEXT,
  used_at TEXT
) STRICT;

CREATE TABLE chats (
  id TEXT PRIMARY KEY,
  owner TEXT NOT NULL REFERENCES people(id),
  bot_id TEXT REFERENCES bots(id),
  title TEXT NOT NULL,
  engine TEXT NOT NULL,
  model TEXT,
  workspace TEXT NOT NULL,
  engine_session TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
) STRICT;

CREATE TABLE messages (
  id TEXT PRIMARY KEY,
  chat_id TEXT REFERENCES chats(id),
  task_id TEXT REFERENCES tasks(id),
  role TEXT NOT NULL CHECK (role IN ('person','agent','harness')),
  text TEXT NOT NULL,
  created_at TEXT NOT NULL,
  CHECK ((task_id IS NULL) <> (chat_id IS NULL))
) STRICT;

-- What people watch: append-only.
CREATE TABLE events (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL,
  owner TEXT NOT NULL,
  task_id TEXT,
  chat_id TEXT,
  run_id TEXT,
  type TEXT NOT NULL,
  data TEXT NOT NULL
) STRICT;
CREATE INDEX events_task ON events(task_id, seq);
CREATE INDEX events_chat ON events(chat_id, seq);

-- Context store.
CREATE TABLE blobs (
  id TEXT PRIMARY KEY,                      -- sha256 of the text
  text TEXT NOT NULL,
  created_at TEXT NOT NULL
) STRICT;
CREATE TABLE blob_refs (                    -- who may recall a blob
  blob_id TEXT NOT NULL REFERENCES blobs(id),
  owner TEXT NOT NULL,
  scope TEXT NOT NULL,                      -- task or chat id
  tool TEXT NOT NULL,
  args TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (blob_id, scope, tool, args)
) STRICT;
CREATE TABLE findings (
  id TEXT PRIMARY KEY,
  owner TEXT NOT NULL,
  workspace TEXT NOT NULL,
  scope TEXT NOT NULL,
  question TEXT NOT NULL,
  answer TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('found','absent','unsure')),
  evidence TEXT NOT NULL,                   -- list of types.Evidence
  searched TEXT NOT NULL,
  blob_ids TEXT NOT NULL,
  created_at TEXT NOT NULL
) STRICT;
CREATE INDEX findings_ws ON findings(owner, workspace);

-- Skills.
CREATE TABLE skills (
  digest TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  version TEXT NOT NULL,
  description TEXT NOT NULL,
  origin TEXT NOT NULL,
  publisher TEXT,
  signature TEXT,
  status TEXT NOT NULL CHECK (status IN
    ('draft','candidate','supported','suspended','expired','revoked')),
  status_reason TEXT,
  scripts_allowed INTEGER NOT NULL DEFAULT 0 CHECK (scripts_allowed IN (0,1)),
  approved_at TEXT,
  expires_at TEXT,
  scan TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL,
  UNIQUE (name, version)
) STRICT;
CREATE TABLE skill_active (name TEXT PRIMARY KEY, digest TEXT NOT NULL REFERENCES skills(digest)) STRICT;
CREATE TABLE skill_uses (                   -- written before the outcome is known
  run_id TEXT NOT NULL REFERENCES runs(id),
  task_id TEXT NOT NULL REFERENCES tasks(id),
  digest TEXT NOT NULL REFERENCES skills(digest),
  PRIMARY KEY (run_id, digest)
) STRICT;
CREATE TABLE skill_log (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  prev_hash TEXT NOT NULL,
  entry TEXT NOT NULL,
  hash TEXT NOT NULL UNIQUE
) STRICT;

-- One row per proof and arm; counts are always derived, never stored.
CREATE TABLE rewards (
  proof_id TEXT NOT NULL REFERENCES proofs(id),
  task_class TEXT NOT NULL,
  arm_kind TEXT NOT NULL CHECK (arm_kind IN ('engine','skill','search')),
  arm TEXT NOT NULL,
  passed INTEGER NOT NULL CHECK (passed IN (0,1)),
  cost_microusd INTEGER,
  tokens INTEGER NOT NULL DEFAULT 0,
  at TEXT NOT NULL,
  PRIMARY KEY (proof_id, arm_kind, arm)
) STRICT;

CREATE INDEX runs_started ON runs(started_at);  -- for the sums of a day

-- Code looks for a change, so that an engine starts only when there is one (docs/ALWAYS-ON.md).
CREATE TABLE watches (
  task_id TEXT PRIMARY KEY REFERENCES tasks(id),
  look TEXT NOT NULL,                       -- types.Look
  set_by TEXT NOT NULL CHECK (set_by IN ('person','engine')),
  every_s INTEGER CHECK (every_s >= 60),    -- for a wait; a schedule looks at its rule's times
  until TEXT,                               -- for a wait: start then in any case
  full_every_s INTEGER DEFAULT 86400 CHECK (full_every_s >= 3600), -- NULL: only on a change
  seen TEXT,                                -- hash from which the last finished work started
  taken TEXT,                               -- hash from which the open work started
  started_at TEXT,
  looked_at TEXT,
  looks INTEGER NOT NULL DEFAULT 0,
  failing_since TEXT,
  problem TEXT
) STRICT;
CREATE TABLE engine_pauses (
  engine TEXT PRIMARY KEY,                  -- or engine/model, if the work names a model
  why TEXT NOT NULL CHECK (why IN ('down','limited','money','key')),
  detail TEXT NOT NULL,
  since TEXT NOT NULL,
  probe_at TEXT NOT NULL,                   -- moved forward in the claim, so only one task tries
  tries INTEGER NOT NULL DEFAULT 0,
  told_at TEXT
) STRICT;

-- Bots and connections (docs/CONNECTIONS.md).
CREATE TABLE bots (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  instructions TEXT NOT NULL DEFAULT '',
  engine TEXT NOT NULL DEFAULT 'auto',
  model TEXT,
  created_by TEXT NOT NULL REFERENCES people(id),
  created_at TEXT NOT NULL,
  disabled_at TEXT
) STRICT;
CREATE TABLE bot_members (
  bot_id TEXT NOT NULL REFERENCES bots(id),
  person TEXT NOT NULL REFERENCES people(id),
  role TEXT NOT NULL CHECK (role IN ('admin','member')),
  PRIMARY KEY (bot_id, person)
) STRICT;
CREATE TABLE connections (
  id TEXT PRIMARY KEY,
  bot_id TEXT NOT NULL REFERENCES bots(id),
  name TEXT NOT NULL,                       -- [a-z0-9-], part of the tool names
  url TEXT NOT NULL,
  auth TEXT NOT NULL CHECK (auth IN ('oauth','key','none')),
  mode TEXT NOT NULL DEFAULT 'shared' CHECK (mode IN ('shared','per_person')),
  epoch INTEGER NOT NULL DEFAULT 1,
  scopes TEXT NOT NULL DEFAULT '[]',
  client_id TEXT,                           -- a registered app; its secret is in secrets
  status TEXT NOT NULL DEFAULT 'on' CHECK (status IN ('on','off','removed')),
  created_at TEXT NOT NULL
) STRICT;
CREATE UNIQUE INDEX connection_names ON connections(bot_id, name) WHERE status <> 'removed';
CREATE TRIGGER connection_epoch BEFORE UPDATE ON connections
WHEN (NEW.mode <> OLD.mode OR NEW.url <> OLD.url OR NEW.auth <> OLD.auth OR NEW.scopes <> OLD.scopes
  OR NEW.client_id IS NOT OLD.client_id) AND NEW.epoch <= OLD.epoch
BEGIN SELECT RAISE(ABORT, 'R13: changing a connection must raise its epoch'); END;
CREATE TABLE connection_tools (
  connection_id TEXT NOT NULL REFERENCES connections(id),
  tool TEXT NOT NULL,
  description TEXT NOT NULL,
  schema TEXT NOT NULL,
  pin TEXT NOT NULL,                        -- hash of name, description and schema
  read_only INTEGER NOT NULL CHECK (read_only IN (0,1)), -- the server's claim
  policy TEXT NOT NULL CHECK (policy IN ('allow','ask','off')),
  PRIMARY KEY (connection_id, tool)
) STRICT;
CREATE TABLE secrets (                      -- encrypted; the key is not in the database
  id TEXT PRIMARY KEY,
  key_id TEXT NOT NULL,
  nonce BLOB NOT NULL,
  data BLOB NOT NULL,
  expires_at TEXT
) STRICT;
CREATE TABLE sign_ins (
  id TEXT PRIMARY KEY,
  principal TEXT NOT NULL,                  -- person:<id> or bot:<id>
  url TEXT NOT NULL,
  client_id TEXT NOT NULL DEFAULT '',
  auth TEXT NOT NULL CHECK (auth IN ('oauth','key')),
  account TEXT,                             -- the vendor's name for it, to show
  scopes TEXT NOT NULL,
  made_by TEXT NOT NULL REFERENCES people(id),
  made_at TEXT NOT NULL,
  ended_at TEXT,
  ended_why TEXT
) STRICT;
CREATE UNIQUE INDEX one_sign_in ON sign_ins(principal, url, client_id, auth) WHERE ended_at IS NULL;
CREATE TABLE grants (                       -- which connection may use which sign-in
  connection_id TEXT NOT NULL REFERENCES connections(id),
  sign_in_id TEXT NOT NULL REFERENCES sign_ins(id),
  epoch INTEGER NOT NULL,
  granted_at TEXT NOT NULL,
  PRIMARY KEY (connection_id, sign_in_id)
) STRICT;
CREATE TABLE calls (                        -- every use of a connection, and its record
  id TEXT PRIMARY KEY,
  connection_id TEXT NOT NULL REFERENCES connections(id),
  epoch INTEGER NOT NULL,
  mode TEXT NOT NULL,
  actor TEXT NOT NULL REFERENCES people(id),
  run_id TEXT NOT NULL REFERENCES runs(id),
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
  CHECK ((task_id IS NULL) <> (chat_id IS NULL))
) STRICT;
CREATE INDEX calls_open ON calls(status) WHERE ended_at IS NULL;
-- R15: a call is sent once, as it was shown, and an ended call stays ended.
CREATE TRIGGER call_once BEFORE UPDATE ON calls
WHEN OLD.ended_at IS NOT NULL
  -- A call the server refused for lack of a sign-in never ran: it goes back with sent_at cleared.
  OR (OLD.sent_at IS NOT NULL AND NOT (NEW.status = 'needs_sign_in' AND NEW.sent_at IS NULL)
    AND (NEW.status IN ('asked','needs_sign_in','needs_approval','ready')
      OR NEW.sent_at IS NOT OLD.sent_at))
  OR NEW.args_hash <> OLD.args_hash OR NEW.tool <> OLD.tool OR NEW.actor <> OLD.actor
  OR NEW.connection_id <> OLD.connection_id OR NEW.epoch <> OLD.epoch
BEGIN SELECT RAISE(ABORT, 'R15: this call cannot be changed or sent again'); END;

CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL) STRICT;

-- R1: a waiting task points at its own pending wake, and that wake cannot be retired under it.
CREATE TRIGGER task_wake_insert BEFORE INSERT ON tasks WHEN NEW.next_wake_id IS NOT NULL
BEGIN
  SELECT RAISE(ABORT, 'R1: insert the wake before the task, in one transaction')
  WHERE NOT EXISTS (SELECT 1 FROM wakes
    WHERE id = NEW.next_wake_id AND task_id = NEW.id AND status = 'pending');
END;
CREATE TRIGGER task_wake_update BEFORE UPDATE ON tasks WHEN NEW.next_wake_id IS NOT NULL
BEGIN
  SELECT RAISE(ABORT, 'R1: the next wake must be a pending wake of this task')
  WHERE NOT EXISTS (SELECT 1 FROM wakes
    WHERE id = NEW.next_wake_id AND task_id = NEW.id AND status = 'pending');
END;
CREATE TRIGGER wake_in_use BEFORE UPDATE ON wakes
WHEN OLD.status = 'pending' AND (NEW.status <> 'pending' OR NEW.task_id <> OLD.task_id OR NEW.id <> OLD.id)
BEGIN
  SELECT RAISE(ABORT, 'R1: a waiting task depends on this wake')
  WHERE EXISTS (SELECT 1 FROM tasks WHERE next_wake_id = OLD.id);
END;
CREATE TRIGGER wake_delete BEFORE DELETE ON wakes
BEGIN SELECT RAISE(ABORT, 'wakes are kept'); END;

-- R2: done needs a passing proof of this task, made for the contract it has now.
CREATE TRIGGER task_done BEFORE UPDATE ON tasks WHEN NEW.proof_id IS NOT NULL
BEGIN
  SELECT RAISE(ABORT, 'R2: done needs a passing proof of this task and its present contract')
  WHERE NOT EXISTS (SELECT 1 FROM proofs
    WHERE id = NEW.proof_id AND task_id = NEW.id AND passed = 1
      AND contract_hash = NEW.contract_hash);
END;
CREATE TRIGGER task_contract BEFORE UPDATE ON tasks
WHEN NEW.contract <> OLD.contract AND NEW.contract_hash = OLD.contract_hash
BEGIN SELECT RAISE(ABORT, 'R2: a changed contract needs its own hash'); END;
CREATE TRIGGER task_done_insert BEFORE INSERT ON tasks WHEN NEW.proof_id IS NOT NULL OR NEW.status = 'done'
BEGIN SELECT RAISE(ABORT, 'R2: a task cannot start done'); END;
CREATE TRIGGER task_closed BEFORE UPDATE OF status ON tasks
WHEN OLD.status IN ('done','failed','cancelled','expired') AND NEW.status <> OLD.status
BEGIN SELECT RAISE(ABORT, 'a closed task stays closed'); END;

-- Records that must not be rewritten.
CREATE TRIGGER proofs_fixed BEFORE UPDATE ON proofs BEGIN SELECT RAISE(ABORT, 'proofs are fixed'); END;
CREATE TRIGGER proofs_kept BEFORE DELETE ON proofs BEGIN SELECT RAISE(ABORT, 'proofs are kept'); END;
CREATE TRIGGER events_fixed BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT, 'events are fixed'); END;
CREATE TRIGGER rewards_fixed BEFORE UPDATE ON rewards BEGIN SELECT RAISE(ABORT, 'rewards are fixed'); END;
CREATE TRIGGER approval_payload BEFORE UPDATE ON approvals
WHEN NEW.payload <> OLD.payload OR NEW.payload_hash <> OLD.payload_hash OR NEW.action <> OLD.action
  OR NEW.task_id <> OLD.task_id OR OLD.status IN ('used','denied','expired')
BEGIN SELECT RAISE(ABORT, 'R4: this approval is fixed'); END;
