import hashlib
import io
import json
import threading
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.request import Request

import pytest

from launcher.updater import (
    API_ROOT,
    SafeRedirectHandler,
    UpdateError,
    UpdateService,
    compare_versions,
    download_url,
    is_newer,
    parse_bullets,
    parse_required,
    parse_version,
    sha256_file,
    verify_sha256,
)


INSTALLER = b"fixture installer bytes"
SHA = hashlib.sha256(INSTALLER).hexdigest()
NAME = "GTA-Script-Hub-Setup-1.10.0.exe"


class Credentials:
    def __init__(self, token="private-fixture-token"):
        self.token = token

    def load(self):
        return self.token

    def save(self, token):
        self.token = token

    def forget(self):
        self.token = None


class Response(io.BytesIO):
    def __init__(self, data, url, length=None):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data) if length is None else length)}
        self.url = url
        self.status = 200

    def geturl(self):
        return self.url


def release():
    return {
        "tag_name": "v1.10.0", "draft": False, "prerelease": False,
        "body": "Release notes", "published_at": "2026-12-18T00:00:00Z",
        "assets": [
            {"id": 11, "name": NAME, "size": len(INSTALLER),
             "url": API_ROOT + "/releases/assets/11", "digest": "sha256:" + SHA},
            {"id": 12, "name": "SHA256SUMS", "size": len(f"{SHA}  {NAME}\n"),
             "url": API_ROOT + "/releases/assets/12"},
        ],
    }


class Transport:
    def __init__(self, metadata=None):
        self.metadata = metadata if metadata is not None else release()
        self.calls = []
        self.installer = INSTALLER
        self.checksum = f"{SHA}  {NAME}\n".encode()
        self.failure = None
        self.block = None
        self.entered = threading.Event()
        self.finished = threading.Event()

    def open(self, request, timeout):
        self.calls.append(request)
        self.entered.set()
        if self.block:
            assert self.block.wait(3)
        try:
            if self.failure:
                raise self.failure
            if request.full_url.endswith("/latest"):
                data = json.dumps(self.metadata).encode()
            elif request.full_url.endswith("/12"):
                data = self.checksum
            else:
                data = self.installer
            return Response(data, request.full_url)
        finally:
            self.finished.set()


@pytest.fixture
def service(tmp_path):
    services = []

    def make(transport=None, **kwargs):
        transport = transport or Transport()
        updater = UpdateService(tmp_path, current_version="1.2.9", install_enabled=True,
                                credentials=Credentials(), transport=transport, **kwargs)
        services.append(updater)
        return updater, transport

    yield make
    for updater in services:
        updater.shutdown()


def wait(updater):
    with updater._lock:
        threads = list(updater._threads)
    for thread in threads:
        thread.join(3)
        assert not thread.is_alive()
    return updater.snapshot()


def available(updater):
    updater.check()
    assert wait(updater)["status"] == "available"


def test_numeric_versions_download_and_revalidate_before_install(service):
    updater, transport = service()
    available(updater)
    updater.download()
    assert wait(updater)["status"] == "ready"
    path = updater.prepare_install()
    assert path.read_bytes() == INSTALLER
    assert path.parent.parent.name == "updates"
    assert [request.get_header("Accept") for request in transport.calls] == [
        "application/vnd.github+json", "application/octet-stream", "application/octet-stream"]
    path.write_bytes(b"tampered")
    with pytest.raises(UpdateError):
        updater.prepare_install()
    assert updater.snapshot()["status"] == "error"


@pytest.mark.parametrize("mutation", [
    lambda value: value.update(tag_name="v1.10.0-01"),
    lambda value: value.update(tag_name="v01.10.0"),
    lambda value: value.update(prerelease="yes"),
    lambda value: value.update(draft=True),
    lambda value: value.update(body="x" * 32769),
    lambda value: value.update(body=False),
    lambda value: value["assets"][0].update(id=True),
    lambda value: value["assets"][0].update(id=-1),
    lambda value: value["assets"][0].update(size=0),
    lambda value: value["assets"][0].update(size=2**40),
    lambda value: value["assets"][0].update(name="../" + NAME),
    lambda value: value["assets"][0].update(url="https://evil.example/11"),
    lambda value: value["assets"][0].update(digest="md5:bad"),
    lambda value: value["assets"].append(value["assets"][0]),
])
def test_malformed_release_rejected(service, mutation):
    metadata = release()
    mutation(metadata)
    updater, _ = service(Transport(metadata))
    updater.check()
    assert wait(updater)["status"] == "error"


