"""패치 판정, 공식 출처 처리, 오프라인 자료 및 화면 동작 검증."""

import json
import tempfile
import threading
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import URLError

from sysmgr.core.config_store import ConfigStore
from sysmgr.core.models import INSTALLED, NOT_INSTALLED, UNKNOWN, DevEnvItem, LibraryItem, ProjectInfo, ScanSnapshot
from sysmgr.services.patch_service import (
    DJANGO, NVD_API, POSTGRES, PYTHON, PYTHON_SUPPORT, UNCHECKED,
    LookupResult, PatchCache, PatchLookup, ResultPart, make_key, product_rows,
)
from sysmgr.services.patch_service import NODE_SUPPORT
from sysmgr.ui.main_window import MainWindow
from sysmgr.ui.views.patch_view import ALL_FILTER, END_OF_SUPPORT, GENERAL_UPDATE, PATCH_NEEDED, UNKNOWN_FILTER


def table(*rows):
    return "<table>" + "".join("<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows) + "</table>"


def fixture():
    return ScanSnapshot(dev_envs=[
        DevEnvItem("Runtime", "Python", True, INSTALLED, "3.13.14", r"C:\test\Python"),
        DevEnvItem("Database", "PostgreSQL", True, INSTALLED, "17.10", registered_version="17.10-2"),
        DevEnvItem("Runtime", "Python", True, INSTALLED, "3.15.0", is_tool_runtime=True),
        DevEnvItem("Server", "Java", False, NOT_INSTALLED),
        DevEnvItem("Runtime", "Node.js", False, UNKNOWN),
    ], projects=[
        ProjectInfo("가상 프로젝트 A", r"C:\private\one", venv_path=r"C:\private\one\.venv",
                    libraries=[LibraryItem("Django", "5.1.4"), LibraryItem("private-internal", "1.0")]),
        ProjectInfo("가상 프로젝트 B", r"C:\private\two", venv_path=r"C:\private\two\.venv",
                    libraries=[LibraryItem("django", "5.1.4")]),
        ProjectInfo("가상환경 없음", r"C:\private\three", libraries=[LibraryItem("Django", "5.1.4")]),
    ])


class PatchServiceTests(unittest.TestCase):
    def test_node_support_uses_the_official_node_site_without_github(self):
        key = make_key("node", "Node.js", "25.1.0")
        source = table(("<span>v</span><span>25</span>", "-", "Oct 15, 2025", "Mar 31, 2026", "EOL"),
                       ("<span>v</span><span>24</span>", "Krypton", "May 06, 2025", "Dec 07, 2026", "LTS"))
        fetch = Mock(return_value=source)
        lookup = PatchLookup(threading.Event(), fetch)
        result = lookup.node_support(key, NODE_SUPPORT)
        self.assertEqual(result, {"status": "지원 종료", "supported_series": {"24": ""}})
        self.assertEqual(next(part for part in lookup.sources(key) if part[0] == "support")[1], NODE_SUPPORT)
        fetch.assert_called_once_with(NODE_SUPPORT, "text/html")

    def test_postgres_uses_actual_version_and_separates_security_and_support(self):
        policy = table(("18", "18.2", "Yes", "-", "-"), ("17", "17.12", "Yes", "-", "-"),
                       ("14", "14.20", "No", "-", "November 12, 2026"))
        advisories = table(("CVE-2026-1234", "18, 17", "18.2, 17.11", "core server 7.5", "공식 요약"),
                           ("CVE-2026-1235", "17", "17.9"))
        fetch = Mock(side_effect=lambda url, _: policy if url.endswith("versioning/") else advisories)
        pg = product_rows(fixture())[1]
        lookup = PatchLookup(threading.Event(), fetch)
        result = lookup.lookup(pg.key)
        self.assertEqual((pg.key.version, pg.registered), ("17.10", "17.10-2"))
        self.assertEqual(result.value("release", "patch"), "17.12")
        self.assertEqual(result.value("release", "latest"), "18.2")
        self.assertEqual(result.value("security", "same_series_fix"), "17.11")
        self.assertEqual([x["identifier"] for x in result.value("security", "findings")], ["CVE-2026-1234"])
        finding = result.value("security", "findings")[0]
        self.assertEqual(finding["fixed"], ("18.2", "17.11"))
        self.assertEqual(finding["severity"], ("CVSS v3 높음 7.5",))
        self.assertEqual(finding["description"], "공식 요약")
        self.assertEqual(result.flags(pg.key), ("보안 패치 필요", "상위 계열 있음"))
        older = lookup.lookup(make_key("postgres", "PostgreSQL", "14.20"))
        self.assertIn("지원 종료", older.flags(make_key("postgres", "PostgreSQL", "14.20")))
        self.assertEqual(fetch.call_count, 2)

    def test_pypi_filters_prereleases_and_yanked_and_deduplicates_public_lookups(self):
        files = [{"filename": f"django-{v}-py3-none-any.whl", "yanked": v == "5.1.12",
                  "upload-time": "2025-12-08T00:00:00Z"}
                 for v in ("5.1.9", "5.1.10", "5.1.12", "5.2", "6.0rc1")]
        version_info = {"info": {"name": "Django", "version": "5.1.4"}, "vulnerabilities": []}
        support = table(("Release Series", "Latest Release", "End of mainstream support", "End of extended support"),
                        ("5.1", "5.1.10", "-", "December 1, 2025"))
        fetch = Mock(side_effect=lambda url, _: support if url == DJANGO else
                     json.dumps({"name": "django", "files": files} if "/simple/" in url else version_info))
        results = {}
        rows = product_rows(fixture())
        self.assertEqual(len(rows), 5)
        keys = [row.key for row in rows if row.project]
        PatchLookup(threading.Event(), fetch).run(keys, Mock(), lambda _, __, key, value: results.update({key: value}))
        key = keys[0]
        self.assertEqual(len(results), 2)
        self.assertEqual(fetch.call_count, 3)
        self.assertEqual(results[key].value("release", "patch"), "5.1.10")
        self.assertEqual(results[key].value("release", "latest"), "5.2")
        self.assertEqual(results[key].value("release", "windows_patch"), "범용 휠 있음")
        self.assertEqual(results[key].value("release", "released_patch"), "2025-12-08T00:00:00Z")
        self.assertEqual(results[key].flags(key), ("일반 업데이트 있음", "상위 계열 있음", "지원 종료"))
        for call in fetch.call_args_list:
            self.assertNotIn("private", call.args[0])
            self.assertNotIn("가상", call.args[0])

    def test_pypi_advisory_uses_installed_version_and_separates_higher_series_fix(self):
        key = make_key("pypi", "waitress", "3.0.1")
        payload = {"info": {"name": "waitress", "version": "3.0.1"}, "vulnerabilities": [
            {"id": "example", "aliases": ["CVE-2026-2222"], "fixed_in": ["4.0.1"], "withdrawn": None},
            {"id": "withdrawn", "fixed_in": ["3.0.2"], "withdrawn": "2026-01-01"},
        ]}
        result = PatchLookup(threading.Event(), Mock(return_value=json.dumps(payload))).pypi_security(key, "fixture")
        self.assertEqual(result["same_series_fix"], "")
        self.assertEqual(result["higher_series_fix"], "4.0.1")
        self.assertEqual(result["findings"][0]["identifier"], "CVE-2026-2222")

    def test_python_security_and_source_only_release(self):
        key = make_key("python", "Python", "3.13.14")
        match = {"vulnerable": True, "criteria": "cpe:2.3:a:python:python:*:*:*:*:*:*:*:*",
                 "versionStartIncluding": "3.13.0", "versionEndExcluding": "3.13.15"}
        cve_data = {"totalResults": 2, "vulnerabilities": [
            {"cve": {"id": "CVE-2026-4321", "configurations": [{"nodes": [{"operator": "OR", "cpeMatch": [match]}]}]}},
            {"cve": {"id": "CVE-2026-4322", "configurations": [{"operator": "AND", "nodes": [
                {"operator": "OR", "cpeMatch": [match]}]}]}},
        ]}
        docs = {
            f"{PYTHON}/downloads/": "Python 3.13.15 <b>Python 3.14.1</b> Python 3.15.0a1",
            PYTHON_SUPPORT: table(("3.13", "PEP", "security", "2024-10", "2029-10")),
            f"{PYTHON}/downloads/release/python-31315/": "<h2>No installers</h2>",
            f"{PYTHON}/downloads/release/python-3141/": "Windows installer (64-bit)",
        }
        fetch = Mock(side_effect=lambda url, _: json.dumps(cve_data) if url.startswith(NVD_API) else docs[url])
        result = PatchLookup(threading.Event(), fetch).lookup(key)
        self.assertFalse(result.failed)
        self.assertEqual(result.value("security", "same_series_fix"), "3.13.15")
        self.assertEqual(result.value("security", "coverage"), UNCHECKED)
        self.assertEqual(result.value("artifact_patch", "windows"), "Windows 설치 파일 없음")
        self.assertEqual(result.value("artifact_latest", "windows"), "Windows 설치 파일 있음")
        self.assertEqual(len(result.value("security", "findings")), 1)

    def test_offline_retains_timestamp_and_cancel_skips_remaining_requests(self):
        key = make_key("postgres", "PostgreSQL", "17.10")
        part = ResultPart("2026-12-09T05:10:00+00:00", POSTGRES, {"patch": "17.11", "latest": "18.1"})
        fetch = Mock(side_effect=URLError("offline"))
        result = PatchLookup(threading.Event(), fetch).lookup(key)
        self.assertEqual(set(result.failed), {"release", "support", "security"})
        self.assertEqual(fetch.call_count, 2)
        with tempfile.TemporaryDirectory() as tmp:
            cache = PatchCache(Path(tmp) / "patch_cache.json")
            cache.merge({key: LookupResult({"release": part})})
            cache.merge({key: result})
            updated = ResultPart("2026-12-10T05:10:00+00:00", POSTGRES, {"status": "지원 중"})
            cache.merge({key: LookupResult({"support": updated}, ("release",))})
            saved = cache.load()[key]
            self.assertEqual(saved.parts["release"], part)
            self.assertEqual(saved.checked_at, updated.checked_at)
            self.assertEqual(saved.failed, ("release",))
        stop = threading.Event()
        completed = Mock()
        fetch = Mock(side_effect=lambda *_: stop.set() or "")
        PatchLookup(stop, fetch).run([key, make_key("python", "Python", "3.13.14")], Mock(), completed)
        fetch.assert_called_once()
        completed.assert_not_called()


class PatchGuiTests(unittest.TestCase):
    def test_patch_view_selects_only_visible_rows_and_displays_cached_failures(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = tk.Tk()
            root.withdraw()
            try:
                config = ConfigStore(Path(tmp) / "config.json")
                window = MainWindow(root, auto_scan=False, config_store=config)
                view = window.patch_view
                key = product_rows(fixture())[1].key
                saved = ResultPart("2026-12-09T01:40:00+00:00", POSTGRES, {"patch": "17.11", "latest": "18.1"})
                view.results[key] = LookupResult({
                    "release": saved,
                    "security": ResultPart(saved.checked_at, POSTGRES, {"same_series_fix": "17.11"}),
                    "support": ResultPart(saved.checked_at, POSTGRES, {"status": "지원 종료"}),
                })
                window.apply_snapshot(fixture())
                window.nav_buttons["patches"].invoke()
                self.assertEqual(view.status_filter.get(), PATCH_NEEDED)
                self.assertEqual(len(view.common.tree.get_children()), 1)
                self.assertEqual(len(view.projects.tree.get_children()), 0)
                view.status_filter.set(ALL_FILTER)
                self.assertEqual(len(view.common.tree.get_children()), 2)
                self.assertEqual(len(view.projects.tree.get_children()), 3)
                view.common.toggle_visible_heading()
                view.common.search.set("PostgreSQL")
                self.assertEqual([row.key for row in view.common.selected_rows()], [key])
                self.assertEqual(view.selection_text.get(), "1건 선택")
                with patch("sysmgr.ui.views.patch_view.PatchLookup") as lookup:
                    def offline(keys, _progress, done):
                        self.assertEqual(keys, [key])
                        done(1, 1, key, LookupResult(failed=("release",)))

                    lookup.return_value.run.side_effect = offline
                    self.assertEqual(lookup.call_count, 0)
                    view.query_btn.invoke()
                    until = threading.Event()
                    timeout = root.after(1000, until.set)
                    while view.stop_signal is not None and not until.is_set():
                        root.tk.dooneevent(0)
                    root.after_cancel(timeout)
                    self.assertIsNone(view.stop_signal)
                    iid, = view.common.tree.get_children()
                    self.assertIn("이전 자료", view.common.tree.set(iid, "status"))
                    status = view.common.tree.set(iid, "status")
                    self.assertGreaterEqual(view.common.tree.column("status", "minwidth"),
                                            view.common.status_font.measure(status))
                    self.assertEqual(view.common.tree.heading("actual", "text"), "현재 버전")
                    self.assertNotIn("registered", view.common.tree["columns"])
                    self.assertNotEqual(view.common.tree.set(iid, "checked_at"), "-")
                    self.assertIn("실패", view.status.get())
                    lookup.assert_called_once()
                self.assertFalse(config.config_path.exists())
            finally:
                root.destroy()

    def test_filters_counts_and_full_query_include_hidden_products(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = tk.Tk()
            root.withdraw()
            try:
                window = MainWindow(root, auto_scan=False, config_store=ConfigStore(Path(tmp) / "config.json"))
                view = window.patch_view
                snapshot = fixture()
                python, postgres, django, private, _duplicate = product_rows(snapshot)
                window.apply_snapshot(snapshot)
                self.assertIn("아직 보안 정보를 조회하지 않았습니다", view.common.empty_text.get())
                self.assertIn("미확인 1건", view.summary_text.get())
                self.assertIn("미조회 4건", view.summary_text.get())
                self.assertFalse(view.query_all_btn.instate(["disabled"]))
                view.common.search.set("없는 제품")
                with patch("sysmgr.ui.views.patch_view.PatchLookup") as lookup:
                    requests = []
                    def run(keys, _progress, done):
                        requests.extend(keys)
                        for index, key in enumerate(keys, start=1):
                            done(index, len(keys), key, LookupResult(failed=("security",)))

                    lookup.return_value.run.side_effect = run
                    view.query_all_btn.invoke()
                    deadline = threading.Event()
                    timeout = root.after(1000, deadline.set)
                    while view.stop_signal is not None and not deadline.is_set():
                        root.tk.dooneevent(0)
                    root.after_cancel(timeout)
                    self.assertIsNone(view.stop_signal)
                    self.assertEqual(requests, [python.key, postgres.key, django.key])
                    self.assertNotIn(private.key, requests)
                self.assertIn("미확인 5건", view.summary_text.get())
                self.assertIn("미조회 0건", view.summary_text.get())
                self.assertIn("미확인·미조회 항목이 남아 있습니다", view.common.empty_text.get())

                now = "2026-12-09T01:40:00+00:00"
                known = ResultPart(now, "fixture", {"coverage": "확인", "findings": []})
                view.results[python.key] = LookupResult({
                    "release": ResultPart(now, "fixture", {"patch": "3.13.15", "latest": "3.14.1"}),
                    "security": known,
                })
                view.results[postgres.key] = LookupResult({
                    "release": ResultPart(now, "fixture", {"patch": "17.10", "latest": "17.10"}),
                    "security": known,
                    "support": ResultPart(now, "fixture", {"status": "지원 종료"}),
                })
                view.common.search.set("")
                view.refresh_results()
                self.assertIn("조회 결과 보안 패치가 필요한 항목이 없습니다", view.common.empty_text.get())
                self.assertIn("지원 종료 1건", view.summary_text.get())

                def products(tab):
                    return [tab.tree.set(iid, "product") for iid in tab.tree.get_children()]

                for mode, common, projects in (
                    (GENERAL_UPDATE, ["Python"], []),
                    (END_OF_SUPPORT, ["PostgreSQL"], []),
                    (UNKNOWN_FILTER, [], ["Django", "private-internal", "django"]),
                    (ALL_FILTER, ["Python", "PostgreSQL"], ["Django", "private-internal", "django"]),
                ):
                    view.status_filter.set(mode)
                    self.assertEqual(products(view.common), common)
                    self.assertEqual(products(view.projects), projects)

                view.results[postgres.key].failed = ("security",)
                view.refresh_results()
                status = view.common.tree.set(view.common.tree.get_children()[1], "status")
                self.assertNotIn("최신 상태", status)
                self.assertIn("일부 보안정보 미확인", status)

                view.results[django.key] = LookupResult({"security": ResultPart(
                    now, "fixture", {"coverage": "확인", "findings": [{"identifier": "CVE-test"}],
                                     "higher_series_fix": "5.2.1"},
                )})
                view.status_filter.set(PATCH_NEEDED)
                self.assertEqual(products(view.projects), ["Django", "django"])
                self.assertIn("보안 패치 필요 2건", view.summary_text.get())
                project_id = view.projects.tree.get_children()[0]
                self.assertIn("상위 계열 보안 수정", view.projects.tree.set(project_id, "status"))
            finally:
                root.destroy()
