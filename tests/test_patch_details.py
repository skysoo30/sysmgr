"""보안 상세, 안내, 개인정보 제외와 레이아웃 회귀 검증."""

import tempfile
import tkinter as tk
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tkinter import font, ttk
from unittest.mock import patch

from sysmgr.core.config_store import AppConfig, ConfigStore
from sysmgr.services.patch_service import DJANGO, LookupResult, ProductRow, ResultPart, make_key
from sysmgr.ui.main_window import MainWindow
from sysmgr.ui.theme import COLORS, apply_theme
from sysmgr.ui.views.patch_detail import (
    LinkLabel, advisories, advisory_urls, analysis_text, cache_status, date_label, local_time, lookup_status,
    open_details, recommended_patch, reference_rows,
)
from sysmgr.ui.views.patch_guide import STEPS

SOURCE = "https://pypi.org/pypi/django/5.1.4/json"
CVE = "https://www.cve.org/CVERecord?id=CVE-2025-27556"
GHSA = "https://github.com/advisories/GHSA-aaaa-bbbb-cccc"
OSV = "https://osv.dev/vulnerability/CVE-2025-27556"
STAMP = "2025-12-09T01:40:00+00:00"


def fixture():
    row = ProductRow("Django", make_key("pypi", "django", "5.1.4"), project="PRIVATE-DEMO",
                     location=r"D:\business\private\.venv", runtime_version="3.13.14")
    parts = {
        "release": ResultPart(STAMP, "https://pypi.org/simple/django/", {"patch": "5.1.15", "latest": "6.1.4",
                                              "windows_patch": "범용 휠 있음"}),
        "security": ResultPart(STAMP, SOURCE, {
            "coverage": "확인", "same_series_fix": "5.1.9",
            "findings": [
                {"identifier": "CVE-2025-27556", "aliases": ["PYSEC-2025-42"], "fixed": ["5.1.8", "5.2.2"],
                 "affected": "5.1.4", "url": CVE, "links": [OSV, CVE], "severity": ["CVSS v3.1 높음 8.1"],
                 "description": "공식 설명. PRIVATE-DEMO, PC-SECRET, 10.8.0.1, ops@company.example, password=xyz123, " +
                                r"D:\business\private\.venv"},
                {"identifier": "GHSA-aaaa-bbbb-cccc", "aliases": ["PYSEC-2025-42"], "fixed": ["5.1.8"],
                 "affected": "5.1.4", "url": GHSA, "severity": ["CVSS v4.0 중간 6.1"]},
                {"identifier": "CVE-2025-12345", "fixed": ["5.1.9"], "affected": "5.1.4", "url": ""},
            ],
        }),
        "support": ResultPart(STAMP, DJANGO, {"status": "지원 종료", "end": "December 3, 2025"}),
    }
    return row, LookupResult(parts)


def walk(widget):
    for child in widget.winfo_children():
        yield child
        yield from walk(child)


