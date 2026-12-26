-- The most memory that the engine of a run and all it started were seen to use, in MB.
ALTER TABLE runs ADD COLUMN peak_mb INTEGER;
