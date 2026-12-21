from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

from app import preview_server


ARTIFACTS = Path(__file__).resolve().parent.parent / "artifacts" / "ui"


@pytest.fixture
def ui(controller):
    server = preview_server(controller, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(
            viewport={"width": 1380, "height": 960}, reduced_motion="reduce"
        )
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on(
            "console",
            lambda message: (
                errors.append(message.text) if message.type == "error" else None
            ),
        )
        page.goto(f"http://127.0.0.1:{server.server_port}")
        expect(page.locator("h1")).to_have_text("Dashboard")
        yield page, errors
        browser.close()
    server.shutdown()
    server.server_close()
    thread.join(timeout=3)


def add_profile(page, username):
    page.locator("#switch-account").click()
    page.locator("#username").fill(username)
    page.locator("#account-server").fill("Local test")
    page.get_by_role("button", name="Buat & masuk").click()
    expect(page.locator("#modal")).not_to_be_visible()
    expect(page.locator("#profile-name")).to_have_text(username)
    result = page.evaluate("""async () => {
        const data=await api('bootstrap');
        data.config.autofish.target_processes=['hub-verification-no-game.exe'];
        data.config.autofish.beep_on_stop=false;
        const saved=await api('save_config',{config:data.config});
        replaceBootstrap(await api('bootstrap'));
        return saved;
    }""")
    assert result["autofish"]["target_processes"] == ["hub-verification-no-game.exe"]


def nav(page, name):
    page.get_by_role("link", name=name, exact=True).click()
    expect(page.locator("h1")).to_have_text(name)


def test_dashboard_theme_lock_and_console_separation(ui, controller):
    page, errors = ui
    expect(page.locator("#console-panel")).to_have_count(0)
    expect(page.locator("#lock-count")).to_have_text("0")
    expect(page.locator("#lock-pill")).to_have_attribute("data-state", "free")
    tokens = page.evaluate(
        """() => {
            const style = getComputedStyle(document.documentElement);
            return {
                accent: style.getPropertyValue('--accent').trim(),
                accentDark: style.getPropertyValue('--accent-dark').trim(),
                bg: style.getPropertyValue('--bg').trim(),
                sidebar: style.getPropertyValue('--sidebar').trim(),
            };
        }"""
    )
    assert tokens == {
        "accent": "#10b981",
        "accentDark": "#064e3b",
        "bg": "#0b0d12",
        "sidebar": "#0f1219",
    }
    run_style = page.evaluate(
        """() => {
            const node = document.querySelector('.run-button');
            const style = getComputedStyle(node);
            return {background: style.backgroundColor, color: style.color};
        }"""
    )
    assert run_style == {"background": "rgb(6, 59, 47)", "color": "rgb(110, 231, 183)"}
    add_profile(page, "Theme Operator")
    page.locator('[data-script="auto-fishing"][data-action="start"]').click()
    expect(page.locator("#lock-count")).to_have_text("1")
    expect(page.locator("#lock-pill")).to_have_attribute("data-state", "locked")
    page.locator("[data-stop-all]").click()
    expect(page.locator("#lock-count")).to_have_text("0")
    expect(page.locator("#lock-pill")).to_have_attribute("data-state", "free")
    nav(page, "Live Console")
    expect(page.locator("#console-panel")).to_be_visible()
    assert errors == []


def test_runner_mode_switch_config_reload_and_preservation(ui, controller):
    page, errors = ui
    add_profile(page, "Runner Operator")
    profile_id = controller.profiles.load()["current_profile_id"]
    store = controller.profiles.config_store(profile_id)
    config = store.load()
    config["chat_t_delay_ms"] = 444
    store.save(config)
    page.locator('[data-card="auto-fishing"] .runner-link').click()
    expect(page.locator("#page-label")).to_contain_text("Runner")
    page.locator("#runner-reload").click()
    expect(page.locator("#toasts")).to_contain_text("dimuat ulang")
    nav(page, "Config Editor")
    expect(page.locator('[name="chat_t_delay_ms"]')).to_have_value("444")
    page.locator('[name="chat_t_delay_ms"]').fill("555")
    page.get_by_role("button", name="Save Config").click()
    expect(page.locator("#config-unsaved")).to_be_empty()
    assert store.load()["chat_t_delay_ms"] == 555
    assert (controller.root / "profiles" / profile_id / "config.json").exists()
    assert any(
        profile["id"] == profile_id for profile in controller.profiles.load()["profiles"]
    )
    page.goto(page.url.split("#")[0] + "#runner/auto-fishing")
    expect(page.locator("h1")).to_have_text("Auto Fishing")
    captured = []

    def handle(route):
        try:
            body = route.request.post_data_json or {}
        except Exception:
            body = {}
        if body.get("operation") == "start":
            captured.append(body.get("payload", {}))
        route.continue_()

    page.route("**/api", handle)
    page.locator("#runner-mode").select_option("bait")
    page.locator('[data-runner-action="start"]').click()
    expect(page.locator("#toasts")).to_contain_text("Run diminta")
    assert captured and captured[-1]["script_id"] == "auto-fishing"
    assert captured[-1]["mode"] == "bait"
    page.unroute("**/api")
    controller.invoke("stop", {"script_id": "auto-fishing"})
    assert errors == []


def test_dashboard_restart_switch_persists_and_recovers_from_save_failure(ui, controller):
    page, errors = ui
    toggle = page.get_by_role("switch", name="Auto-restart Auto Fishing", exact=True)
    expect(toggle).to_be_disabled()
    add_profile(page, "Restart Operator")
    expect(toggle).not_to_be_checked()
    toggle.focus()
    page.keyboard.press("Space")
    expect(toggle).to_be_checked()
    expect(toggle).to_be_enabled()
    expect(toggle).to_be_focused()
    assert controller.invoke("bootstrap")["data"]["config"]["script_auto_restart"] == {
        "auto-fishing": True
    }
    page.reload()
    expect(toggle).to_be_checked()
    expect(page.locator('[data-card="auto-fishing"]')).to_contain_text(
        "Run/Restart berikutnya"
    )
    page.route(
        "**/api",
        lambda route: route.fulfill(
            json={"ok": False, "error": "Penyimpanan gagal: disk penuh."}
        ),
    )
    toggle.uncheck()
    expect(page.locator("#toasts")).to_contain_text("gagal")
    expect(toggle).to_be_checked()
    page.unroute("**/api")
    toggle.uncheck()
    expect(toggle).to_be_enabled()
    page.reload()
    expect(toggle).not_to_be_checked()
    for width, height in ((1380, 960), (1024, 768), (390, 844)):
        page.set_viewport_size({"width": width, "height": height})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=str(ARTIFACTS / f"command-hub-{width}.png"), full_page=True)
    assert errors == []