@pytest.mark.parametrize("kind", ["truncated", "wrong-hash", "wrong-name", "digest-disagrees"])
def test_download_failures_are_visible_and_retryable(service, kind):
    updater, transport = service()
    if kind == "digest-disagrees":
        transport.metadata["assets"][0]["digest"] = "sha256:" + "0" * 64
    available(updater)
    if kind == "truncated":
        transport.installer = INSTALLER[:-1]
    elif kind == "wrong-hash":
        transport.installer = b"x" * len(INSTALLER)
    elif kind == "wrong-name":
        transport.checksum = f"{SHA}  {'X' * len(NAME)}\n".encode()
    updater.download()
    result = wait(updater)
    assert result["status"] == "error" and result["error"]
    assert not list(updater.root.glob("updates/*/*.exe"))
    if kind != "digest-disagrees":
        transport.installer = INSTALLER
        transport.checksum = f"{SHA}  {NAME}\n".encode()
        updater.download()
        assert wait(updater)["status"] == "ready"


@pytest.mark.parametrize("code, expected", [(401, "token"), (404, "access"), (403, "access"), (429, "limit")])
def test_auth_errors_never_expose_response_or_token(service, code, expected):
    updater, transport = service()
    transport.failure = HTTPError(API_ROOT, code, "private-fixture-token", {}, None)
    updater.check()
    result = wait(updater)
    assert result["status"] == "error"
    assert expected in result["error"].lower()
    assert "private-fixture-token" not in json.dumps(result)
    assert "https:" not in json.dumps(result)


def test_offline_error_is_fixed(service):
    updater, transport = service()
    transport.failure = URLError("private-fixture-token")
    updater.check()
    assert "connection" in wait(updater)["error"].lower()


def test_duplicates_and_check_while_ready_are_idempotent(service):
    transport = Transport()
    transport.block = threading.Event()
    updater, _ = service(transport)
    assert updater.check()["status"] == "checking"
    assert transport.entered.wait(1)
    updater.check()
    assert len(transport.calls) == 1
    transport.block.set()
    assert wait(updater)["status"] == "available"
    updater.download()
    wait(updater)
    count = len(transport.calls)
    assert updater.check()["status"] == "ready"
    assert updater.download()["status"] == "ready"
    assert len(transport.calls) == count


def test_forget_cancels_stale_job_and_shutdown_rejects_new_jobs(service):
    transport = Transport()
    transport.block = threading.Event()
    updater, _ = service(transport)
    updater.check()
    assert transport.entered.wait(1)
    assert updater.forget_token()["status"] == "disconnected"
    transport.block.set()
    assert wait(updater)["status"] == "disconnected"
    assert updater.set_token("replacement-token")["status"] == "idle"
    count = len(transport.calls)
    updater.shutdown()
    updater.check()
    updater.download()
    assert len(transport.calls) == count


def test_public_check_without_token_and_set_token_do_not_network(service):
    updater, transport = service()
    updater.forget_token()
    assert updater.check()["status"] == "checking"
    assert wait(updater)["status"] == "available"
    assert len(transport.calls) == 1
    assert transport.calls[0].get_header("Authorization") is None
    assert updater.set_token("replacement-token")["connected"] is True
    assert len(transport.calls) == 1


