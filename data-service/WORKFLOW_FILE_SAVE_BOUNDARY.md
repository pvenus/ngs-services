# Workflow file save boundary

1. Open a read-only Workflow SQLite snapshot and validate the exact running
   claim and its dependencies. Copy the proof and close the snapshot.
2. For a mutation, reserve the same task and attempt with a short SQLite CAS.
   The persistent marker is shown as saving. Do not hold SQLite across
   validation of Filex data, storage reads, writing, or reply verification.
3. Filex performs the authorized storage operation. It does not own the
   Workflow state. The worker clears the marker in the same transaction as
   completion or ordinary failure. A lost save response or an abandoned
   reservation must become a normal failure, not proof of success. Expiry is
   claim-bound, skips live PDS handoffs, and performs no file replay or recovery.
4. The two Filex transports reject calls made inside a Workflow snapshot.
   Serial frame uploads may continue a single claim; the in-process guard
   excludes overlapping calls for that claim.
5. Deploy worker versions that clear the additive marker before enabling the
   common PDS save boundary. Verify with an independent write during Filex I/O,
   a failed save response, and a real run from saving to terminal state.

## Adding a single-artifact request

Register new worker-to-Filex artifact writes at `POST /v1/workflow/<type>/publish`.
The PDS Filex transport rejects this route before making any request if there
is no active persistent save handoff. Do not add a second publish transport or
rename an artifact route to bypass this contract. Pre-existing non-`/publish`
APIs are not reclassified by this rule.

After exact claim authorization, pass type-specific validation, the Filex write,
and receipt validation as one callback to `publish_claimed_artifact`. Validate
the media inside that callback, so a rejected image cannot strand a running
task without a save marker. Keep pre-handoff transport failure on the shared
unreserved-failure transition; leave an active reservation to PDS. On loss of
the success response, read back the exact stored receipt before deciding outcome.

For every new Filex publication, test: direct transport must fail before I/O;
valid publication has a saving marker at the actual writer call and clears it
on completion; rejected media and an unreachable PDS yield retryable failure;
a lost success response recovers the exact receipt without a second write.

## PDS framework entry

`http_server.Handler` dispatches internal workflow requests only through the PDS
workflow registry. Add new requests as `Route` definitions in the registry,
not as HTTP handlers or compatibility callbacks. For an artifact, supply an
`Artifact` definition: the expected Filex route and the claim, validation,
write and receipt-verification callbacks. The framework admits and parses the
request and establishes the exact save reservation. It opens only the declared
writer route for the duration of the write callback. The PDS Filex bridge
rejects unregistered workflow writes; changing the suffix is not an escape.
The provider / Worker / Filex contracts are not changed by this arrangement.

The existing handler paths and existing nonstandard Filex paths are explicitly
frozen in the compatibility inventory while their callbacks are migrated. Their
special request-specific parsing and save semantics remain unchanged. The
background-layer workflow has been migrated to the framework lifecycle, not
just routed through the compatibility entry.
