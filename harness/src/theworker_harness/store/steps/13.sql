-- From data version 12 to 13: a memory that can be swapped (docs/MEMORY-MODULE.md).

-- Also for a text that is not in the memory yet: somebody else's may be taking it in just now,
-- outside of our transaction. Taking out what is not there does no harm.
DROP TRIGGER record_gone;
CREATE TRIGGER record_gone AFTER DELETE ON records
BEGIN INSERT INTO records_gone(seq, owner) VALUES (OLD.seq, OLD.owner); END;
