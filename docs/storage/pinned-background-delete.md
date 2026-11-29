# Background entry removal
NGS submits one official `file.delete` with a directory under
`canonical-files/binari/cinematics/backgrounds`, the selected background image's SHA-256
as the relative target path, and the selected publication's exact `expected.sourceRequestId`.
The existing file-delete knowledge, planner, file worker, PDS and dedicated background
readiness route are shared, with no new worker or request type.

Filex resolves the connected publications from deterministic workflow publication IDs; it
never trusts folder membership or sends separate leaf deletes from the browser. It moves all
owned source folders (including hidden drafts) to one timestamped archive, retires their
publication digests, and updates the active catalog in its existing recoverable transaction.
Images merely used as external references and independently stored animation packages are
not part of this image family archive. Historical leaf requests are accepted for replay or
already queued versions but are no longer emitted by NGS. Folder commands require the
folder catalog migration to be complete. No backup is published in the active catalog.