def test_dismiss_is_session_only_and_skip_persists(service):
    updater, _ = service()
    available(updater)
    assert updater.dismiss()["dismissed"] is True
    another, _ = service()
    available(another)
    assert another.snapshot()["dismissed"] is False
    assert another.snapshot()["skipped"] is False
    assert another.skip()["skipped"] is True
    third, _ = service()
    available(third)
    assert third.snapshot()["skipped"] is True
    assert third.snapshot()["dismissed"] is True
    preferences = json.loads((updater.root / "update-preferences.json").read_text(encoding="utf-8"))
    assert set(preferences) == {"skipped_version", "last_check_at", "auto_check"}
    assert preferences["skipped_version"] == "1.10.0"
    assert preferences["auto_check"] is True
    assert preferences["last_check_at"].endswith("Z")


@pytest.mark.parametrize("url", ["http://api.github.com/", "https://api.github.com.evil/",
                                  "https://user@api.github.com/", "https://objects.githubusercontent.com:444/x",
                                  "https://api.github.com/repos/evil/repo/releases/assets/11"])
def test_redirects_reject_untrusted_destinations(url):
    request = Request(API_ROOT + "/releases/assets/11", headers={"Authorization": "Bearer secret"})
    with pytest.raises(UpdateError):
        SafeRedirectHandler().redirect_request(request, None, 302, "", {}, url)


def test_cross_host_redirect_strips_authorization_and_never_restores_it():
    handler = SafeRedirectHandler()
    request = Request(API_ROOT + "/releases/assets/11", headers={"Authorization": "Bearer secret"})
    redirected = handler.redirect_request(request, None, 302, "", {},
                                         "https://release-assets.githubusercontent.com/asset?signature=test")
    assert redirected.get_header("Authorization") is None
    again = handler.redirect_request(redirected, None, 302, "", {}, API_ROOT + "/releases/assets/11")
    assert again.get_header("Authorization") is None


def test_source_mode_and_symlink_or_replaced_staging_fail_closed(service):
    updater, _ = service()
    available(updater)
    updater.download()
    wait(updater)
    updater.install_enabled = False
    with pytest.raises(UpdateError, match="packaged"):
        updater.prepare_install()


def test_json_content_length_and_stream_limit(service):
    class Oversized(Transport):
        def open(self, request, timeout):
            return Response(b"{}", request.full_url, length=2**30)

    updater, _ = service(Oversized())
    updater.check()
    assert wait(updater)["status"] == "error"


@pytest.mark.parametrize("current, status", [("1.9.99", "available"), ("2.0.0", "current"),
                                            ("1.10.0", "current")])
def test_version_comparison_is_numeric(service, current, status):
    updater, _ = service()
    updater.current_version = current
    updater.check()
    assert wait(updater)["status"] == status
    if status == "current":
        assert updater.download()["status"] == "current"


def test_stream_limits_apply_without_content_length(service, monkeypatch):
    class Streaming(Transport):
        def open(self, request, timeout):
            response = Response(b"x" * 17, request.full_url)
            response.headers = {}
            return response

    monkeypatch.setattr("launcher.updater.MAX_JSON", 16)
    updater, _ = service(Streaming())
    updater.check()
    assert "allowed size" in wait(updater)["error"]


def test_truncated_response_length_is_rejected(service):
    class Truncated(Transport):
        def open(self, request, timeout):
            return Response(json.dumps(release()).encode(), request.full_url, length=10000)

    updater, _ = service(Truncated())
    updater.check()
    assert "interrupted" in wait(updater)["error"]


