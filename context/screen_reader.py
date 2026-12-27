"""On-demand UI Automation text extraction and lightweight Windows OCR."""
from __future__ import annotations

import logging
import subprocess
from pathlib import Path

from automation.windows_control import take_screenshot

logger = logging.getLogger("anka.context.screen_reader")


def extract_window_uia_text(hwnd: int, max_chars: int = 3000) -> str:
    """Extract visible text from a window's UI Automation tree (lazy-loaded)."""
    if not hwnd:
        return ""
    try:
        from pywinauto import Desktop

        win = Desktop(backend="uia").window(handle=hwnd)
        chunks: list[str] = []
        total = 0
        for ctrl in win.descendants():
            try:
                txt = (ctrl.window_text() or "").strip()
                if txt and len(txt) > 2:
                    chunks.append(txt)
                    total += len(txt)
                    if total >= max_chars:
                        break
            except Exception:
                continue
        # Deduplicate while preserving order
        seen: set[str] = set()
        unique = []
        for c in chunks:
            if c not in seen:
                seen.add(c)
                unique.append(c)
        return "\n".join(unique)[:max_chars]
    except Exception as exc:
        logger.debug("UIA text extraction skipped: %s", exc)
        return ""


def ocr_image_windows(image_path: str) -> str:
    """Run built-in Windows 10/11 WinRT OCR on an image file without external models."""
    p = Path(image_path).resolve()
    if not p.exists():
        return ""
    ps_script = (
        "$ErrorActionPreference='Stop';"
        "Add-Type -AssemblyName System.Runtime.WindowsRuntime;"
        "$null=[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime];"
        "$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime];"
        "$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime];"
        "function Await($op,$type){$m=[System.WindowsRuntimeSystemExtensions].GetMethods()|Where-Object{$_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.IsGenericMethod}|Select-Object -First 1;$m.MakeGenericMethod($type).Invoke($null,@($op)).GetAwaiter().GetResult()};"
        f"$file=Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{str(p).replace(chr(39), chr(39)*2)}')) ([Windows.Storage.StorageFile]);"
        "$stream=Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream]);"
        "$dec=Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder]);"
        "$bmp=Await ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap]);"
        "$eng=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages();"
        "$res=Await ($eng.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult]);"
        "Write-Output $res.Text"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=12,
        )
        return (proc.stdout or "").strip() if proc.returncode == 0 else ""
    except Exception as exc:
        logger.debug("Windows OCR failed: %s", exc)
        return ""


def capture_and_read_screen(hwnd: int = 0) -> str:
    """Capture visible text on demand using UIA first, then Windows OCR fallback."""
    uia_text = extract_window_uia_text(hwnd)
    if len(uia_text) >= 80:
        return uia_text
    try:
        shot_path = take_screenshot("context_capture.png")
        ocr_text = ocr_image_windows(shot_path)
        if ocr_text:
            return f"{uia_text}\n{ocr_text}".strip() if uia_text else ocr_text
    except Exception as exc:
        logger.debug("On-demand screen capture skipped: %s", exc)
    return uia_text
