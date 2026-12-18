from __future__ import annotations

import json

import pytest

from launcher.script_registry import ScriptRegistry
from launcher.storage import write_json


def script(script_id, **changes):
    return {
        "id": script_id,
        "name": script_id,
        "description": "Bundled script",
        "category": "Tools",
        "icon": "code",
        "path": f"{script_id}.py",
        "custom": False,
        "demo": False,
        "modes": [{"id": "default", "label": "Default"}],
        **changes,
    }


@pytest.fixture
def installation(tmp_path):
    resources = tmp_path / "resources"
    user_root = tmp_path / "user"
    (resources / "scripts").mkdir(parents=True)
    (user_root / "scripts").mkdir(parents=True)

    def prepare(bundled, installed):
        write_json(resources / "data" / "scripts.json", bundled)
        write_json(user_root / "scripts.json", installed)
        for entry in [*bundled, *installed]:
            root = user_root if entry.get("custom") is True else resources
            (root / "scripts" / entry["path"]).write_text(
                'print("original")\n', encoding="utf-8"
            )
        return resources, user_root

    return prepare


def test_existing_install_receives_new_official_script(installation):
    fishing = script("auto-fishing")
    new_script = script("new-tool")
    resources, user_root = installation([fishing, new_script], [fishing])

    assert ScriptRegistry(resources, user_root).load() == [fishing, new_script]


def test_bundle_without_fishing_preserves_unknown_local_entry(installation):
    local = script("older-local")
    current = script("new-tool")
    resources, user_root = installation([current], [local])

    assert ScriptRegistry(resources, user_root).load() == [local, current]


def test_existing_official_metadata_and_modes_follow_release(installation):
    old = script("auto-fishing", integration_version=1, obsolete=True)
    current = script(
        "auto-fishing",
        name="Fishing v2",
        description="Updated behavior",
        category="Automation",
        icon="fish",
        path="fishing_v2.py",
        integration_version=2,
        modes=[{"id": "selftest", "label": "Selftest"}],
    )
    resources, user_root = installation([current], [old])
    (resources / "scripts" / old["path"]).unlink()

    assert ScriptRegistry(resources, user_root).load() == [current]


def test_upgrade_preserves_unknown_entries_and_user_files(installation):
    fishing = script("auto-fishing")
    custom = script("user-macro", custom=True, user_metadata={"delay": 42})
    legacy_custom = script("auto-mining", custom=True)
    unknown = script("local-tool", user_metadata="keep")
    resources, user_root = installation(
        [fishing, script("new-tool")], [custom, fishing, unknown, legacy_custom]
    )
    protected = [
        user_root / "scripts" / custom["path"],
        user_root / "scripts" / legacy_custom["path"],
        user_root / "profiles.json",
        user_root / "profiles" / "operator" / "config.json",
        user_root / "assets" / "calibrated.png",
    ]
    for path in protected:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"user-owned data\x00")

    upgraded = ScriptRegistry(resources, user_root).load()

    assert upgraded == [custom, fishing, unknown, legacy_custom, script("new-tool")]
    assert all(path.read_bytes() == b"user-owned data\x00" for path in protected)


def test_identical_registry_is_not_rewritten(installation, monkeypatch):
    fishing = script("auto-fishing")
    resources, user_root = installation([fishing], [fishing])
    original = (user_root / "scripts.json").read_bytes()

    def unexpected_write(*args, **kwargs):
        pytest.fail("An unchanged registry must not be rewritten")

    monkeypatch.setattr("launcher.script_registry.write_json", unexpected_write)
    ScriptRegistry(resources, user_root)

    assert (user_root / "scripts.json").read_bytes() == original
    assert not list(user_root.glob("*.bak"))


def test_upgrade_is_idempotent(installation, monkeypatch):
    resources, user_root = installation(
        [script("auto-fishing"), script("new-tool")], []
    )
    ScriptRegistry(resources, user_root)

    def unexpected_write(*args, **kwargs):
        pytest.fail("The second startup must not rewrite the merged registry")

    monkeypatch.setattr("launcher.script_registry.write_json", unexpected_write)
    assert len(ScriptRegistry(resources, user_root).load()) == 2


def test_custom_collision_fails_without_overwriting_registry(installation):
    fishing = script("auto-fishing")
    custom = script("new-tool", custom=True)
    resources, user_root = installation([fishing, script("new-tool")], [custom])
    original = (user_root / "scripts.json").read_bytes()
    custom_bytes = (user_root / "scripts" / custom["path"]).read_bytes()

    with pytest.raises(ValueError, match="new-tool.*custom"):
        ScriptRegistry(resources, user_root)

    assert (user_root / "scripts.json").read_bytes() == original
    assert (user_root / "scripts" / custom["path"]).read_bytes() == custom_bytes


def test_upgrade_limit_does_not_drop_user_entries(installation):
    fishing = script("auto-fishing")
    custom = [script(f"custom-{i}", custom=True) for i in range(99)]
    resources, user_root = installation(
        [fishing, script("new-tool")], [fishing, *custom]
    )
    original = (user_root / "scripts.json").read_bytes()

    with pytest.raises(ValueError, match="100"):
        ScriptRegistry(resources, user_root)

    assert (user_root / "scripts.json").read_bytes() == original
    assert len(list((user_root / "scripts").iterdir())) == 99


def test_upgrade_allows_exactly_100_scripts(installation):
    fishing = script("auto-fishing")
    custom = [script(f"custom-{i}", custom=True) for i in range(98)]
    resources, user_root = installation(
        [fishing, script("new-tool")], [fishing, *custom]
    )

    assert ScriptRegistry(resources, user_root).load() == [
        fishing,
        *custom,
        script("new-tool"),
    ]


def test_legacy_backups_keep_exact_original_and_are_never_replaced(installation):
    current = script("auto-fishing", path="auto_fish.py")
    old = {**current, "demo": True, "description": "Old demo"}
    retired = [script(script_id) for script_id in ScriptRegistry.LEGACY_DEMO_IDS]
    resources, user_root = installation([current, script("new-tool")], [old, *retired])
    original = json.dumps([old, *retired], indent=4).encode("utf-8")
    (user_root / "scripts.json").write_bytes(original)

    assert ScriptRegistry(resources, user_root).load() == [current, script("new-tool")]
    backups = [
        user_root / "scripts.before-autofish-v1.bak",
        user_root / "scripts.before-demo-removal.bak",
    ]
    assert all(path.read_bytes() == original for path in backups)

    (user_root / "scripts.json").write_bytes(json.dumps([old, *retired]).encode())
    ScriptRegistry(resources, user_root)
    assert all(path.read_bytes() == original for path in backups)


@pytest.mark.parametrize("bad_bundle", ["duplicate", "missing-script"])
def test_invalid_bundled_release_does_not_rewrite_installed_registry(
    installation, bad_bundle
):
    fishing = script("auto-fishing")
    resources, user_root = installation([fishing, script("new-tool")], [fishing])
    if bad_bundle == "duplicate":
        write_json(resources / "data" / "scripts.json", [fishing, fishing])
    else:
        (resources / "scripts" / "new-tool.py").unlink()
    original = (user_root / "scripts.json").read_bytes()

    with pytest.raises(ValueError):
        ScriptRegistry(resources, user_root)

    assert (user_root / "scripts.json").read_bytes() == original