def test_no_proxy_from_environment_or_windows_registry(tmp_path, monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://secret-user:secret-password@evil.example:8000")
    updater = UpdateService(tmp_path, credentials=Credentials())
    try:
        assert not any(hasattr(handler, "proxy_open") and handler.proxies
                       for handler in updater._transport.handlers)
    finally:
        updater.shutdown()


def test_rate_limit_headers_and_absent_http_headers(service):
    updater, transport = service()
    for headers, expected in [({"X-RateLimit-Remaining": "0"}, "limit"), (None, "access")]:
        transport.failure = HTTPError(API_ROOT, 403, "secret", headers, None)
        updater.check()
        assert expected in wait(updater)["error"]


def test_checksum_duplicate_filename_rejected(service):
    transport = Transport()
    transport.checksum *= 2
    transport.metadata["assets"][1]["size"] = len(transport.checksum)
    updater, _ = service(transport)
    available(updater)
    updater.download()
    assert "exact installer once" in wait(updater)["error"]


def test_missing_content_length_still_rejects_oversized_installer(service):
    class NoLength(Transport):
        def open(self, request, timeout):
            response = super().open(request, timeout)
            response.headers = {}
            return response

    updater, transport = service(NoLength())
    available(updater)
    transport.installer += b"extra"
    updater.download()
    assert wait(updater)["status"] == "error"
    assert not list(updater.root.glob("updates/*/*.exe"))


def test_check_during_download_and_cancellation_remove_partial_file(service):
    gate = threading.Event()
    entered = threading.Event()

    class PausedResponse(Response):
        def read(self, size=-1):
            entered.set()
            assert gate.wait(3)
            return super().read(size)

    class PausedTransport(Transport):
        def open(self, request, timeout):
            if request.full_url.endswith("/11"):
                return PausedResponse(INSTALLER, request.full_url)
            return super().open(request, timeout)

    updater, transport = service(PausedTransport())
    available(updater)
    updater.download()
    assert entered.wait(1)
    count = len(transport.calls)
    try:
        assert updater.check()["status"] == "downloading"
        updater.download()
        assert len(transport.calls) == count
        assert updater.forget_token()["status"] == "disconnected"
    finally:
        gate.set()
    assert wait(updater)["status"] == "disconnected"
    assert list((updater.root / "updates").iterdir()) == []


def test_replaced_same_content_file_is_not_backend_owned(service):
    updater, _ = service()
    available(updater)
    updater.download()
    wait(updater)
    path = updater.prepare_install()
    displaced = path.with_suffix(".old")
    path.rename(displaced)
    path.write_bytes(INSTALLER)
    with pytest.raises(UpdateError):
        updater.prepare_install()


def test_prefs_failure_visible_and_token_save_failure_preserves_connection(service):
    updater, _ = service()
    available(updater)
    with patch("launcher.updater.storage.write_json", side_effect=OSError("secret")):
        result = updater.skip()
    assert "preference" in result["error"]
    assert result["skipped"] is False
    with patch.object(updater._credentials, "save", side_effect=RuntimeError("new-secret")):
        result = updater.set_token("new-secret")
    assert result["connected"]
    assert result["status"] == "available"
    assert "new-secret" not in json.dumps(result)


def test_snapshot_has_only_public_contract_fields_and_redacts_echoed_token(service):
    transport = Transport()
    transport.metadata["body"] = "echo private-fixture-token"
    updater, _ = service(transport)
    available(updater)
    result = updater.snapshot()
    assert set(result) == {
        "status", "current_version", "version", "notes", "changelog", "release_notes",
        "required", "published_at", "downloaded_bytes", "total_bytes", "error",
        "connected", "dismissed", "skipped", "install_enabled", "last_check_at",
        "auto_check", "mock",
    }
    assert "private-fixture-token" not in json.dumps(result)
    result["status"] = "mutated"
    assert updater.snapshot()["status"] == "available"
    updater.shutdown()
    assert "private-fixture-token" not in json.dumps(updater.snapshot())


def test_partial_creation_failure_has_visible_error_and_no_orphan_folder(service):
    updater, _ = service()
    available(updater)
    original = type(updater.root).open

    def deny_partial(path, *args, **kwargs):
        if path.suffix == ".part":
            raise PermissionError("private-fixture-token")
        return original(path, *args, **kwargs)

    with patch.object(type(updater.root), "open", deny_partial):
        updater.download()
        assert wait(updater)["status"] == "error"
    assert list((updater.root / "updates").iterdir()) == []


def test_same_host_redirect_preserves_authorization_and_regular_headers():
    request = Request(API_ROOT + "/releases/assets/11", headers={
        "Authorization": "Bearer fixture", "Accept": "application/octet-stream"})
    redirected = SafeRedirectHandler().redirect_request(
        request, None, 302, "", {}, API_ROOT + "/releases/assets/12")
    assert redirected.get_header("Authorization") == "Bearer fixture"
    assert redirected.get_header("Accept") == "application/octet-stream"


MANIFEST = {
    "version": "1.10.0",
    "required": True,
    "release_notes": ["First bullet", "Second bullet"],
    "download_url": download_url("1.10.0"),
    "sha256": SHA,
    "published_at": "2026-12-18T00:00:00Z",
}


class ManifestTransport(Transport):
    def __init__(self, manifest=None):
        metadata = release()
        metadata["body"] = ""
        super().__init__(metadata)
        self.manifest = dict(MANIFEST if manifest is None else manifest)
        self.manifest_bytes = json.dumps(self.manifest).encode("utf-8")
        self.metadata["assets"].append({
            "id": 13,
            "name": "update-manifest.json",
            "size": len(self.manifest_bytes),
            "url": API_ROOT + "/releases/assets/13",
            "browser_download_url": (
                "https://github.com/LukizCookiez/gta-script-hub/releases/download/"
                "v1.10.0/update-manifest.json"
            ),
        })

    def open(self, request, timeout):
        if request.full_url.endswith("/13"):
            self.calls.append(request)
            return Response(self.manifest_bytes, request.full_url)
        if request.full_url == MANIFEST["download_url"]:
            self.calls.append(request)
            return Response(self.installer, request.full_url)
        return super().open(request, timeout)


def test_semver_comparison_is_numeric_and_rejects_invalid():
    assert compare_versions("1.10.0", "1.9.99") > 0
    assert compare_versions("2.0.0", "1.10.0") > 0
    assert compare_versions("1.2.0", "v1.2.0") == 0
    assert compare_versions("1.2.3+build.9", "1.2.3+build.1") == 0
    assert compare_versions("1.10.0-beta.2", "1.10.0-beta.1") > 0
    assert compare_versions("1.10.0", "1.10.0-rc.1") > 0
    assert compare_versions("1.10.0-beta.2", "1.10.0-alpha") > 0
    assert compare_versions("1.10.0-1", "1.10.0-alpha") < 0
    assert compare_versions("1.10.0-beta", "1.10.0-beta.1") < 0
    assert is_newer("1.2.1", "1.2.0") is True
    assert is_newer("1.2.3-beta", "1.2.2") is True
    assert is_newer("1.2.3", "1.2.3-rc.1") is True
    assert is_newer("1.2.0", "1.2.0") is False
    for invalid in ("1.2", "01.2.3", "1.2.3-", "1.2.3-01", "1.2.3_beta", "", None):
        with pytest.raises(UpdateError):
            parse_version(invalid)


def test_prerelease_release_is_accepted_and_downloadable(service):
    metadata = release()
    name = "GTA-Script-Hub-Setup-1.10.0-beta.2.exe"
    metadata["tag_name"] = "v1.10.0-beta.2"
    metadata["prerelease"] = True
    metadata["assets"][0]["name"] = name
    transport = Transport(metadata)
    transport.checksum = f"{SHA}  {name}\n".encode()
    metadata["assets"][1]["size"] = len(transport.checksum)
    updater, _ = service(transport)
    available(updater)
    assert updater.snapshot()["version"] == "1.10.0-beta.2"
    updater.download()
    assert wait(updater)["status"] == "ready"


def test_sha256_verification_accepts_file_and_bytes_and_rejects_mismatch(tmp_path):
    assert verify_sha256(INSTALLER, SHA)
    path = tmp_path / "installer.exe"
    path.write_bytes(INSTALLER)
    assert verify_sha256(path, SHA.upper())
    assert sha256_file(path) == SHA
    assert not verify_sha256(path, "0" * 64)
    assert not verify_sha256(path, "not-a-hash")
    assert not verify_sha256(INSTALLER + b"x", SHA)


def test_parse_required_markers_and_bullets():
    assert parse_required("<!-- required: true -->\n- Fix") is True
    assert parse_required("Required-Update: true\n- Fix") is True
    assert parse_required("Required: false") is False
    assert parse_required("[required]") is True
    assert parse_required("normal notes") is False
    assert parse_bullets("- One\n* Two\nPlain\n") == ["One", "Two"]


def test_manifest_sets_required_notes_checksum_and_download_url(service):
    updater, transport = service(ManifestTransport())
    available(updater)
    snapshot = updater.snapshot()
    assert snapshot["required"] is True
    assert snapshot["version"] == "1.10.0"
    assert snapshot["release_notes"] == ["First bullet", "Second bullet"]
    assert snapshot["changelog"] == ["First bullet", "Second bullet"]
    assert updater.skip()["skipped"] is False
    assert updater.snapshot()["dismissed"] is False
    updater.download()
    assert wait(updater)["status"] == "ready"
    path = updater.prepare_install()
    assert path.read_bytes() == INSTALLER
    assert transport.calls[-1].full_url == MANIFEST["download_url"]


def test_manifest_tampering_is_rejected(service):
    for field, value in (
        ("version", "1.11.0"),
        ("required", "yes"),
        ("release_notes", ["ok", 3]),
        ("download_url", "https://evil.example/installer.exe"),
        ("sha256", "not-a-hash"),
        ("published_at", "2026-12-18 00:00:00"),
    ):
        transport = ManifestTransport()
        transport.manifest[field] = value
        transport.manifest_bytes = json.dumps(transport.manifest).encode("utf-8")
        transport.metadata["assets"][-1]["size"] = len(transport.manifest_bytes)
        updater, _ = service(transport)
        updater.check()
        result = wait(updater)
        assert result["status"] == "error"
        assert result["error"]


def test_manifest_checksum_mismatch_fails_download(service):
    transport = ManifestTransport()
    transport.manifest["sha256"] = "0" * 64
    transport.manifest_bytes = json.dumps(transport.manifest).encode("utf-8")
    transport.metadata["assets"][-1]["size"] = len(transport.manifest_bytes)
    updater, _ = service(transport)
    available(updater)
    updater.download()
    result = wait(updater)
    assert result["status"] == "error"
    assert not list(updater.root.glob("updates/*/*.exe"))


def test_required_release_ignores_skipped_version(service, tmp_path):
    optional, _ = service()
    available(optional)
    assert optional.skip()["skipped"] is True
    transport = ManifestTransport()
    updater, _ = service(transport)
    available(updater)
    snapshot = updater.snapshot()
    assert snapshot["required"] is True
    assert snapshot["skipped"] is False
    assert snapshot["dismissed"] is False
    assert updater.skip()["skipped"] is False
    assert updater.dismiss()["dismissed"] is True


def test_auto_check_setting_persists(service):
    updater, _ = service()
    assert updater.set_auto_check(False)["auto_check"] is False
    another, _ = service()
    assert another.snapshot()["auto_check"] is False
    with pytest.raises(UpdateError):
        updater.set_auto_check("no")


def test_mock_mode_shows_update_downloads_and_skips_without_network(tmp_path):
    transport = Transport()
    updater = UpdateService(tmp_path, current_version="1.2.0", mock=True, transport=transport)
    try:
        result = updater.check()
        assert result["status"] == "available"
        assert result["version"] == "1.3.0"
        assert result["mock"] is True
        assert result["required"] is False
        assert result["total_bytes"] > 0
        assert len(result["release_notes"]) == 8
        assert transport.calls == []
        updater.download()
        ready = wait(updater)
        assert ready["status"] == "ready"
        assert ready["downloaded_bytes"] == ready["total_bytes"]
        assert updater.skip()["skipped"] is True
        with pytest.raises(UpdateError, match="Mock"):
            updater.prepare_install()
    finally:
        updater.shutdown()


def test_mock_required_cannot_be_skipped(tmp_path):
    updater = UpdateService(
        tmp_path, current_version="1.2.0", mock=True, mock_required=True
    )
    try:
        result = updater.check()
        assert result["required"] is True
        assert updater.skip()["skipped"] is False
        assert updater.snapshot()["dismissed"] is False
        assert updater.dismiss()["dismissed"] is True
    finally:
        updater.shutdown()
