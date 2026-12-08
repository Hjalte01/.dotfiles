import os
import stat
import sys
import uuid
from pathlib import Path


def raise_walk_error(error):
    raise error


def audio_files(root):
    for directory, subdirectories, files in os.walk(root, onerror=raise_walk_error):
        subdirectories[:] = [
            name for name in subdirectories if not name.startswith(".")
        ]
        for name in files:
            path = Path(directory, name)
            if name.startswith(".") or path.suffix.casefold() != ".mp3":
                continue
            if stat.S_ISREG(path.lstat().st_mode):
                yield path.relative_to(root)


def sync_audio(source, library):
    if not source.is_dir() or not library.is_dir():
        raise FileNotFoundError("The Youtarr and Jellyfin audio folders must exist")

    downloaded = set(audio_files(source))
    published = set(audio_files(library))
    for relative_path in downloaded:
        track = source / relative_path
        destination = library / relative_path
        if destination.exists() and track.samefile(destination):
            continue

        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.parent / f".youtarr-link-{uuid.uuid4().hex}"
        os.link(track, temporary, follow_symlinks=False)
        try:
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)

    for relative_path in sorted(published - downloaded, key=lambda path: len(path.parts), reverse=True):
        stale_track = library / relative_path
        stale_track.unlink()
        for parent in stale_track.parents:
            if parent == library or any(parent.iterdir()):
                break
            parent.rmdir()


if __name__ == "__main__":
    sync_audio(Path(sys.argv[1]), Path(sys.argv[2]))
