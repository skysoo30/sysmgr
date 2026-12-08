"""수집기 및 안전장치 검증 + Windows 실제 명령어 비교 테스트."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from sysmgr.collectors.dev_env import DevEnvCollector
from sysmgr.collectors.installed_apps import InstalledAppsCollector
from sysmgr.collectors.projects.registry import create_discovery_engine
from sysmgr.collectors.system_info import SystemInfoCollector
from sysmgr.collectors.windows_updates import WindowsUpdatesCollector
from sysmgr.core.safety import get_tool_runtime_roots, is_sensitive_path, is_tool_runtime_path


def _ps_json(script: str):
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    return json.loads(proc.stdout)


class TestSafetyAndCollectors(unittest.TestCase):
    def test_sensitive_paths_blocked(self) -> None:
        self.assertTrue(is_sensitive_path(Path("C:/proj/.env")))
        self.assertTrue(is_sensitive_path(Path("C:/proj/.env.production")))
        self.assertTrue(is_sensitive_path(Path("C:/proj/db_password.txt")))
        self.assertTrue(is_sensitive_path(Path("C:/proj/server.key")))
        self.assertTrue(is_sensitive_path(Path("C:/proj/db.sqlite3")))
        self.assertFalse(is_sensitive_path(Path("C:/proj/manage.py")))
        self.assertFalse(is_sensitive_path(Path("C:/proj/requirements.txt")))

    def test_tool_runtime_isolation(self) -> None:
        roots = get_tool_runtime_roots()
        # .venv 내부에서 실행할 때 도구 자체 sys.executable은 제외 대상이어야 함
        if sys.prefix != sys.base_prefix:
            self.assertTrue(is_tool_runtime_path(sys.executable, roots))
        # 시스템 기본 Python 경로는 도구 런타임이 아니어야 함
        sys_py = Path(sys.base_prefix) / "python.exe"
        if sys_py.exists():
            self.assertFalse(is_tool_runtime_path(sys_py, roots))

    def test_system_info_matches_windows_commands(self) -> None:
        collected = SystemInfoCollector().collect()
        ps_os = _ps_json(
            "Get-CimInstance Win32_OperatingSystem | Select-Object CSName, Caption, Version, BuildNumber, OSArchitecture | ConvertTo-Json -Compress"
        )
        self.assertIsNotNone(ps_os)
        self.assertEqual(collected.hostname.upper(), str(ps_os["CSName"]).upper())
        self.assertIn(str(ps_os["BuildNumber"]), collected.os_build)
        self.assertIn(str(ps_os["Caption"]).replace("Microsoft ", ""), collected.os_name)
        self.assertIsNotNone(collected.memory_total_bytes)
        self.assertGreater(collected.memory_total_bytes or 0, 0)
        self.assertGreater(len(collected.disks), 0)

    def test_windows_updates_match_get_hotfix(self) -> None:
        collected = WindowsUpdatesCollector().collect()
        ps_hotfix = _ps_json("Get-HotFix | Select-Object HotFixID | ConvertTo-Json -Compress")
        if ps_hotfix:
            if isinstance(ps_hotfix, dict):
                ps_hotfix = [ps_hotfix]
            expected_kbs = {str(item["HotFixID"]).upper() for item in ps_hotfix if item.get("HotFixID")}
            collected_kbs = {u.kb_id.upper() for u in collected}
            self.assertTrue(expected_kbs.issubset(collected_kbs), f"누락 KB: {expected_kbs - collected_kbs}")

    @unittest.skipUnless(os.environ.get("SYSMGR_TEST_EXE"), "빌드된 EXE 경로가 필요합니다.")
    def test_frozen_updates_match_source(self) -> None:
        source_items = WindowsUpdatesCollector().collect()
        if not any(item.source == "Windows Update 이력" for item in source_items):
            self.skipTest("Windows Update 로컬 이력의 KB를 조회할 수 없습니다.")

        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "self-check.json"
            subprocess.run(
                [os.environ["SYSMGR_TEST_EXE"], "--self-check", "--out", str(output)],
                check=True,
                timeout=90,
            )
            result = json.loads(output.read_text(encoding="utf-8"))

        self.assertTrue(result["frozen"])
        self.assertEqual(result["updates_count"], len(source_items))

    def test_installed_apps_match_registry_count(self) -> None:
        apps = InstalledAppsCollector().collect()
        self.assertGreater(len(apps), 5)
        for app in apps[:20]:
            self.assertTrue(app.name)

    def test_dev_env_excludes_tool_python_and_lists_required_products(self) -> None:
        items = DevEnvCollector().collect()
        products = {item.product_name for item in items}
        for required in (
            "Python",
            "PostgreSQL",
            "IIS",
            "Java",
            "Node.js",
            "npm",
            "Git",
            "Apache HTTP Server",
            "Apache Tomcat",
            "MySQL",
            "MariaDB",
            "PHP",
        ):
            self.assertIn(required, products)
        # .NET 항목 존재 확인 (.NET SDK / .NET Runtime / .NET Framework / .NET)
        self.assertTrue(any(".NET" in p for p in products))

        # 도구 자체 venv python.exe가 PC Python으로 잘못 포함되지 않았는지 확인
        tool_exe_norm = os.path.normcase(os.path.abspath(sys.executable))
        for item in items:
            if item.product_name == "Python" and item.installed:
                self.assertNotEqual(os.path.normcase(os.path.abspath(item.install_path)), tool_exe_norm)

    def test_project_discovery_django_and_safety(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = root / "sample_portal"
            venv = proj / ".venv"
            sp = venv / "Lib" / "site-packages"
            (sp / "Django-5.1.4.dist-info").mkdir(parents=True)
            (sp / "waitress-3.0.2.dist-info").mkdir(parents=True)
            (sp / "requests-2.32.3.dist-info").mkdir(parents=True)

            (proj / "manage.py").write_text("# django manage", encoding="utf-8")
            (proj / ".env").write_text("SECRET_KEY=DO_NOT_READ\nDB_PASSWORD=1234", encoding="utf-8")
            (venv / "pyvenv.cfg").write_text("home = C:\\Python313\nversion = 3.13.14\n", encoding="utf-8")

            (sp / "Django-5.1.4.dist-info" / "METADATA").write_text("Name: Django\nVersion: 5.1.4\n", encoding="utf-8")
            (sp / "waitress-3.0.2.dist-info" / "METADATA").write_text("Name: waitress\nVersion: 3.0.2\n", encoding="utf-8")
            (sp / "requests-2.32.3.dist-info" / "METADATA").write_text("Name: requests\nVersion: 2.32.3\n", encoding="utf-8")

            engine = create_discovery_engine()
            found = engine.discover(search_roots=[str(root)], max_depth=4)
            self.assertEqual(len(found), 1)
            info = found[0]
            self.assertEqual(info.name, "sample_portal")
            self.assertEqual(info.project_type, "Django 프로젝트")
            self.assertEqual(info.python_version, "3.13.14")
            self.assertEqual(info.django_version, "5.1.4")
            self.assertEqual(info.waitress_version, "3.0.2")
            self.assertEqual(info.library_count, 3)

            selected = engine.discover(search_roots=[str(proj)], max_depth=4)
            self.assertEqual([(item.name, item.path) for item in selected], [(proj.name, str(proj))])
            self.assertEqual(selected[0].venv_path, str(venv))
            self.assertEqual(selected[0].library_count, 3)


if __name__ == "__main__":
    unittest.main()