def test_real_backend_ui_workflows(ui, controller, tmp_path):
    page, errors = ui
    wait_source = tmp_path / "qa_wait.py"
    wait_source.write_text(
        """import argparse
import time
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--config")
parser.add_argument("--stop-file")
parser.add_argument("--mode")
args = parser.parse_args()
stop = Path(args.stop_file)
print("[OK] QA wait worker aktif", flush=True)
while not stop.exists():
    time.sleep(0.05)
""",
        encoding="utf-8",
    )
    wait_id = controller.registry.add({"name": "QA Wait"}, wait_source)["id"]
    crash_source = tmp_path / "qa_crash.py"
    crash_source.write_text(
        """import sys

print(
    "[ERROR] Crash yang disengaja untuk menguji retry limit.",
    file=sys.stderr,
    flush=True,
)
raise SystemExit(7)
""",
        encoding="utf-8",
    )
    crash_id = controller.registry.add({"name": "QA Crash"}, crash_source)["id"]
    page.screenshot(path=str(ARTIFACTS / "dashboard-empty.png"), full_page=True)
    expect(page.locator("#console-panel")).to_have_count(0)
    page.locator('[data-script="auto-fishing"][data-action="start"]').click()
    expect(page.locator("#toasts")).to_contain_text("Masuk ke profil")
    add_profile(page, "QA Operator")
    page.locator('[data-script="auto-fishing"][data-action="start"]').click()
    page.locator(f'[data-script="{wait_id}"][data-action="start"]').click()
    expect(page.locator("#active-total")).to_have_text("2")
    expect(page.locator("#lock-count")).to_have_text("1")
    expect(page.locator("#session-banner")).to_be_visible()
    page.screenshot(path=str(ARTIFACTS / "dashboard-running.png"), full_page=True)
    nav(page, "Live Console")
    expect(page.locator("#log-output")).to_contain_text("Config dimuat")
    nav(page, "Dashboard")
    first_id = controller.profiles.load()["current_profile_id"]
    first_pid = controller.manager.snapshot()["states"]["auto-fishing"]["pid"]
    page.get_by_role("button", name="Restart Auto Fishing", exact=True).click()
    expect(page.locator("#toasts")).to_contain_text("Auto Fishing: Restart diminta.")
    page.wait_for_function(
        "() => document.querySelector('[data-card=\"auto-fishing\"]').dataset.state === 'running'"
    )
    assert controller.manager.snapshot()["states"]["auto-fishing"]["pid"] != first_pid
    page.locator('[data-card="auto-fishing"] .runner-link').click()
    expect(page.locator("#page-label")).to_contain_text("Runner")
    expect(page.locator("#runner-mode")).to_be_visible()
    expect(page.locator("#runner-log")).to_contain_text("Config dimuat")
    expect(page.locator('[data-runner-action="pause"]')).to_be_enabled()
    page.locator('[data-runner-action="pause"]').click()
    expect(page.locator('[data-runner-action="resume"]')).to_be_enabled()
    page.locator('[data-runner-action="resume"]').click()
    expect(page.locator('[data-runner-action="pause"]')).to_be_enabled()
    page.locator(".back-link").click()
    expect(page.locator("#active-total")).to_have_text("2")
    page.locator("[data-stop-all]").click()
    expect(page.locator("#active-total")).to_have_text("0")
    nav(page, "Config Editor")
    page.locator('[name="chat_t_delay_ms"]').fill("555")
    assert '"chat_t_delay_ms": 555' in page.locator("#json-editor").input_value()
    page.get_by_role("button", name="Save Config").click()
    expect(page.locator("#config-unsaved")).to_be_empty()
    page.locator('[name="chat_t_delay_ms"]').fill("0")
    expect(page.get_by_role("button", name="Save Config")).to_be_disabled()
    expect(page.locator("#config-error")).to_contain_text("50 sampai 5000")
    valid = json.dumps(
        {
            **controller.profiles.config_store(first_id).load(),
            "auto_restart": True,
            "retry_limit": 1,
            "restart_delay_ms": 100,
        }
    )
    page.locator("#json-editor").fill("{invalid")
    expect(page.locator("#json-status")).to_have_text("INVALID")
    page.locator("#json-editor").fill(valid)
    page.get_by_role("button", name="Save Config").click()
    expect(page.locator("#config-unsaved")).to_be_empty()
    page.screenshot(path=str(ARTIFACTS / "config-editor.png"), full_page=True)
    add_profile(page, "QA Second")
    expect(page.locator('[name="chat_t_delay_ms"]')).to_have_value("300")
    nav(page, "Account & Profiles")
    page.locator(f'[data-switch="{first_id}"]').click()
    expect(page.locator("#profile-name")).to_have_text("QA Operator")
    page.screenshot(path=str(ARTIFACTS / "accounts.png"), full_page=True)
    nav(page, "Dashboard")
    page.locator(f'[data-details="{crash_id}"]').click()
    page.locator("#details-run").click()
    expect(page.locator(f'[data-card="{crash_id}"]')).to_have_attribute(
        "data-state", "error", timeout=15000
    )
    nav(page, "Live Console")
    page.locator("#log-script").select_option(crash_id)
    page.locator("#log-level").select_option("ERROR")
    expect(page.locator("#log-output")).to_contain_text("Crash yang disengaja")
    page.screenshot(path=str(ARTIFACTS / "console-error.png"), full_page=True)
    page.locator("#export-logs").click()
    expect(page.locator("#toasts")).to_contain_text("diekspor")
    assert list((controller.root / "exports").glob("*.log"))
    nav(page, "Script Library")
    page.locator("#script-search").fill("not-found")
    expect(page.locator("#library-list")).to_contain_text("Skrip tidak ditemukan")
    page.locator("#script-search").fill("")
    page.get_by_role("button", name="Buat template", exact=True).click()
    expect(page.locator("#library-list")).to_contain_text("Script Baru")
    source = tmp_path / "qa.py"
    source.write_text("print('[OK] E2E_CUSTOM_SUCCESS', flush=True)", encoding="utf-8")
    page.locator("#add-script").click()
    page.locator("#script-name").fill("QA Custom")
    page.locator("#script-source").fill(str(source))
    page.locator("#script-description").fill('<img src=x onerror="window.xss=true">')
    page.locator("#add-form [type=submit]").click()
    expect(page.locator("#modal")).not_to_be_visible()
    expect(page.locator("#library-list")).to_contain_text("QA Custom")
    assert page.evaluate("window.xss") is None
    nav(page, "Dashboard")
    page.locator("#script-search").fill("QA Custom")
    page.locator("[data-action=start]").click()
    expect(page.locator(".script-card")).to_have_attribute("data-state", "stopped")
    page.locator("#script-search").fill("")
    page.locator('[data-favorite="auto-fishing"]').click()
    expect(page.locator('[data-favorite="auto-fishing"]')).to_have_attribute(
        "aria-pressed", "true"
    )
    page.get_by_role("button", name="Favorit", exact=True).click()
    expect(page.locator(".script-card")).to_have_count(1)
    page.locator('[data-filter="all"]').click()
    page.locator("#add-script").click()
    expect(page.locator("#script-name")).to_be_focused()
    page.keyboard.press("Escape")
    expect(page.locator("#modal")).not_to_be_visible()
    expect(page.locator("#add-script")).to_be_focused()
    page.locator("#collapse").click()
    expect(page.locator("body")).to_have_class("sidebar-collapsed")
    page.locator("#collapse").click()
    nav(page, "Settings / Build")
    expect(page.get_by_text("gta-script-hub.exe", exact=True)).to_be_visible()
    page.locator("#motion-setting").uncheck()
    expect(page.locator("body")).to_have_class("no-motion")
    page.locator("#motion-setting").check()
    page.locator("#quick-search").click()
    expect(page.locator("#script-search")).to_be_focused()
    nav(page, "Live Console")
    page.locator("#expand-console").click()
    expect(page.locator("#expand-console")).to_have_attribute("aria-expanded", "true")
    page.locator("#expand-console").click()
    page.locator("#follow-logs").click()
    expect(page.locator("#follow-logs")).to_have_attribute("aria-pressed", "false")
    page.locator("#clear-logs").click()
    expect(page.locator("#log-count")).to_have_text("0 baris")
    nav(page, "Account & Profiles")
    page.get_by_role("button", name="Sign out", exact=True).click()
    expect(page.locator("#profile-name")).to_have_text("Belum masuk")
    assert errors == []
    (ARTIFACTS / "workflows.json").write_text(
        json.dumps(
            {
                "ok": True,
                "browser_errors": errors,
                "checks": [
                    "local sign in",
                    "multi-process run",
                    "single-script lock banner",
                    "runner pause/resume",
                    "restart PID",
                    "stop all",
                    "form/JSON validation",
                    "per-profile presets",
                    "crash/retry",
                    "console filter/export",
                    "search/empty",
                    "template/import/XSS escaping",
                    "favorites",
                    "Escape/focus return",
                    "sign out",
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def test_responsive_all_pages_and_keyboard(ui):
    page, errors = ui
    results = []
    for width, height in ((1380, 960), (1280, 720), (1024, 768), (390, 844)):
        page.set_viewport_size({"width": width, "height": height})
        for page_id, title in (
            ("dashboard", "Dashboard"),
            ("library", "Script Library"),
            ("config", "Config Editor"),
            ("accounts", "Account & Profiles"),
            ("settings", "Settings / Build"),
            ("console", "Live Console"),
            ("runner/auto-fishing", "Auto Fishing"),
        ):
            page.goto(page.url.split("#")[0] + "#" + page_id)
            expect(page.locator("h1")).to_have_text(title)
            assert page.evaluate(
                "document.documentElement.scrollWidth <= innerWidth"
            ), f"{width} {page_id} overflow"
            page.screenshot(
                path=str(ARTIFACTS / f"{page_id}-{width}.png"), full_page=True
            )
            results.append(
                {"viewport": f"{width}x{height}", "page": page_id, "overflow": False}
            )
        page.goto(page.url.split("#")[0] + "#dashboard")
        expect(page.locator("h1")).to_have_text("Dashboard")
        if width == 390:
            page.locator("#mobile-menu").click()
            expect(page.locator("nav a").first).to_be_focused()
            page.keyboard.press("Escape")
            expect(page.locator("#mobile-menu")).to_be_focused()
        page.locator("#add-script").click()
        expect(page.locator("#modal")).to_be_visible()
        assert page.evaluate(
            'document.querySelector("#modal").getBoundingClientRect().width <= innerWidth'
        )
        page.keyboard.press("Escape")
        expect(page.locator("#modal")).not_to_be_visible()
    assert errors == []
    (ARTIFACTS / "responsive.json").write_text(
        json.dumps(results, indent=2), encoding="utf-8"
    )
