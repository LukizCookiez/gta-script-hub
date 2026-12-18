from copy import deepcopy

from test_core import signed_in, wait_for, state_of


def test_real_fishing_worker_waits_for_game_stops_and_restarts(controller):
    signed_in(controller)
    assert controller.invoke("start", {"script_id": "auto-fishing"})["ok"]
    wait_for(
        lambda: any(
            "Menunggu jendela game aktif" in row["message"]
            for row in controller.manager.snapshot()["logs"]
        )
    )
    pid = state_of(controller, "auto-fishing")["pid"]
    assert controller.invoke("restart", {"script_id": "auto-fishing"})["ok"]
    wait_for(lambda: state_of(controller, "auto-fishing").get("pid") not in (None, pid))
    assert controller.invoke("stop", {"script_id": "auto-fishing"})["ok"]
    wait_for(lambda: state_of(controller, "auto-fishing").get("status") == "stopped")
    assert state_of(controller, "auto-fishing")["exit_code"] == 0
    assert any(
        "Cleanup selesai" in row["message"]
        for row in controller.manager.snapshot()["logs"]
    )


def test_selftest_loads_all_assets_from_worker(controller):
    signed_in(controller)
    assert controller.invoke(
        "start", {"script_id": "auto-fishing", "mode": "selftest"}
    )["ok"]
    wait_for(
        lambda: (
            state_of(controller, "auto-fishing").get("status") in ("stopped", "error")
        ),
        timeout=20,
    )
    assert state_of(controller, "auto-fishing")["exit_code"] == 0, (
        controller.manager.snapshot()["logs"]
    )
    assert (
        sum(
            "Template " in row["message"]
            for row in controller.manager.snapshot()["logs"]
        )
        == 8
    )


def test_missing_user_template_triggers_bounded_fishing_retry(controller):
    data = signed_in(controller)
    cfg = deepcopy(data["config"])
    cfg.update(auto_restart=True, retry_limit=1, restart_delay_ms=100)
    assert controller.invoke("save_config", {"config": cfg})["ok"]
    (controller.root / "assets/autofish/inv_title.png").unlink()
    assert controller.invoke("start", {"script_id": "auto-fishing", "mode": "full"})[
        "ok"
    ]
    wait_for(
        lambda: state_of(controller, "auto-fishing").get("status") == "error",
        timeout=20,
    )
    assert state_of(controller, "auto-fishing")["retries"] == 1
    assert state_of(controller, "auto-fishing")["exit_code"] == 1
    assert any(
        "template hilang" in row["message"]
        for row in controller.manager.snapshot()["logs"]
    )
