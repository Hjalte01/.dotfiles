# Registry and publication records

`scripts/test_hub.py` uses standard-library Python. Registry commands are local;
`release` delegates enabled pending presentation metadata to `roblox-cloud`.
Use `--state DIR` for fixtures; do not put fixtures in default state. State is
owned/mode0700 and registry/receipts mode0600. `status` is read-only.

The single authority has `schemaVersion:1`, `hub`, `projects`, `lease`,
`lastCompletedOperation` and optional `presentation`.

- `hub`: `name`, `universeId`, `startPlaceId`, `ownerUserId`, `privacy:"Private"`, `ownerOnly:true`, `url`, `verifiedAt`, `verificationReceipt` and optional `lastPublished`.
- `projects`: map of slot slugs to successful `name`, universe/place/owner IDs, `source`, `targetVerificationReceipt`, `placeVersion`, `publishedAt`, `operationId`, `receipt`, `status:"published"` and `previous` successful metadata.
- A `source` binds its original absolute `path`, `sha256`, `bytes`, and an immutable local `snapshot` path. It never rewrites the original.
- Receipt references bind exact retained JSON `path`, `sha256`, `bytes`. History and snapshots are retained under the same private state directory.
- The durable lease contains a random `id`/`token`, `thread`, owner `{pid,startTimeTicks,bootId}`, expiration and phase. It survives external tool calls. `status` omits its token. Its phase is `idle`, `prepared`, `submitted` or `uncertain`.

Use a long-lived known owner process, such as the current guard watchdog, rather than the short-lived command shell. Keep the returned token within this local workflow.

```text
status
reserve --thread CHAT_ID --owner-pid PID [--ttl 1800]
init-record --token TOKEN --receipt HUB_RECEIPT --name "Roblox Test Hub"
prepare --token TOKEN --slot PROJECT --source PLACE_FILE --place-id PLACE_ID --name DISPLAY_NAME [--target-receipt TARGET_RECEIPT]
mark-submitted --token TOKEN
record --token TOKEN --receipt PUBLICATION_RECEIPT
release --token TOKEN
configure-presentation --token TOKEN --idempotency-key KEY --description-file FILE --icon-asset-id IMAGE_ID
```

Pass global `--state DIR` before the command when using a nondefault state. `prepare` returns the operation ID and snapshot; use that exact snapshot as the external publisher input. The publisher must independently honor target/source authorization and its own no-duplicate submission journal. For direct API place publication, verify its exact registered target/owner/private attestation and source hash; do not assume the helper has queried cloud privacy.

`renew --token TOKEN --ttl SECONDS` refreshes a live owner’s lease. `mark-uncertain --token TOKEN --reason TEXT` preserves an unknown outcome and blocks another submit. `recover --lease-id ID --thread CHAT_ID --owner-pid PID --evidence FILE` refuses a still-live old owner; its evidence must have schema1/status `lease-recovery-reviewed`, matching `leaseId`, `observedAt` and `reason`. Recovery does not resubmit anything; dispatched pending work remains uncertain. Do not use a recovery fixture as evidence.

## Receipt fields

Every receipt is a real observed JSON object with `schemaVersion:1`, a timezone-bearing `observedAt`, and nonempty `verificationMethod`. IDs/versions are positive safe integers; zero placeholders are refused. A helper validates local associations, not the truth of an invented observation.

A hub receipt has status `private-hub-verified` and:

```text
universeId, startPlaceId, ownerUserId, privacy:"Private", ownerOnly:true
```

`init-record` records it after initial private creation. Repeating it can refresh verification for the same permanent IDs and name, while preserving slot history. It cannot replace the hub with different IDs.

A new child target receipt has status `private-place-verified` and:

```text
universeId, placeId, ownerUserId, privacy:"Private", ownerOnly:true
```

Supply it to `prepare --target-receipt` the first time. It must match the hub and target, and is copied into immutable receipt storage. Later updates reuse that exact slot/target reference. A project cannot target the root place or another slot’s place.

A normal publication receipt has status `published` or `not-published` and:

```text
operationId, slot, universeId, placeId, ownerUserId,
sourceSha256, sourceBytes, privacy:"Private", ownerOnly:true,
placeVersion (for published)
definitiveNoPublication:true (for not-published)
```

Match the pending operation and retained source exactly. A timeout or disconnected response is not definitive proof of no publication. Successful versions advance; changing a receipt cannot overwrite a recorded result. The global lease remains held after `record` so one chat can publish a child and then update the hub menu without another chat interleaving. Release it when that bounded update is finished.

## Initial Studio bootstrap

