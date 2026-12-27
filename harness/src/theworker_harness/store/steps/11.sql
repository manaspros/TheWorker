-- From data version 10 to 11.

-- Sessions of Claude Code and Codex whose work was forgotten. Their files stay, as they are theirs,
-- and `ask` leaves them out. A hash of the id and nothing else.
CREATE TABLE unlisted_sessions (
  hash TEXT PRIMARY KEY
) STRICT;
