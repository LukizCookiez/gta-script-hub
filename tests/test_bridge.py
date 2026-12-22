def test_desktop_bridge_exposes_only_allowlisted_invoke(controller):
    from app import DesktopBridge

    bridge = DesktopBridge(controller)
    public = [name for name in dir(bridge) if not name.startswith("_")]
    assert public == ["invoke"]
    assert bridge.invoke("bootstrap")["ok"]
    assert not bridge.invoke("manager.start")["ok"]


def test_desktop_js_diagnostics_only_log_safe_fields(controller):
    from app import DesktopBridge

    bridge = DesktopBridge(controller)
    payload = {"kind": "error", "name": "TypeError", "line": 51, "column": 12,
               "message": "sensitive-test-value"}
    assert not bridge.invoke("ui_diagnostic", payload)["ok"]  # preview
    controller.window = object()
    assert bridge.invoke("ui_diagnostic", payload)["ok"]
    assert bridge.invoke("ui_diagnostic", payload)["ok"]
    assert bridge.invoke("ui_diagnostic", {"kind": "unhandledrejection"})["ok"]
    for key in ("kind", "line", "column"):
        assert not bridge.invoke("ui_diagnostic", {**payload, key: payload["message"]})["ok"]
    log = (controller.root / "launcher.log").read_text(encoding="utf-8")
    assert log.count("JS error TypeError 51:12") == 1
    assert "JS unhandledrejection" in log
    assert payload["message"] not in log
