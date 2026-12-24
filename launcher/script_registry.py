from __future__ import annotations

import re
import shutil
import uuid
from pathlib import Path
from typing import Any

from .storage import read_json, write_json


class ScriptRegistry:
    LEGACY_DEMO_IDS = frozenset({"auto-mining", "auto-inv", "custom-macro"})

    def __init__(
        self, resources: Path, user_root: Path, *, local_scripts: tuple[dict, ...] = ()
    ) -> None:
        self.resources = resources
        self.root = user_root
        self.local_scripts = local_scripts
        self.path = self.root / "scripts.json"
        self.custom_root = self.root / "scripts"
        self.custom_root.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            write_json(self.path, read_json(resources / "data" / "scripts.json"))
        else:
            self._migrate()

    def _backup(self, name: str) -> None:
        backup = self.path.with_name(name)
        if not backup.exists():
            shutil.copyfile(self.path, backup)

    def _migrate(self) -> None:
        entries = read_json(self.path)
        if not isinstance(entries, list):
            raise ValueError("Registry harus berupa array berisi maksimal 100 skrip.")
        bundled = read_json(self.resources / "data" / "scripts.json")
        self._validate_entries(bundled)
        defaults = {
            entry["id"]: entry for entry in bundled if entry.get("custom") is False
        }
        remaining = []
        ids: set[str] = set()
        fishing_changed = False
        demos_removed = False
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
                raise ValueError("ID skrip tidak valid.")
            script_id = entry["id"]
            if script_id in ids:
                raise ValueError("Registry memiliki ID duplikat.")
            ids.add(script_id)
            replacement = defaults.get(script_id)
            if replacement is not None and entry.get("custom") is not False:
                raise ValueError(
                    f"ID skrip {script_id} berbenturan dengan skrip custom/lokal. "
                    "Ubah ID skrip lokal sebelum memperbarui registry."
                )
            if (
                replacement is not None
                and script_id == "auto-fishing"
                and entry.get("custom") is False
                and entry.get("demo") is True
                and entry.get("path") == "auto_fish.py"
            ):
                fishing_changed = True
            if (
                replacement is None
                and script_id in self.LEGACY_DEMO_IDS
                and entry.get("custom") is False
            ):
                demos_removed = True
                continue
            # Only current bundled IDs establish ownership; unknown local entries stay.
            remaining.append(replacement if replacement is not None else entry)
        remaining.extend(entry for key, entry in defaults.items() if key not in ids)
        if len(remaining) > 100:
            raise ValueError(
                "Pembaruan registry melebihi maksimal 100 skrip. "
                "Hapus sebagian skrip lokal sebelum memperbarui; data belum diubah."
            )
        self._validate_entries(remaining)
        if fishing_changed:
            self._backup("scripts.before-autofish-v1.bak")
        if demos_removed:
            self._backup("scripts.before-demo-removal.bak")
        if remaining != entries:
            write_json(self.path, remaining)

    def _stored_entries(self) -> list[dict[str, Any]]:
        entries = read_json(self.path)
        self._validate_entries(entries)
        return entries

    def load(self) -> list[dict[str, Any]]:
        # Keep local workers out of scripts.json so an older installed build can read it.
        entries = self._stored_entries()
        for entry in self.local_scripts:
            self.validate(entry)
            if any(item["id"] == entry["id"] for item in entries):
                raise ValueError(f"ID skrip {entry['id']} berbenturan dengan skrip lokal.")
            entries.append(entry)
        return entries

    def _validate_entries(self, entries: Any) -> None:
        if not isinstance(entries, list) or len(entries) > 100:
            raise ValueError("Registry harus berupa array berisi maksimal 100 skrip.")
        ids: set[str] = set()
        for entry in entries:
            self.validate(entry)
            if entry["id"] in ids:
                raise ValueError("Registry memiliki ID duplikat.")
            ids.add(entry["id"])

    def get(self, script_id: str) -> dict[str, Any]:
        for entry in self.load():
            if entry["id"] == script_id:
                return entry
        raise ValueError("Skrip tidak ditemukan.")

    def validate(self, entry: Any) -> None:
        if not isinstance(entry, dict) or not re.fullmatch(
            r"[a-z0-9][a-z0-9-]{1,59}", str(entry.get("id", ""))
        ):
            raise ValueError("ID skrip tidak valid.")
        for key, limit in (
            ("name", 64),
            ("description", 240),
            ("category", 32),
            ("icon", 20),
        ):
            if not isinstance(entry.get(key), str) or not 1 <= len(entry[key]) <= limit:
                raise ValueError(f"{key} skrip tidak valid.")
        modes = entry.get("modes")
        if (
            not isinstance(modes, list)
            or not modes
            or len(modes) > 12
            or any(
                not isinstance(m, dict)
                or not re.fullmatch(r"[a-z0-9-]{1,40}", str(m.get("id", "")))
                or not isinstance(m.get("label"), str)
                or not 1 <= len(m["label"]) <= 60
                for m in modes
            )
        ):
            raise ValueError("Mode skrip tidak valid.")
        self.resolve(entry)

    def resolve(self, entry: dict[str, Any]) -> Path:
        value = entry.get("path")
        if not isinstance(value, str):
            raise ValueError("Path skrip tidak valid.")
        relative = Path(value)
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or relative.suffix.lower() != ".py"
        ):
            raise ValueError("Path skrip harus relatif dan berakhiran .py.")
        root = (
            self.custom_root
            if entry.get("custom") is True
            else self.resources / "scripts"
        )
        candidate = (root / relative).resolve()
        if not candidate.is_relative_to(root.resolve()) or not candidate.is_file():
            raise ValueError(f"File skrip tidak ditemukan di folder scripts: {value}")
        return candidate

    def add(self, value: Any, source: Path) -> dict[str, Any]:
        if not isinstance(value, dict):
            raise ValueError("Metadata skrip tidak valid.")
        if (
            source.suffix.lower() != ".py"
            or not source.is_file()
            or source.stat().st_size > 2_000_000
        ):
            raise ValueError("Pilih file Python .py dengan ukuran maksimal 2 MB.")
        entries = self._stored_entries()
        if len(entries) + len(self.local_scripts) >= 100:
            raise ValueError("Maksimal 100 skrip.")
        script_id = f"custom-{uuid.uuid4().hex[:12]}"
        target = self.custom_root / f"{script_id}.py"
        entry = {
            "id": script_id,
            "name": value.get("name", ""),
            "description": value.get("description") or "Skrip Python lokal.",
            "category": value.get("category") or "Custom",
            "icon": "code",
            "path": target.name,
            "custom": True,
            "demo": False,
            "modes": [{"id": "default", "label": "Default"}],
        }
        shutil.copyfile(source, target)
        try:
            self.validate(entry)
            write_json(self.path, [*entries, entry])
        except Exception:
            target.unlink(missing_ok=True)
            raise
        return entry
