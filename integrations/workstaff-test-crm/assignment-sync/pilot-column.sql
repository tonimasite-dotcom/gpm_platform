-- Only in the isolated TS schema and in ordinary TS after scope checks.
-- Existing rows keep NULL. No backfill and no replacement of manual assignments.
ALTER TABLE order_user ADD COLUMN gpm_assignment_revision CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NULL DEFAULT NULL, ALGORITHM=INSTANT;
