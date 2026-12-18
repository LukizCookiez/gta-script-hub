from __future__ import annotations

import time

from launcher.version import APP_VERSION


def smoke_test(controller) -> dict:
    profile = controller.invoke(
        "add_profile",
        {"username": f"Smoke-{time.time_ns()}", "server": "Local build test"},
    )
    if not profile["ok"]:
        return profile
    source = controller.root / "smoke_worker.py"
    source.write_text(
        "print('[OK] Smoke worker berjalan.', flush=True)\n", encoding="utf-8"
    )
    entry = controller.registry.add({"name": "Smoke Worker"}, source)
    result = controller.invoke("start", {"script_id": entry["id"]})
    deadline = time.monotonic() + 30
    snapshot = {}
    while result["ok"] and time.monotonic() < deadline:
        snapshot = controller.manager.snapshot()
        state = snapshot["states"].get(entry["id"], {})
        if state.get("status") in {"stopped", "error"}:
            break
        time.sleep(0.1)
    state = snapshot.get("states", {}).get(entry["id"], {})
    resources = {
        name: (controller.resources / name).is_file()
        for name in (
            "web/index.html",
            "web/styles.css",
            "web/app.js",
            "data/config.json",
            "data/scripts.json",
            "scripts/auto_fish.py",
            "scripts/standalone_template.py",
            "data/autofish-config.json",
            "assets/autofish/bait_cacing.png",
        )
    }
    fishing_start = controller.invoke(
        "start", {"script_id": "auto-fishing", "mode": "selftest"}
    )
    fishing_deadline = time.monotonic() + 35
    while fishing_start["ok"] and time.monotonic() < fishing_deadline:
        fishing_state = controller.manager.snapshot()["states"].get("auto-fishing", {})
        if fishing_state.get("status") in ("stopped", "error"):
            break
        time.sleep(0.1)
    final_snapshot = controller.manager.snapshot()
    fishing_state = final_snapshot["states"].get("auto-fishing", {})
    fishing_logs = [
        row for row in final_snapshot["logs"] if row["script_id"] == "auto-fishing"
    ]
    fishing_ok = (
        fishing_state.get("status") == "stopped"
        and fishing_state.get("exit_code") == 0
        and sum("Template " in row["message"] for row in fishing_logs) == 8
    )
    return {
        "version": APP_VERSION,
        "ok": state.get("status") == "stopped"
        and state.get("exit_code") == 0
        and len(snapshot.get("logs", [])) >= 2
        and all(resources.values())
        and fishing_ok,
        "worker_id": entry["id"],
        "autofish_ok": fishing_ok,
        "autofish_state": fishing_state,
        "autofish_logs": fishing_logs,
        "frozen": bool(__import__("sys").frozen)
        if hasattr(__import__("sys"), "frozen")
        else False,
        "resources": resources,
        "state": state,
        "logs": snapshot.get("logs", []),
        "data_dir": str(controller.root),
    }
