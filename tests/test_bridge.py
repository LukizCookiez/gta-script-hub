def test_desktop_bridge_exposes_only_allowlisted_invoke(controller):
    from app import DesktopBridge

    bridge = DesktopBridge(controller)
    public = [name for name in dir(bridge) if not name.startswith("_")]
    assert public == ["invoke"]
    assert bridge.invoke("bootstrap")["ok"]
    assert not bridge.invoke("manager.start")["ok"]
