import os

import pytest

from launcher.update_credentials import CredentialError, UpdateCredentialStore


def test_encrypted_roundtrip_and_forget(tmp_path):
    store = UpdateCredentialStore(
        tmp_path, protect=lambda value: b"encrypted:" + value[::-1],
        unprotect=lambda value: value.removeprefix(b"encrypted:")[::-1],
    )
    assert store.load() is None
    store.save("github_pat_example")
    assert b"github_pat_example" not in store.path.read_bytes()
    assert store.load() == "github_pat_example"
    store.forget()
    store.forget()
    assert store.load() is None


@pytest.mark.parametrize("token", ["", "abc\r\nAuthorization: evil", "a b", "x" * 4097, None])
def test_invalid_tokens_never_written(tmp_path, token):
    store = UpdateCredentialStore(tmp_path, protect=lambda value: value)
    with pytest.raises(CredentialError, match="valid GitHub token"):
        store.save(token)
    assert not store.path.exists()


def test_encryption_failure_preserves_existing_secret(tmp_path):
    store = UpdateCredentialStore(tmp_path, protect=lambda value: b"old encrypted")
    store.save("old-token")
    store._protect = lambda value: (_ for _ in ()).throw(RuntimeError("secret-token"))
    with pytest.raises(CredentialError) as error:
        store.save("secret-token")
    assert "secret-token" not in str(error.value)
    assert store.path.read_bytes() == b"old encrypted"
    assert list(tmp_path.iterdir()) == [store.path]


def test_corrupt_or_oversized_store_is_safe(tmp_path):
    store = UpdateCredentialStore(tmp_path, unprotect=lambda value: b"bad\nvalue")
    store.path.write_bytes(b"bad")
    with pytest.raises(CredentialError):
        store.load()
    store.path.write_bytes(b"x" * 65537)
    with pytest.raises(CredentialError):
        store.load()


@pytest.mark.skipif(os.name != "nt", reason="DPAPI requires Windows")
def test_windows_dpapi_real_roundtrip_and_ciphertext_corruption(tmp_path):
    store = UpdateCredentialStore(tmp_path)
    store.save("github_pat_dpapi_fixture_only")
    ciphertext = store.path.read_bytes()
    assert b"github_pat_dpapi_fixture_only" not in ciphertext
    assert store.load() == "github_pat_dpapi_fixture_only"
    store.path.write_bytes(b"invalid dpapi fixture")
    with pytest.raises(CredentialError):
        store.load()
