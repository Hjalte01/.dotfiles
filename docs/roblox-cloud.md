# Roblox Open Cloud

`roblox-cloud` uses a private, local API key to upload custom assets directly to
Roblox, without requiring an open Studio session. Studio MCP can then insert the
returned asset IDs and test the game.

## Supply the key privately

1. Open [Creator Dashboard → API Keys](https://create.roblox.com/dashboard/credentials?activeTab=ApiKeysTab).
2. Create a separate key named, for example, `Local asset uploads`. Under access
   permissions, choose **Assets**, with **Read** and **Write**. The helper currently
   handles assets only; publishing places and managing game data are separate
   workflows and do not need to be enabled on this key.
3. Generate and copy the key. Treat it like a password. Roblox documents optional
   IP restrictions and expiration dates in its [API-key guide](https://create.roblox.com/docs/cloud/auth/api-keys).
4. In your own terminal, run:

   ```sh
   roblox-cloud setup
   ```

5. Choose whether assets belong to your user or a group and enter that creator's
   numeric ID. Your user ID is the number in your Roblox profile URL, such as
   `https://www.roblox.com/users/123456789/profile`. For group assets, use the group
   ID and an account with the necessary group permissions.
6. Paste the key at the hidden API-key prompt and press Enter. Pasting does not
   display the key. Tell the assistant **“the Roblox key is configured”**; do not
   paste the key into the chat.

The key is stored in `~/.config/roblox-cloud/api-key` (or the corresponding
`$XDG_CONFIG_HOME` location). Its directory is accessible only by your account
(`0700`); the credential and creator configuration files are readable and writable
only by your account (`0600`). They are outside Git repositories and are not
copied into the Nix store. The file is permission-protected plaintext, not an
encrypted vault: programs running as your user, administrators, and backups that
include it may still access it. The helper does not print it, put it in command
arguments or environment variables, or return raw Roblox response bodies.

The command is installed declaratively on both Linux hosts, but the credential
stays on the machine where you enter it. Set it up separately on another host
when needed. Re-running `setup` replaces the saved credential; cancelling its
input leaves the previous credential in place. Revoke old keys in Creator
Dashboard when replacing them.

## Check the connection

```sh
roblox-cloud status
roblox-cloud check
```

`status` checks local configuration. `check` contacts Roblox's key-introspection
endpoint and reports a limited summary of authorization without uploading or
changing an asset. A valid key does not prove that a particular group or game
grants access; the target operation still enforces its own permissions.

## Upload an asset

Preview a request without reading credentials or sending a network request:

```sh
roblox-cloud upload /absolute/path/dragon.glb --name "Dragon" --dry-run
```

Upload the reviewed file:

```sh
roblox-cloud upload /absolute/path/dragon.glb --name "Dragon"
```

The helper supports model files (`.fbx`, `.glb`, self-contained `.gltf`, `.rbxm`,
`.rbxmx`), images (`.png`, `.jpg`, `.jpeg`, `.bmp`, `.tga`) and audio (`.mp3`, `.ogg`,
`.wav`, `.flac`), up to 20 MiB per file. Prefer **GLB with embedded textures** for
Blender exports. A `.gltf` with external buffers or images is rejected because a
single-file upload would omit those dependencies. Models are uploaded as Roblox
Model assets/packages. See Roblox's [Assets API guide](https://create.roblox.com/docs/cloud/guides/usage-assets)
for current format restrictions, quotas, and permissions.

Every upload declares an expected price of **zero Robux**; the request must fail
if Roblox requires a fee above that amount. Uploading creates a cloud asset and
is separate from publishing an experience. Roblox moderation and the intended
experience's asset permissions still apply.

The command prints an operation ID before waiting for processing and returns the
asset ID when processing finishes. If waiting times out, resume that operation
instead of uploading the file again:

```sh
roblox-cloud operation operations/OPERATION_ID
```

An upload request is never automatically retried: if the network disconnects
before an operation ID is returned, the result is uncertain. Check Creator
Dashboard before creating another upload. The default wait is bounded; use
`--help` for timeout options.

## Instructions for assistants

- Use the installed `roblox-cloud` command to access the credential internally.
  Never read, display, copy, search, or attach the credential file; never ask the
  user to send a key in chat or pass one through a shell command.
- Start with `status` and, when appropriate, `check`. These commands have safe
  output. `check` only validates authorization; it does not authorize uploads.
- Preview a proposed upload with `--dry-run` and use the existing task's
  authorization before creating cloud assets. Keep asset IDs and operation IDs
  in task receipts; never include the credential.
- Use `operation` to follow an accepted upload rather than issuing it again.
- The CLI exposes asset uploads/status and the narrowly registered private
  Test Hub place operations below. An API key does not itself add tools for
  every Open Cloud operation.


## Shared private Test Hub place updates

For a user-authorized private preview, the installed `roblox-test-hub` skill coordinates the one permanent hub from the LPS coordinator and per-project child places. `roblox-cloud publish-place` updates only an already-created, registered private hub target from its exact retained source snapshot, with a live matching publication lease and an expected SHA-256. Initial hub/child creation uses Studio. This does not authorize production publication, new access, public release or a second hub. Credentials remain internal to the helper; no new key scopes or setup are required if the actual asset-write operation is permitted.

Prepare/inspect with the skill's registry helper, then `roblox-cloud publish-place SNAPSHOT --place-id PLACE_ID --expected-sha256 SHA --lease-token LEASE_TOKEN --dry-run`. Mark the exact helper operation submitted, then run without `--dry-run`. An accepted operation is saved before polling. Use the recorded `--resume-operation OPERATION_ID` for polling only; never resend an uncertain publication. Source is bounded to20MiB and .rbxl/.rbxlx. The receipt records actual returned place/version/published status, while privacy remains an explicitly retained Studio/dashboard attestation, not a new live privacy API query. Keep the original project and all useful source versions separate.

### Read a registered place before retrying an uncertain update

```sh
roblox-cloud inspect-place --place-id PLACE_ID --dry-run
roblox-cloud inspect-place --place-id PLACE_ID
roblox-cloud inspect-place --place-id PLACE_ID --versions
roblox-cloud inspect-place --place-id PLACE_ID --version VERSION_NUMBER
```

`inspect-place` sends only GET requests for the exact registered private Test
Hub entry or project place, using the credential internally. Its retained
ownership/private-target receipts and configured creator must match. Reads do
not require a live publication lease and never alter the registry, resolve a
journal, publish, create assets, retry a write or change permissions. `--dry-run`
validates the target without credentials or network requests.

The filtered JSON reports observed asset/revision IDs, publication flags,
creator and revision timestamps. Missing fields remain `null`; the current
asset's publication flag comes from `isPublished`, not its write-request
`published` field. `--versions` reads one page of at most 50 versions and does
not claim complete history. An exact `--version` reads that revision separately.
This metadata does not prove which source bytes a cloud revision contains.

Endpoint and field contracts: [Roblox Assets API reference](https://create.roblox.com/docs/cloud/reference/features/assets.md).

### Visible Test Hub titles and artwork

The Test Hub skill can enable a shared `Test Hub vN` counter with
`configure-presentation`. Every newly verified successful entry/child update
increments it once; failed updates and repeated receipts do not. Its normal
`record` → `release` flow automatically synchronizes the title, description
and retained icon, with exact readback required before releasing the lease.

```sh
roblox-cloud sync-test-hub-presentation --lease-token TOKEN --dry-run
roblox-cloud sync-test-hub-presentation --lease-token TOKEN --inspect
roblox-cloud sync-test-hub-presentation --lease-token TOKEN
```

Only the registered private owner-only root is eligible. The command consumes
the exact queued fields from registry state; it accepts no arbitrary target,
URL, metadata body or content file. `--inspect` is GET-only and returns the
three asset fields, Universe title/description, and Cloud root-place text/update
time. Those diagnostic GETs never change pending/journal state and do not
resend metadata. A root-place title alone is not experience-title proof. Dry-run reads no
credential and sends nothing. Normal sync verifies the private Universe, owner
and root. Cloud Places `universe.place:write` first updates the actual root
name/description; Assets `asset:read`/`asset:write` then assigns only the icon.
Both PATCHes have separate journals and exact GET readback. It never uploads
place content, republishes a game or changes access. Older asset-only verdicts
are reconciled at the same revision, retaining the successful icon update.

If the PATCH response is lost, preserve the journal, pending metadata and
lease. A retry reads the live metadata first: matching fields reconcile without
another PATCH; an accepted operation may be polled; an unknown nonmatching
outcome is refused. Do not republish content or resend an uncertain PATCH just
to update its title. [Roblox's icon API guide](https://create.roblox.com/docs/cloud/guides/experience-icons-and-thumbnails)
documents the Image asset path and metadata-only update contract.
The [Cloud API schema](https://raw.githubusercontent.com/Roblox/creator-docs/main/content/en-us/reference/cloud/cloud.docs.json)
marks Universe displayName/description read-only and documents root Place
metadata writes. Explicit HTTP 401/403 rejections can retry after correcting
authentication/permission; server errors and unknown outcomes are reconciled
through GET only.

For a proven mismatch where the root already has canonical text but Universe
still equals the original accepted request's baseline, the skill reference
documents explicit `--repair-experience` (and its dry-run). This separate,
two-step metadata correction is never automatic: it archives original evidence,
restores that baseline, applies canonical text, and journals each dispatch.
Accepted/unknown steps reconcile through GET without replay. It does not bump
the pending release, upload content, change the icon or clear registry state;
normal sync must subsequently verify and record the final result.
