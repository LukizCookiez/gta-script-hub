"""Uji autofish.config: load/save, nilai rusak, dan sanitasi input."""

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from autofish.config import DEFAULT_CONFIG, load_config, normalize_config, save_config  # noqa: E402


def main():
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)

        # 1) file belum ada -> dibuat dari default
        p_new = d / "baru" / "config.json"
        warns = []
        cfg = load_config(p_new, log=warns.append)
        assert p_new.is_file()
        assert set(cfg) == set(DEFAULT_CONFIG)
        assert cfg == DEFAULT_CONFIG
        assert any("ditulis" in w for w in warns)

        # 2) nilai rusak/berbahaya disanitasi, kunci asing dibuang
        p_bad = d / "bad.json"
        raw = {
            "key_hold_ms": 99999,
            "chat_t_delay_ms": "abc",
            "open_attempts": 0,
            "match_threshold": 1.5,
            "inventory_command": "/rm -rf; ",
            "target_processes": ["C:\\Games\\GTA_SA.EXE", 123, "..\\x.exe"],
            "hotkey_toggle": "<script>",
            "hotkey_quit": "f9",
            "bait_label": "Udang",
            "key_pool": ["Y", "Z", "y"],
            "bait_cell": [0.5, 0.3],
            "use_button": [2, 3],
            "beep_on_stop": "false",
            "kunci_asing": {"x": 1},
        }
        p_bad.write_text(json.dumps(raw), encoding="utf-8")
        warns = []
        cfg = load_config(p_bad, log=warns.append)
        assert "kunci_asing" not in cfg
        assert cfg["key_hold_ms"] == 500
        assert cfg["chat_t_delay_ms"] == DEFAULT_CONFIG["chat_t_delay_ms"]
        assert cfg["open_attempts"] == 1
        assert cfg["match_threshold"] == 0.99
        assert cfg["inventory_command"] == "i"
        assert cfg["target_processes"] == ["gta_sa.exe", "x.exe"]
        assert cfg["hotkey_toggle"] == "F8"
        assert cfg["hotkey_quit"] == "F9"
        assert cfg["bait_label"] == "Cacing"
        assert cfg["key_pool"] == ["Y"]
        assert cfg["bait_cell"] == [0.5, 0.3]
        assert cfg["use_button"] is None
        assert cfg["beep_on_stop"] is False
        assert any("inventory_command" in w for w in warns)
        assert any("hotkey_toggle" in w for w in warns)
        assert any("Udang" in w for w in warns)

        # 3) perintah chat multi-huruf yang sah dipertahankan
        cfg2 = normalize_config({"inventory_command": " inv_2 "})
        assert cfg2["inventory_command"] == "inv_2"
        assert (
            normalize_config({"inventory_command": "x" * 40})["inventory_command"]
            == "i"
        )
        assert normalize_config({"cast_enabled": "tidak"})["cast_enabled"] is False
        assert normalize_config({"bait_cell": [-0.1, 0.5]})["bait_cell"] is None

        # 4) JSON rusak -> default, file pengguna tidak ditimpa
        p_broken = d / "broken.json"
        p_broken.write_text("{bukan json", encoding="utf-8")
        warns = []
        cfg = load_config(p_broken, log=warns.append)
        assert cfg == DEFAULT_CONFIG
        assert p_broken.read_text(encoding="utf-8") == "{bukan json"
        assert any("tidak valid" in w for w in warns)

        # 5) save_config menulis atomik dan bisa dibaca ulang
        p_save = d / "out" / "config.json"
        c = dict(cfg, inventory_command="inv", open_attempts=5)
        save_config(c, p_save)
        assert (
            json.loads(p_save.read_text(encoding="utf-8"))["inventory_command"] == "inv"
        )
        assert load_config(p_save)["open_attempts"] == 5
        assert not list((d / "out").glob("*.tmp"))
    print("test_config OK")


if __name__ == "__main__":
    main()
