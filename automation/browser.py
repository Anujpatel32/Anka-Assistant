"""Browser opening, YouTube shortcuts, tab controls, and Playwright automation."""
from __future__ import annotations

import urllib.parse
import webbrowser


def _friendly_site_name(url: str) -> str:
    host = urllib.parse.urlparse(url).netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    if "youtube.com" in host or "youtu.be" in host:
        return "YouTube"
    if host.endswith(".com"):
        return host[:-4].capitalize()
    return host or "the website"


def open_url(url: str) -> str:
    target = url.strip()
    if not target.startswith(("http://", "https://")):
        target = f"https://{target}"
    webbrowser.open(target)
    return f"Opening {_friendly_site_name(target)}."


def _find_first_youtube_video_url(query: str) -> str | None:
    """Fetch the first watch?v= URL from YouTube search results using lightweight httpx."""
    import re
    import httpx

    encoded = urllib.parse.quote_plus(query.strip())
    search_url = f"https://www.youtube.com/results?search_query={encoded}"
    try:
        resp = httpx.get(
            search_url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
            timeout=6.0,
            follow_redirects=True,
        )
        m = re.search(r'"videoId":"([A-Za-z0-9_-]{11})"', resp.text)
        if m:
            return f"https://www.youtube.com/watch?v={m.group(1)}"
    except Exception:
        pass
    return None


def youtube_action(action: str = "open", query: str = "", **kwargs) -> str:
    """Open YouTube home, subscriptions, history, watch later, shorts, search, or play a video."""
    q = (query or kwargs.get("q") or kwargs.get("search") or kwargs.get("video") or "").strip()
    act = action.strip().lower().replace(" ", "_")
    routes = {
        "open": "https://www.youtube.com",
        "home": "https://www.youtube.com",
        "subscriptions": "https://www.youtube.com/feed/subscriptions",
        "subscription": "https://www.youtube.com/feed/subscriptions",
        "history": "https://www.youtube.com/feed/history",
        "watch_later": "https://www.youtube.com/playlist?list=WL",
        "liked": "https://www.youtube.com/playlist?list=LL",
        "shorts": "https://www.youtube.com/shorts",
        "trending": "https://www.youtube.com/feed/trending",
    }
    if q:
        if act in ("play", "watch", "open"):
            video_url = _find_first_youtube_video_url(q)
            if video_url:
                webbrowser.open(video_url)
                return f"Playing {q} on YouTube."
        encoded = urllib.parse.quote_plus(q)
        url = f"https://www.youtube.com/results?search_query={encoded}"
        webbrowser.open(url)
        return f"Searching YouTube for {q}."

    url = routes.get(act, "https://www.youtube.com")
    webbrowser.open(url)
    return f"Opening YouTube ({act})."


def browser_tab_action(action: str, window_title: str = "", tab_query: str = "", fallback_hwnd: int = 0) -> str:
    """Control browser tabs (new_tab, close_tab, close_all_tabs, reopen_tab, next_tab, prev_tab, switch_to_tab, refresh, back, forward)."""
    import ctypes
    import time
    from automation.windows_control import _find_hwnd, _focus_hwnd_preserve_state, _is_own_hwnd, press_hotkey, type_text

    hwnd = _find_hwnd(window_title) if window_title.strip() else fallback_hwnd
    if _is_own_hwnd(hwnd):
        hwnd = _find_hwnd("Google Chrome") or _find_hwnd("Microsoft Edge") or _find_hwnd("Firefox") or 0
    if hwnd:
        _focus_hwnd_preserve_state(hwnd)

    act = action.strip().lower().replace(" ", "_")
    if act == "switch_to_tab":
        q = tab_query.strip().lower()
        if not q:
            return "Tab name is required to switch tabs."
        if hwnd:
            try:
                from pywinauto import Desktop

                win = Desktop(backend="uia").window(handle=hwnd)
                for tab in win.descendants(control_type="TabItem"):
                    name = (tab.window_text() or getattr(tab.element_info, "name", "") or "").strip()
                    if name and q in name.lower():
                        tab.click_input()
                        return f"Switched to tab '{name}'."
            except Exception:
                pass
            # Fallback: Chrome/Edge built-in Tab Search (Ctrl+Shift+A)
            press_hotkey("ctrl+shift+a")
            time.sleep(0.35)
            type_text(tab_query.strip())
            time.sleep(0.35)
            press_hotkey("enter")
            return f"Switched to tab matching '{tab_query.strip()}'."
        return "No browser window found."
    hotkeys = {
        "new_tab": "ctrl+t",
        "close_tab": "ctrl+w",
        "close_this_tab": "ctrl+w",
        "close_all_tabs": "ctrl+shift+w",
        "reopen_tab": "ctrl+shift+t",
        "next_tab": "ctrl+tab",
        "prev_tab": "ctrl+shift+tab",
        "previous_tab": "ctrl+shift+tab",
        "refresh": "f5",
        "reload": "f5",
        "back": "alt+left",
        "forward": "alt+right",
        "address_bar": "ctrl+l",
    }
    hk = hotkeys.get(act)
    if not hk:
        return f"Unsupported tab action '{action}'."
    press_hotkey(hk)
    return f"Executed browser tab action: {act}."


