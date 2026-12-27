---
name: roblox-test-hub
description: Publish verified playable Roblox changes to the shared owner-only iPad Test Hub at run completion, or open and manage its private previews across projects.
---

# Shared Roblox Test Hub

The user chose one reusable private iPad test link across games, experiments and chats on 6 November 2026. Use its touch-friendly menu and existing project slots; do not create a new experience or link for every preview.

On the LPS (`um870`), run `python3 -B scripts/test_hub.py status` relative to this skill. From the main PC, use `ssh lps 'python3 -B ~/.codex/skills/roblox-test-hub/scripts/test_hub.py status'`.

The LPS is the designated publication coordinator. Its live registry is `~/.local/state/codex/roblox-test-hub/registry.json` on that host. During a coordinated migration, use the currently active registry until the LPS has activated the transferred registry. An unconfigured LPS status during migration is a reason to check the handoff. Keep the existing private universe and use only one live registry and lease.

Send a verified place file from another host into a private directory on the LPS using the existing SSH connection. Check its SHA-256 there before preparing the publication. Run the entire reservation, dispatch, reconciliation, and release on the LPS. Use an LPS guard PID for a guarded local task. For a single SSH release, keep the same LPS process alive as the lease owner through the entire transaction so a disconnected write can be reconciled in the local journal.

## Private previews at run completion

The user's standing request of 22 November 2026 applies across projects and chats. When a completed run changes what the iPad would load or how it plays, publish the verified build to the shared owner-only Test Hub before reporting completion. This includes gameplay, UI, assets, saves, performance and fixes. An explicit local-only or no-upload instruction takes precedence.

Use the existing project slot or the established onboarding flow for a new preview inside this private universe. Update every copy that serves that game. For Era Mining this includes both its child and the permanent direct-entry start place. Preserve the destinations for other projects. Follow the LPS lease and publication workflow below, verify the published place versions and visible title, and return the permanent link and new version.

For documentation, tests or tooling alone, upload only if the resulting playable build actually changed. A build already verified at every intended destination needs no duplicate publication. If verification fails or publication is blocked or uncertain, report the pending update and last confirmed live version. Public or production releases, changes to access and protected Skybound/controller work retain their separate authorization requirements.

Keep the user’s original working files and frozen evidence unchanged. Build a distinct test copy and bind its exact saved bytes. Different child places [share one universe’s DataStores](https://create.roblox.com/docs/cloud-services/data-stores): isolate copied game persistence by project, or disable it for the preview. Preserve production services and identifiers instead of blindly running them from a test copy.

The permanent entry URL is in `hub.url`. Retain one child place per project/preview slot and update that place’s version. Different chats must not overwrite another slot or the hub entry place with a whole game. Update the hub menu after a new verified slot is ready; preserve unrelated menu entries.

## Coordinate publication

The helper coordinates local content records; it never publishes place content.
When presentation versioning is enabled, `release` delegates its queued title,
description and icon to the safe `roblox-cloud` command and verifies readback
before dropping the lease. Read [registry operations](references/registry.md)
when publishing, configuring presentation or reconciling a stopped attempt.

- Reserve the shared lease with the current chat and a known long-lived LPS owner PID. Its process identity uses PID/start time/boot ID; run in the guard’s actual host process view.
- Keep the lease during all external Studio/API publication steps. A short registry file mutex is released between helper commands; a publisher’s own per-place submission journal can coexist with it.
- Prepare the exact slot, place ID and immutable source snapshot. New child targets need a retained proof of their membership, owner and private access. The root hub uses its registered verification receipt.
- Verify the live destination and use a supported publication path. Never read, copy or pass credentials; use existing safe helpers or Studio’s saved login. Existing asset-upload permissions do not imply place-publication API scope.
- Mark the one operation submitted immediately before dispatch. If the outcome is unknown, mark it uncertain and reconcile the actual cloud place/version before another attempt. Do not automatically retry creation or upload.
- Record the real result and observed version, keeping the old successful manifest and source snapshot. Refresh private verification when needed without changing permanent IDs. Release the lease only after the outcome is known.

## Visible release versions

The user's 13 November request enables a shared **Test Hub vN** title counter.
This counts successful changes across the entry and every child, independently
of each place's own version. Configure it once with `configure-presentation`
under the existing lease, an idempotency key, a concise base-description file
and an uploaded Image icon ID. Initial setup starts at v1; current historical
place versions are not summed or relabelled.

Subsequent successful `record`/`record-initial` calls queue one next title and
description containing the current child versions. Failed/uncertain outcomes
and repeated receipts do not increment it. Keep using `record` then `release`:
release synchronizes this metadata automatically without republishing the hub.
Ordinary updates retain the configured icon. If sync fails, keep the lease and
pending metadata, reconcile the safe sync command, then retry release. For a genuinely changed private child build after a proven hash-filtered listing, use the explicit replacement path in the registry operations reference. Never
republish game content merely to retry its title or icon. The reference documents
the GET-only inspection and dry-run commands.

An expired lease is not permission to steal it. Preserve a live owner. A dead owner needs explicit evidence-backed recovery; submitted work remains uncertain until its result is reconciled.

Initial Studio creation can publish a new child and reveal its ID in one step. Use `record-initial` afterward with actual bootstrap/source/version/target evidence; do not fabricate a pre-submit target or timestamp.

## Verify and hand over

Confirm the registered universe, private owner and target IDs; inspect the published build/version and asset loading. Studio simulation is separate from native iPad behavior. Teleports require a published-session check. State any untested device behavior plainly.

Return the same `hub.url`, the preview name/version and the next useful action. Once the user bookmarks/favorites that entry, they can reopen it after updates. An already-running server may keep an older build; ask the user to leave and rejoin when appropriate. Do not promise hot replacement or automatic remote opening on the iPad.
