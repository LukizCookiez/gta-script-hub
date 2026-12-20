from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import stat
import threading
import time
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from launcher import storage
from launcher.update_credentials import CredentialError, UpdateCredentialStore, validate_token
from launcher.version import APP_VERSION, GITHUB_REPOSITORY


API_ROOT = f"https://api.github.com/repos/{GITHUB_REPOSITORY}"
MAX_JSON = 1024 * 1024
MAX_MANIFEST = 256 * 1024
MAX_NOTES = 32768
MAX_CHECKSUM = 65536
MAX_INSTALLER = 512 * 1024 * 1024
MAX_BULLETS = 50
MAX_BULLET_LENGTH = 300
CHUNK_SIZE = 65536
TIMEOUT = 15
JOB_TIMEOUT = 600
_PRERELEASE_ID = r"(?:0|[1-9][0-9]{0,8}|[0-9A-Za-z-]*[A-Za-z-][0-9A-Za-z-]*)"
_VERSION = (
    r"(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})"
    rf"(?:-({_PRERELEASE_ID}(?:\.{_PRERELEASE_ID})*))?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
)
MAX_PRERELEASE = 64
_ALLOWED_HOSTS = {
    "api.github.com",
    "github.com",
    "release-assets.githubusercontent.com",
    "objects.githubusercontent.com",
}
_REQUIRED_LINE = re.compile(
    r"(?im)^\s*(?:[-*]\s*)?(?:required(?:[-\s]+update)?|wajib)\s*[:=]\s*"
    r"(true|yes|1|ya|false|no|0|tidak)\s*$"
)
_REQUIRED_COMMENT = re.compile(
    r"(?is)<!--\s*required\s*:\s*(true|yes|1|ya|false|no|0|tidak)\s*-->"
)
_REQUIRED_TAG = re.compile(r"(?im)^\s*\[required\]\s*$")
_TRUE_VALUES = {"true", "yes", "1", "ya"}


class UpdateError(ValueError):
    pass


class _Cancelled(Exception):
    pass


def _parse_semver(value: str, *, tag=False, prefix: str = "optional"):
    if not isinstance(value, str):
        raise UpdateError("The release version is invalid.")
    if tag:
        prefix = "v"
    leading = {"optional": "v?", "none": "", "v": "v"}[prefix]
    match = re.fullmatch(leading + _VERSION, value)
    if match is None:
        raise UpdateError("The release version is invalid.")
    prerelease = match.group(4)
    if prerelease is not None and len(prerelease) > MAX_PRERELEASE:
        raise UpdateError("The release version is invalid.")
    identifiers = []
    for item in (prerelease or "").split("."):
        if not item:
            continue
        identifiers.append((0, int(item)) if item.isdigit() else (1, item))
    return int(match.group(1)), int(match.group(2)), int(match.group(3)), tuple(identifiers)


def parse_version(value: str) -> tuple[int, int, int]:
    major, minor, patch, _ = _parse_semver(value)
    return major, minor, patch


def _compare_parsed(left, right) -> int:
    if left[:3] != right[:3]:
        return 1 if left[:3] > right[:3] else -1
    left_pre, right_pre = left[3], right[3]
    if not left_pre and not right_pre:
        return 0
    if not left_pre:
        return 1
    if not right_pre:
        return -1
    for left_item, right_item in zip(left_pre, right_pre):
        if left_item != right_item:
            return 1 if left_item > right_item else -1
    return (len(left_pre) > len(right_pre)) - (len(left_pre) < len(right_pre))


def compare_versions(left: str, right: str) -> int:
    return _compare_parsed(_parse_semver(left), _parse_semver(right))


