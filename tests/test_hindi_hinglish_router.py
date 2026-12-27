"""Tests for Task 7 Hindi and Hinglish direct intent routing without breaking English."""
from __future__ import annotations

from automation.intent_router import route_direct_command


def test_hinglish_and_hindi_open_commands() -> None:
    r1 = route_direct_command("YouTube kholo")
    assert r1 is not None and r1.tool_name == "open_url" and "youtube.com" in r1.args["url"]

    r2 = route_direct_command("Chrome khol do")
    assert r2 is not None and r2.tool_name == "open_app" and r2.args["name_or_path"].lower() == "chrome"

    r3 = route_direct_command("यूट्यूब खोलो")
    assert r3 is not None and r3.tool_name == "open_url" and "youtube.com" in r3.args["url"]

    r4 = route_direct_command("नोटपैड खोलो")
    assert r4 is not None and r4.tool_name == "open_app" and r4.args["name_or_path"] == "notepad"


def test_hinglish_window_tab_scroll_volume_and_email_commands() -> None:
    r_close_win = route_direct_command("Chrome band karo")
    assert r_close_win is not None and r_close_win.tool_name == "manage_window" and r_close_win.args["action"] == "close"

    r_close_tab = route_direct_command("yeh tab band karo")
    assert r_close_tab is not None and r_close_tab.tool_name == "browser_tab_action" and r_close_tab.args["action"] == "close_tab"

    r_close_all = route_direct_command("saare tab band karo")
    assert r_close_all is not None and r_close_all.tool_name == "browser_tab_action" and r_close_all.args["action"] == "close_all_tabs"

    r_switch = route_direct_command("Nvidia tab par jao")
    assert r_switch is not None and r_switch.tool_name == "browser_tab_action" and r_switch.args["tab_query"] == "nvidia"

    r_min = route_direct_command("chhota karo")
    assert r_min is not None and r_min.tool_name == "manage_window" and r_min.args["action"] == "minimize"

    r_down = route_direct_command("niche scroll karo")
    assert r_down is not None and r_down.tool_name == "mouse_scroll" and r_down.args["clicks"] < 0

    r_up = route_direct_command("upar scroll karo")
    assert r_up is not None and r_up.tool_name == "mouse_scroll" and r_up.args["clicks"] > 0

    r_vol = route_direct_command("awaaz badhao")
    assert r_vol is not None and r_vol.tool_name == "control_volume" and r_vol.args["action"] == "up"

    r_shot = route_direct_command("screenshot lo")
    assert r_shot is not None and r_shot.tool_name == "take_screenshot"

    r_mail = route_direct_command("subah ke mails padho")
    assert r_mail is not None and r_mail.tool_name == "search_emails"


def test_english_commands_remain_intact() -> None:
    assert route_direct_command("open YouTube").tool_name == "open_url"  # type: ignore[union-attr]
    assert route_direct_command("open Chrome").tool_name == "open_app"  # type: ignore[union-attr]
    assert route_direct_command("close this tab").args["action"] == "close_tab"  # type: ignore[union-attr]
    assert route_direct_command("scroll down").args["clicks"] < 0  # type: ignore[union-attr]
    assert route_direct_command("read my morning mails").tool_name == "search_emails"  # type: ignore[union-attr]
    assert route_direct_command("volume up").args["action"] == "up"  # type: ignore[union-attr]
    assert route_direct_command("volume down").args["action"] == "down"  # type: ignore[union-attr]
    assert route_direct_command("mute volume").args["action"] == "mute"  # type: ignore[union-attr]
    assert route_direct_command("unmute volume").args["action"] == "mute"  # type: ignore[union-attr]
    assert route_direct_command("mujhe python samjhao") is None
