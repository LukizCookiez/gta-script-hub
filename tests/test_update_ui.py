from __future__ import annotations

import threading
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

from app import preview_server
from launcher.version import APP_VERSION


ARTIFACTS = Path(__file__).resolve().parent.parent / "artifacts" / "ui"


def make_update(**overrides):
    update = {
        "status": "available",
        "current_version": "1.0.0",
        "version": "1.2.0",
        "notes": "Release notes. " * 80,
        "changelog": [f"Change {index}" for index in range(1, 9)],
        "release_notes": [f"Change {index}" for index in range(1, 9)],
        "required": False,
        "published_at": "2026-12-18T12:00:00Z",
        "downloaded_bytes": 0,
        "total_bytes": 10485760,
        "error": "",
        "connected": False,
        "dismissed": False,
        "skipped": False,
        "install_enabled": True,
        "last_check_at": "2026-12-18T12:00:00Z",
        "auto_check": True,
        "mock": False,
    }
    update.update(overrides)
    return update


@pytest.fixture
def update_ui(controller):
    server = preview_server(controller, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    model = {
        "update": make_update(),
        "calls": [],
        "install_fails": False,
    }

    def handle(route):
        request = route.request.post_data_json
        operation = request["operation"]
        if operation in {
            "check_update", "download_update", "install_update", "dismiss_update",
            "skip_update", "set_update_auto_check",
        }:
            model["calls"].append(request)
            if operation == "install_update" and model["install_fails"]:
                route.fulfill(json={"ok": False, "error": "Installer could not start."})
                return
            if operation == "dismiss_update":
                model["update"]["dismissed"] = True
                route.fulfill(json={"ok": True, "data": model["update"]})
            elif operation == "skip_update":
                model["update"].update(skipped=True, dismissed=True)
                route.fulfill(json={"ok": True, "data": model["update"]})
            elif operation == "set_update_auto_check":
                model["update"]["auto_check"] = request["payload"]["auto_check"]
                route.fulfill(json={"ok": True, "data": model["update"]})
            elif operation == "check_update":
                model["update"]["status"] = "checking"
                route.fulfill(json={"ok": True, "data": model["update"]})
            elif operation == "download_update":
                model["update"]["status"] = "downloading"
                route.fulfill(json={"ok": True, "data": model["update"]})
            elif operation == "install_update":
                model["update"]["status"] = "installing"
                route.fulfill(json={"ok": True, "data": True})
            return
        response = route.fetch()
        data = response.json()
        if operation in {"bootstrap", "poll", "add_profile"} and data["ok"]:
            data["data"]["update"] = model["update"]
        route.fulfill(response=response, json=data)

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(
                viewport={"width": 1380, "height": 960}, reduced_motion="reduce"
            )
            model["errors"] = []
            page.on("pageerror", lambda error: model["errors"].append(str(error)))
            page.route("**/api", handle)
            page.goto(f"http://127.0.0.1:{server.server_port}")
            expect(page.locator("h1")).to_have_text("Dashboard")
            yield page, model
            assert model["errors"] == []
            page.unroute_all(behavior="ignoreErrors")
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def desktop_bridge(page):
    # Exercise desktop-only install gates while every backend command stays mocked.
    page.evaluate("""() => {
      state.data.build.frozen = true;
      window.pywebview = {api: {invoke: async (operation, payload) => {
        const response = await fetch('/api', {method: 'POST', headers: {
          'Content-Type': 'application/json',
          'X-Hub-Token': document.querySelector('meta[name="hub-token"]').content
        }, body: JSON.stringify({operation, payload})});
        return response.json();
      }}};
      renderPage();
    }""")


def test_card_content_changelog_limit_icon_and_xss_safety(update_ui):
    page, model = update_ui
    notes = '<img src=x onerror="window.updateXss=true">\n' + "Release notes. " * 80
    model["update"].update(
        notes=notes,
        changelog=['<img src=x onerror="window.updateXss=true">'] + [f"Change {i}" for i in range(2, 10)],
    )
    expect(page.locator("#update-card")).to_be_visible()
    expect(page.locator("#update-title")).to_have_text("GTA Script Hub 1.2.0 is available")
    expect(page.locator("#update-version")).to_have_text("Current version 1.0.0")
    expect(page.locator("#update-required")).to_be_hidden()
    expect(page.locator("#update-skip")).to_be_visible()
    expect(page.locator("#update-preserve")).to_have_text(
        "Your config, profiles, and logs are kept."
    )
    expect(page.locator("#update-action")).to_have_text("Update")
    expect(page.locator("#update-later")).to_have_text("Later")
    expect(page.locator("#update-skip")).to_have_text("Skip this version")
    icon = page.locator("#update-card img")
    expect(icon).to_have_count(1)
    assert icon.get_attribute("src").endswith("command-hub.svg")
    items = page.locator("#update-changelog li")
    expect(items).to_have_count(6)
    expect(items.first).to_contain_text("<img src=x")
    expect(page.locator("#update-more")).to_have_text("... and 3 more")
    expect(page.locator("#update-changelog img")).to_have_count(0)
    desktop_bridge(page)
    page.locator("#update-details").click()
    expect(page.locator("#modal-title")).to_have_text("Release 1.2.0")
    expect(page.locator(".release-notes")).to_contain_text("<img src=x")
    expect(page.locator(".release-notes a, .release-notes img")).to_have_count(0)
    page.keyboard.press("Escape")
    expect(page.locator("#update-details")).to_be_focused()
    assert page.evaluate("window.updateXss") is None


def test_required_update_badge_hides_skip_and_later_still_hides(update_ui):
    page, model = update_ui
    model["update"]["required"] = True
    expect(page.locator("#update-card")).to_be_visible()
    expect(page.locator("#update-required")).to_be_visible()
    expect(page.locator("#update-required")).to_have_text("Required update")
    expect(page.locator("#update-skip")).to_be_hidden()
    page.locator("#update-later").click()
    expect(page.locator("#update-card")).to_be_hidden()
    expect(page.locator('nav [data-page="settings"]')).to_be_focused()
    assert [call["operation"] for call in model["calls"]] == ["dismiss_update"]


def test_close_and_skip_actions_and_focus_return(update_ui):
    page, model = update_ui
    expect(page.locator("#update-card")).to_be_visible()
    page.locator("#update-close").click()
    expect(page.locator("#update-card")).to_be_hidden()
    expect(page.locator('nav [data-page="settings"]')).to_be_focused()
    assert model["calls"][-1]["operation"] == "dismiss_update"
    model["update"].update(dismissed=False)
    page.evaluate("acceptUpdate({...state.update, dismissed: false})")
    expect(page.locator("#update-card")).to_be_visible()
    page.locator("#update-skip").click()
    expect(page.locator("#update-card")).to_be_hidden()
    assert model["calls"][-1]["operation"] == "skip_update"
    assert page.evaluate("state.update.skipped") is True


@pytest.mark.parametrize("mobile", [False, True])
def test_later_hides_card_but_settings_can_show_release_details(update_ui, mobile):
    page, model = update_ui
    if mobile:
        page.set_viewport_size({"width": 390, "height": 844})
    expect(page.locator("#update-card")).to_be_visible()
    page.locator("#update-later").click()
    expect(page.locator("#update-card")).to_be_hidden()
    if mobile:
        expect(page.locator("#mobile-menu")).to_be_focused()
        page.locator("#mobile-menu").click()
    else:
        expect(page.locator('nav [data-page="settings"]')).to_be_focused()
    page.get_by_role("link", name="Settings / Build", exact=True).click()
    expect(page.locator("#updates-status")).to_contain_text("Version 1.2.0")
    page.locator("#updates-show").click()
    expect(page.locator("#modal-title")).to_have_text("Release 1.2.0")
    assert [call["operation"] for call in model["calls"]] == ["dismiss_update"]
    page.keyboard.press("Escape")
    expect(page.locator("#modal")).not_to_be_visible()


def test_settings_check_auto_check_and_preview_gate(update_ui):
    page, model = update_ui
    page.get_by_role("link", name="Settings / Build", exact=True).click()
    expect(page.locator("#updates-heading")).to_have_text("App updates")
    expect(page.locator("#updates-installed")).to_contain_text(f"Installed version: {APP_VERSION}")
    expect(page.locator("#updates-connect-form, #updates-token")).to_have_count(0)
    expect(page.locator("#updates-auto-check")).to_be_checked()
    expect(page.locator("#updates-preview")).to_be_visible()
    expect(page.locator("#updates-preview")).to_contain_text("Preview mode cannot install")
    expect(page.locator("#updates-last-check")).to_contain_text("Last checked:")
    page.locator("#updates-check").click()
    assert model["calls"][-1]["operation"] == "check_update"
    model["update"].update(status="available")
    expect(page.locator("#updates-status")).to_contain_text("ready to download")
    page.locator("#updates-auto-check").uncheck()
    expect(page.locator("#updates-auto-check")).not_to_be_checked()
    assert model["calls"][-1] == {
        "operation": "set_update_auto_check", "payload": {"auto_check": False},
    }
    model["update"].update(status="ready", install_enabled=True)
    expect(page.locator("#updates-action")).to_be_disabled()
    page.evaluate("confirmUpdateInstall()")
    expect(page.locator("#modal")).not_to_be_visible()
    desktop_bridge(page)
    expect(page.locator("#updates-preview")).to_be_hidden()
    expect(page.locator("#update-action")).to_be_enabled()
    expect(page.locator("#updates-action")).to_be_enabled()


def test_download_progress_ready_install_and_installing_state(update_ui):
    page, model = update_ui
    desktop_bridge(page)
    expect(page.locator("#update-card")).to_be_visible()
    page.locator("#update-action").click()
    expect(page.locator("#update-progress-wrap")).to_be_visible()
    expect(page.locator("#update-action")).to_be_disabled()
    page.locator("#update-details").focus()
    page.evaluate("window.savedUpdateDetails = document.querySelector('#update-details')")
    model["update"]["downloaded_bytes"] = 5242880
    expect(page.locator("#update-progress-text")).to_contain_text("50%")
    expect(page.locator("#update-details")).to_be_focused()
    assert page.evaluate("window.savedUpdateDetails === document.querySelector('#update-details')")
    model["update"].update(status="ready", downloaded_bytes=10485760)
    expect(page.locator("#update-action")).to_have_text("Install update")
    expect(page.locator("#update-progress-wrap")).to_be_hidden()
    page.locator("#update-action").click()
    expect(page.locator("#modal-title")).to_have_text("Install update now?")
    page.locator("#update-confirm-install").click()
    expect(page.locator("#modal")).to_be_hidden()
    expect(page.locator("#update-action")).to_have_text("Installing...")
    expect(page.locator("#update-action")).to_be_disabled()
    expect(page.locator("#update-later")).to_be_disabled()
    expect(page.locator("#update-status")).to_contain_text("Installing")
    model["update"].update(status="current", version="1.2.0")
    expect(page.locator("#update-card")).to_be_hidden()


def test_install_failure_remains_accessible_inside_confirmation(update_ui):
    page, model = update_ui
    model["update"].update(status="ready")
    model["install_fails"] = True
    desktop_bridge(page)
    expect(page.locator("#update-action")).to_have_text("Install update")
    page.locator("#update-action").click()
    page.locator("#update-confirm-install").click()
    expect(page.locator("#modal")).to_be_visible()
    expect(page.locator("#modal-error")).to_have_text("Installer could not start.")
    expect(page.locator("#modal-error")).to_have_attribute("role", "alert")
    expect(page.locator("#update-confirm-install")).to_be_enabled()
    assert model["calls"][-1]["operation"] == "install_update"
    page.get_by_role("button", name="Cancel", exact=True).click()
    expect(page.locator("#modal")).not_to_be_visible()


def test_install_requires_confirmation_and_preserves_invalid_dirty_config(update_ui):
    page, model = update_ui
    model["update"].update(status="ready")
    page.evaluate("""async () => replaceBootstrap(await api('add_profile', {
      username: 'Update Tester', server: 'Test server'
    }))""")
    desktop_bridge(page)
    page.locator("#update-action").click()
    expect(page.locator("#modal")).to_contain_text("stops all running scripts")
    expect(page.locator("#modal")).to_contain_text("closes the app")
    expect(page.locator("#modal")).to_contain_text("opens again automatically")
    expect(page.locator("#modal")).to_contain_text("config, profiles, and logs are kept")
    page.get_by_role("button", name="Cancel", exact=True).click()
    expect(page.locator("#modal")).not_to_be_visible()
    assert model["calls"] == []
    page.get_by_role("link", name="Config Editor", exact=True).click()
    page.locator("#json-editor").fill("{unsaved invalid config")
    page.locator("#update-action").click()
    expect(page.locator("#modal-title")).to_have_text("Save config before installing")
    expect(page.locator("#update-confirm-install")).to_have_count(0)
    page.get_by_role("button", name="Cancel", exact=True).click()
    expect(page.locator("#modal")).not_to_be_visible()
    expect(page.locator("#json-editor")).to_have_value("{unsaved invalid config")
    assert page.evaluate("state.dirty") is True
    assert model["calls"] == []
    page.locator("#json-editor").fill(page.evaluate("JSON.stringify(state.data.config)"))
    page.locator("#view").evaluate("el => el.scrollTop = el.scrollHeight")
    page.get_by_role("button", name="Save Config", exact=True).click()
    expect(page.locator("#config-unsaved")).to_be_empty()
    page.locator("#update-action").click()
    page.locator("#update-confirm-install").click()
    expect(page.locator("#modal")).to_be_hidden()
    expect(page.locator("#update-action")).to_have_text("Installing...")
    assert [call["operation"] for call in model["calls"]] == ["install_update"]


def test_mock_mode_downloads_without_desktop_and_installs_in_preview(update_ui):
    page, model = update_ui
    model["update"].update(mock=True, status="available", required=True)
    expect(page.locator("#update-card")).to_be_visible()
    expect(page.locator("#update-required")).to_be_visible()
    expect(page.locator("#update-skip")).to_be_hidden()
    page.get_by_role("link", name="Settings / Build", exact=True).click()
    expect(page.locator("#updates-preview")).to_have_text(
        "Mock update mode is on. No files are downloaded or installed."
    )
    page.locator("#updates-check").click()
    model["update"].update(status="available")
    expect(page.locator("#updates-status")).to_contain_text("ready to download")
    page.locator("#update-action").click()
    expect(page.locator("#update-progress-wrap")).to_be_visible()
    model["update"].update(status="ready")
    expect(page.locator("#update-action")).to_have_text("Install update")
    page.locator("#update-action").click()
    page.locator("#update-confirm-install").click()
    expect(page.locator("#update-action")).to_have_text("Installing...")
    assert model["calls"][-1]["operation"] == "install_update"


def test_update_status_transitions_and_responsive_layout(update_ui):
    page, model = update_ui
    desktop_bridge(page)
    expect(page.locator("#update-card")).to_be_visible()
    page.get_by_role("link", name="Settings / Build", exact=True).click()
    for status, text in (
        ("disconnected", "Ready to check public releases"),
        ("idle", "Ready to check for updates"),
        ("checking", "Checking for the latest release"),
        ("current", "You are on the latest version"),
        ("available", "A new version is ready to download"),
        ("downloading", "Downloading the update"),
        ("error", "Update failed"),
        ("ready", "ready to install"),
    ):
        model["update"].update(status=status)
        expect(page.locator("#updates-status")).to_contain_text(text)
        if status in {"checking", "downloading"}:
            expect(page.locator("#updates-check")).to_be_disabled()
    model["update"]["install_enabled"] = False
    expect(page.locator("#update-action")).to_be_disabled()
    model["update"].update(status="error", error="Download was incomplete.")
    expect(page.locator("#update-card-error")).to_have_text("Download was incomplete.")
    expect(page.locator("#update-card-error")).to_have_attribute("role", "alert")
    page.locator("#update-action").click()
    expect(page.locator("#updates-status")).to_contain_text("Checking for the latest release")
    assert model["calls"][-1]["operation"] == "check_update"
    model["update"].update(status="ready", error="", install_enabled=True)
    expect(page.locator("#updates-status")).to_contain_text("ready to install")
    expect(page.locator("#update-action")).to_be_visible()
    for width, height in ((1380, 960), (1024, 768), (390, 844)):
        page.set_viewport_size({"width": width, "height": height})
        assert page.locator("#update-card").evaluate("""el => {
          const r = el.getBoundingClientRect();
          return r.left >= 0 && r.right <= innerWidth && r.bottom <= innerHeight;
        }""")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        for selector in ("#update-action", "#update-later", "#update-close", "#update-details"):
            box = page.locator(selector).bounding_box()
            assert box and box["height"] >= 36, (width, selector, box)
        ARTIFACTS.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(ARTIFACTS / f"update-card-{width}.png"))
