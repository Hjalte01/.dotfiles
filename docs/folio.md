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

## Pages and deleted books

Open a book and swipe left or right, tap the arrows, or use the arrow keys.
The cover is a single page. Auto layout shows facing pages on wider screens.
Tap a page to enlarge it, or switch between one and two pages. Previews and
PDF downloads use the same print layout and access checks. Deleting a book
moves it to Recently Deleted for 30 days. It does not remove any photos.

## Folder exports and sorting

**Folders → New folder** makes an empty folder. Use **Move items here** or
upload directly into it. Files keep stable internal IDs so moves do not break
books. Folder downloads and backups put original files under Originals in
their assigned folders. Unsafe path characters are replaced in ZIP paths.
The exact app folder name is recorded in Folio.json.

Auto organize previews its changes and defaults to unfiled items only. The
first option groups dated items by year, separates months with at least 20
items in the same country, and groups undated items by suggested topic.
There are also date-only, country and topic views. Review folder names before
sharing a photo. Undo applies to the last sort and skips later manual moves.

## Local visual search and people

The LPS runs a quantized CLIP image and text model, OpenCV YuNet and SFace.
New files are indexed every few minutes. Video indexing uses the cover frame.
The indexer and search service cannot connect to the Internet. Model weights
are downloaded and verified during Nix builds. Indexing starts enabled for
the original Hjalte profile. Other protected profiles can opt in via People.

Use English keywords for visual suggestions. The timeline also searches
captions, folder names, date strings, Danish and English country names and
person names. A suggested match is not proof of identity or location.

Name a group in People, or open a photo and select People in photo. Use
Separate before naming a wrongly grouped face, Ignore for a false detection,
or Merge with an existing named group. A blank name returns a group to
Unknown. Only the unlocked profile sees face crops, groups and names.
Settings can remove the index, including person labels. Portable ZIPs do
not export face embeddings or person names. Protect full database backups
accordingly.