When the initial native Studio operation creates/publishes a place and only then reveals its ID, retain that actual result separately. `record-initial --token TOKEN --slot PROJECT --source PLACE_FILE --receipt INITIAL_RECEIPT [--target-receipt TARGET_RECEIPT]` records the observed initial state without claiming this helper dispatched it.

The initial receipt uses status `initial-publication-verified` and:

```text
slot, name, universeId, placeId, ownerUserId,
sourceSha256, sourceBytes, placeVersion, privacy:"Private", ownerOnly:true
```

The initial source and target proof are still mandatory and must match. It only initializes a slot with no prior successful manifest; later changes use the normal prepared/submitted flow. History labels it `initial-record-only` and `submittedByHelper:false`.

Registry data and copies are metadata/rollback evidence. Removing an old menu entry or test place does not authorize deleting original source, project progress, old publication receipts or cloud versions.

## Shared visible release counter

`configure-presentation` enables the user's `Test Hub vN` title, starting at 1.
It reads a UTF-8 base-description file, binds a positive Image asset ID and
requires a live idle lease. Reusing its idempotency key with identical input
does nothing; conflicting input is refused. A new key with changed description
or icon is a new metadata release. Unchanged fields do not increment it.

`presentation` retains `revision`, `baseDescription`, `icon`, counted
`releaseIds`, exact `pending` fields/hash and `appliedRevision`/readback receipt.
Only verified newly published content records increment it. The description
includes that global revision and the current registered child versions.
New content preparation is refused while earlier metadata remains pending.

`release` invokes the following metadata-only command when required:

```sh
roblox-cloud sync-test-hub-presentation --lease-token TOKEN --dry-run
roblox-cloud sync-test-hub-presentation --lease-token TOKEN --inspect
roblox-cloud sync-test-hub-presentation --lease-token TOKEN
```

Use `--registry PATH/registry.json` with the corresponding fixture state.
Dry-run validates without credentials/network/writes. Inspect GETs the current
display name, description and icon plus experience-visible title/description
and validated Cloud root-place text/update time, without changing pending or
journal state. The separate values diagnose propagation; a Place title alone
does not establish the experience title. Normal sync verifies the registered private
Universe, owner and root. Cloud Places first changes only the root place's name
and description, which controls the experience title; Assets then assigns only
the icon. Assets never pre-sets text before the experience-aware update. This
uses no place file, content upload, new
content publication, privacy change or access grant. Roblox requires
`asset:read`/`asset:write` and `universe.place:write` for the respective writes.

Exact root icon and Universe title/description GET readback clears pending
metadata; only then does release unlock the lease. Older root-asset-only
verdicts reconcile at the same revision without repeating their successful
Assets PATCH. A lost PATCH response is retained as uncertain and never resent. An
accepted operation can be polled again. If later GET already matches, sync
records success without another PATCH. If it still differs, preserve the
pending state/journal and investigate rather than republishing content.
Explicit authentication/permission rejection (HTTP 401/403) is recorded as
rejected; after fixing that dependency, the same pinned request can be retried.
Server errors and other uncertain failures remain GET-only. `check` reports recognized `universe.place` grants without exposing
credentials. Universe displayName/description are read-only; the supported
write is the root **Place** metadata endpoint.

### Explicit correction of a proven root/Universe mismatch

When a retained experience journal is `response-received`, the Cloud root
already matches the canonical pending text, and Universe readback still equals
that journal's old baseline, an explicitly authorized correction is available:

```sh
roblox-cloud sync-test-hub-presentation --lease-token TOKEN --repair-experience --dry-run
roblox-cloud sync-test-hub-presentation --lease-token TOKEN --repair-experience
```

This is never part of automatic release. It retains the same pending revision,
archives the original journal byte-for-byte and pins the baseline/desired
observations in a separate repair journal. Two fixed metadata-only steps restore
the observed baseline and then apply canonical text. Each is journalled before
dispatch. Accepted/unknown steps are never resent: matching root GET proof can
advance the next step, while stale readback keeps the operation pending. Only
explicit 401/403 rejections may retry after their dependency is corrected.
Both root and Universe must finally match canonical text. The icon, content,
counter, original journal and registry remain unchanged by repair. Run normal
sync afterward to record completion and release the existing lease.


### Replacing a child after a filtered listing

For an authorized new build of an existing private child, use normal `prepare` with
`--replace-filtered-listing` when Roblox has replaced both root text fields with hash
marks. The helper checks a fresh read of the root, asset and experience against
the counted release journal and last verified title. It also requires different
saved place bytes. The prepare record retains the old pending fields, journal
hash and live observation. A failed or uncertain content operation leaves that
listing pending. Recording the successful new version queues the next global
number and archives the observations in operation history. Run normal `release`
and verify the new title and Workshop version. The filtered revision keeps its
original publication count and never receives a successful listing receipt.