class PatchDetailsTests(unittest.TestCase):
    def test_recommendation_row_fills_width_and_uses_each_state_palette(self):
        root = tk.Tk()
        try:
            apply_theme(root)
            root.update()
            for status, coverage, has_findings, colors, message in (
                ("지원 중", "확인", True, ("#FFF1EE", "#B85C4A"), "5.1.15"),
                ("지원 종료", "확인", True, ("#FCE8E8", "#B91C1C"), "지원 중인 계열로 전환 검토"),
                ("지원 중", "확인", False, ("#EFFAF5", "#2F7D57"), "확인된 권장 패치 없음"),
                ("지원 중", "미확인", True, ("#FFF8E1", "#946200"), "검토 필요"),
            ):
                with self.subTest(message=message):
                    row, result = fixture()
                    result.parts["support"].values.update(status=status, end="")
                    security = result.parts["security"].values
                    security["coverage"] = coverage
                    if not has_findings:
                        security["findings"] = []
                    detail = open_details(root, row, result, (), False)
                    detail.geometry("790x410")
                    root.update()
                    label = next(widget for widget in walk(detail) if isinstance(widget, tk.Label)
                                 and widget.cget("text").startswith("권장 패치 및 조치  "))
                    self.assertEqual((label.cget("bg"), label.cget("fg")), colors)
                    self.assertIn(message, label.cget("text"))
                    self.assertEqual(label.winfo_width(), label.master.winfo_width()
                                     - 2 * int(label.master.cget("padx")))
                    label_font = font.Font(root=root, font=label.cget("font"))
                    self.assertEqual(label_font.actual("weight"), "bold")
                    self.assertLessEqual(label_font.measure(label.cget("text")), int(label.cget("wraplength")))
                    detail.destroy()
        finally:
            root.destroy()

    def test_merge_aliases_preserves_scores_descriptions_and_all_source_links(self):
        row, result = fixture()
        issues = advisories(result)
        self.assertEqual(len(issues), 2)
        self.assertEqual(issues[0].identifier, "CVE-2025-27556")
        self.assertEqual(issues[0].links, [CVE, OSV, GHSA])
        self.assertEqual(issues[0].fixed, ["5.1.8", "5.2.2"])
        self.assertEqual(len(issues[0].severities), 2)
        self.assertIn("공식 설명", issues[0].descriptions[0])
        self.assertEqual(recommended_patch(row, result, issues), "지원 중인 계열로 전환 검토 · 호환성 검토 필요")
        self.assertIn("30일 경과", cache_status(result, False))
        result.failed = ("security",)
        self.assertEqual(recommended_patch(row, result, issues), "지원 중인 계열로 전환 검토 · 호환성 검토 필요")
        self.assertIn("최근 조회 실패", cache_status(result, False))

    def test_representative_id_hides_aliases_without_losing_findings(self):
        _, result = fixture()
        result.parts["security"].values["findings"].extend([
            {"identifier": "GHSA-abcd-abcd-abcd", "aliases": ["pysec-2025-19"], "url": GHSA},
            {"identifier": "GHSA-ffff-ffff-ffff", "url": "https://osv.dev/vulnerability/GHSA-ffff-ffff-ffff"},
            {"identifier": "BIT-django-2026-91", "url": ""},
            {"identifier": "CVE-2025-27556", "url": "https://osv.dev/vulnerability/GHSA-wqfg-m96j-85vm"},
        ])
        issues = advisories(result)
        self.assertEqual([item.identifier for item in issues],
                         ["CVE-2025-27556", "CVE-2025-12345", "PYSEC-2025-19", "대표 번호 미확인", "BIT-django-2026-91"])
        self.assertEqual(advisory_urls(issues[3]), [])
        issues[0].links = ["https://osv.dev/vulnerability/GHSA-wqfg-m96j-85vm"]
        self.assertEqual(advisory_urls(issues[0]), [CVE])

    def test_recommendation_checks_each_issue_release_and_supported_series(self):
        row, result = fixture()
        support = result.parts["support"].values
        release = result.parts["release"].values
        security = result.parts["security"].values
        issues = advisories(result)
        support.update({"status": "지원 중", "end": "December 3, 2099"})
        self.assertEqual(recommended_patch(row, result, issues), "5.1.15")
        release["patch"] = "5.1.8"
        self.assertEqual(recommended_patch(row, result, issues), "검토 필요")
        release["patch"] = "5.1.15"
        security["coverage"] = "미확인"
        self.assertEqual(recommended_patch(row, result, issues), "검토 필요")
        security["coverage"] = "확인"
        result.failed = ("release",)
        self.assertEqual(recommended_patch(row, result, issues), "검토 필요")
        result.failed = ()

        support.update({"status": "지원 종료", "end": "December 3, 2025",
                        "supported_series": {"5.2": "2099-12", "6.1": "2099-12"}})
        release["series_releases"] = {"5.2": "5.2.10", "6.1": "6.1.4"}
        self.assertNotIn("5.2.10", recommended_patch(row, result, issues))
        issues[1].fixed.extend(["5.2.3", "6.1.1"])
        self.assertEqual(recommended_patch(row, result, issues),
                         "지원 중인 계열로 전환 검토 (5.2.10) · 호환성 검토 필요")
        support["supported_series"]["5.2"] = "2025-12"
        self.assertEqual(recommended_patch(row, result, issues), "지원 중인 계열로 전환 검토 · 호환성 검토 필요")

    def test_presentation_uses_kst_elapsed_duration_and_separates_api_sources(self):
        row, result = fixture()
        issue = advisories(result)[0]
        issue.links.extend([OSV + "/", "https://pypi.org/project/django/", SOURCE])
        self.assertEqual(advisory_urls(issue), [CVE, OSV])
        self.assertIn(GHSA, issue.links)
        sources = dict(reference_rows(row, result))
        self.assertEqual(sources["보안 취약점"][0].url, "https://pypi.org/project/django/5.1.4/")
        self.assertEqual(sources["보안 취약점"][0].fetched_from, SOURCE)
        self.assertEqual(sources["버전 및 배포 정보"][0].url, "https://pypi.org/project/django/")
        self.assertEqual(sources["기술지원 일정"][0].url, DJANGO)
        self.assertEqual(local_time("2026-12-11T23:30:00+00:00"), "2026-12-12 08:30:00 KST")
        self.assertEqual(local_time("2026-12-12T08:30:00"), "-")
        self.assertEqual(date_label("December 3, 2025"), "2025.12.03")
        self.assertEqual(date_label("September 2029"), "2029.09")
        self.assertEqual(date_label("2027-04-24"), "2027.04.24")

        now = datetime(2025, 12, 10, 1, 39, tzinfo=timezone.utc)
        recent, method, elapsed, state = lookup_status(result, False, now)
        self.assertEqual((recent, method, elapsed, state),
                         ("2025-12-09 10:40:00 KST", "저장된 보안정보 사용", "0일", "정상"))
        result.failed = ("release", "security")
        _, method, elapsed, state = lookup_status(result, True, datetime(2026, 1, 10, tzinfo=timezone.utc))
        self.assertEqual((method, elapsed), ("저장된 보안정보 사용", "31일"))
        self.assertIn("최근 조회 실패 (버전·보안)", state)
        self.assertIn("30일 경과", state)

    def test_clipboard_text_excludes_local_identifiers_and_keeps_public_facts(self):
        row, result = fixture()
        with patch("sysmgr.ui.views.patch_detail.socket.gethostname", return_value="PC-SECRET"):
            copied = analysis_text(row, result, False)
        for blocked in ("PRIVATE-DEMO", "PC-SECRET", "10.8.0.1", r"D:\business", "xyz123", "ops@company.example",
                        "GHSA-", "github.com", "PYSEC-2025-42"):
            self.assertNotIn(blocked, copied)
        for public in ("현재 버전: 5.1.4", "5.1.9", "CVSS v3.1 높음 8.1", "CVSS v4.0 중간 6.1",
                       CVE, OSV, "가상환경 Python 버전: 3.13.14", "동일 계열 보안 수정 버전", "권장 패치 및 조치",
                       "지원 중인 계열로 전환 검토", "2025.12.03", "설치파일 있음(범용)"):
            self.assertIn(public, copied)

    def test_tk_tabs_details_links_clipboard_scroll_and_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ConfigStore(Path(tmp) / "config.json")
            original = AppConfig(manual_projects=[r"D:\scratch\test-registration"])
            store.save(original)
            root = tk.Tk()
            try:
                win = MainWindow(root, auto_scan=False, config_store=store)
                win.nav_buttons["patches"].invoke()
                view = win.patch_view
                tab_titles, positions = [], []
                for tab in view.notebook.tabs():
                    view.notebook.select(tab)
                    root.update()
                    tab_titles.append(view.notebook.tab(tab, "text"))
                    positions.append(root.nametowidget(tab).winfo_y())
                self.assertEqual(tab_titles, ["공통 설치환경", "개별 프로젝트", "보안패치 안내"])
                self.assertEqual(len(set(positions)), 1)
                style = ttk.Style(root)
                self.assertEqual(style.lookup("Patch.TNotebook.Tab", "background", ("selected",)), COLORS["primary"])
                self.assertEqual(style.lookup("Patch.TNotebook.Tab", "foreground", ("selected",)), "#FFFFFF")
                self.assertEqual(style.lookup("Patch.TNotebook.Tab", "padding", ("selected",)),
                                 style.lookup("Patch.TNotebook.Tab", "padding", ("!selected",)))
                for number, (_, _, prompt) in enumerate(STEPS, start=1):
                    button = next(child for child in walk(view.guide)
                                  if isinstance(child, ttk.Button) and f"STEP {number:02d}" in child.cget("text"))
                    button.invoke()
                    self.assertEqual(root.clipboard_get(), prompt)
                with patch("sysmgr.ui.views.patch_guide.webbrowser.open") as browser:
                    button = next(child for child in walk(view.guide)
                                  if isinstance(child, ttk.Button) and child.cget("text") == "ChatGPT 바로가기")
                    button.invoke()
                    browser.assert_called_once_with("https://chatgpt.com/")
                row, result = fixture()
                view.results[row.key] = result
                detail = view.show_details(row)
                detail.geometry("820x410")
                root.update()
                labels = list(walk(detail))
                visible = "\n".join(child.cget("text") for child in labels if isinstance(child, tk.Label))
                self.assertIn("취약점 해당 버전", visible)
                self.assertIn("2025.12.03", visible)
                self.assertIn("권장 패치 및 조치", visible)
                self.assertNotIn("GHSA-", visible)
                self.assertTrue(any(isinstance(child, ttk.Separator) and str(child.cget("orient")) == "vertical"
                                    for child in labels))
                scroll = next(child for child in labels if hasattr(child, "v_scroll"))
                self.assertTrue(scroll.v_scroll.winfo_ismapped())
                scroll.canvas.yview_moveto(1)
                root.update()
                with patch("sysmgr.ui.views.patch_detail.webbrowser.open") as browser:
                    links = [child for child in labels if isinstance(child, LinkLabel)]
                    self.assertFalse(any("github" in child.url for child in links))
                    link = next(child for child in links if child.url == OSV)
                    self.assertEqual(link.tip_text, OSV)
                    link.open()
                    browser.assert_called_once_with(OSV)
                copy = next(child for child in labels if isinstance(child, ttk.Button)
                            and child.cget("text") == "AI 분석용 정보 복사")
                self.assertTrue(copy.winfo_ismapped())
                copy.invoke()
                self.assertNotIn(row.project, root.clipboard_get())
            finally:
                root.destroy()
            root = tk.Tk()
            try:
                restarted = MainWindow(root, auto_scan=False, config_store=store)
                self.assertEqual(restarted.app_config, original)
            finally:
                root.destroy()
