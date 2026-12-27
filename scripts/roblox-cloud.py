#!/usr/bin/env python3
"""Private local credentials and narrowly scoped Roblox Open Cloud asset uploads.

The key is never accepted through command arguments or environment variables.
Only Roblox's fixed HTTPS API origin receives credentials. API response bodies
and exception details are deliberately excluded from user-facing output.
"""

from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import getpass
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import sys
import time
from urllib import error, request
import uuid
import warnings
import xml.etree.ElementTree as ET


API_ORIGIN = "https://apis.roblox.com"
MAX_ASSET_BYTES = 20 * 1024 * 1024
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
MAX_PRIVATE_FILE_BYTES = 16 * 1024
MAX_PUBLICATION_JSON_BYTES = 5 * 1024 * 1024
DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
OPERATION_RE = re.compile(r"[A-Za-z0-9-]{1,128}\Z")
ID_RE = re.compile(r"[1-9][0-9]{0,19}\Z")
SHA_RE = re.compile(r"[0-9a-f]{64}\Z")
MAX_PLACE_BYTES = 20 * 1024 * 1024
DEFAULT_HUB_REGISTRY = Path.home() / ".local/state/codex/roblox-test-hub/registry.json"
FORMATS = {
    ".fbx": ("Model", "model/fbx"),
    ".gltf": ("Model", "model/gltf+json"),
    ".glb": ("Model", "model/gltf-binary"),
    ".rbxm": ("Model", "model/x-rbxm"),
    ".rbxmx": ("Model", "model/x-rbxm"),
    ".png": ("Image", "image/png"),
    ".jpg": ("Image", "image/jpeg"),
    ".jpeg": ("Image", "image/jpeg"),
    ".bmp": ("Image", "image/bmp"),
    ".tga": ("Image", "image/tga"),
    ".mp3": ("Audio", "audio/mpeg"),
    ".ogg": ("Audio", "audio/ogg"),
    ".wav": ("Audio", "audio/wav"),
    ".flac": ("Audio", "audio/flac"),
}


class UserError(Exception):
    """A fixed, safe user-facing error; never include caught exception text."""


class RejectedRequest(UserError):
    def __init__(self, status):
        self.status = status
        super().__init__(f"Roblox rejected the request (HTTP {status}); response details were withheld.")


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise UserError("Roblox returned a redirect; it was blocked to protect the key.")


def config_home() -> Path:
    value = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")))
    if not value.is_absolute() or ".." in value.parts:
        raise UserError("XDG_CONFIG_HOME must be an absolute path without parent traversal.")
    return value


def _check_directory(fd: int, *, private: bool = False) -> None:
    info = os.fstat(fd)
    uid = os.getuid()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid not in (uid, 0):
        raise UserError("The credential path must use directories owned by you or root.")
    # Root-owned sticky directories, such as /tmp, are safe traversal ancestors.
    sticky_root = info.st_uid == 0 and bool(info.st_mode & stat.S_ISVTX)
    if info.st_mode & 0o022 and not sticky_root:
        raise UserError("A credential parent directory is writable by other users.")
    if private and (info.st_uid != uid or stat.S_IMODE(info.st_mode) != 0o700):
        raise UserError("The roblox-cloud directory must be owned by you with permissions 700.")


def open_config_directory(*, create: bool = False) -> int | None:
    """Open the whole path without following directory symlinks."""
    base = config_home()
    fd = os.open("/", DIRECTORY_FLAGS)
    try:
        segments = (*base.parts[1:], "roblox-cloud")
        for index, segment in enumerate(segments):
            try:
                child = os.open(segment, DIRECTORY_FLAGS, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    return None
                os.mkdir(segment, mode=0o700, dir_fd=fd)
                child = os.open(segment, DIRECTORY_FLAGS, dir_fd=fd)
            except OSError:
                raise UserError("The credential path must not contain symlinks or invalid directories.") from None
            os.close(fd)
            fd = child
            _check_directory(fd, private=index == len(segments) - 1)
        result = fd
        fd = -1
        return result
    finally:
        if fd >= 0:
            os.close(fd)


def _check_file(fd: int) -> os.stat_result:
    info = os.fstat(fd)
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.getuid()
        or stat.S_IMODE(info.st_mode) != 0o600
        or info.st_nlink != 1
    ):
        raise UserError("Credential files must be ordinary files owned by you with permissions 600 and no hard links.")
    return info


def _read_private(fd: int, name: str, *, maximum: int = MAX_PRIVATE_FILE_BYTES) -> bytes | None:
    try:
        file_fd = os.open(name, FILE_FLAGS, dir_fd=fd)
    except FileNotFoundError:
        return None
    except OSError:
        raise UserError("Credential files must not be symlinks or special files.") from None
    try:
        info = _check_file(file_fd)
        if info.st_size > maximum:
            raise UserError(f"The private file {name} exceeds its {maximum}-byte limit.")
        with os.fdopen(file_fd, "rb", closefd=False) as stream:
            result = stream.read(maximum + 1)
        if len(result) > maximum:
            raise UserError(f"The private file {name} exceeds its {maximum}-byte limit.")
        return result
    finally:
        os.close(file_fd)


def _atomic_private_write(fd: int, name: str, content: bytes, *, maximum: int = MAX_PRIVATE_FILE_BYTES) -> None:
    # Inspect the existing destination, including symlinks, before replacing it.
    if len(content) > maximum:
        raise UserError(f"The private file {name} exceeds its {maximum}-byte limit.")
    _read_private(fd, name, maximum=maximum)
    temporary = ".new-" + uuid.uuid4().hex
    file_fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=fd)
    try:
        os.fchmod(file_fd, 0o600)
        with os.fdopen(file_fd, "wb", closefd=False) as stream:
            stream.write(content)
            stream.flush()
            os.fsync(file_fd)
        os.replace(temporary, name, src_dir_fd=fd, dst_dir_fd=fd)
        os.fsync(fd)
    finally:
        os.close(file_fd)
        try:
            os.unlink(temporary, dir_fd=fd)
        except FileNotFoundError:
            pass


def validate_key(value: str) -> str:
    value = value.strip()
    if not value or len(value) > 8192 or any(not (33 <= ord(c) <= 126) for c in value):
        raise UserError("The key must be a nonempty single line without spaces or control characters.")
    return value


def validate_creator(kind: str, creator_id: str) -> dict:
    if kind not in ("user", "group") or not ID_RE.fullmatch(str(creator_id)):
        raise UserError("Choose user or group and enter its numeric Roblox ID.")
    return {"creator_type": kind, "creator_id": str(creator_id)}


def save_credentials(key: str, creator: dict) -> None:
    key = validate_key(key)
    creator = validate_creator(creator.get("creator_type"), creator.get("creator_id"))
    fd = open_config_directory(create=True)
    try:
        # Validate both destinations before either is changed.
        _read_private(fd, "api-key")
        _read_private(fd, "config.json")
        _atomic_private_write(fd, "config.json", (json.dumps(creator) + "\n").encode())
        _atomic_private_write(fd, "api-key", (key + "\n").encode())
    finally:
        os.close(fd)


def load_credentials(*, required: bool = True) -> tuple[str | None, dict | None]:
    fd = open_config_directory()
    if fd is None:
        if required:
            raise UserError("No key is configured. Run roblox-cloud setup in a terminal.")
        return None, None
    try:
        key_data = _read_private(fd, "api-key")
        config_data = _read_private(fd, "config.json")
    finally:
        os.close(fd)
    if not key_data or not config_data:
        if required:
            raise UserError("The key setup is incomplete. Run roblox-cloud setup in a terminal.")
        return None, None
    try:
        key = validate_key(key_data.decode("ascii"))
        config = json.loads(config_data)
        creator = validate_creator(config.get("creator_type"), config.get("creator_id"))
    except (UnicodeError, ValueError, AttributeError, TypeError):
        raise UserError("The saved credential configuration is invalid. Run setup again.") from None
    return key, creator


def emit(value: dict, key: str | None = None) -> None:
    def redact(item):
        if key and isinstance(item, str):
            return item.replace(key, "[redacted]")
        if isinstance(item, dict):
            return {name: redact(child) for name, child in item.items()}
        if isinstance(item, list):
            return [redact(child) for child in item]
        return item
    print(json.dumps(redact(value), sort_keys=True, ensure_ascii=True), flush=True)


def setup(args) -> int:
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise UserError("Run roblox-cloud setup directly in a terminal so the key can be entered invisibly.")
    kind = args.creator_type or input("Upload owner: user or group [user]: ").strip().lower() or "user"
    creator_id = args.creator_id or input("Roblox owner ID (the number in the profile/group URL): ").strip()
    creator = validate_creator(kind, creator_id)
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            key = getpass.getpass("Paste Roblox API key (hidden), then press Enter: ")
        except getpass.GetPassWarning:
            raise UserError("This terminal cannot hide input. Nothing was saved; use a normal terminal.") from None
    save_credentials(key, creator)
    emit({"status": "saved", "creator": creator, "key_displayed": False}, key)
    return 0


