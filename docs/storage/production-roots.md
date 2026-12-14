# Production root cutover

The original asset roots are `titles/<title-id>/`, `assemblies/<assembly-id>/`,
and `actors/<actor-id>/`. IDs, state bytes, revision files, and per-item pins
do not change. `ui/assets` stays in UI; the title publishing endpoint and
scope remain under UI, and Actor and assembly publishing remain under
cinematics. Root scopes are mount-only and do not acquire publishing rights.
PDS sync discovers each item folder independently; the root scan does not
recursively copy the item files again. Title and assembly catalog `meta`
remain separately discoverable, just like those files before the move.
Actor and assembly internal receipt/delete markers outside the moved
folders stay with their owner and are not exported. No audio change.

Before changing live mounts, stop all writers and synchronization clients.
Check that no item catalog transaction is pending. Back up the project and
review the dry run of `filex-writer/migrate_production_roots.py` with the
canonical project path. Apply only after the coordinated release is ready.
The helper does same-device renames and refuses non-empty destinations,
links and unresolved catalog journals before the first rename. It is
idempotent if restarted. The old runtime and helper must not be started
after cutover. To roll back, stop writers/sync first and reverse the three
root renames before restoring old runtime/mounts; do not merge duplicates.
Historic request result strings are not rewritten.
