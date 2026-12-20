from launcher.process_manager import ACTIVE
from test_core import add_worker, signed_in, state_of, wait_for

LOOP_SOURCE = "import time\nwhile True:\n    time.sleep(0.05)\n"


def test_pause_and_resume_worker(controller, tmp_path):
    signed_in(controller)
    entry = add_worker(controller, tmp_path, "Pausable Worker", LOOP_SOURCE)
    script_id = entry["id"]
    assert controller.invoke("start", {"script_id": script_id})["ok"]
    wait_for(lambda: state_of(controller, script_id).get("status") == "running")
    assert "paused" in ACTIVE

    paused = controller.invoke("pause", {"script_id": script_id})
    assert paused["ok"], paused
    paused_state = state_of(controller, script_id)
    assert paused_state["status"] == "paused"
    assert paused_state["pid"]

    resumed = controller.invoke("resume", {"script_id": script_id})
    assert resumed["ok"], resumed
    assert state_of(controller, script_id)["status"] == "running"

    assert controller.invoke("pause", {"script_id": script_id})["ok"]
    assert not controller.invoke("pause", {"script_id": script_id})["ok"]
    # Stop harus membangunkan worker yang dijeda agar cleanup tetap berjalan.
    assert controller.invoke("stop", {"script_id": script_id})["ok"]
    wait_for(
        lambda: state_of(controller, script_id).get("status") in ("stopped", "error")
    )


def test_pause_and_resume_reject_idle_scripts(controller):
    signed_in(controller)
    for operation in ("pause", "resume"):
        result = controller.invoke(operation, {"script_id": "auto-fishing"})
        assert not result["ok"], result
