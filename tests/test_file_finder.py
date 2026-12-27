"""Tests for Task 5: File finder by name, type, and date (including natural queries)."""
from __future__ import annotations

import os
from datetime import datetime, timedelta

from ai.tools import ToolRegistry
from automation import file_manager
from automation.registry import register_phase3_tools
from security.permissions import PermissionManager


def _set_mtime(path, dt: datetime) -> None:
    ts = dt.timestamp()
    os.utime(path, (ts, ts))


def test_search_files_by_name_type_and_date(tmp_path) -> None:
    now = datetime(2026, 12, 27, 14, 0, 0)
    yesterday = now - timedelta(days=1)
    old = now - timedelta(days=10)

    f_today_pdf = tmp_path / "invoice_today.pdf"
    f_yest_pdf = tmp_path / "ticket_yest.pdf"
    f_yest_png = tmp_path / "photo_yest.png"
    f_old_pdf = tmp_path / "archive_old.pdf"

    for p in (f_today_pdf, f_yest_pdf, f_yest_png, f_old_pdf):
        p.write_text("data", encoding="utf-8")

    _set_mtime(f_today_pdf, now - timedelta(hours=1))
    _set_mtime(f_yest_pdf, yesterday)
    _set_mtime(f_yest_png, yesterday)
    _set_mtime(f_old_pdf, old)

    res_yest_pdf = file_manager.search_files(
        root=str(tmp_path),
        file_type="pdf",
        date_filter="yesterday",
        now=now,
    )
    assert res_yest_pdf == [str(f_yest_pdf)]

    res_today = file_manager.search_files(
        root=str(tmp_path),
        date_filter="today",
        now=now,
    )
    assert res_today == [str(f_today_pdf)]

    res_img = file_manager.search_files(
        root=str(tmp_path),
        file_type="images",
        now=now,
    )
    assert res_img == [str(f_yest_png)]

    res_named = file_manager.search_files(
        query="archive",
        root=str(tmp_path),
        file_type="pdf",
        date_filter="2026-12-17",
        now=now,
    )
    assert res_named == [str(f_old_pdf)]


def test_find_files_natural_pdf_downloaded_yesterday(tmp_path, monkeypatch) -> None:
    now = datetime(2026, 12, 27, 14, 0, 0)
    dl = tmp_path / "Downloads"
    dl.mkdir()

    yest_pdf = dl / "report.pdf"
    today_pdf = dl / "notes.pdf"
    yest_zip = dl / "bundle.zip"
    for p in (yest_pdf, today_pdf, yest_zip):
        p.write_text("x", encoding="utf-8")

    _set_mtime(yest_pdf, now - timedelta(days=1))
    _set_mtime(yest_zip, now - timedelta(days=1))
    _set_mtime(today_pdf, now - timedelta(hours=2))

    monkeypatch.setattr(
        file_manager,
        "resolve_user_path",
        lambda name: dl if str(name).lower() == "downloads" else tmp_path,
    )

    out = file_manager.find_files_natural("the PDF I downloaded yesterday", now=now)
    assert out == [str(yest_pdf)]


def test_find_files_tool_is_blocked_from_phone(tmp_path, monkeypatch) -> None:
    pm = PermissionManager()
    reg = ToolRegistry(pm)
    register_phase3_tools(reg)

    monkeypatch.setattr(file_manager, "resolve_user_path", lambda _p: tmp_path)
    (tmp_path / "sample.pdf").write_text("ok", encoding="utf-8")

    assert len(reg.execute("find_files", description="pdf", root=str(tmp_path), origin="local")) == 1
    try:
        reg.execute("find_files", description="pdf", root=str(tmp_path), origin="remote")
        assert False, "Expected PermissionError when calling find_files from phone"
    except PermissionError:
        pass