def request_json(method: str, path: str, key: str, body: bytes | None = None, content_type: str | None = None, *, timeout: float = 30, authorized_place_id: str | None = None, authorized_metadata_place_id: str | None = None, authorized_hub_universe_id: str | None = None, authorized_hub_root_place_id: str | None = None) -> dict | list:
    is_place_publish = (method == "PATCH" and isinstance(authorized_place_id, str)
                        and bool(ID_RE.fullmatch(authorized_place_id))
                        and path == "/assets/v1/assets/" + authorized_place_id)
    is_upload = (method == "POST" and path == "/assets/v1/assets") or is_place_publish
    place_path = ("/assets/v1/assets/" + authorized_place_id
                  if isinstance(authorized_place_id, str) and ID_RE.fullmatch(authorized_place_id) else None)
    is_version_list = method == "GET" and place_path is not None and path == place_path + "/versions?maxPageSize=50"
    is_place_read = method == "GET" and place_path is not None and body is None and (
        path == place_path or is_version_list
        or (path.startswith(place_path + "/versions/")
            and bool(ID_RE.fullmatch(path[len(place_path + "/versions/"):]))))
    metadata_path = ("/assets/v1/assets/" + authorized_metadata_place_id
                     if isinstance(authorized_metadata_place_id, str) and ID_RE.fullmatch(authorized_metadata_place_id) else None)
    metadata_mask = "displayName,description,icon"
    is_metadata = metadata_path is not None and (
        method == "GET" and body is None and path == metadata_path + "?readMask=" + metadata_mask
        or method == "PATCH" and path == metadata_path + "?updateMask=icon")
    universe_path = ("/cloud/v2/universes/" + authorized_hub_universe_id
                     if isinstance(authorized_hub_universe_id, str) and ID_RE.fullmatch(authorized_hub_universe_id)
                     and isinstance(authorized_hub_root_place_id, str) and ID_RE.fullmatch(authorized_hub_root_place_id) else None)
    root_path = universe_path + "/places/" + authorized_hub_root_place_id if universe_path is not None else None
    is_hub_presentation = universe_path is not None and (
        method == "GET" and body is None and path in (universe_path, root_path)
        or method == "PATCH" and path == root_path + "?updateMask=displayName,description")
    permitted = path in ("/api-keys/v1/introspect", "/assets/v1/assets")
    permitted = permitted or is_place_publish or is_place_read or is_metadata or is_hub_presentation
    if not permitted:
        prefix = "/assets/v1/operations/"
        permitted = path.startswith(prefix) and bool(OPERATION_RE.fullmatch(path[len(prefix):]))
    if not permitted:
        raise UserError("The request endpoint is outside the permitted Roblox asset API.")
    headers = {"x-api-key": key, "Accept": "application/json", "User-Agent": "roblox-cloud-local/1"}
    if content_type:
        headers["Content-Type"] = content_type
    req = request.Request(API_ORIGIN + path, data=body, headers=headers, method=method)
    opener = request.build_opener(NoRedirect())
    try:
        with opener.open(req, timeout=max(0.1, min(timeout, 30))) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            if is_place_publish:
                raise UserError("Roblox returned an unexpectedly large publication response. The write may exist; inspect place history before retrying. No automatic retry was made.")
            if is_upload:
                raise UserError("Roblox returned an unexpectedly large upload response. The upload may exist; check your inventory before retrying. No automatic retry was made.")
            raise UserError("Roblox returned an unexpectedly large response; its content was withheld.")
        result = json.loads(raw)
        if not isinstance(result, dict) and not (is_version_list and isinstance(result, list)):
            raise ValueError()
        return result
    except error.HTTPError as exc:
        status = int(exc.code)
        exc.close()
        if is_place_publish and status >= 500:
            raise UserError("Publication returned a server error. Roblox may have accepted the write; inspect place history before retrying. No automatic retry was made.") from None
        if is_upload and status >= 500:
            raise UserError("Upload returned a server error. Roblox may have accepted it; check your inventory before retrying. No automatic retry was made.") from None
        if is_hub_presentation and method == "PATCH" and status >= 500:
            raise UserError("The root-place metadata request returned a server error. Roblox may have accepted it; reconcile GET readback without resending the PATCH.") from None
        raise RejectedRequest(status) from None
    except (error.URLError, TimeoutError, OSError):
        if is_place_publish:
            raise UserError("The publication connection failed. Roblox may have accepted the write; inspect place history before retrying. No automatic retry was made.") from None
        if is_upload:
            raise UserError("The upload connection failed. Roblox may have accepted it; check your inventory before retrying. No automatic retry was made.") from None
        raise UserError("The Roblox connection failed or timed out; request details were withheld.") from None
    except (ValueError, UnicodeError):
        if is_place_publish:
            raise UserError("Roblox returned an invalid publication response. The write may exist; inspect place history before retrying. No automatic retry was made.") from None
        if is_upload:
            raise UserError("Roblox returned an invalid upload response. The upload may exist; check your inventory before retrying. No automatic retry was made.") from None
        raise UserError("Roblox returned an invalid response; its content was withheld.") from None


def check(args) -> int:
    key, creator = load_credentials()
    result = request_json("POST", "/api-keys/v1/introspect", key, json.dumps({"apiKey": key}).encode(), "application/json")
    if not isinstance(result.get("enabled"), bool) or not isinstance(result.get("expired"), bool):
        raise UserError("Roblox did not return a recognizable key validation response.")
    valid = result["enabled"] and not result["expired"]
    permissions = set()
    universe_place_permissions = set()
    scope_summary = []
    scopes = result.get("scopes", [])
    if isinstance(scopes, list):
        for scope in scopes:
            if isinstance(scope, dict):
                name = scope.get("name")
                if len(scope_summary) < 64 and isinstance(name, str) and re.fullmatch(r"[a-z][a-z0-9_.-]{0,79}", name):
                    operations = scope.get("operations", [])
                    clean_operations = sorted({v for v in operations[:32] if isinstance(v, str)
                                               and re.fullmatch(r"[a-z][a-z0-9_.:-]{0,63}", v)}) if isinstance(operations, list) else []
                    universes = scope.get("universeIds", [])
                    universes = list(universes[:64]) if isinstance(universes, list) else []
                    if "universeId" in scope:
                        universes.append(scope["universeId"])
                    clean_universes = sorted({str(v) for v in universes if type(v) in (str, int)
                                             and (str(v) == "*" or ID_RE.fullmatch(str(v)))})[:64]
                    scope_summary.append({"name": name, "operations": clean_operations, "universe_ids": clean_universes})
            if isinstance(scope, dict) and scope.get("name") == "asset":
                operations = scope.get("operations", [])
                if isinstance(operations, list):
                    permissions.update(x for x in operations if isinstance(x, str) and x in ("read", "write"))
            if isinstance(scope, dict) and scope.get("name") == "universe.place":
                operations = scope.get("operations", [])
                if isinstance(operations, list):
                    universe_place_permissions.update(x for x in operations if isinstance(x, str) and x in ("read", "write"))
    raw_name = result.get("name")
    key_name = re.sub(r"[^A-Za-z0-9 ._:/()@+=\-]", "", raw_name.replace(key, "redacted"))[:120].strip() if isinstance(raw_name, str) else None
    output = {"status": "valid" if valid else "inactive", "enabled": result["enabled"], "expired": result["expired"], "asset_permissions": sorted(permissions), "universe_place_permissions": sorted(universe_place_permissions), "key_name": key_name, "scope_summary": scope_summary, "creator": creator}
    authorized = str(result.get("authorizedUserId", ""))
    if ID_RE.fullmatch(authorized):
        output["authorized_user_id"] = authorized
    emit(output, key)
    return 0 if valid else 1


def read_asset(path: Path) -> tuple[bytes, str, str]:
    suffix = path.suffix.lower()
    if suffix not in FORMATS:
        raise UserError("Unsupported asset format. Use FBX, GLB, self-contained glTF, RBXM/RBXMX, PNG/JPEG/BMP/TGA, or MP3/OGG/WAV/FLAC.")
    try:
        file_fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK)
        with os.fdopen(file_fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise UserError("The upload source must be an ordinary file.")
            if not 0 < info.st_size <= MAX_ASSET_BYTES:
                raise UserError("The upload source must contain between 1 byte and 20 MiB.")
            content = stream.read(MAX_ASSET_BYTES + 1)
    except OSError:
        raise UserError("The upload source could not be read.") from None
    if not 0 < len(content) <= MAX_ASSET_BYTES:
        raise UserError("The upload source must contain between 1 byte and 20 MiB.")
    if suffix == ".gltf":
        try:
            gltf = json.loads(content)
            if not isinstance(gltf, dict):
                raise ValueError()
            for collection in ("buffers", "images"):
                entries = gltf.get(collection, [])
                if not isinstance(entries, list):
                    raise ValueError()
                for item in entries:
                    if not isinstance(item, dict):
                        raise ValueError()
                    uri = item.get("uri")
                    if uri is not None and (not isinstance(uri, str) or not uri.startswith("data:")):
                        raise UserError("This glTF depends on external files. Export a self-contained GLB before uploading.")
        except (ValueError, UnicodeError):
            raise UserError("The glTF file is not valid JSON.") from None
    asset_type, mime = FORMATS[suffix]
    return content, asset_type, mime


def multipart(content: bytes, suffix: str, metadata: dict, mime: str) -> tuple[bytes, str]:
    boundary = "roblox-cloud-" + uuid.uuid4().hex
    header = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"request\"\r\nContent-Type: application/json\r\n\r\n"
    ).encode()
    file_header = (
        f"\r\n--{boundary}\r\nContent-Disposition: form-data; name=\"fileContent\"; filename=\"asset{suffix}\"\r\nContent-Type: {mime}\r\n\r\n"
    ).encode()
    body = header + json.dumps(metadata).encode() + file_header + content + f"\r\n--{boundary}--\r\n".encode()
    return body, "multipart/form-data; boundary=" + boundary


def operation_id(value: str) -> str:
    if not isinstance(value, str):
        raise UserError("Roblox did not return a usable operation ID; check your inventory before retrying the upload.")
    if value.startswith("operations/"):
        value = value[len("operations/"):]
    if not OPERATION_RE.fullmatch(value):
        raise UserError("The operation ID is invalid; no request was sent to that operation.")
    return value


