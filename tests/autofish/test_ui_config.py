import json

from test_ui import ui, add_profile, nav  # noqa: F401
from playwright.sync_api import expect


def test_fishing_form_json_preserves_settings(request):
    page, errors = request.getfixturevalue("ui")
    add_profile(page, "Fishing QA")
    nav(page, "Config Editor")
    page.locator(".fishing-settings summary").click()
    page.locator('[name="af_open_attempts"]').fill("5")
    page.locator('[name="af_match_threshold"]').fill("0.81")
    page.locator('[name="af_bait_cell"]').fill("[0.3,0.4]")
    value = json.loads(page.locator("#json-editor").input_value())
    assert value["autofish"]["open_attempts"] == 5
    assert value["autofish"]["bait_cell"] == [0.3, 0.4]
    expect(page.locator('[name="af_calibration_profiles"]')).to_have_value("{}")
    page.locator('[name="af_widescreen"]').select_option("on")
    page.locator('[name="af_input_mode"]').select_option("vk")
    page.locator('[name="af_adaptive_pacing"]').uncheck()
    page.locator('[name="af_debug_overlay"]').check()
    page.locator('[name="af_post_fish_enabled"]').uncheck()
    value = json.loads(page.locator("#json-editor").input_value())
    assert value["autofish"]["widescreen"] == "on"
    assert value["autofish"]["input_mode"] == "vk"
    assert value["autofish"]["adaptive_pacing"] is False
    assert value["autofish"]["debug_overlay"] is True
    assert value["autofish"]["post_fish_enabled"] is False
    value["autofish"]["widescreen"] = "off"
    value["autofish"]["calibration_profiles"] = {}
    page.locator("#json-editor").fill(json.dumps(value))
    expect(page.locator('[name="af_widescreen"]')).to_have_value("off")
    expect(page.locator('[name="af_adaptive_pacing"]')).not_to_be_checked()
    expect(page.locator('[name="af_debug_overlay"]')).to_be_checked()
    value = json.loads(page.locator("#json-editor").input_value())
    value["autofish"]["use_retry_ms"] = 1200
    page.locator("#json-editor").fill(json.dumps(value))
    expect(page.locator('[name="af_use_retry_ms"]')).to_have_value("1200")
    page.locator('[name="chat_t_delay_ms"]').fill("600")
    value = json.loads(page.locator("#json-editor").input_value())
    assert value["autofish"]["use_retry_ms"] == 1200
    assert value["autofish"]["match_threshold"] == 0.81
    page.get_by_role("button", name="Save Config").click()
    expect(page.locator("#config-unsaved")).to_be_empty()
    page.reload()
    expect(page.locator("h1")).to_have_text("Config Editor")
    expect(page.locator('[name="af_open_attempts"]')).to_have_value("5")
    expect(page.locator('[name="af_widescreen"]')).to_have_value("off")
    expect(page.locator('[name="af_input_mode"]')).to_have_value("vk")
    expect(page.locator('[name="af_debug_overlay"]')).to_be_checked()
    assert (
        json.loads(page.locator("#json-editor").input_value())["autofish"][
            "use_retry_ms"
        ]
        == 1200
    )
    page.locator(".fishing-settings summary").click()
    page.locator('[name="af_hotkey_quit"]').fill("F8")
    expect(page.get_by_role("button", name="Save Config")).to_be_disabled()
    expect(page.locator("#config-error")).to_contain_text("berbeda")
    page.screenshot(path="artifacts/ui/fishing-config.png", full_page=True)
    assert not errors