def is_newer(candidate: str, current: str) -> bool:
    return compare_versions(candidate, current) > 0


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        while chunk := stream.read(CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def verify_sha256(path: Path | bytes, expected: str) -> bool:
    if not isinstance(expected, str) or re.fullmatch(r"[0-9a-fA-F]{64}", expected) is None:
        return False
    if isinstance(path, (bytes, bytearray)):
        actual = hashlib.sha256(path).hexdigest()
    else:
        actual = sha256_file(Path(path))
    return hmac.compare_digest(actual.lower(), expected.lower())


def _version(value: str, *, tag=False) -> tuple[int, int, int]:
    major, minor, patch, _ = _parse_semver(value, tag=tag, prefix="none")
    return major, minor, patch


def installer_name(version: str) -> str:
    _version(version)
    return f"GTA-Script-Hub-Setup-{version}.exe"


def download_url(version: str) -> str:
    return (
        f"https://github.com/{GITHUB_REPOSITORY}/releases/download/"
        f"v{version}/{installer_name(version)}"
    )


def parse_required(notes: str) -> bool:
    if not isinstance(notes, str):
        return False
    for pattern in (_REQUIRED_COMMENT, _REQUIRED_LINE):
        match = pattern.search(notes)
        if match:
            return match.group(1).lower() in _TRUE_VALUES
    return bool(_REQUIRED_TAG.search(notes))


def parse_bullets(notes: str) -> list[str]:
    if not isinstance(notes, str):
        return []
    bullets: list[str] = []
    for line in notes.splitlines():
        stripped = line.strip()
        if stripped.startswith(("- ", "* ")):
            item = stripped[2:].strip()
            if item:
                bullets.append(item[:MAX_BULLET_LENGTH])
        if len(bullets) >= MAX_BULLETS:
            break
    if bullets:
        return bullets
    for line in notes.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "<!--", "[required]")):
            continue
        if _REQUIRED_LINE.match(stripped):
            continue
        bullets.append(stripped[:MAX_BULLET_LENGTH])
        if len(bullets) >= MAX_BULLETS:
            break
    return bullets


def _validate_url(url: str) -> str:
    try:
        if not isinstance(url, str) or any(ord(char) <= 32 or ord(char) >= 127 for char in url):
            raise ValueError
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or parsed.hostname not in _ALLOWED_HOSTS
                or parsed.netloc != parsed.hostname or parsed.fragment
                or "\\" in url):
            raise ValueError
        if parsed.hostname == "api.github.com":
            suffix = url.removeprefix(API_ROOT)
            if (parsed.query or not url.startswith(API_ROOT)
                    or re.fullmatch(r"/releases/(latest|assets/[1-9][0-9]{0,18})", suffix) is None):
                raise ValueError
        elif parsed.hostname == "github.com":
            if parsed.query or re.fullmatch(
                rf"/{re.escape(GITHUB_REPOSITORY)}/releases/download/v{_VERSION}/"
                rf"GTA-Script-Hub-Setup-{_VERSION}\.exe",
                parsed.path,
            ) is None:
                raise ValueError
            path_version = re.search(rf"/v({_VERSION})/", parsed.path)
            file_version = re.search(rf"Setup-({_VERSION})\.exe$", parsed.path)
            if path_version is None or file_version is None or path_version.group(1) != file_version.group(1):
                raise ValueError
        return parsed.hostname
    except (ValueError, TypeError):
        raise UpdateError("GitHub returned an unsafe download address.") from None


class SafeRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old_host = _validate_url(req.full_url)
        new_host = _validate_url(newurl)
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected is not None and old_host != new_host:
            redirected.remove_header("Authorization")
            redirected.remove_header("Proxy-Authorization")
        return redirected


@dataclass(frozen=True)
class _Asset:
    identifier: int
    name: str
    size: int
    digest: str | None


@dataclass(frozen=True)
class _Release:
    version: str
    notes: str
    changelog: tuple[str, ...]
    required: bool
    published_at: str
    installer: _Asset | None
    checksum: _Asset | None
    manifest: _Asset | None = None
    download_url: str | None = None
    sha256: str | None = None


def _asset(value, *, name: str, limit: int, version: str) -> _Asset:
    if not isinstance(value, dict):
        raise UpdateError("The release assets are invalid.")
    identifier, size = value.get("id"), value.get("size")
    if (type(identifier) is not int or not 0 < identifier < 2**63
            or type(size) is not int or not 0 < size <= limit or value.get("name") != name
            or value.get("url") != f"{API_ROOT}/releases/assets/{identifier}"):
        raise UpdateError("The release assets are invalid.")
    browser_url = value.get("browser_download_url")
    if browser_url is not None and browser_url != (
            f"https://github.com/{GITHUB_REPOSITORY}/releases/download/v{version}/{name}"):
        raise UpdateError("The release assets are invalid.")
    digest = value.get("digest")
    if digest is not None:
        if not isinstance(digest, str) or re.fullmatch(r"sha256:[0-9a-fA-F]{64}", digest) is None:
            raise UpdateError("The release checksum is invalid.")
        digest = digest[7:].lower()
    return _Asset(identifier, name, size, digest)


