# Master Concept item authority

Each stable category ID owns one independent document in
`concept/<category-id>/content.md` with an adjacent
`concept/<category-id>/metadata.json`.
The sidecar contains only item identity, title, content format, SHA-256,
item revision, last-save time, and the last committing workflow task ID.
Additions have revision 1; a normal overwrite retains the ID and only
increments that item's revision. An overwrite preserves the catalog bytes.
Deletion moves the whole item, including its sidecar, into the existing
`concept/.versions/<timestamp>/target/` archive workflow.

The common `concept/meta/content.json` continues to own membership,
order, groups and archive placement, and the existing catalog revision,
project identity and save metadata. Its old `_markdownSections` item
metadata map is removed. `_sectionStorage: "item-metadata"` identifies the
layout and `_sectionOrderAuthoritative: true` derives priority from the
catalog order instead of copying it into every item. No content is duplicated
into the sidecars or catalog. The existing PDS snapshot's read projection
remains identical across migration.

## Cutover (operator only)

1. Deploy the matching Filex/PDS services and Local/Space/Viewer readers
   first. They can read existing published catalogs; when the marker is
   present they must read sidecars and never fall back to stale catalog
   metadata. Validate the deployed shared workspace, effect/BGM selector,
   prop design basis, and story/TTS guide readers.
2. Stop or suspend Concept writes and replica sends for this project. Wait
   until no in-progress mutation or journal remains. Run the offline
   `tools/migrate_concept_item_metadata.py <canonical-concept-root>
   --backup <new-off-root-backup>` without `--apply` to check all category
   IDs, hashes and the existing catalog revision. Compare the reported basis
   against the expected catalog and scope.
3. If approved, rerun with `--apply`. The tool checks a full backup, stages
   the complete tree, verifies no source change, swaps the staged tree, checks
   integrity, and parks the untouched predecessor alongside it for rollback.
   It does not change any existing Markdown, receipt or version backup bytes.
   Legacy catalog metadata contained no per-item revision; each existing
   item takes the prior catalog revision as its baseline rather than inventing
   past item revisions or attribution.
4. Force a scoped Concept sync using normal folder sync so item folders
   publish before `concept/meta`. Check all project channels, verify the
   selected guide/body hashes and the list order, then resume normal writes.
   If a pre-resume check fails, restore the checked predecessor with readers
   and writers paused and resync. Do not manually merge divergent live trees
   after writes resume; retain the backup and reconcile through the normal
   publication contract.

The migration is not executed by the runtime writer, workflows, or workers.
