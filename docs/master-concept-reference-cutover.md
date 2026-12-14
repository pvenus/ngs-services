# Master Concept reference cutover

No data migration is triggered by these readers. Before release configuration is
set, the deployed legacy catalog/IDs continue to serve. Do not remove that
catalog or any old item folders during copy or verification.

The copy release must verify the registered publication receipt for every old
item, confirm the exact byte digest of the new `content.md` against the old
source and the matching new `metadata.json`, and check that the initial new
`id` and `officialRequestId` are the backend-issued copy request ID. Confirm
all 22 items before preparing release configuration: a partial map is invalid.

Use the same old-ID to new-ID map for the PDS/Filex
`NGS_CONCEPT_REFERENCE_TARGETS` setting and the platform
`conceptReferenceTargets` compiled release configuration. These are deployment
policy, not project content, and are not transmitted as a shared Concept
metadata file. Deploy PDS before the scoped image worker, and coordinate the
mapping activation for PDS, Filex, Local, Space and Viewer. Verify the new files
are replicated before activating release-specific readers. An inactive mapping
only means the previous deployment remains in service; an active mapping must
never fall back to the corresponding old files.

The replacement identity is pinned at cutover; its Markdown digest and last
writing request are then permitted to change with formal item revision. Every
read checks the actual Markdown digest against that new item's current
metadata. Structured Markdown retains its existing field markers, so consumers
of technical rendering rules can continue to use their established field IDs
without loading old folders or reconstructing a shared group catalog.

An active-map read failure is a synchronization/publication issue, not a reason
to remove the old folders or retry with a similar title. Keep the original
data until the operator requests an explicit cleanup separately.
