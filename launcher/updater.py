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
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from launcher import storage
from launcher.update_credentials import CredentialError, UpdateCredentialStore, validate_token
from launcher.version import APP_VERSION, GITHUB_REPOSITORY


API_ROOT = f"https://api.github.com/repos/{GITHUB_REPOSITORY}"
MAX_JSON = 1024 * 1024
MAX_NOTES = 32768
MAX_CHECKSUM = 65536
MAX_INSTALLER = 512 * 1024 * 1024
CHUNK_SIZE = 65536
TIMEOUT = 15
JOB_TIMEOUT = 600
_VERSION = r"(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})"
_ALLOWED_HOSTS = {"api.github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}


class UpdateError(ValueError):
    pass


class _Cancelled(Exception):
    pass


def _version(value: str, *, tag=False) -> tuple[int, int, int]:
    if not isinstance(value, str):
        raise UpdateError("The release version is invalid.")
    match = re.fullmatch(("v" if tag else "") + _VERSION, value)
    if match is None:
        raise UpdateError("The release version is invalid.")
    return tuple(int(part) for part in match.groups())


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
    published_at: str
    installer: _Asset
    checksum: _Asset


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


def _parse_release(value) -> _Release:
    if (not isinstance(value, dict) or value.get("draft") is not False
            or value.get("prerelease") is not False):
        raise UpdateError("GitHub did not return a stable release.")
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
    name = f"GTA-Script-Hub-Setup-{version}.exe"
    if not isinstance(assets, list) or len(assets) > 100:
        raise UpdateError("The release assets are invalid.")
    selected = []
    for expected, limit in ((name, MAX_INSTALLER), ("SHA256SUMS", MAX_CHECKSUM)):
        matches = [entry for entry in assets if isinstance(entry, dict) and entry.get("name") == expected]
        if len(matches) != 1:
            raise UpdateError("The release must include its installer and SHA256SUMS.")
        selected.append(_asset(matches[0], name=expected, limit=limit, version=version))
    if selected[0].identifier == selected[1].identifier:
        raise UpdateError("The release assets are invalid.")
    return _Release(version, notes, published, *selected)


def _message(error: Exception, *, downloading: bool) -> str:
    if isinstance(error, HTTPError):
        headers = error.headers or {}
        if error.code == 401:
            return "GitHub rejected the token. Reconnect GitHub with a valid token."
        if error.code == 429 or (error.code == 403 and (
                headers.get("X-RateLimit-Remaining") == "0" or headers.get("Retry-After"))):
            return "GitHub's request limit was reached. Try again later."
        if error.code in (403, 404):
            return "The token cannot access this private repository or release. Check its Contents read permission."
        return "GitHub could not complete the update request. Try again later."
    if isinstance(error, (URLError, TimeoutError, ConnectionError)):
        return "Could not reach GitHub. Check your connection and try again."
    if isinstance(error, UpdateError):
        return str(error)
    return "The update download failed. Try again." if downloading else "Could not check for updates. Try again."


class UpdateService:
    def __init__(self, root: Path, current_version=APP_VERSION, install_enabled=False, *,
                 credentials=None, transport=None):
        _version(current_version)
        self.root = Path(root).resolve()
        self.current_version = current_version
        self.install_enabled = bool(install_enabled)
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
        self._prefs = self.root / "update-preferences.json"
        self._dismissed_version = None
        try:
            if self._prefs.exists():
                preferences = storage.read_json(self._prefs)
                candidate = preferences.get("dismissed_version") if isinstance(preferences, dict) else None
                if candidate is not None:
                    _version(candidate)
                    self._dismissed_version = candidate
        except (OSError, ValueError):
            pass
        error = ""
        try:
            self._token = self._credentials.load()
            if self._token is not None:
                validate_token(self._token)
        except (CredentialError, OSError, ValueError):
            self._token = None
            error = "Reconnect GitHub to replace the saved credential."
        self._state = self._empty_state("idle" if self._token else "disconnected")
        self._state["error"] = error

    @staticmethod
    def _empty_state(status):
        return {"status": status, "version": "", "notes": "", "published_at": "",
                "downloaded_bytes": 0, "total_bytes": 0, "error": ""}

    def snapshot(self) -> dict:
        with self._lock:
            result = dict(self._state)
            result.update(current_version=self.current_version, connected=bool(self._token),
                          dismissed=bool(self._release and self._release.version == self._dismissed_version),
                          install_enabled=self.install_enabled)
            if self._token:
                for field in ("notes", "error"):
                    result[field] = result[field].replace(self._token, "[redacted]")
            return result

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

    def check(self) -> dict:
        with self._lock:
            if self._closed or self._busy or self._state["status"] in ("ready", "downloading"):
                return self.snapshot()
            if not self._token:
                return self.snapshot()
            self._release = None
            self._downloaded = None
            self._state = self._empty_state("checking")
            self._start(False)
            return self.snapshot()

    def download(self) -> dict:
        with self._lock:
            if (self._closed or self._busy or not self._token or not self._release
                    or self._state["status"] == "ready"):
                return self.snapshot()
            if _version(self._release.version) <= _version(self.current_version):
                return self.snapshot()
            self._state.update(status="downloading", error="", downloaded_bytes=0,
                               total_bytes=self._release.installer.size)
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

    def _active(self, cancel):
        if cancel.is_set() or self._closed:
            raise _Cancelled

    def _publish(self, cancel, **fields):
        with self._lock:
            self._active(cancel)
            if cancel is not self._cancel:
                raise _Cancelled
            self._state.update(fields)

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
                with self._lock:
                    self._active(cancel)
                    self._release = found
                    self._publish(cancel, status=("available" if _version(found.version) >
                                                _version(self.current_version) else "current"),
                                  version=found.version, notes=found.notes.replace(token, "[redacted]"),
                                  published_at=found.published_at)
        except _Cancelled:
            pass
        except Exception as error:
            with self._lock:
                if cancel is self._cancel and not cancel.is_set() and not self._closed:
                    self._state.update(status="error", error=_message(error, downloading=downloading))
        finally:
            with self._lock:
                if cancel is self._cancel:
                    self._busy = False
                self._threads.discard(threading.current_thread())

    def _read(self, url, token, cancel, deadline, limit, *, expected=None, sink=None):
        self._active(cancel)
        if time.monotonic() >= deadline:
            raise TimeoutError
        if _validate_url(url) != "api.github.com":
            raise UpdateError("The update request is invalid.")
        request = Request(url, headers={
            "Authorization": f"Bearer {token}", "User-Agent": "GTA-Script-Hub-Updater",
            "Accept": "application/octet-stream" if expected is not None else "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28", "Accept-Encoding": "identity",
        })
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

    def _download_release(self, release, token, cancel, deadline):
        checksum = self._read(f"{API_ROOT}/releases/assets/{release.checksum.identifier}",
                              token, cancel, deadline, MAX_CHECKSUM, expected=release.checksum.size)
        if release.checksum.digest and not hmac.compare_digest(
                hashlib.sha256(checksum).hexdigest(), release.checksum.digest):
            raise UpdateError("The checksum file failed verification. Try again.")
        try:
            lines = checksum.decode("ascii").splitlines()
        except UnicodeError:
            raise UpdateError("The release checksum file is invalid.") from None
        matches = []
        for line in lines:
            match = re.fullmatch(r"([0-9a-fA-F]{64}) [ *]([^\r\n]+)", line)
            if match and match[2] == release.installer.name:
                matches.append(match[1].lower())
        if len(matches) != 1:
            raise UpdateError("The release checksum must name the exact installer once.")
        expected_hash = release.installer.digest or matches[0]
        if not hmac.compare_digest(expected_hash, matches[0]):
            raise UpdateError("GitHub's asset digest does not match SHA256SUMS.")
        self._active(cancel)
        updates = self.root / "updates"
        updates.mkdir(parents=True, exist_ok=True)
        if updates.is_symlink() or updates.resolve() != updates:
            raise UpdateError("The update staging folder is unsafe.")
        staging = updates / uuid.uuid4().hex
        staging.mkdir(mode=0o700)
        staging_info = staging.stat()
        staging_identity = (staging_info.st_dev, staging_info.st_ino)
        partial = staging / (release.installer.name + ".part")
        final = staging / release.installer.name
        file_identity = None
        try:
            with partial.open("xb") as stream:
                partial_info = os.fstat(stream.fileno())
                file_identity = (partial_info.st_dev, partial_info.st_ino)
                actual = self._read(f"{API_ROOT}/releases/assets/{release.installer.identifier}",
                                    token, cancel, deadline, MAX_INSTALLER,
                                    expected=release.installer.size, sink=stream)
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
            with self._lock:
                self._active(cancel)
                self._staging = staging
                self._file_identity = file_identity
                self._staging_identity = staging_identity
                self._downloaded = (final, expected_hash, release.installer.size)
                self._publish(cancel, status="ready", downloaded_bytes=release.installer.size)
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
            try:
                storage.write_json(self._prefs, {"dismissed_version": self._release.version})
            except (OSError, ValueError):
                self._state["error"] = "Could not save the update preference. Try again."
                return self.snapshot()
            self._dismissed_version = self._release.version
            return self.snapshot()

    @staticmethod
    def _identity(path):
        info = path.stat()
        return info.st_dev, info.st_ino

    def prepare_install(self) -> Path:
        with self._lock:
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
                        or not self._release or path.name != self._release.installer.name):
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

    def shutdown(self):
        with self._lock:
            self._closed = True
            self._cancel.set()
            self._token = None