def _parse_manifest(value, version: str) -> dict:
    expected = {"version", "required", "release_notes", "download_url", "sha256", "published_at"}
    if not isinstance(value, dict) or set(value) != expected:
        raise UpdateError("The update manifest is invalid.")
    if value["version"] != version:
        raise UpdateError("The update manifest version does not match the release.")
    if type(value["required"]) is not bool:
        raise UpdateError("The update manifest is invalid.")
    notes = value["release_notes"]
    if (not isinstance(notes, list) or len(notes) > MAX_BULLETS
            or any(not isinstance(item, str) or not 1 <= len(item) <= MAX_BULLET_LENGTH
                   for item in notes)):
        raise UpdateError("The update manifest release notes are invalid.")
    if value["download_url"] != download_url(version):
        raise UpdateError("The update manifest download address is invalid.")
    digest = value["sha256"]
    if not isinstance(digest, str) or re.fullmatch(r"[0-9a-fA-F]{64}", digest) is None:
        raise UpdateError("The update manifest checksum is invalid.")
    published = value["published_at"]
    if (not isinstance(published, str)
            or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", published) is None):
        raise UpdateError("The update manifest published date is invalid.")
    return {
        "required": value["required"],
        "release_notes": [item.strip() for item in notes],
        "download_url": value["download_url"],
        "sha256": digest.lower(),
        "published_at": published,
    }


def _parse_release(value) -> _Release:
    if (not isinstance(value, dict) or value.get("draft") is not False
            or type(value.get("prerelease")) is not bool):
        raise UpdateError("GitHub did not return a valid release.")
    _version(value.get("tag_name"), tag=True)
    version = value["tag_name"][1:]
    notes = value.get("body")
    if notes is None:
        notes = ""
    published = value.get("published_at")
    if (not isinstance(notes, str) or len(notes.encode("utf-8")) > MAX_NOTES
            or not isinstance(published, str)
            or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", published) is None):
        raise UpdateError("The release details are invalid.")
    assets = value.get("assets")
    name = installer_name(version)
    if not isinstance(assets, list) or len(assets) > 100:
        raise UpdateError("The release assets are invalid.")

    def matching(expected: str) -> list[dict]:
        return [entry for entry in assets if isinstance(entry, dict) and entry.get("name") == expected]

    manifests = matching("update-manifest.json")
    if len(manifests) > 1:
        raise UpdateError("The release must include at most one update-manifest.json.")
    installers = matching(name)
    if len(installers) > 1:
        raise UpdateError("The release must include its installer exactly once.")
    installer = (_asset(installers[0], name=name, limit=MAX_INSTALLER, version=version)
                 if installers else None)

    if manifests:
        manifest = _asset(manifests[0], name="update-manifest.json",
                          limit=MAX_MANIFEST, version=version)
        checksum_matches = matching("SHA256SUMS")
        if len(checksum_matches) > 1:
            raise UpdateError("The release checksum manifest is invalid.")
        if not checksum_matches:
            checksum_matches = matching("SHA256SUMS.txt")
            if len(checksum_matches) > 1:
                raise UpdateError("The release checksum manifest is invalid.")
        checksum = (_asset(checksum_matches[0], name=checksum_matches[0]["name"],
                           limit=MAX_CHECKSUM, version=version) if checksum_matches else None)
        if installer is not None and checksum is not None and installer.identifier == checksum.identifier:
            raise UpdateError("The release assets are invalid.")
        return _Release(version, notes, tuple(parse_bullets(notes)), parse_required(notes),
                        published, installer, checksum, manifest=manifest)

    if installer is None:
        raise UpdateError("The release must include its installer and SHA256SUMS.")
    checksums = matching("SHA256SUMS")
    if not checksums:
        checksums = matching("SHA256SUMS.txt")
    if len(checksums) != 1:
        raise UpdateError("The release must include its installer and SHA256SUMS.")
    checksum = _asset(checksums[0], name=checksums[0]["name"], limit=MAX_CHECKSUM, version=version)
    if installer.identifier == checksum.identifier:
        raise UpdateError("The release assets are invalid.")
    return _Release(version, notes, tuple(parse_bullets(notes)), parse_required(notes),
                    published, installer, checksum)


def _apply_manifest(release: _Release, value) -> _Release:
    parsed = _parse_manifest(value, release.version)
    return replace(
        release,
        notes=release.notes or "\n".join(f"- {item}" for item in parsed["release_notes"]),
        changelog=tuple(parsed["release_notes"]),
        required=parsed["required"],
        published_at=parsed["published_at"],
        download_url=parsed["download_url"],
        sha256=parsed["sha256"],
    )


def _message(error: Exception, *, downloading: bool, has_token: bool = False) -> str:
    if isinstance(error, HTTPError):
        headers = error.headers or {}
        if error.code == 401:
            if has_token:
                return "GitHub rejected the token. Reconnect GitHub with a valid token."
            return "GitHub rejected the update request. Try again later."
        if error.code == 429 or (error.code == 403 and (
                headers.get("X-RateLimit-Remaining") == "0" or headers.get("Retry-After"))):
            return "GitHub's request limit was reached. Try again later."
        if error.code in (403, 404):
            if has_token:
                return "The token cannot access this repository or release. Check its Contents read permission."
            if error.code == 404:
                return "No published release is available yet. Try again later."
            return "GitHub could not complete the update request. Try again later."
        return "GitHub could not complete the update request. Try again later."
    if isinstance(error, (URLError, TimeoutError, ConnectionError)):
        return "Could not reach GitHub. Check your connection and try again."
    if isinstance(error, UpdateError):
        return str(error)
    return "The update download failed. Try again." if downloading else "Could not check for updates. Try again."


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class UpdateService:
    def __init__(self, root: Path, current_version=APP_VERSION, install_enabled=False, *,
                 credentials=None, transport=None, progress_callback=None,
                 mock=False, mock_required=False):
        _version(current_version)
        self.root = Path(root).resolve()
        self.current_version = current_version
        self.install_enabled = bool(install_enabled)
        self.mock = bool(mock)
        self.mock_required = bool(mock_required)
        self._credentials = credentials or UpdateCredentialStore(self.root)
        # An empty ProxyHandler disables environment and Windows proxy credential inheritance.
        self._transport = transport or build_opener(ProxyHandler({}), SafeRedirectHandler())
        self._lock = threading.RLock()
        self._threads: set[threading.Thread] = set()
        self._cancel = threading.Event()
        self._closed = False
        self._busy = False
        self._release: _Release | None = None
        self._downloaded: tuple[Path, str, int] | None = None
        self._staging: Path | None = None
        self._file_identity = None
        self._staging_identity = None
        self._progress_callback = progress_callback
        self._prefs = self.root / "update-preferences.json"
        self._dismissed_version: str | None = None
        self._skipped_version: str | None = None
        self._last_check_at = ""
        self._auto_check = True
        try:
            if self._prefs.exists():
                preferences = storage.read_json(self._prefs)
                if isinstance(preferences, dict):
                    candidate = preferences.get("skipped_version")
                    if candidate is None:
                        candidate = preferences.get("dismissed_version")
                    if candidate is not None:
                        _version(candidate)
                        self._skipped_version = candidate
                    last_check = preferences.get("last_check_at")
                    if isinstance(last_check, str) and re.fullmatch(
                            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", last_check):
                        self._last_check_at = last_check
                    auto_check = preferences.get("auto_check")
                    if type(auto_check) is bool:
                        self._auto_check = auto_check
        except (OSError, ValueError):
            pass
        if self.mock:
            self._token = None
            self._state = self._empty_state("idle")
            return
        try:
            self._token = self._credentials.load()
            if self._token is not None:
                validate_token(self._token)
        except (CredentialError, OSError, ValueError):
            self._token = None
        self._state = self._empty_state("idle")

    @staticmethod
    def _empty_state(status):
        return {"status": status, "version": "", "notes": "", "changelog": [],
                "required": False, "published_at": "", "downloaded_bytes": 0,
                "total_bytes": 0, "error": ""}

    def snapshot(self) -> dict:
        with self._lock:
            result = dict(self._state)
            changelog = [str(item) for item in result.get("changelog") or []]
            if self._token:
                for field in ("notes", "error"):
                    result[field] = str(result.get(field, "")).replace(self._token, "[redacted]")
                changelog = [item.replace(self._token, "[redacted]") for item in changelog]
            result["changelog"] = changelog
            release = self._release
            skipped = bool(
                release and not release.required
                and release.version == self._skipped_version
            )
            dismissed = bool(
                release and (
                    release.version == self._dismissed_version
                    or (not release.required and release.version == self._skipped_version)
                )
            )
            result.update(
                current_version=self.current_version,
                connected=bool(self._token),
                dismissed=dismissed,
                skipped=skipped,
                install_enabled=self.install_enabled,
                last_check_at=self._last_check_at,
                auto_check=self._auto_check,
                mock=self.mock,
                release_notes=list(changelog),
            )
            return result

    def _save_preferences(self) -> None:
        storage.write_json(self._prefs, {
            "skipped_version": self._skipped_version,
            "last_check_at": self._last_check_at,
            "auto_check": self._auto_check,
        })

    def _record_check(self, cancel=None) -> None:
        if cancel is not None and cancel.is_set():
            return
        self._last_check_at = _utc_now()
        try:
            self._save_preferences()
        except (OSError, ValueError):
            pass

    def _invalidate(self):
        self._cancel.set()
        self._cancel = threading.Event()
        self._busy = False
        self._release = None
        self._downloaded = None
        self._staging = None
        self._file_identity = None
        self._staging_identity = None

    def set_token(self, token: str) -> dict:
        with self._lock:
            if self._closed:
                return self.snapshot()
            try:
                validate_token(token)
                self._credentials.save(token)
            except Exception:
                self._state["error"] = "Could not save the token securely. Enter a valid token and try again."
                return self.snapshot()
            self._invalidate()
            self._token = token
            self._state = self._empty_state("idle")
            return self.snapshot()

    def forget_token(self) -> dict:
        with self._lock:
            if self._closed:
                return self.snapshot()
            try:
                self._credentials.forget()
            except Exception:
                self._state["error"] = "Could not remove the saved credential. Try again."
                return self.snapshot()
            self._invalidate()
            self._token = None
            self._state = self._empty_state("disconnected")
            return self.snapshot()

    def set_auto_check(self, value: bool) -> dict:
        with self._lock:
            if type(value) is not bool:
                raise UpdateError("auto_check must be a boolean.")
            previous = self._auto_check
            self._auto_check = value
            try:
                self._save_preferences()
            except (OSError, ValueError):
                self._auto_check = previous
                self._state["error"] = "Could not save the update preference. Try again."
            return self.snapshot()

    def _mock_release(self) -> _Release:
        version = f"{parse_version(self.current_version)[0]}.{parse_version(self.current_version)[1] + 1}.0"
        bullets = (
            "Improved script runner stability",
            "Fixed Auto Fishing inventory timing",
            "Reduced startup memory usage",
            "Updated dashboard status header",
            "Added per-script pause and resume controls",
            "Hardened release checksum verification",
            "Refined settings and update panel",
            "Updated documentation and troubleshooting guides",
        )
        notes = "\n".join(f"- {item}" for item in bullets)
        return _Release(
            version=version,
            notes=notes,
            changelog=bullets,
            required=self.mock_required,
            published_at=_utc_now(),
            installer=None,
            checksum=None,
            download_url=download_url(version),
            sha256="0" * 64,
        )

    def check(self) -> dict:
        with self._lock:
            if self._closed or self._busy or self._state["status"] in ("ready", "downloading"):
                return self.snapshot()
            if self.mock:
                found = self._mock_release()
                self._release = found
                self._state.update(
                    status="available" if is_newer(found.version, self.current_version) else "current",
                    version=found.version,
                    notes=found.notes,
                    changelog=list(found.changelog),
                    required=found.required,
                    published_at=found.published_at,
                    downloaded_bytes=0,
                    total_bytes=12 * 1024 * 1024,
                    error="",
                )
                self._record_check()
                return self.snapshot()
            self._release = None
            self._downloaded = None
            self._state = self._empty_state("checking")
            self._start(False)
            return self.snapshot()

    def download(self, progress_callback=None) -> dict:
        with self._lock:
            if (self._closed or self._busy or not self._release
                    or self._state["status"] == "ready"):
                return self.snapshot()
            if not is_newer(self._release.version, self.current_version):
                return self.snapshot()
            if progress_callback is not None:
                self._progress_callback = progress_callback
            total = self._release.installer.size if self._release.installer else (
                12 * 1024 * 1024 if self.mock else 0)
            self._state.update(status="downloading", error="", downloaded_bytes=0,
                               total_bytes=total)
            if self.mock:
                cancel = self._cancel
                self._busy = True
                thread = threading.Thread(target=self._run_mock_download, args=(cancel,),
                                          name="mock-updater", daemon=True)
                self._threads.add(thread)
                try:
                    thread.start()
                except Exception:
                    self._threads.discard(thread)
                    self._busy = False
                    self._state.update(status="error", error="Could not start the update request. Try again.")
                return self.snapshot()
            self._start(True)
            return self.snapshot()

    def _start(self, downloading: bool):
        cancel, token, release = self._cancel, self._token, self._release
        self._busy = True
        thread = threading.Thread(target=self._run, args=(downloading, cancel, token, release),
                                  name="github-updater", daemon=True)
        self._threads.add(thread)
        try:
            thread.start()
        except Exception:
            self._threads.discard(thread)
            self._busy = False
            self._state.update(status="error", error="Could not start the update request. Try again.")

    def _run_mock_download(self, cancel):
        total = 12 * 1024 * 1024
        try:
            steps = 10
            for step in range(1, steps + 1):
                if cancel.wait(0.06):
                    raise _Cancelled
                downloaded = total * step // steps
                with self._lock:
                    if cancel is not self._cancel:
                        raise _Cancelled
                    self._state.update(downloaded_bytes=downloaded)
                    callback = self._progress_callback
                if callback:
                    try:
                        callback(downloaded, total)
                    except Exception:
                        pass
            with self._lock:
                if cancel is not self._cancel:
                    raise _Cancelled
                self._state.update(status="ready", downloaded_bytes=total)
        except _Cancelled:
            pass
        finally:
            with self._lock:
                if cancel is self._cancel:
                    self._busy = False
                self._threads.discard(threading.current_thread())

    def _active(self, cancel):
        if cancel.is_set() or self._closed:
            raise _Cancelled

    def _publish(self, cancel, **fields):
        callback = None
        with self._lock:
            self._active(cancel)
            if cancel is not self._cancel:
                raise _Cancelled
            self._state.update(fields)
            if "downloaded_bytes" in fields:
                callback = self._progress_callback
                downloaded = self._state["downloaded_bytes"]
                total = self._state["total_bytes"]
        if callback:
            try:
                callback(downloaded, total)
            except Exception:
                pass

    def _run(self, downloading, cancel, token, release):
        try:
            deadline = time.monotonic() + JOB_TIMEOUT
            if downloading:
                self._download_release(release, token, cancel, deadline)
            else:
                raw = self._read(API_ROOT + "/releases/latest", token, cancel, deadline, MAX_JSON)
                try:
                    value = json.loads(raw.decode("utf-8"))
                except (ValueError, UnicodeError):
                    raise UpdateError("GitHub returned invalid release details.") from None
                found = _parse_release(value)
                if found.manifest is not None:
                    raw_manifest = self._read(
                        f"{API_ROOT}/releases/assets/{found.manifest.identifier}",
                        token, cancel, deadline, MAX_MANIFEST, expected=found.manifest.size,
                    )
                    if found.manifest.digest and not hmac.compare_digest(
                            hashlib.sha256(raw_manifest).hexdigest(), found.manifest.digest):
                        raise UpdateError("The update manifest failed verification.")
                    try:
                        manifest_value = json.loads(raw_manifest.decode("utf-8"))
                    except (ValueError, UnicodeError):
                        raise UpdateError("GitHub returned an invalid update manifest.") from None
                    found = _apply_manifest(found, manifest_value)
                with self._lock:
                    self._active(cancel)
                    self._release = found
                    notes = found.notes.replace(token, "[redacted]") if token else found.notes
                    changelog = [
                        item.replace(token, "[redacted]") if token else item
                        for item in found.changelog
                    ]
                    self._publish(cancel, status=("available" if is_newer(
                        found.version, self.current_version) else "current"),
                        version=found.version, notes=notes,
                        changelog=changelog, required=found.required,
                        published_at=found.published_at)
                self._record_check(cancel)
        except _Cancelled:
            pass
        except Exception as error:
            with self._lock:
                if cancel is self._cancel and not cancel.is_set() and not self._closed:
                    self._state.update(
                        status="error",
                        error=_message(error, downloading=downloading, has_token=bool(token)),
                    )
                    self._record_check()
        finally:
            with self._lock:
                if cancel is self._cancel:
                    self._busy = False
                self._threads.discard(threading.current_thread())

    def _read(self, url, token, cancel, deadline, limit, *, expected=None, sink=None):
        self._active(cancel)
        if time.monotonic() >= deadline:
            raise TimeoutError
        host = _validate_url(url)
        headers = {
            "User-Agent": "GTA-Script-Hub-Updater",
            "Accept": "application/octet-stream" if expected is not None or host == "github.com"
            else "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Accept-Encoding": "identity",
        }
        if token and host == "api.github.com":
            headers["Authorization"] = f"Bearer {token}"
        request = Request(url, headers=headers)
        with self._transport.open(request, timeout=TIMEOUT) as response:
            self._active(cancel)
            _validate_url(response.geturl())
            if getattr(response, "status", 200) != 200:
                raise UpdateError("GitHub returned an incomplete update response.")
            if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                raise UpdateError("GitHub returned an unsupported update response.")
            declared = response.headers.get("Content-Length")
            if declared is not None:
                if not re.fullmatch(r"[0-9]{1,12}", declared):
                    raise UpdateError("GitHub returned an invalid download size.")
                declared = int(declared)
                if declared > limit or (expected is not None and declared != expected):
                    raise UpdateError("The update download size does not match the release.")
            count = 0
            chunks = []
            digest = hashlib.sha256()
            while True:
                self._active(cancel)
                if time.monotonic() >= deadline:
                    raise TimeoutError
                chunk = response.read(min(CHUNK_SIZE, limit - count + 1))
                self._active(cancel)
                if not chunk:
                    break
                count += len(chunk)
                if count > limit or (expected is not None and count > expected):
                    raise UpdateError("The update download exceeds its allowed size.")
                digest.update(chunk)
                if sink is None:
                    chunks.append(chunk)
                else:
                    sink.write(chunk)
                    self._publish(cancel, downloaded_bytes=count)
            if (declared is not None and count != declared) or (expected is not None and count != expected):
                raise UpdateError("The update download was interrupted. Try again.")
            return b"".join(chunks) if sink is None else digest.hexdigest()

    def _checksum_for(self, release: _Release, token, cancel, deadline) -> str | None:
        if release.checksum is None:
            return None
        checksum = self._read(f"{API_ROOT}/releases/assets/{release.checksum.identifier}",
                              token, cancel, deadline, MAX_CHECKSUM, expected=release.checksum.size)
        if release.checksum.digest and not hmac.compare_digest(
                hashlib.sha256(checksum).hexdigest(), release.checksum.digest):
            raise UpdateError("The checksum file failed verification. Try again.")
        try:
            lines = checksum.decode("ascii").splitlines()
        except UnicodeError:
            raise UpdateError("The release checksum file is invalid.") from None
        expected_name = release.installer.name if release.installer else installer_name(release.version)
        matches = []
        for line in lines:
            match = re.fullmatch(r"([0-9a-fA-F]{64}) [ *]([^\r\n]+)", line)
            if match and match[2] == expected_name:
                matches.append(match[1].lower())
        if len(matches) != 1:
            raise UpdateError("The release checksum must name the exact installer once.")
        if release.sha256 is not None and not hmac.compare_digest(release.sha256, matches[0]):
            raise UpdateError("The update manifest checksum does not match SHA256SUMS.")
        return matches[0]

    def _download_release(self, release, token, cancel, deadline):
        if release.download_url is not None and release.sha256 is not None:
            expected_hash = release.sha256
            if release.checksum is not None:
                self._checksum_for(release, token, cancel, deadline)
            target_url = release.download_url
            expected_size = release.installer.size if release.installer else None
        else:
            checksum_hash = self._checksum_for(release, token, cancel, deadline)
            if release.installer is None or checksum_hash is None:
                raise UpdateError("The release assets are invalid.")
            expected_hash = release.installer.digest or checksum_hash
            if not hmac.compare_digest(expected_hash, checksum_hash):
                raise UpdateError("GitHub's asset digest does not match SHA256SUMS.")
            target_url = f"{API_ROOT}/releases/assets/{release.installer.identifier}"
            expected_size = release.installer.size
        self._active(cancel)
        updates = self.root / "updates"
        updates.mkdir(parents=True, exist_ok=True)
        if updates.is_symlink() or updates.resolve() != updates:
            raise UpdateError("The update staging folder is unsafe.")
        staging = updates / uuid.uuid4().hex
        staging.mkdir(mode=0o700)
        staging_info = staging.stat()
        staging_identity = (staging_info.st_dev, staging_info.st_ino)
        name = release.installer.name if release.installer else installer_name(release.version)
        partial = staging / (name + ".part")
        final = staging / name
        file_identity = None
        try:
            with partial.open("xb") as stream:
                partial_info = os.fstat(stream.fileno())
                file_identity = (partial_info.st_dev, partial_info.st_ino)
                actual = self._read(target_url, token, cancel, deadline, MAX_INSTALLER,
                                    expected=expected_size, sink=stream)
                stream.flush()
                os.fsync(stream.fileno())
            if not hmac.compare_digest(actual, expected_hash):
                raise UpdateError("The installer checksum did not match. Download it again.")
            self._active(cancel)
            if (staging.resolve() != staging or partial.resolve() != partial
                    or self._identity(staging) != staging_identity
                    or self._identity(partial) != file_identity):
                raise UpdateError("The update staging folder changed. Download it again.")
            os.replace(partial, final)
            size = final.stat().st_size
            with self._lock:
                self._active(cancel)
                self._staging = staging
                self._file_identity = file_identity
                self._staging_identity = staging_identity
                self._downloaded = (final, expected_hash, size)
                self._publish(cancel, status="ready", downloaded_bytes=size, total_bytes=size)
        finally:
            with self._lock:
                keep = self._downloaded is not None and self._downloaded[0] == final
            if not keep:
                self._cleanup_staging(staging, staging_identity, partial, final, file_identity)

    def _cleanup_staging(self, staging, staging_identity, partial, final, file_identity):
        try:
            if staging.resolve() != staging or self._identity(staging) != staging_identity:
                return
            for path in (partial, final):
                if path.exists() and not path.is_symlink() and self._identity(path) == file_identity:
                    path.unlink()
            staging.rmdir()
        except OSError:
            # A replaced or locked folder is left alone instead of following an unowned path.
            pass

    def dismiss(self) -> dict:
        with self._lock:
            if self._closed or self._release is None:
                return self.snapshot()
            self._dismissed_version = self._release.version
            return self.snapshot()

    def skip(self) -> dict:
        with self._lock:
            if self._closed or self._release is None:
                return self.snapshot()
            if self._release.required:
                return self.snapshot()
            previous = self._skipped_version
            self._skipped_version = self._release.version
            try:
                self._save_preferences()
            except (OSError, ValueError):
                self._skipped_version = previous
                self._state["error"] = "Could not save the update preference. Try again."
            return self.snapshot()

    @staticmethod
    def _identity(path):
        info = path.stat()
        return info.st_dev, info.st_ino

    def prepare_install(self) -> Path:
        with self._lock:
            if self.mock:
                raise UpdateError("Mock update mode does not install a real package.")
            if not self.install_enabled:
                raise UpdateError("Installing updates requires the packaged Windows application.")
            if self._closed or self._state["status"] != "ready" or self._downloaded is None:
                raise UpdateError("Download and verify an update before installing.")
            path, expected_hash, expected_size = self._downloaded
            try:
                updates = self.root / "updates"
                if (self._staging is None or path.parent != self._staging
                        or self._staging.parent != updates or updates.is_symlink()
                        or self._staging.is_symlink() or path.is_symlink()
                        or path.resolve(strict=True) != path
                        or self._identity(self._staging) != self._staging_identity
                        or self._identity(path) != self._file_identity
                        or not self._release or path.name != (
                            self._release.installer.name if self._release.installer
                            else installer_name(self._release.version))):
                    raise ValueError
                with path.open("rb") as stream:
                    info = os.fstat(stream.fileno())
                    if (not stat.S_ISREG(info.st_mode) or info.st_size != expected_size
                            or info.st_nlink != 1 or (info.st_dev, info.st_ino) != self._file_identity):
                        raise ValueError
                    digest = hashlib.sha256()
                    count = 0
                    while chunk := stream.read(CHUNK_SIZE):
                        count += len(chunk)
                        if count > expected_size:
                            raise ValueError
                        digest.update(chunk)
                    if count != expected_size or not hmac.compare_digest(digest.hexdigest(), expected_hash):
                        raise ValueError
                if (path.resolve(strict=True) != path or self._identity(path) != self._file_identity
                        or self._identity(self._staging) != self._staging_identity):
                    raise ValueError
                return path
            except (OSError, ValueError):
                self._downloaded = None
                self._state.update(status="error", error="The installer changed or is missing. Download it again.")
                raise UpdateError(self._state["error"]) from None

    def complete_mock_install(self) -> dict:
        with self._lock:
            if not self.mock:
                raise UpdateError("Mock mode is not enabled.")
            if self._closed:
                return self.snapshot()
            self._invalidate()
            self._state = self._empty_state("current")
            self._state["version"] = self.current_version
            return self.snapshot()

    def shutdown(self):
        with self._lock:
            self._closed = True
            self._cancel.set()
            self._token = None
