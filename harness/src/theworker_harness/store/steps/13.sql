-- From data version 12 to 13: a memory that can be swapped (docs/MEMORY-MODULE.md).

-- Also for a text that is not in the memory yet: somebody else's may be taking it in just now,
-- outside of our transaction. Taking out what is not there does no harm.
DROP TRIGGER record_gone;
CREATE TRIGGER record_gone AFTER DELETE ON records
BEGIN INSERT INTO records_gone(seq, owner) VALUES (OLD.seq, OLD.owner); END;

-- `worker remember TEXT --replaces ID`: which note of the same folder this one replaces. The old one
-- stays and is found, after everything that is not replaced. When the new one is forgotten, the old
-- one counts again, or is replaced by the note that had replaced the new one.
ALTER TABLE notes ADD COLUMN replaces TEXT;
CREATE UNIQUE INDEX notes_replaces ON notes(replaces) WHERE replaces IS NOT NULL;
CREATE TRIGGER note_replaces AFTER DELETE ON notes
BEGIN UPDATE notes SET replaces = OLD.replaces WHERE replaces = OLD.id; END;
