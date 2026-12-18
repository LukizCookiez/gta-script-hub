from __future__ import annotations

import threading
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

from app import preview_server


ARTIFACTS = Path(__file__).resolve().parent.parent / "artifacts" / "ui"


@pytest.fixture
def update_ui(controller):
    server = preview_server(controller, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    model = {
        "update": {
            "status": "available", "current_version": "1.0.0", "version": "1.2.0",
            "notes": "Perbaikan worker\n" + "Catatan rilis. " * 80,
            "published_at": "2026-12-18T12:00:00Z", "downloaded_bytes": 0,
            "total_bytes": 10485760, "error": "", "connected": True,
            "dismissed": False, "install_enabled": True,
        },
        "calls": [], "connect_fails": False, "install_fails": False,
    }

    def handle(route):
        request = route.request.post_data_json
        operation = request["operation"]
        if operation in {
            "check_update", "download_update", "install_update", "dismiss_update",
            "connect_updates", "disconnect_updates",
        }:
            model["calls"].append(request)
            if operation == "connect_updates" and model["connect_fails"]:
                route.fulfill(json={"ok": False, "error": "Rejected test PAT"})
                return
            if operation == "install_update" and model["install_fails"]:
                route.fulfill(json={"ok": False, "error": "Installer tidak dapat dimulai."})
                return
            if operation == "dismiss_update":
                model["update"]["dismissed"] = True
            elif operation == "download_update":
                model["update"]["status"] = "downloading"
            elif operation == "connect_updates":
                model["update"].update(connected=True, status="idle")
            elif operation == "disconnect_updates":
                model["update"].update(connected=False, status="disconnected")
            route.fulfill(json={"ok": True, "data": model["update"]})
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
    # Exercise the desktop UI gates while every backend update command stays mocked.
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


def test_persistent_card_plain_notes_progress_focus_and_responsive(update_ui):
    page, model = update_ui
    notes = '<img src=x onerror="window.updateXss=true">\n' + "Release notes. " * 100
    model["update"]["notes"] = notes
    expect(page.locator("#update-notes")).to_contain_text("<img")
    expect(page.locator("#update-card img")).to_have_count(0)
    assert len(page.locator("#update-notes").inner_text()) <= 241
    desktop_bridge(page)
    page.locator("#update-details").click()
    expect(page.locator(".release-notes")).to_have_text(notes)
    expect(page.locator(".release-notes a, .release-notes img")).to_have_count(0)
    page.keyboard.press("Escape")
    expect(page.locator("#update-details")).to_be_focused()
    page.locator("#update-action").click()
    expect(page.locator("#update-progress-wrap")).to_be_visible()
    page.locator("#update-details").focus()
    page.evaluate("window.savedUpdateDetails = document.querySelector('#update-details')")
    model["update"]["downloaded_bytes"] = 5242880
    expect(page.locator("#update-progress-text")).to_contain_text("50%")
    expect(page.locator("#update-details")).to_be_focused()
    assert page.evaluate("window.savedUpdateDetails === document.querySelector('#update-details')")
    page.get_by_role("link", name="Settings / Build", exact=True).click()
    expect(page.locator("#updates-status")).to_contain_text("Mengunduh")
    model["update"].update(status="ready", downloaded_bytes=10485760)
    expect(page.locator("#updates-status")).to_contain_text("siap dipasang")
    expect(page.locator("#update-card")).to_be_visible()
    for width, height in ((1380, 960), (1024, 768), (390, 844)):
        page.set_viewport_size({"width": width, "height": height})
        assert page.locator("#update-card").evaluate("""el => {
          const r = el.getBoundingClientRect();
          return r.left >= 0 && r.right <= innerWidth && r.bottom <= innerHeight;
        }""")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        ARTIFACTS.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(ARTIFACTS / f"update-card-{width}.png"))
    assert page.evaluate("window.updateXss") is None


@pytest.mark.parametrize("mobile", [False, True])
def test_later_hides_card_but_settings_can_show_release_details(update_ui, mobile):
    page, model = update_ui
    if mobile:
        page.set_viewport_size({"width": 390, "height": 844})
    page.locator("#update-later").click()
    expect(page.locator("#update-card")).to_be_hidden()
    if mobile:
        expect(page.locator("#mobile-menu")).to_be_focused()
        page.locator("#mobile-menu").click()
    else:
        expect(page.locator('nav [data-page="settings"]')).to_be_focused()
    page.get_by_role("link", name="Settings / Build", exact=True).click()
    expect(page.locator("#updates-status")).to_contain_text("1.2.0")
    page.locator("#updates-show").click()
    expect(page.locator("#modal-title")).to_have_text("Rilis 1.2.0")
    assert [call["operation"] for call in model["calls"]] == ["dismiss_update"]
    page.keyboard.press("Escape")
    expect(page.locator("#modal")).not_to_be_visible()
    desktop_bridge(page)
    page.locator("#updates-action").click()
    expect(page.locator("#updates-status")).to_contain_text("Mengunduh")
    assert model["calls"][-1]["operation"] == "download_update"


def test_preview_blocks_credentials_and_installation(update_ui):
    page, model = update_ui
    page.evaluate("""() => {
      state.data.build.version = '2.3.4';
      updateShell();
    }""")
    expect(page.locator("#app-version")).to_have_text("v2.3.4")
    model["update"].update(status="ready", connected=False)
    page.get_by_role("link", name="Settings / Build", exact=True).click()
    expect(page.locator("#updates-connect-form")).to_be_hidden()
    expect(page.locator("#updates-preview")).to_be_visible()
    expect(page.locator("#update-action")).to_be_disabled()
    page.evaluate("confirmUpdateInstall()")
    expect(page.locator("#modal")).not_to_be_visible()
    assert model["calls"] == []