def operation_error_summary(value, key: str) -> dict:
    """Return a bounded code and fixed diagnostic label, never server text."""
    code = value.get("code", value.get("error")) if isinstance(value, dict) else None
    if isinstance(value, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", value):
        code = value
    summary = {}
    if isinstance(code, int) and not isinstance(code, bool) and -(2 ** 31) <= code < 2 ** 31:
        summary["error_code"] = code
    elif (isinstance(code, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", code)
          and not (key and (key in code or code in key))):
        summary["error_code"] = code
    # Inspect only a bounded message prefix in memory. Details and other fields
    # are not traversed, copied, hashed or returned.
    message = value.get("message", "") if isinstance(value, dict) else value
    text = message[:4096] if isinstance(message, str) else ""
    if key:
        text = text.replace(key, "[redacted]")
    text = " ".join(text.casefold().split())
    accepted = summary.get("error_code")
    canonical = accepted.upper() if isinstance(accepted, str) else accepted
    permission = ("permission denied", "not authorized", "not authorised", "unauthorized", "unauthorised",
                  "insufficient permission", "does not have permission", "do not have permission",
                  "not owned by", "insufficient scope", "missing scope", "invalid api key")
    unsupported = ("not supported", "unsupported", "not allowed", "not permitted", "only supports models",
                   "only models are supported", "only supports model", "only models can")
    invalid_xml = ("invalid xml", "malformed xml", "parse xml", "xml parse", "xml parsing", "xml syntax", "well-formed", "well formed")
    if canonical in (7, 16, 401, 403, "PERMISSION_DENIED", "UNAUTHENTICATED", "FORBIDDEN", "UNAUTHORIZED") or any(p in text for p in permission):
        category = "permission"
    elif canonical in ("INVALID_XML", "XML_PARSE_ERROR", "INVALID_XML_FORMAT") or any(p in text for p in invalid_xml):
        category = "invalid-xml"
    elif (("place" in text or "rbxl" in text) and any(p in text for p in unsupported)) or canonical in ("UNSUPPORTED_PLACE", "UNSUPPORTED_PLACE_FORMAT"):
        category = "unsupported-place-format"
    elif (any(p in text for p in unsupported) and any(p in text for p in ("asset", "file", "format", "model", "extension"))) or canonical in ("UNSUPPORTED_ASSET_TYPE", "ASSET_TYPE_NOT_SUPPORTED", "UNSUPPORTED_FORMAT", "UNSUPPORTED_FILE_TYPE"):
        category = "unsupported-format"
    elif canonical in (1, 4, 8, 10, 13, 14, 408, 429, 499, 500, 502, 503, 504,
                       "CANCELLED", "DEADLINE_EXCEEDED", "RESOURCE_EXHAUSTED", "ABORTED", "INTERNAL", "UNAVAILABLE") or any(p in text for p in ("temporarily unavailable", "try again later", "timed out", "rate limit")):
        category = "transient"
    else:
        category = "unknown"
    summary["error_category"] = category
    return summary


def wait_for_operation(identifier: str, key: str, wait_timeout: float) -> dict:
    identifier = operation_id(identifier)
    deadline = time.monotonic() + wait_timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return {"status": "pending", "operation_id": identifier}
        result = request_json("GET", "/assets/v1/operations/" + identifier, key, timeout=min(remaining, 30))
        if result.get("done") is True:
            if result.get("error"):
                output = {"status": "failed", "operation_id": identifier}
                output.update(operation_error_summary(result["error"], key))
                return output
            asset = result.get("response")
            if not isinstance(asset, dict):
                raise UserError("The completed operation did not include asset information.")
            asset_id = str(asset.get("assetId", ""))
            if not ID_RE.fullmatch(asset_id):
                asset_path = asset.get("path", "")
                if isinstance(asset_path, str) and asset_path.startswith("assets/"):
                    asset_id = asset_path[len("assets/"):]
            if not ID_RE.fullmatch(asset_id):
                raise UserError("The completed operation did not include a valid asset ID.")
            output = {"status": "complete", "operation_id": identifier, "asset_id": asset_id}
            revision = str(asset.get("revisionId", ""))
            if ID_RE.fullmatch(revision):
                output["revision_id"] = revision
            if isinstance(asset.get("isPublished"), bool):
                output["is_published"] = asset["isPublished"]
            moderation = asset.get("moderationResult", {})
            if isinstance(moderation, dict):
                state = moderation.get("moderationState")
                if state in ("MODERATION_STATE_UNSPECIFIED", "MODERATION_STATE_REVIEWING", "MODERATION_STATE_APPROVED", "MODERATION_STATE_REJECTED", "Reviewing", "Approved", "Rejected"):
                    output["moderation_status"] = state
            return output
        if result.get("done") not in (False, None):
            raise UserError("Roblox returned an invalid operation state.")
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(2, remaining))


def upload(args) -> int:
    if not args.name.strip() or len(args.name) > 100:
        raise UserError("Supply a nonempty asset name of at most 100 characters.")
    if len(args.description) > 1000:
        raise UserError("The asset description must contain at most 1000 characters.")
    content, asset_type, mime = read_asset(Path(args.file))
    if args.dry_run:
        emit({"status": "dry_run", "asset_type": asset_type, "name": args.name, "description": args.description, "content_type": mime, "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest(), "expected_price": 0, "request_sent": False})
        return 0
    key, creator = load_credentials()
    creator_field = "userId" if creator["creator_type"] == "user" else "groupId"
    metadata = {"assetType": asset_type, "displayName": args.name, "description": args.description,
                "creationContext": {"creator": {creator_field: creator["creator_id"]}, "expectedPrice": 0}}
    body, content_type = multipart(content, Path(args.file).suffix.lower(), metadata, mime)
    result = request_json("POST", "/assets/v1/assets", key, body, content_type)
    try:
        identifier = operation_id(result.get("path"))
    except UserError:
        raise UserError("Roblox returned no usable upload operation ID. The upload may exist; check your inventory before retrying. No automatic retry was made.") from None
    emit({"status": "accepted", "operation_id": identifier, "asset_type": asset_type, "creator": creator}, key)
    output = wait_for_operation(identifier, key, args.wait_timeout)
    emit(output, key)
    return 0 if output["status"] == "complete" else 2 if output["status"] == "pending" else 1


def publication_directory(path: Path, *, private: bool = False) -> int:
    """Open owned, non-writable-by-others ancestors without following links."""
    path = path.expanduser().absolute()
    if ".." in path.parts:
        raise UserError("Publication paths must not contain parent traversal.")
    fd = os.open("/", DIRECTORY_FLAGS)
    try:
        for segment in path.parts[1:]:
            child = os.open(segment, DIRECTORY_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
            info = os.fstat(fd)
            sticky_root = info.st_uid == 0 and bool(info.st_mode & stat.S_ISVTX)
            if info.st_uid not in (os.getuid(), 0) or (info.st_mode & 0o022 and not sticky_root):
                raise UserError("Publication directories must be owned and protected from other users' writes.")
        info = os.fstat(fd)
        if private and (info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700):
            raise UserError("The hub state directory must be owned by you with permissions 700.")
        answer, fd = fd, -1
        return answer
    except OSError:
        raise UserError("Publication directories must exist without symlinks or special components.") from None
    finally:
        if fd >= 0:
            os.close(fd)


def publication_bytes(path: Path, maximum: int, *, private: bool = False) -> bytes:
    directory = publication_directory(path.parent)
    try:
        fd = os.open(path.name, FILE_FLAGS, dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            before = os.fstat(stream.fileno())
            if (not stat.S_ISREG(before.st_mode) or before.st_uid != os.getuid()
                    or before.st_nlink != 1 or before.st_mode & 0o022
                    or (private and stat.S_IMODE(before.st_mode) != 0o600)):
                raise UserError("Publication input must be an owned regular file without links or unsafe permissions.")
            if not 0 < before.st_size <= maximum:
                raise UserError("Publication input is empty or exceeds its bounded size limit.")
            raw = stream.read(maximum + 1)
            after = os.fstat(stream.fileno())
            if (len(raw) != before.st_size or len(raw) > maximum
                    or (before.st_size, before.st_mtime_ns, before.st_ctime_ns)
                    != (after.st_size, after.st_mtime_ns, after.st_ctime_ns)):
                raise UserError("Publication input changed while being read.")
            return raw
    except OSError:
        raise UserError("Publication input could not be read without following links.") from None
    finally:
        os.close(directory)


def publication_json(path: Path, *, private: bool = False) -> tuple[dict, bytes]:
    raw = publication_bytes(path, MAX_PUBLICATION_JSON_BYTES, private=private)
    try:
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError()
        return value, raw
    except (ValueError, UnicodeError):
        raise UserError("Publication metadata must be one valid JSON object.") from None


def require_publication(value: bool, message: str) -> None:
    if not value:
        raise UserError(message)


def publication_proof(registry: Path, reference: dict) -> tuple[dict, str]:
    require_publication(isinstance(reference, dict), "A retained target verification receipt is required.")
    sha = reference.get("sha256")
    require_publication(isinstance(sha, str) and bool(SHA_RE.fullmatch(sha)), "Target receipt hash is invalid.")
    expected = registry.parent / "receipts" / (sha + ".json")
    require_publication(reference.get("path") == str(expected), "Target receipt must be retained in this hub's receipt directory.")
    value, raw = publication_json(expected, private=True)
    require_publication(len(raw) == reference.get("bytes") and hashlib.sha256(raw).hexdigest() == sha,
                        "Retained target verification receipt changed.")
    return value, sha


def authorize_place_read(args) -> dict:
    """Allow metadata reads for registered private-hub targets, even while a write is uncertain."""
    registry = Path(args.registry).expanduser().absolute()
    directory = publication_directory(registry.parent, private=True)
    os.close(directory)
    value, _ = publication_json(registry, private=True)
    hub, projects = value.get("hub"), value.get("projects")
    require_publication(value.get("schemaVersion") == 1 and isinstance(hub, dict)
                        and isinstance(projects, dict) and all(isinstance(x, dict) for x in projects.values()),
                        "The shared hub registry is invalid.")
    require_publication(hub.get("privacy") == "Private" and hub.get("ownerOnly") is True,
                        "Inspect only the registered private owner-only test hub.")
    require_publication(all(type(hub.get(k)) is int and 0 < hub[k] <= 9007199254740991
                            for k in ("universeId", "startPlaceId", "ownerUserId")), "Registered hub IDs are invalid.")
    place_id = str(args.place_id)
    require_publication(bool(ID_RE.fullmatch(place_id)), "Place ID must be a positive numeric ID.")
    initial, _ = publication_proof(registry, hub.get("verificationReceipt"))
    require_publication(initial.get("schemaVersion") == 1 and initial.get("status") == "private-hub-verified"
                        and all(initial.get(k) == hub[k] for k in ("universeId", "startPlaceId", "ownerUserId"))
                        and initial.get("privacy") == "Private" and initial.get("ownerOnly") is True,
                        "The hub's retained private ownership verification does not match.")
    matches = [(slot, row) for slot, row in projects.items() if str(row.get("placeId")) == place_id]
    if place_id == str(hub["startPlaceId"]):
        require_publication(not matches, "The hub entry place is also assigned to a project.")
        slot = "hub"
    else:
        require_publication(len(matches) == 1, "Place ID must belong to exactly one registered private-hub project.")
        slot, target = matches[0]
        require_publication(isinstance(slot, str) and bool(re.fullmatch(r"[a-z][a-z0-9-]{0,63}", slot))
                            and slot not in ("skybound", "skybound-expedition", "merge-of-top-games"),
                            "Invalid or protected preview slot.")
        require_publication(type(target.get("placeId")) is int
                            and all(target.get(k) == hub[k] for k in ("universeId", "ownerUserId")),
                            "The registered project does not match this private hub.")
        proof, _ = publication_proof(registry, target.get("targetVerificationReceipt"))
        require_publication(proof.get("schemaVersion") == 1 and proof.get("status") == "private-place-verified"
                            and proof.get("placeId") == target["placeId"]
                            and all(proof.get(k) == hub[k] for k in ("universeId", "ownerUserId"))
                            and proof.get("privacy") == "Private" and proof.get("ownerOnly") is True,
                            "The retained private place verification does not match.")
    return {"place_id": place_id, "universe_id": str(hub["universeId"]),
            "registered_owner_user_id": str(hub["ownerUserId"]), "slot": slot}


def inspected_place_metadata(value: dict, target: dict, *, version: str | None = None) -> dict:
    """Return typed identity/version fields only, never arbitrary API strings or inferred publication."""
    require_publication(isinstance(value, dict), "Roblox returned invalid place metadata; its content was withheld.")
    place_id = target["place_id"]
    expected_path = "assets/" + place_id + ("/versions/" + version if version else "")
    identity = value.get("path")
    asset_id = value.get("assetId")
    require_publication(identity == expected_path or (version is None and str(asset_id) == place_id),
                        "Roblox returned a different or missing place identity.")
    require_publication((identity is None or identity == expected_path)
                        and (asset_id is None or type(asset_id) in (int, str) and str(asset_id) == place_id),
                        "Roblox returned conflicting place identities.")
    asset_type = value.get("assetType")
    require_publication(asset_type in (None, "Place", "ASSET_TYPE_PLACE"), "Roblox did not return a Place asset.")
    context = value.get("creationContext")
    require_publication(context is None or isinstance(context, dict), "Roblox returned an invalid place creation context.")
    creator = context.get("creator") if context is not None else None
    owner = None
    if creator is not None:
        require_publication(isinstance(creator, dict) and str(creator.get("userId")) == target["registered_owner_user_id"]
                            and creator.get("groupId") in (None, "", 0), "Roblox returned a different or invalid place creator.")
        owner = {"user_id": str(creator["userId"])}
    revision = version if version else value.get("revisionId")
    require_publication(revision is None or type(revision) in (str, int) and bool(ID_RE.fullmatch(str(revision))),
                        "Roblox returned an invalid place revision.")
    published = value.get("published" if version else "isPublished")
    require_publication(published is None or type(published) is bool, "Roblox returned an invalid publication flag.")
    time_value = value.get("createTime" if version else "revisionCreateTime")
    timestamp = None
    if time_value is not None:
        require_publication(isinstance(time_value, str) and len(time_value) <= 64,
                            "Roblox returned an invalid revision timestamp.")
        try:
            parsed = dt.datetime.fromisoformat(time_value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                raise ValueError()
            timestamp = parsed.astimezone(dt.timezone.utc).isoformat()
        except ValueError:
            raise UserError("Roblox returned an invalid revision timestamp.") from None
    return {"asset_id": place_id, "revision_id": str(revision) if revision is not None else None,
            "is_published": published, "creator": owner, "revision_create_time": timestamp}


def inspect_place(args) -> int:
    target = authorize_place_read(args)
    if args.version is not None:
        require_publication(bool(ID_RE.fullmatch(args.version)), "Version must be a positive numeric ID.")
    if args.dry_run:
        emit(dict(target, status="dry_run", request_sent=False, read_only=True))
        return 0
    key, creator = load_credentials()
    require_publication(creator == {"creator_type": "user", "creator_id": target["registered_owner_user_id"]},
                        "The configured creator must own this registered private test hub.")
    path = "/assets/v1/assets/" + target["place_id"]
    metadata = request_json("GET", path, key, authorized_place_id=target["place_id"])
    result = dict(target, status="inspected", read_only=True,
                  observed_at=dt.datetime.now(dt.timezone.utc).isoformat(),
                  asset=inspected_place_metadata(metadata, target))
    if args.versions:
        versions = request_json("GET", path + "/versions?maxPageSize=50", key, authorized_place_id=target["place_id"])
        if isinstance(versions, dict):
            versions = versions.get("assetVersions")
        require_publication(isinstance(versions, list) and len(versions) <= 50, "Roblox returned an invalid bounded version list.")
        rows = []
        for row in versions:
            raw_path = row.get("path") if isinstance(row, dict) else None
            prefix = "assets/" + target["place_id"] + "/versions/"
            require_publication(isinstance(raw_path, str) and raw_path.startswith(prefix)
                                and bool(ID_RE.fullmatch(raw_path[len(prefix):])), "Roblox returned an invalid version identity.")
            rows.append(inspected_place_metadata(row, target, version=raw_path[len(prefix):]))
        result.update(versions=rows, version_page_limit=50, history_complete=False)
    elif args.version is not None:
        row = request_json("GET", path + "/versions/" + args.version, key, authorized_place_id=target["place_id"])
        result["version"] = inspected_place_metadata(row, target, version=args.version)
    emit(result, key)
    return 0


def authorize_place(args, *, resume: bool = False) -> dict:
    registry = Path(args.registry).expanduser().absolute()
    directory = publication_directory(registry.parent, private=True)
    os.close(directory)
    x, _ = publication_json(registry, private=True)
    require_publication(x.get("schemaVersion") == 1 and isinstance(x.get("projects"), dict), "The shared hub registry is invalid.")
    require_publication(all(isinstance(row, dict) for row in x["projects"].values()), "The registered project allowlist contains a malformed row.")
    hub, lease = x.get("hub"), x.get("lease")
    require_publication(isinstance(hub, dict) and isinstance(lease, dict), "A registered private hub and publication lease are required.")
    require_publication(hub.get("privacy") == "Private" and hub.get("ownerOnly") is True, "Only the registered private owner-only test hub can be updated.")
    for value in (hub.get("universeId"), hub.get("startPlaceId"), hub.get("ownerUserId")):
        require_publication(type(value) is int and 0 < value <= 9007199254740991, "Registered hub IDs are invalid.")
    require_publication(isinstance(args.lease_token, str) and bool(re.fullmatch(r"[0-9a-f]{32}", args.lease_token))
                        and lease.get("token") == args.lease_token, "The active publication lease token is required.")
    phase = lease.get("phase")
    allowed = ("submitted", "uncertain") if resume else (("prepared", "submitted") if args.dry_run else ("submitted",))
    require_publication(phase in allowed, "Prepare and mark this publication submitted before dispatch; uncertain writes can only be resumed.")
    owner = lease.get("owner")
    require_publication(isinstance(owner, dict) and type(owner.get("pid")) is int and owner["pid"] > 0, "A live publication lease owner is required.")
    try:
        fields = Path(f"/proc/{owner['pid']}/stat").read_text().rsplit(")", 1)[1].split()
        current_boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        active = fields[0] != "Z" and fields[19] == owner.get("startTimeTicks") and current_boot == owner.get("bootId")
    except (OSError, IndexError):
        active = False
    expires = lease.get("expiresAt")
    require_publication(active and type(expires) in (int, float) and math.isfinite(expires) and expires > time.time(),
                        "The publication lease owner must be live and its lease unexpired.")
    pending = lease.get("pending")
    require_publication(isinstance(pending, dict), "The lease has no exact pending publication.")
    for field in ("universeId", "ownerUserId"):
        require_publication(pending.get(field) == hub[field], "Pending target differs from the permanent private hub.")
    require_publication(ID_RE.fullmatch(str(args.place_id)) is not None and type(pending.get("placeId")) is int
                        and str(pending["placeId"]) == str(args.place_id), "Place ID is outside this exact pending publication.")
    slot = pending.get("slot")
    require_publication(isinstance(slot, str) and bool(re.fullmatch(r"[a-z][a-z0-9-]{0,63}", slot))
                        and slot not in ("skybound", "skybound-expedition", "merge-of-top-games"), "Invalid or protected preview slot.")
    if slot == "hub":
        require_publication(pending["placeId"] == hub["startPlaceId"], "The hub must retain its permanent start place.")
    else:
        require_publication(pending["placeId"] != hub["startPlaceId"], "A project cannot overwrite the hub entry place.")
        require_publication(all(k == slot or v.get("placeId") != pending["placeId"] for k, v in x["projects"].items()),
                            "The target belongs to another project slot.")
        previous = x["projects"].get(slot)
        require_publication(previous is None or (isinstance(previous, dict) and previous.get("placeId") == pending["placeId"]),
                            "An existing project must retain its registered place ID.")
    initial, _ = publication_proof(registry, hub.get("verificationReceipt"))
    require_publication(initial.get("schemaVersion") == 1 and initial.get("status") == "private-hub-verified"
                        and all(initial.get(k) == hub[k] for k in ("universeId", "startPlaceId", "ownerUserId"))
                        and initial.get("privacy") == "Private" and initial.get("ownerOnly") is True,
                        "The hub's retained private ownership verification does not match.")
    proof, proof_sha = publication_proof(registry, pending.get("targetVerificationReceipt"))
    proof_place = proof.get("startPlaceId") if slot == "hub" else proof.get("placeId")
    require_publication(proof.get("schemaVersion") == 1 and proof.get("status") == ("private-hub-verified" if slot == "hub" else "private-place-verified")
                        and proof_place == pending["placeId"] and proof.get("universeId") == hub["universeId"]
                        and proof.get("ownerUserId") == hub["ownerUserId"] and proof.get("privacy") == "Private" and proof.get("ownerOnly") is True,
                        "The target's retained private ownership and universe membership verification does not match.")
    require_publication(all(isinstance(proof.get(k), str) and proof[k].strip() for k in ("observedAt", "verificationMethod")),
                        "The target proof must record its actual observation and verification method.")
    source = pending.get("source")
    require_publication(isinstance(source, dict) and isinstance(args.expected_sha256, str) and bool(SHA_RE.fullmatch(args.expected_sha256))
                        and source.get("sha256") == args.expected_sha256, "Source SHA-256 must match the exact pending immutable snapshot.")
    path = Path(args.file).expanduser().absolute()
    require_publication(path.suffix.lower() in (".rbxlx", ".rbxl") and source.get("snapshot") == str(path)
                        and path.parent == registry.parent / "sources" and path.stem == args.expected_sha256,
                        "Publish only this hub's retained immutable place snapshot.")
    require_publication(not any(p == "merge_of_top_games" for p in Path(source.get("path", "")).parts), "Protected controller sources cannot use this publisher.")
    raw = publication_bytes(path, MAX_PLACE_BYTES, private=True)
    require_publication(len(raw) == source.get("bytes") and hashlib.sha256(raw).hexdigest() == args.expected_sha256,
                        "The retained place bytes or SHA-256 changed.")
    if path.suffix.lower() == ".rbxlx":
        require_publication(b"<!DOCTYPE" not in raw.upper() and b"<!ENTITY" not in raw.upper(), "Place XML declarations/entities are not accepted.")
        try:
            xml = ET.fromstring(raw)
            require_publication(xml.tag == "roblox" and xml.get("version") == "4" and any(c.tag == "Item" for c in xml), "Expected an actual saved Roblox XML place.")
        except ET.ParseError:
            raise UserError("The place XML is invalid.") from None
    else:
        require_publication(len(raw) >= 32 and raw.startswith(b"<roblox!\x89\xff\r\n\x1a\n"), "Expected an actual saved Roblox binary place.")
    logical_id = pending.get("operationId")
    require_publication(isinstance(logical_id, str) and bool(re.fullmatch(r"[0-9a-f]{32}", logical_id)), "Pending publication ID is invalid.")
    return {"registry": registry, "hub": hub, "pending": pending, "content": raw, "suffix": path.suffix.lower(),
            "proofSha256": proof_sha, "leaseId": lease.get("id")}


def publish_place(args) -> int:
    """Update exactly one previously verified private-hub place; never create one."""
    auth = authorize_place(args, resume=bool(args.resume_operation))
    hub, pending, content = auth["hub"], auth["pending"], auth["content"]
    summary = {"place_id": str(pending["placeId"]), "universe_id": str(hub["universeId"]), "slot": pending["slot"],
               "sha256": args.expected_sha256, "bytes": len(content), "live_privacy_queried": False,
               "privacy_verification": "retained Studio/dashboard target attestation", "hub_operation_id": pending["operationId"]}
    if args.dry_run:
        emit(dict(summary, status="dry_run", request_sent=False, operation="resume" if args.resume_operation else "publish-place"))
        return 0
    key, creator = load_credentials()
    require_publication(creator == {"creator_type": "user", "creator_id": str(hub["ownerUserId"])}, "The configured creator must own this registered private test hub.")
    state_fd = publication_directory(auth["registry"].parent, private=True)
    receipts_fd = lock_fd = None
    try:
        try:
            os.mkdir("publisher-receipts", mode=0o700, dir_fd=state_fd)
        except FileExistsError:
            pass
        receipts_fd = os.open("publisher-receipts", DIRECTORY_FLAGS, dir_fd=state_fd)
        _check_directory(receipts_fd, private=True)
        lock_fd = os.open("publisher.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=state_fd)
        _check_file(lock_fd)
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise UserError("Another private-hub publication is dispatching; no request was sent.") from None
        refreshed = authorize_place(args, resume=bool(args.resume_operation))
        require_publication(refreshed["pending"] == pending and refreshed["leaseId"] == auth["leaseId"], "The pending publication changed before dispatch.")
        name = pending["operationId"] + ".json"
        receipt_path = auth["registry"].parent / "publisher-receipts" / name
        old_raw = _read_private(receipts_fd, name)
        if args.resume_operation:
            require_publication(old_raw is not None, "No accepted publication journal exists for this operation.")
            journal = json.loads(old_raw)
            identifier = operation_id(args.resume_operation)
            require_publication(journal.get("schemaVersion") == 1 and journal.get("status") in ("accepted", "pending", "published", "cloud-operation-failed")
                                and journal.get("cloudOperationId") == identifier and journal.get("operationId") == pending["operationId"]
                                and journal.get("sourceSha256") == args.expected_sha256 and journal.get("sourceBytes") == len(content)
                                and all(journal.get(k) == pending[k] for k in ("slot", "universeId", "placeId", "ownerUserId")),
                                "Resume only the recorded accepted cloud operation for these exact place bytes.")
        else:
            require_publication(old_raw is None, "This publication was already attempted; inspect its journal and resume the accepted operation instead of resubmitting.")
            journal = {"schemaVersion": 1, "status": "dispatch-started-outcome-unknown", "operationId": pending["operationId"],
                       "slot": pending["slot"], "universeId": hub["universeId"], "placeId": pending["placeId"], "ownerUserId": hub["ownerUserId"],
                       "sourceSha256": args.expected_sha256, "sourceBytes": len(content), "privacy": "Private", "ownerOnly": True,
                       "livePrivacyQueried": False, "targetVerificationReceiptSha256": auth["proofSha256"],
                       "startedAt": dt.datetime.now(dt.timezone.utc).isoformat()}
            _atomic_private_write(receipts_fd, name, (json.dumps(journal, sort_keys=True) + "\n").encode())
            mime = "application/xml" if auth["suffix"] == ".rbxlx" else "application/octet-stream"
            metadata = {"assetId": pending["placeId"], "assetType": "Place", "published": True,
                        "creationContext": {"creator": {"userId": str(hub["ownerUserId"])}, "expectedPrice": 0}}
            body, content_type = multipart(content, auth["suffix"], metadata, mime)
            result = request_json("PATCH", "/assets/v1/assets/" + str(pending["placeId"]), key, body, content_type,
                                  authorized_place_id=str(pending["placeId"]))
            try:
                identifier = operation_id(result.get("path"))
            except UserError:
                raise UserError("Roblox returned no usable publication operation ID. The write may exist; inspect place history before retrying. No automatic retry was made.") from None
            require_publication(key not in identifier, "Roblox returned an unsafe publication identifier; inspect place history without resubmitting.")
            journal.update(status="accepted", cloudOperationId=identifier)
            _atomic_private_write(receipts_fd, name, (json.dumps(journal, sort_keys=True) + "\n").encode())
        require_publication(key not in identifier, "The recorded publication identifier is unsafe; inspect place history without resubmitting.")
        emit(dict(summary, status="accepted", operation_id=identifier, receipt_path=str(receipt_path), publication_request_sent=not bool(args.resume_operation)), key)
        output = wait_for_operation(identifier, key, args.wait_timeout)
        if output["status"] == "complete":
            require_publication(output.get("asset_id") == str(pending["placeId"]), "Completed publication returned a different asset ID; inspect history before any new write.")
            require_publication(output.get("is_published") is True and ID_RE.fullmatch(output.get("revision_id", "")) is not None,
                                "The accepted operation did not verify a published place version; inspect its history before any new write.")
            version = int(output["revision_id"])
            require_publication(version <= 9007199254740991, "Published place version exceeds the supported safe integer range.")
            journal.update(status="published", placeVersion=version, isPublished=True,
                           observedAt=dt.datetime.now(dt.timezone.utc).isoformat(),
                           verificationMethod="Assets API operation completed; private ownership/membership from retained Studio/dashboard attestation; no live privacy query")
        else:
            journal.update(status="pending" if output["status"] == "pending" else "cloud-operation-failed")
            if "error_code" in output:
                journal["errorCode"] = output["error_code"]
            if "error_category" in output:
                journal["errorCategory"] = output["error_category"]
        _atomic_private_write(receipts_fd, name, (json.dumps(journal, sort_keys=True) + "\n").encode())
        emit(dict(summary, **output, receipt_path=str(receipt_path)), key)
        return 0 if journal["status"] == "published" else 2 if output["status"] == "pending" else 1
    finally:
        for fd in (lock_fd, receipts_fd, state_fd):
            if fd is not None:
                os.close(fd)


def presentation_encoded(value: dict) -> bytes:
    return (json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode()


def authorize_presentation(args) -> dict:
    """Bind a metadata-only request to the registered root, lease and exact pending fields."""
    registry = Path(args.registry).expanduser().absolute()
    require_publication(registry.name == "registry.json", "Use the shared hub registry.json for presentation synchronization.")
    x, raw = publication_json(registry, private=True)
    hub, lease, p = x.get("hub"), x.get("lease"), x.get("presentation")
    require_publication(isinstance(hub, dict) and isinstance(lease, dict) and isinstance(p, dict)
                        and p.get("schemaVersion") == 1, "A configured hub presentation and live lease are required.")
    target = authorize_place_read(argparse.Namespace(registry=registry, place_id=hub.get("startPlaceId")))
    require_publication(target["slot"] == "hub", "Presentation updates may target only the registered hub root.")
    require_publication(isinstance(args.lease_token, str) and bool(re.fullmatch(r"[0-9a-f]{32}", args.lease_token))
                        and lease.get("token") == args.lease_token and lease.get("phase") in ("idle", "prepared"),
                        "A matching idle/prepared presentation lease is required; reconcile content publication first.")
    owner = lease.get("owner")
    require_publication(isinstance(owner, dict) and type(owner.get("pid")) is int and owner["pid"] > 0,
                        "A live presentation lease owner is required.")
    try:
        proc = Path(f"/proc/{owner['pid']}/stat").read_text().rsplit(")", 1)[1].split()
        live = proc[0] != "Z" and proc[19] == owner.get("startTimeTicks") and Path("/proc/sys/kernel/random/boot_id").read_text().strip() == owner.get("bootId")
    except (OSError, IndexError):
        live = False
    expires = lease.get("expiresAt")
    require_publication(live and type(expires) in (int, float) and math.isfinite(expires) and expires > time.time(),
                        "The presentation lease owner must be live and its lease unexpired.")
    revision = p.get("revision")
    require_publication(type(revision) is int and 0 < revision <= 9007199254740991, "Invalid hub presentation revision.")
    pending = p.get("pending")
    repair_pending = False
    if pending is None:
        require_publication(p.get("appliedRevision") == revision, "Hub presentation is missing its pending or applied state.")
        applied = p.get("applied")
        require_publication(isinstance(applied, dict), "Applied presentation receipt is missing.")
        if applied.get("experienceVerified") is True:
            return {"registry": registry, "registry_raw": raw, "state": x, "hub": hub, "pending": None, "revision": revision, "target": target}
        # Earlier tool versions verified only the asset resource. Reconcile the
        # experience-visible root metadata at the same revision, retaining its
        # successful icon/asset journal and counted release identity.
        release_ids = p.get("releaseIds", {})
        matches = sorted(k for k, v in release_ids.items() if isinstance(v, dict) and v.get("revision") == revision)
        require_publication(bool(matches), "Cannot reconcile legacy presentation without its counted release.")
        pending = {"revision": revision, "idempotencyKey": applied.get("idempotencyKey", matches[0]),
                   "fields": applied.get("fields"), "sha256": applied.get("sha256"), "preparedAt": applied.get("observedAt")}
        p["pending"] = pending
        repair_pending = True
    require_publication(isinstance(pending, dict) and pending.get("revision") == revision,
                        "Pending presentation revision differs from the registered revision.")
    fields = pending.get("fields")
    require_publication(isinstance(fields, dict) and set(fields) == {"displayName", "description", "icon"}
                        and fields.get("displayName") == "Test Hub v" + str(revision)
                        and isinstance(fields.get("description"), str) and 1 <= len(fields["description"]) <= 1000
                        and isinstance(fields.get("icon"), str) and re.fullmatch(r"assets/[1-9][0-9]{0,19}", fields["icon"])
                        and p.get("icon") == fields["icon"], "Presentation must contain only the exact title, description and Image icon.")
    require_publication(pending.get("sha256") == hashlib.sha256(presentation_encoded(fields)).hexdigest(),
                        "Pinned presentation fields changed.")
    release_id = pending.get("idempotencyKey")
    releases = p.get("releaseIds")
    require_publication(isinstance(release_id, str) and isinstance(releases, dict)
                        and isinstance(releases.get(release_id), dict) and releases[release_id].get("revision") == revision,
                        "Pending presentation is not bound to a counted release.")
    return {"registry": registry, "registry_raw": raw, "state": x, "hub": hub, "pending": pending, "revision": revision, "target": target, "repair_pending": repair_pending}


def presentation_metadata(value: dict, target: dict) -> dict:
    # A readMask response can omit default identity/creator fields. The reader
    # verifies them with an unmasked GET first; any explicit masked identity
    # must still agree with that exact root.
    require_publication(isinstance(value, dict), "Roblox returned invalid hub presentation fields.")
    if "path" in value or "assetId" in value:
        inspected_place_metadata(value, target)
    require_publication(value.get("assetType") in (None, "Place", "ASSET_TYPE_PLACE"),
                        "Roblox returned a different asset type in hub presentation metadata.")
    if "creationContext" in value:
        context = value["creationContext"]
        creator = context.get("creator") if isinstance(context, dict) else None
        require_publication(isinstance(creator, dict) and str(creator.get("userId")) == target["registered_owner_user_id"]
                            and creator.get("groupId") in (None, "", 0),
                            "Roblox returned a different or invalid hub metadata creator.")
    fields = {name: value.get(name, "") for name in ("displayName", "description", "icon")}
    require_publication(all(isinstance(v, str) for v in fields.values()), "Roblox returned invalid hub presentation fields.")
    require_publication(len(fields["displayName"]) <= 100 and len(fields["description"]) <= 1000
                        and (fields["icon"] == "" or re.fullmatch(r"assets/[1-9][0-9]{0,19}", fields["icon"])),
                        "Roblox returned unsupported hub presentation fields.")
    return fields


def read_presentation_metadata(key: str, target: dict) -> dict:
    path = "/assets/v1/assets/" + target["place_id"]
    identity = inspected_place_metadata(request_json("GET", path, key, timeout=10,
                                                    authorized_place_id=target["place_id"]), target)
    require_publication(identity.get("creator") == {"user_id": target["registered_owner_user_id"]},
                        "Roblox must confirm the registered hub owner before presentation changes.")
    return presentation_metadata(request_json("GET", path + "?readMask=displayName,description,icon", key,
                                              timeout=10, authorized_metadata_place_id=target["place_id"]), target)


def experience_request_scope(target: dict) -> dict:
    return {"authorized_hub_universe_id": target["universe_id"], "authorized_hub_root_place_id": target["place_id"]}


def read_experience_metadata(key: str, target: dict) -> dict:
    universe = request_json("GET", "/cloud/v2/universes/" + target["universe_id"], key, timeout=10,
                            **experience_request_scope(target))
    expected_path = "universes/" + target["universe_id"]
    require_publication(isinstance(universe, dict) and universe.get("path") == expected_path
                        and universe.get("rootPlace") == expected_path + "/places/" + target["place_id"]
                        and universe.get("user") == "users/" + target["registered_owner_user_id"]
                        and universe.get("group") in (None, "") and universe.get("visibility") == "PRIVATE",
                        "Roblox must confirm the same private user-owned universe and root before presentation changes.")
    fields = {name: universe.get(name, "") for name in ("displayName", "description")}
    require_publication(all(isinstance(v, str) for v in fields.values())
                        and len(fields["displayName"]) <= 100 and len(fields["description"]) <= 1000,
                        "Roblox returned invalid experience title or description.")
    return fields


def root_place_metadata(value: dict, target: dict, *, require_identity=True) -> dict:
    expected = "universes/" + target["universe_id"] + "/places/" + target["place_id"]
    require_publication(isinstance(value, dict), "Roblox returned invalid root-place metadata.")
    if require_identity or "path" in value:
        require_publication(value.get("path") == expected, "Roblox returned a different root-place resource.")
    if require_identity or "root" in value:
        require_publication(value.get("root") is True, "Roblox returned a non-root place.")
    answer = {}
    for name, maximum in (("displayName", 100), ("description", 1000)):
        if name in value:
            require_publication(isinstance(value[name], str) and len(value[name]) <= maximum,
                                "Roblox returned invalid bounded root-place text.")
            answer[name] = value[name]
    if "updateTime" in value:
        text = value["updateTime"]
        require_publication(isinstance(text, str) and len(text) <= 64, "Roblox returned an invalid root-place update timestamp.")
        try:
            parsed = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
            require_publication(parsed.tzinfo is not None, "Roblox returned a root-place update timestamp without timezone.")
        except ValueError:
            raise UserError("Roblox returned an invalid root-place update timestamp.") from None
        answer["updateTime"] = text
    for name in ("path", "root"):
        if name in value:
            answer[name] = value[name]
    return answer


def read_root_place_metadata(key: str, target: dict) -> dict:
    path = "/cloud/v2/universes/" + target["universe_id"] + "/places/" + target["place_id"]
    return root_place_metadata(request_json("GET", path, key, timeout=10, **experience_request_scope(target)), target)


def sync_experience_metadata(key, target, pending, receipts_fd, name, observed):
    """Cloud Places updates the actual experience name; Assets metadata alone does not."""
    desired = {k: pending["fields"][k] for k in ("displayName", "description")}
    require_publication(all(key not in v for v in (*observed.values(), *desired.values())), "Experience metadata contained unsafe credential-like content.")
    raw = _read_private(receipts_fd, name)
    journal = json.loads(raw) if raw else None
    if journal is not None:
        require_publication(journal.get("schemaVersion") == 1 and journal.get("revision") == pending["revision"]
                            and journal.get("fieldsSha256") == pending["sha256"]
                            and journal.get("idempotencyKey") == pending["idempotencyKey"]
                            and journal.get("placeId") == int(target["place_id"])
                            and journal.get("universeId") == int(target["universe_id"])
                            and journal.get("ownerUserId") == int(target["registered_owner_user_id"]),
                            "Existing experience metadata journal differs from the pinned root request.")
    dispatched = False
    if observed != desired:
        require_publication(journal is None or journal.get("status") == "rejected",
                            "An earlier root-place metadata PATCH is not yet confirmed by experience readback. Preserve its journal and lease; retry only GET reconciliation, not content publication.")
        root_path = "/cloud/v2/universes/" + target["universe_id"] + "/places/" + target["place_id"]
        read_root_place_metadata(key, target)
        journal = {"schemaVersion": 1, "status": "dispatch-started-outcome-unknown", "revision": pending["revision"],
                   "fieldsSha256": pending["sha256"], "idempotencyKey": pending["idempotencyKey"],
                   "placeId": int(target["place_id"]), "universeId": int(target["universe_id"]),
                   "ownerUserId": int(target["registered_owner_user_id"]), "fields": desired,
                   "previousFields": observed, "startedAt": dt.datetime.now(dt.timezone.utc).isoformat()}
        _atomic_private_write(receipts_fd, name, presentation_encoded(journal))
        try:
            response = request_json("PATCH", root_path + "?updateMask=displayName,description", key,
                                    json.dumps(desired, ensure_ascii=False, allow_nan=False).encode(), "application/json", timeout=15,
                                    **experience_request_scope(target))
        except RejectedRequest as exc:
            # Only authentication/permission refusals establish that this
            # mutation was not accepted. A 5xx response can follow a committed
            # write, so retain the already-written uncertain dispatch journal.
            if exc.status not in (401, 403):
                raise
            journal.update(status="rejected", httpStatus=exc.status)
            _atomic_private_write(receipts_fd, name, presentation_encoded(journal))
            if exc.status == 403:
                raise UserError("Roblox rejected the root-place title update (HTTP 403). Check universe.place:write access on the registered Test Hub; pending metadata and lease are retained.") from None
            raise
        # Preserve only bounded known metadata for diagnosing propagation. This
        # records the existing response without changing retry/dispatch rules.
        try:
            returned = root_place_metadata(response, target, require_identity=False)
            journal["responseFields"] = {k: v.replace(key, "[redacted]") if isinstance(v, str) else v for k, v in returned.items()}
        except UserError:
            journal["responseFieldsValid"] = False
        journal["status"] = "response-received"
        _atomic_private_write(receipts_fd, name, presentation_encoded(journal))
        dispatched = True
        observed = read_experience_metadata(key, target)
    require_publication(observed == desired, "Experience-visible title/description readback has not caught up. Lease retained; reconcile GET without resending a successful or uncertain PATCH.")
    if journal is None:
        journal = {"schemaVersion": 1, "revision": pending["revision"], "fieldsSha256": pending["sha256"],
                   "idempotencyKey": pending["idempotencyKey"], "placeId": int(target["place_id"]),
                   "universeId": int(target["universe_id"]), "ownerUserId": int(target["registered_owner_user_id"]), "fields": desired}
    journal.update(status="applied", observedFields=observed, observedAt=dt.datetime.now(dt.timezone.utc).isoformat(),
                   verificationMethod="Exact Cloud Universe GET confirms experience-visible title, description, private owner and registered root")
    _atomic_private_write(receipts_fd, name, presentation_encoded(journal))
    return {"fields": observed, "metadata_patch_sent": dispatched, "journal": journal}


def repair_test_hub_experience(args, auth) -> int:
    """Explicit two-step correction for a proven root/Universe mismatch; never automatic."""
    require_publication(not args.inspect, "Use either inspection or the explicit experience repair.")
    pending, target = auth["pending"], auth["target"]
    require_publication(isinstance(pending, dict) and not auth.get("repair_pending"),
                        "Repair requires the exact already-pending hub release; reconcile legacy state with normal sync first.")
    desired = {k: pending["fields"][k] for k in ("displayName", "description")}
    base_name = str(pending["revision"]) + "-" + pending["sha256"]
    state_fd = publication_directory(auth["registry"].parent, private=True)
    lock_fd = receipts_fd = None
    try:
        lock_fd = os.open("registry.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=state_fd)
        _check_file(lock_fd)
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise UserError("Another hub registry operation is active; no repair request was sent.") from None
        fresh = authorize_presentation(args)
        require_publication(fresh["pending"] == pending and fresh["registry_raw"] == auth["registry_raw"],
                            "The pending hub release changed before repair.")
        receipts_fd = os.open("presentation-receipts", DIRECTORY_FLAGS, dir_fd=state_fd)
        _check_directory(receipts_fd, private=True)
        original_name = base_name + ".experience.json"
        repair_name = base_name + ".experience-repair.json"
        archive_name = base_name + ".experience-original.json"
        original_raw = _read_private(receipts_fd, original_name)
        require_publication(original_raw is not None, "Repair requires its existing accepted experience metadata journal.")
        original = json.loads(original_raw)
        require_publication(original.get("schemaVersion") == 1 and original.get("status") == "response-received"
                            and original.get("revision") == pending["revision"] and original.get("fieldsSha256") == pending["sha256"]
                            and original.get("idempotencyKey") == pending["idempotencyKey"] and original.get("fields") == desired
                            and original.get("placeId") == int(target["place_id"]) and original.get("universeId") == int(target["universe_id"])
                            and original.get("ownerUserId") == int(target["registered_owner_user_id"]),
                            "Repair may only reconcile this exact response-received root metadata update.")
        baseline = original.get("previousFields")
        require_publication(isinstance(baseline, dict) and set(baseline) == {"displayName", "description"}
                            and all(isinstance(v, str) for v in baseline.values()) and len(baseline["displayName"]) <= 100
                            and len(baseline["description"]) <= 1000 and baseline != desired,
                            "Repair requires the retained distinct Universe baseline.")
        old_repair = _read_private(receipts_fd, repair_name)
        repair = json.loads(old_repair) if old_repair else None
        original_sha = hashlib.sha256(original_raw).hexdigest()
        if repair is not None:
            require_publication(repair.get("schemaVersion") == 1 and repair.get("revision") == pending["revision"]
                                and repair.get("fieldsSha256") == pending["sha256"] and repair.get("idempotencyKey") == pending["idempotencyKey"]
                                and repair.get("baseline") == baseline and repair.get("desired") == desired
                                and repair.get("placeId") == int(target["place_id"]) and repair.get("universeId") == int(target["universe_id"])
                                and repair.get("ownerUserId") == int(target["registered_owner_user_id"])
                                and repair.get("originalJournalSha256") == original_sha,
                                "Existing repair differs from the pinned pending release and original journal.")
            archived = _read_private(receipts_fd, archive_name)
            require_publication(archived == original_raw, "The immutable original experience journal archive differs.")
            steps = repair.get("steps")
            require_publication(isinstance(steps, list) and len(steps) == 2
                                and steps[0].get("name") == "restore-baseline" and steps[0].get("fields") == baseline
                                and steps[1].get("name") == "apply-desired" and steps[1].get("fields") == desired,
                                "Repair step definitions changed.")
        if args.dry_run:
            emit({"status": "dry_run", "request_sent": False, "revision": pending["revision"], "baseline": baseline,
                  "desired": desired, "repair_journal": str(auth["registry"].parent / "presentation-receipts" / repair_name),
                  "resuming": repair is not None, "counter_changes": False, "content_publication_performed": False})
            return 0
        key, creator = load_credentials()
        require_publication(creator == {"creator_type": "user", "creator_id": target["registered_owner_user_id"]},
                            "The configured creator must own the private hub being repaired.")
        require_publication(key not in original_raw.decode("utf-8")
                            and all(key not in v for v in (*baseline.values(), *desired.values())),
                            "Repair input contained unsafe credential-like content; no repair was sent.")
        current_universe = read_experience_metadata(key, target)
        current_root = read_root_place_metadata(key, target)
        if repair is None:
            require_publication(current_universe == baseline and all(current_root.get(k) == v for k, v in desired.items()),
                                "Initial repair requires the exact retained Universe baseline and canonical desired root metadata.")
            archived = _read_private(receipts_fd, archive_name)
            require_publication(archived is None or archived == original_raw, "An original-journal archive already differs; preserve it.")
            if archived is None:
                _atomic_private_write(receipts_fd, archive_name, original_raw)
            repair = {"schemaVersion": 1, "revision": pending["revision"], "fieldsSha256": pending["sha256"],
                      "idempotencyKey": pending["idempotencyKey"], "baseline": baseline, "desired": desired,
                      "placeId": int(target["place_id"]), "universeId": int(target["universe_id"]),
                      "ownerUserId": int(target["registered_owner_user_id"]), "originalJournalSha256": original_sha,
                      "originalJournalArchive": archive_name, "initialRoot": current_root, "initialUniverse": current_universe,
                      "steps": [{"name": "restore-baseline", "fields": baseline, "status": "not-dispatched"},
                                {"name": "apply-desired", "fields": desired, "status": "not-dispatched"}]}
            _atomic_private_write(receipts_fd, repair_name, presentation_encoded(repair))
        patches = 0
        root_path = "/cloud/v2/universes/" + target["universe_id"] + "/places/" + target["place_id"]
        for index, step in enumerate(repair["steps"]):
            status = step.get("status")
            require_publication(status in ("not-dispatched", "dispatch-started-outcome-unknown", "response-received", "rejected", "verified"),
                                "Unknown repair step state; preserve its journal.")
            if status == "verified":
                continue
            root_fields = read_root_place_metadata(key, target)
            matches = all(root_fields.get(k) == v for k, v in step["fields"].items())
            if not matches:
                require_publication(status == "not-dispatched" or status == "rejected" and step.get("httpStatus") in (401, 403),
                                    "An accepted or uncertain repair step has no matching GET proof yet; retain it without resending.")
                fresh = authorize_presentation(args)
                require_publication(fresh["pending"] == pending and fresh["registry_raw"] == auth["registry_raw"],
                                    "Pending release changed during repair; no new step was sent.")
                current_universe = read_experience_metadata(key, target)
                required_root = desired if index == 0 else baseline
                require_publication(current_universe == baseline and all(root_fields.get(k) == v for k, v in required_root.items()),
                                    "Repair prerequisite metadata changed; preserve it instead of overwriting another change.")
                step.update(status="dispatch-started-outcome-unknown", startedAt=dt.datetime.now(dt.timezone.utc).isoformat())
                _atomic_private_write(receipts_fd, repair_name, presentation_encoded(repair))
                try:
                    response = request_json("PATCH", root_path + "?updateMask=displayName,description", key,
                                            json.dumps(step["fields"], ensure_ascii=False, allow_nan=False).encode(), "application/json", timeout=15,
                                            **experience_request_scope(target))
                except RejectedRequest as exc:
                    if exc.status in (401, 403):
                        step.update(status="rejected", httpStatus=exc.status)
                        _atomic_private_write(receipts_fd, repair_name, presentation_encoded(repair))
                    raise
                try:
                    returned = root_place_metadata(response, target, require_identity=False)
                    step["responseFields"] = {k: v.replace(key, "[redacted]") if isinstance(v, str) else v for k, v in returned.items()}
                except UserError:
                    step["responseFieldsValid"] = False
                step["status"] = "response-received"
                _atomic_private_write(receipts_fd, repair_name, presentation_encoded(repair))
                patches += 1
                root_fields = read_root_place_metadata(key, target)
                require_publication(all(root_fields.get(k) == v for k, v in step["fields"].items()),
                                    "Repair root readback is not confirmed; retain the accepted step without resending.")
            step.update(status="verified", verifiedAt=dt.datetime.now(dt.timezone.utc).isoformat(), observedRoot=root_fields)
            _atomic_private_write(receipts_fd, repair_name, presentation_encoded(repair))
        final_root = read_root_place_metadata(key, target)
        final_universe = read_experience_metadata(key, target)
        require_publication(all(final_root.get(k) == v for k, v in desired.items()) and final_universe == desired,
                            "Repair root is verified but experience readback is still pending; repeat GET reconciliation only, never the verified steps.")
        repair.update(status="verified", finalRoot=final_root, finalUniverse=final_universe, verifiedAt=dt.datetime.now(dt.timezone.utc).isoformat())
        _atomic_private_write(receipts_fd, repair_name, presentation_encoded(repair))
        require_publication(publication_bytes(auth["registry"], MAX_PUBLICATION_JSON_BYTES, private=True) == auth["registry_raw"],
                            "Registry changed during repair; retain its journal for reconciliation.")
        emit({"status": "repair_verified", "revision": pending["revision"], "fields": desired, "metadata_patches_sent": patches,
              "counter_changes": False, "icon_changes": False, "content_publication_performed": False,
              "repair_journal": str(auth["registry"].parent / "presentation-receipts" / repair_name),
              "next_step": "Run normal sync to record the verified presentation, then release the existing lease."}, key)
        return 0
    finally:
        for fd in (receipts_fd, lock_fd, state_fd):
            if fd is not None:
                os.close(fd)


def presentation_multipart(place_id: str, fields: dict) -> tuple[bytes, str]:
    boundary = "roblox-cloud-presentation-" + uuid.uuid4().hex
    metadata = {"assetId": place_id, **fields}
    raw = json.dumps(metadata, ensure_ascii=False, allow_nan=False).encode()
    body = ("--" + boundary + '\r\nContent-Disposition: form-data; name="request"\r\nContent-Type: application/json\r\n\r\n').encode() + raw + ("\r\n--" + boundary + "--\r\n").encode()
    return body, "multipart/form-data; boundary=" + boundary


def sync_test_hub_presentation(args) -> int:
    """Reconcile or apply exact root metadata once; never uploads content or retries an uncertain PATCH."""
    auth = authorize_presentation(args)
    pending, revision, target = auth["pending"], auth["revision"], auth["target"]
    summary = {"place_id": target["place_id"], "universe_id": target["universe_id"], "revision": revision,
               "live_privacy_queried": False, "content_publication_performed": False}
    if args.repair_experience:
        return repair_test_hub_experience(args, auth)
    if args.dry_run:
        emit(dict(summary, status="dry_run", request_sent=False, fields=pending["fields"] if pending else None))
        return 0
    if args.inspect:
        key, creator = load_credentials()
        require_publication(creator == {"creator_type": "user", "creator_id": target["registered_owner_user_id"]},
                            "The configured creator must own this registered private hub.")
        fields = read_presentation_metadata(key, target)
        experience_fields = read_experience_metadata(key, target)
        root_place_fields = read_root_place_metadata(key, target)
        emit(dict(summary, status="inspected", read_only=True, fields=fields, experience_fields=experience_fields,
                  root_place_fields=root_place_fields), key)
        return 0
    if pending is None:
        emit(dict(summary, status="already_synced", request_sent=False))
        return 0
    state_fd = publication_directory(auth["registry"].parent, private=True)
    lock_fd = receipts_fd = None
    try:
        lock_fd = os.open("registry.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=state_fd)
        _check_file(lock_fd)
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise UserError("Another hub registry operation is active; no presentation request was sent.") from None
        fresh = authorize_presentation(args)
        require_publication(fresh["pending"] == pending and fresh["registry_raw"] == auth["registry_raw"],
                            "The pending hub presentation changed before synchronization.")
        if auth.get("repair_pending"):
            # Upgrade the earlier root-asset-only verdict without allocating a
            # release or discarding its successful icon assignment/journal.
            migrated = presentation_encoded(auth["state"])
            _atomic_private_write(state_fd, auth["registry"].name, migrated, maximum=MAX_PUBLICATION_JSON_BYTES)
            auth["registry_raw"] = migrated
        key, creator = load_credentials()
        require_publication(creator == {"creator_type": "user", "creator_id": target["registered_owner_user_id"]},
                            "The configured creator must own this registered private hub.")
        try:
            os.mkdir("presentation-receipts", mode=0o700, dir_fd=state_fd)
        except FileExistsError:
            pass
        receipts_fd = os.open("presentation-receipts", DIRECTORY_FLAGS, dir_fd=state_fd)
        _check_directory(receipts_fd, private=True)
        name = str(revision) + "-" + pending["sha256"] + ".json"
        receipt_path = auth["registry"].parent / "presentation-receipts" / name
        old_raw = _read_private(receipts_fd, name)
        journal = json.loads(old_raw) if old_raw else None
        if journal is not None:
            require_publication(journal.get("schemaVersion") == 1 and journal.get("revision") == revision
                                and journal.get("fieldsSha256") == pending["sha256"]
                                and journal.get("placeId") == int(target["place_id"])
                                and journal.get("ownerUserId") == int(target["registered_owner_user_id"])
                                and journal.get("universeId") == int(target["universe_id"])
                                and journal.get("idempotencyKey") == pending["idempotencyKey"],
                                "Existing presentation journal does not match the pinned request.")
        path = "/assets/v1/assets/" + target["place_id"]
        observed = read_presentation_metadata(key, target)
        desired = pending["fields"]
        experience_observed = read_experience_metadata(key, target)
        require_publication(all(key not in text for text in (*observed.values(), *desired.values())),
                            "Hub presentation contained unsafe credential-like content; no metadata was written.")
        # Cloud Places owns experience text. Do this before Assets and keep
        # icon assignment separate from the experience-aware text update.
        experience_name = str(revision) + "-" + pending["sha256"] + ".experience.json"
        experience = sync_experience_metadata(key, target, pending, receipts_fd, experience_name, experience_observed)
        experience_receipt = auth["registry"].parent / "presentation-receipts" / experience_name
        dispatched = False
        if observed["icon"] != desired["icon"]:
            if journal is None:
                journal = {"schemaVersion": 1, "status": "dispatch-started-outcome-unknown", "revision": revision,
                           "fieldsSha256": pending["sha256"], "fields": desired, "previousFields": observed,
                           "idempotencyKey": pending["idempotencyKey"], "placeId": int(target["place_id"]),
                           "ownerUserId": int(target["registered_owner_user_id"]), "universeId": int(target["universe_id"]),
                           "privacy": "Private", "ownerOnly": True, "startedAt": dt.datetime.now(dt.timezone.utc).isoformat()}
                _atomic_private_write(receipts_fd, name, presentation_encoded(journal))
                body, content_type = presentation_multipart(target["place_id"], {"icon": desired["icon"]})
                response = request_json("PATCH", path + "?updateMask=icon", key, body, content_type,
                                        timeout=15, authorized_metadata_place_id=target["place_id"])
                identifier = operation_id(response.get("path"))
                require_publication(key not in identifier, "Roblox returned an unsafe presentation operation identifier; reconcile without resending.")
                journal.update(status="accepted", cloudOperationId=identifier)
                _atomic_private_write(receipts_fd, name, presentation_encoded(journal))
                dispatched = True
            identifier = journal.get("cloudOperationId")
            require_publication(isinstance(identifier, str), "An earlier metadata PATCH has an unknown outcome. Readback does not match yet; preserve the journal and lease, and do not republish content or resend the PATCH.")
            identifier = operation_id(identifier)
            require_publication(key not in identifier, "The recorded presentation operation identifier is unsafe.")
            result = wait_for_operation(identifier, key, min(args.wait_timeout, 10))
            journal["operationStatus"] = result["status"]
            _atomic_private_write(receipts_fd, name, presentation_encoded(journal))
            observed = read_presentation_metadata(key, target)
        require_publication(observed["icon"] == desired["icon"], "Hub icon readback does not yet match the requested release. Pending state and lease are retained; reconcile this sync without republishing content.")
        if journal is None:
            journal = {"schemaVersion": 1, "revision": revision, "fieldsSha256": pending["sha256"],
                       "idempotencyKey": pending["idempotencyKey"], "fields": desired, "placeId": int(target["place_id"]),
                       "ownerUserId": int(target["registered_owner_user_id"]), "universeId": int(target["universe_id"]),
                       "privacy": "Private", "ownerOnly": True}
        journal.update(status="applied", observedAt=dt.datetime.now(dt.timezone.utc).isoformat(), observedFields={"icon": observed["icon"]},
                       experienceReceipt=str(experience_receipt),
                       verificationMethod="Exact Assets API root icon readback plus Cloud Universe experience-visible metadata and private owner/root verification; no content upload")
        _atomic_private_write(receipts_fd, name, presentation_encoded(journal))
        require_publication(publication_bytes(auth["registry"], MAX_PUBLICATION_JSON_BYTES, private=True) == auth["registry_raw"],
                            "Hub registry changed during metadata synchronization; preserve applied receipt for reconciliation.")
        state = auth["state"]
        state["presentation"].update(appliedRevision=revision, pending=None,
                                      applied={"revision": revision, "fields": desired, "sha256": pending["sha256"],
                                               "idempotencyKey": pending["idempotencyKey"], "experienceVerified": True,
                                               "experienceReceipt": str(experience_receipt),
                                               "receipt": str(receipt_path), "observedAt": journal["observedAt"]})
        _atomic_private_write(state_fd, auth["registry"].name, presentation_encoded(state), maximum=MAX_PUBLICATION_JSON_BYTES)
        emit(dict(summary, status="applied", title=desired["displayName"], fields=desired,
                  previous_fields=journal.get("previousFields"), metadata_patch_sent=dispatched,
                  experience_fields=experience["fields"], experience_metadata_patch_sent=experience["metadata_patch_sent"],
                  experience_receipt_path=str(experience_receipt), receipt_path=str(receipt_path)), key)
        return 0
    finally:
        for fd in (receipts_fd, lock_fd, state_fd):
            if fd is not None:
                os.close(fd)


def operation(args) -> int:
    identifier = operation_id(args.operation_id)
    key, _ = load_credentials()
    output = wait_for_operation(identifier, key, args.wait_timeout)
    emit(output, key)
    return 0 if output["status"] == "complete" else 2 if output["status"] == "pending" else 1


def status(args) -> int:
    key, creator = load_credentials(required=False)
    emit({"status": "configured" if key and creator else "missing", "creator": creator, "key_displayed": False}, key)
    return 0


def wait_seconds(value: str) -> float:
    try:
        number = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError("Use a number between 0 and 600 seconds.") from None
    if not math.isfinite(number) or not 0 <= number <= 600:
        raise argparse.ArgumentTypeError("Use a number between 0 and 600 seconds.")
    return number


class SafeParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse normally repeats unrecognized arguments, which might be a
        # mistakenly supplied key. Never print argument values on errors.
        self.print_usage(sys.stderr)
        self.exit(2, "roblox-cloud: Invalid arguments. Use --help; enter keys only through setup.\n")


def parser() -> argparse.ArgumentParser:
    result = SafeParser(description="Private local Roblox key setup and Open Cloud asset uploads. Never paste your key into chat or a command.")
    commands = result.add_subparsers(dest="command", required=True)
    setup_parser = commands.add_parser("setup", help="Save a key through hidden terminal input")
    setup_parser.add_argument("--creator-type", choices=("user", "group"))
    setup_parser.add_argument("--creator-id")
    setup_parser.set_defaults(run=setup)
    commands.add_parser("status", help="Show local setup status without displaying the key").set_defaults(run=status)
    commands.add_parser("check", help="Check the saved key with Roblox without changing assets").set_defaults(run=check)
    upload_parser = commands.add_parser("upload", help="Upload one asset; never automatically retries an upload")
    upload_parser.add_argument("file")
    upload_parser.add_argument("--name", required=True)
    upload_parser.add_argument("--description", default="")
    upload_parser.add_argument("--dry-run", action="store_true")
    upload_parser.add_argument("--wait-timeout", type=wait_seconds, default=120)
    upload_parser.set_defaults(run=upload)
    place_parser = commands.add_parser("publish-place", help="Update an exact registered private test-hub place; never creates games or retries writes")
    place_parser.add_argument("file")
    place_parser.add_argument("--place-id", required=True)
    place_parser.add_argument("--expected-sha256", required=True)
    place_parser.add_argument("--registry", type=Path, default=DEFAULT_HUB_REGISTRY)
    place_parser.add_argument("--lease-token", required=True)
    place_parser.add_argument("--dry-run", action="store_true")
    place_parser.add_argument("--resume-operation")
    place_parser.add_argument("--wait-timeout", type=wait_seconds, default=120)
    place_parser.set_defaults(run=publish_place)
    inspect_parser = commands.add_parser("inspect-place", help="Read metadata for an existing registered private Test Hub place; never publishes")
    inspect_parser.add_argument("--place-id", required=True)
    inspect_parser.add_argument("--registry", type=Path, default=DEFAULT_HUB_REGISTRY)
    inspect_parser.add_argument("--dry-run", action="store_true")
    versions = inspect_parser.add_mutually_exclusive_group()
    versions.add_argument("--versions", action="store_true", help="Read one bounded page of up to 50 asset versions")
    versions.add_argument("--version", help="Read one exact numeric asset version")
    inspect_parser.set_defaults(run=inspect_place)
    presentation_parser = commands.add_parser("sync-test-hub-presentation", help="Reconcile the registered hub's queued title, description and icon; never publishes content")
    presentation_parser.add_argument("--registry", type=Path, default=DEFAULT_HUB_REGISTRY)
    presentation_parser.add_argument("--lease-token", required=True)
    presentation_mode = presentation_parser.add_mutually_exclusive_group()
    presentation_mode.add_argument("--dry-run", action="store_true")
    presentation_mode.add_argument("--inspect", action="store_true", help="Read only the current three metadata fields; preserve pending state")
    presentation_parser.add_argument("--wait-timeout", type=wait_seconds, default=20)
    presentation_parser.add_argument("--repair-experience", action="store_true", help="Explicit journalled baseline-to-desired root metadata correction at the same pending revision")
    presentation_parser.set_defaults(run=sync_test_hub_presentation)
    operation_parser = commands.add_parser("operation", help="Resume checking an accepted operation without uploading again")
    operation_parser.add_argument("operation_id")
    operation_parser.add_argument("--wait-timeout", type=wait_seconds, default=120)
    operation_parser.set_defaults(run=operation)
    return result


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return args.run(args)
    except UserError as exc:
        print("roblox-cloud: " + str(exc), file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("roblox-cloud: Cancelled; no key was displayed.", file=sys.stderr)
        return 130
    except Exception:
        print("roblox-cloud: The local operation failed; sensitive details were withheld.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