def list_chrome_profiles() -> list[dict]:
    """Read Chrome's Local State to list profile directories, names, emails, and photo status."""
    import json
    import os
    from pathlib import Path

    local_state = Path(os.environ.get("LocalAppData", "")) / "Google" / "Chrome" / "User Data" / "Local State"
    if not local_state.exists():
        return []
    try:
        data = json.loads(local_state.read_text(encoding="utf-8"))
        cache = data.get("profile", {}).get("info_cache", {})
        profiles = []
        for dir_name, info in cache.items():
            if isinstance(info, dict):
                profiles.append(
                    {
                        "directory": dir_name,
                        "name": info.get("name", dir_name),
                        "email": info.get("user_name", ""),
                        "has_photo": bool(info.get("gaia_picture_file_name") or info.get("use_gaia_picture")),
                    }
                )
        return profiles
    except Exception:
        return []


def open_chrome_profile(profile_query: str = "", **kwargs) -> str:
    """Open Chrome with a specific profile matched by name, email, or photo preference."""
    import subprocess
    from automation.windows_control import _resolve_windows_executable

    q = (profile_query or kwargs.get("name") or kwargs.get("profile") or "").strip().lower()
    chrome_exe = _resolve_windows_executable("chrome")
    if not chrome_exe:
        raise FileNotFoundError("Google Chrome is not installed on this PC.")

    profiles = list_chrome_profiles()
    if not profiles:
        subprocess.Popen([chrome_exe])
        return "Opening Chrome."

    wants_photo = any(w in q for w in ("photo", "picture", "pic", "avatar", "image"))
    clean_q = q
    for noise in ("with my photo", "with photo", "my photo", "profile", "constant"):
        clean_q = clean_q.replace(noise, "").strip()

    best = None
    best_score = -1
    for p in profiles:
        score = 0
        pname = p["name"].lower()
        pemail = p["email"].lower()
        if clean_q and clean_q in pname:
            score += 3
        if clean_q and clean_q in pemail:
            score += 4
        if wants_photo and p["has_photo"]:
            score += 2
        if score > best_score:
            best_score = score
            best = p

    chosen = best or profiles[0]
    subprocess.Popen([chrome_exe, f"--profile-directory={chosen['directory']}"])
    label = f"{chosen['name']} ({chosen['email']})" if chosen["email"] else chosen["name"]
    return f"Opening Chrome profile '{label}'."


def download_file(url: str, filename: str = "") -> str:
    """Download a file from a direct URL into the user's Downloads folder."""
    from pathlib import Path
    import httpx

    target = url.strip()
    if not target.startswith(("http://", "https://")):
        target = f"https://{target}"
    downloads = Path.home() / "Downloads"
    downloads.mkdir(parents=True, exist_ok=True)
    fname = filename.strip() or Path(urllib.parse.urlparse(target).path).name or "downloaded_file"
    dest = downloads / fname
    with httpx.stream("GET", target, follow_redirects=True, timeout=30.0) as resp:
        resp.raise_for_status()
        with open(dest, "wb") as fh:
            for chunk in resp.iter_bytes(chunk_size=65536):
                fh.write(chunk)
    return f"Downloaded '{fname}' to {dest}."


def automate_browser_read_page(url: str) -> str:
    """Navigate to a URL with Playwright (or httpx fallback) and extract visible page text."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        from integrations.web_search import read_article

        return read_article(url)

    target = url.strip()
    if not target.startswith(("http://", "https://")):
        target = f"https://{target}"

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.goto(target, wait_until="domcontentloaded", timeout=20000)
            title = page.title()
            text = page.inner_text("body")[:4000]
            return f"Title: {title}\n\n{text.strip()}"
        finally:
            browser.close()