def test_token_cleared_on_submit_success_failure_and_not_persisted(update_ui):
    page, model = update_ui
    model["update"].update(connected=False, status="disconnected")
    desktop_bridge(page)
    page.get_by_role("link", name="Settings / Build", exact=True).click()
    expect(page.locator("#updates-connect-form")).to_be_visible()
    expect(page.locator("#updates-token")).to_have_attribute("type", "password")
    expect(page.locator("#updates-token-help")).to_contain_text("Contents: Read-only")
    expect(page.locator("#updates-token-help")).to_contain_text("LukizCookiez/gta-script-hub")
    model["connect_fails"] = True
    sentinel = "github_pat_frontend_test_only"
    page.locator("#updates-token").fill(sentinel)
    model["update"]["error"] = "Periksa izin repository."
    expect(page.locator("#updates-error")).to_have_text("Periksa izin repository.")
    expect(page.locator("#updates-token")).to_be_focused()
    expect(page.locator("#updates-token")).to_have_value(sentinel)
    page.locator("#updates-connect-form button").click()
    expect(page.locator("#updates-token")).to_have_value("")
    expect(page.locator("#updates-connect-error")).to_contain_text("masukkan ulang")
    assert model["calls"][-1]["payload"] == {"token": sentinel}
    assert sentinel not in page.content()
    assert sentinel not in page.evaluate("JSON.stringify(localStorage) + JSON.stringify(sessionStorage)")
    model["connect_fails"] = False
    page.locator("#updates-token").fill(sentinel)
    page.locator("#updates-connect-form button").click()
    expect(page.locator("#updates-connect-form")).to_be_hidden()
    expect(page.locator("#updates-token")).to_have_value("")
    expect(page.locator("#updates-status")).to_contain_text("Akses GitHub diverifikasi saat pemeriksaan")
    page.locator("#updates-disconnect").click()
    expect(page.locator("#updates-connect-form")).to_be_visible()
    expect(page.locator("#updates-token")).to_have_value("")


def test_update_status_transitions_and_install_availability(update_ui):
    page, model = update_ui
    desktop_bridge(page)
    page.get_by_role("link", name="Settings / Build", exact=True).click()
    for status, text in (
        ("disconnected", "belum terhubung"),
        ("idle", "Siap memeriksa"),
        ("checking", "Memeriksa rilis"),
        ("current", "versi terbaru"),
        ("available", "Versi baru tersedia"),
        ("downloading", "Mengunduh update"),
        ("error", "Pembaruan gagal"),
        ("ready", "siap dipasang"),
    ):
        model["update"].update(status=status, connected=status != "disconnected")
        expect(page.locator("#updates-status")).to_contain_text(text)
        if status in {"checking", "downloading"}:
            expect(page.locator("#updates-check")).to_be_disabled()
    model["update"]["install_enabled"] = False
    expect(page.locator("#update-action")).to_be_disabled()
    model["update"].update(status="error", error="Unduhan belum lengkap.")
    expect(page.locator("#update-card-error")).to_have_text("Unduhan belum lengkap.")
    page.locator("#update-action").click()
    assert model["calls"][-1]["operation"] == "check_update"


def test_install_failure_remains_accessible_inside_confirmation(update_ui):
    page, model = update_ui
    model["update"].update(status="ready", connected=True)
    model["install_fails"] = True
    desktop_bridge(page)
    expect(page.locator("#update-action")).to_have_text("Pasang & tutup aplikasi")
    expect(page.locator("#update-action")).to_be_enabled()
    page.locator("#update-action").click()
    page.locator("#update-confirm-install").click()
    expect(page.locator("#modal")).to_be_visible()
    expect(page.locator("#modal-error")).to_have_text("Installer tidak dapat dimulai.")
    expect(page.locator("#modal-error")).to_have_attribute("role", "alert")
    expect(page.locator("#update-confirm-install")).to_be_enabled()
    assert model["calls"][-1]["operation"] == "install_update"
    page.get_by_role("button", name="Batal", exact=True).click()
    expect(page.locator("#modal")).not_to_be_visible()


def test_install_requires_confirmation_and_preserves_invalid_dirty_config(update_ui):
    page, model = update_ui
    model["update"].update(status="ready", connected=True)
    page.evaluate("""async () => replaceBootstrap(await api('add_profile', {
      username: 'Update Tester', server: 'Test server'
    }))""")
    desktop_bridge(page)
    page.locator("#update-action").click()
    expect(page.locator("#modal")).to_contain_text("menghentikan semua skrip")
    expect(page.locator("#modal")).to_contain_text("menutup aplikasi")
    expect(page.locator("#modal")).to_contain_text("terbuka kembali secara otomatis")
    page.get_by_role("button", name="Batal", exact=True).click()
    expect(page.locator("#modal")).not_to_be_visible()
    assert model["calls"] == []
    page.get_by_role("link", name="Config Editor", exact=True).click()
    page.locator("#json-editor").fill("{unsaved invalid config")
    page.locator("#update-action").click()
    expect(page.locator("#modal-title")).to_have_text("Simpan config sebelum memasang")
    expect(page.locator("#update-confirm-install")).to_have_count(0)
    page.get_by_role("button", name="Batal", exact=True).click()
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
    expect(page.locator("#modal")).not_to_be_visible()
    assert [call["operation"] for call in model["calls"]] == ["install_update"]
