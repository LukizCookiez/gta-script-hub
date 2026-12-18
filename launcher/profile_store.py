from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Any

from .config_store import ConfigStore
from .storage import read_json, write_json


class ProfileStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.path = root / "profiles.json"
        if not self.path.exists():
            write_json(self.path, {"current_profile_id": None, "profiles": []})

    def load(self) -> dict[str, Any]:
        payload = read_json(self.path)
        if not isinstance(payload, dict) or not isinstance(
            payload.get("profiles"), list
        ):
            raise ValueError("profiles.json tidak valid.")
        for profile in payload["profiles"]:
            if not isinstance(profile, dict) or not re.fullmatch(
                r"[a-f0-9]{32}", str(profile.get("id", ""))
            ):
                raise ValueError("ID profil pada profiles.json tidak valid.")
        current = payload.get("current_profile_id")
        if current is not None and current not in {
            profile["id"] for profile in payload["profiles"]
        }:
            raise ValueError("Profil aktif tidak ditemukan.")
        return payload

    def config_store(self, profile_id: str) -> ConfigStore:
        if profile_id not in {profile["id"] for profile in self.load()["profiles"]}:
            raise ValueError("Profil tidak ditemukan.")
        return ConfigStore(self.root / "profiles" / profile_id / "config.json")

    def switch(self, profile_id: str | None) -> dict[str, Any]:
        payload = self.load()
        if profile_id is not None and profile_id not in {
            item["id"] for item in payload["profiles"]
        }:
            raise ValueError("Profil tidak ditemukan.")
        payload["current_profile_id"] = profile_id
        write_json(self.path, payload)
        return payload

    def add(self, username: Any, server: Any) -> dict[str, Any]:
        if not isinstance(username, str) or not 2 <= len(username.strip()) <= 48:
            raise ValueError("Username harus 2 sampai 48 karakter.")
        if not isinstance(server, str) or not 2 <= len(server.strip()) <= 64:
            raise ValueError("Nama server harus 2 sampai 64 karakter.")
        payload = self.load()
        if len(payload["profiles"]) >= 30:
            raise ValueError("Maksimal 30 profil lokal.")
        if any(
            p["username"].casefold() == username.strip().casefold()
            for p in payload["profiles"]
        ):
            raise ValueError("Username profil sudah digunakan.")
        profile = {
            "id": uuid.uuid4().hex,
            "username": username.strip(),
            "role": "Local",
            "server": server.strip(),
        }
        ConfigStore(self.root / "profiles" / profile["id"] / "config.json").load()
        payload["profiles"].append(profile)
        payload["current_profile_id"] = profile["id"]
        write_json(self.path, payload)
        return payload
