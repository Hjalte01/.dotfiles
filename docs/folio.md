# Folio on the UM870

Open **Personal → Folio · Photos** in the [private Hub](https://mobile-dev.tail55f864.ts.net/photos/).
Only the existing Hub owner can set the initial Hjalte password. New imports
to a password-protected profile are private. Choose **Select → Family friendly**
to share within Folio. Sharing includes the caption and folder name. The
original stays behind the profile login. Tap **Lock** on a shared device.

## Navigation and trusted devices

Use Back and Forward to navigate between the timeline, folders, books,
the photo picker, individual photos and Recently Deleted. The address uses
section names and internal record IDs. Private links still need access to the
profile, and unsaved book drafts are held only in the current page.

**Remember this device for 30 days** is off by default. Choose it on the
password screen only for a personal browser. Anyone using that browser with
the same Tailscale login can then reopen the profile. Lock or switch profiles
to forget the device. Changing the password revokes remembered access on all
devices for that profile. Without this setting, the login ends after 30 minutes
idle, five minutes in the background, eight hours total, or a full page reload.

## Another family member

1. Allow their own Tailscale login under **Settings → Family access**. Use
   the exact login that their Tailscale device uses. This changes Folio's
   allowlist only. To disconnect them, remove the login here.
2. Arrange access to just the LPS on TCP 10443 through your tailnet rules.
   They can open [Folio directly](https://mobile-dev.tail55f864.ts.net:10443/).
   They do not need SSH or access to the rest of the Hub.
3. They choose the profile menu, **New profile**, then a name and a personal
   password. A profile without a password has family-visible content and
   only its creator identity can manage it. Add a password before importing
   anything sensitive.
4. Use **Add photos** and choose pictures or videos in Photos or Files. Export
   files from an encrypted provider first if it does not offer a file picker.
   There is no cloud login or background sync. Keep the tab open during import.

## Organizing and printing

The timeline uses local capture dates, then dates parsed from filenames.
File timestamps alone are unreliable. Those items appear under **Undated**.
Use **Edit details** to supply a date, caption or folder. Names in the backup
start with the year or Undated and include a unique suffix.

**Books** suggests groups with at least two dated photos, based on time
and approximate country. Country matching uses Natural Earth data on the LPS.
No model or external location lookup is involved. Review the grouping before
printing, especially near coastlines. You can also select your own photos
in the timeline and choose **Make book**. Save edits before downloading.
A family book shares its prose, so review the title and notes as well as
the photos. The PDF uses the current visibility filter.

## Recovery

**Recently deleted** retains files for 30 days. The hourly expiry service
removes expired originals and previews. Separate backups remain unchanged.
**Settings → Download full backup** streams a ZIP of the active profile,
including private originals and a Folio.json manifest with SHA-256 digests,
dates, original names, folders and book text. The archive is unencrypted.
Store it on a trusted device and verify it before relying on it. It is a
portable copy, not a one-click database restore.

For disaster recovery of all accounts, a trusted LPS administrator should
stop the photo service and expiry timer, ensure the expiry unit is idle,
snapshot the entire /var/lib/photo-books directory with permissions intact,
then restart the timer and service. Protect the snapshot like the originals.
It contains the SQLite database, password hashes, media and recoverable trash.
The service isolates profiles at application level. A system administrator
with root access can still read the files.

The NixOS module is nixos/photo-books.nix and the source is pkgs/photo-books.
The module checks synthetic mixed-privacy books, expiry, country recognition
and archive integrity during builds. The dedicated service has no IP network.
Only Tailscale Serve and loopback nginx expose the site. Its authenticated
traffic uses port 10443. The normal Hub only links to it and checks health.
