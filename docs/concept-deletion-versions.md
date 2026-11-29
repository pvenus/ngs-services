# Master concept deletion history
Only removal (or legacy format conversion that removes the previous files)
creates a history snapshot. Ordinary update still atomically replaces the
entire canonical Markdown, pinning the previous hash with no backup.

Filex stores the complete deleted folder and its placement/hash record under
`concept/.versions/YYYYMMDDTHHMMSS.mmmZ/`. The time is UTC; same-millisecond
collisions advance by one millisecond. `target/` contains the intact item
folder and `record.json` its group and prior catalog position. The operation
receipt continues to support exact retry; the storage delete uses the same
atomic move and ownership checks as other Filex categories. Other category
types retain their existing storage behavior.

After deploying the new Filex writer, the scoped maintenance utility
`concept_version_migrate.py <canonical-concept-root>` plans migration from
the former two roots. `--apply --retire` verifies each historical receipt,
pairs original files with original metadata, and uses the original record's
filesystem modification time (ms). Old roots are retired under the unified
history's hidden rollback subfolder, not published or synchronized. The
active catalog, request receipts and other assets are unchanged. Do not run
retirement under the older writer, which cannot use the migration map.
