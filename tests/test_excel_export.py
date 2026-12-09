"""엑셀 6개 시트 저장 기능 검증 테스트."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from openpyxl import load_workbook

from sysmgr.core.models import (
    INSTALLED,
    DevEnvItem,
    DiskInfo,
    InstalledAppItem,
    LibraryItem,
    ProjectInfo,
    ScanSnapshot,
    SystemInfo,
    WindowsUpdateItem,
)
from sysmgr.exporters.excel_exporter import export_snapshot_to_excel


class TestExcelExport(unittest.TestCase):
    def test_export_six_sheets(self) -> None:
        snapshot = ScanSnapshot(
            collected_at="2026-12-06 20:50:00",
            app_version="1.0.0",
            system_info=SystemInfo(
                hostname="TEST-PC",
                os_name="Microsoft Windows 11 Pro",
                os_version="10.0.22631 (23H2)",
                os_build="22631.4460",
                architecture="64비트",
                cpu_name="Test CPU",
                cpu_cores_physical=8,
                cpu_cores_logical=16,
                memory_total_bytes=16 * 1024**3,
                memory_used_bytes=8 * 1024**3,
                memory_percent=50.0,
                uptime_seconds=3660,
                uptime_text="1시간 1분",
                boot_time_text="2026-12-06 19:49:00",
                disks=[DiskInfo("C:\\", "C:\\", "NTFS", 500 * 1024**3, 200 * 1024**3, 300 * 1024**3, 40.0, "정상")],
            ),
            updates=[WindowsUpdateItem("KB5048685", "Security Update", "2026-12-01", "Win32_QuickFixEngineering")],
            installed_apps=[InstalledAppItem("Git", "2.47.0", "The Git Development Community", "2026-10-01", r"C:\Program Files\Git", "64-bit")],
            dev_envs=[
                DevEnvItem("Python", "Python", True, INSTALLED, "3.13.14", r"C:\Python313\python.exe"),
                DevEnvItem("Database", "PostgreSQL", True, INSTALLED, "17.10", registered_version="17.10-2"),
            ],
            projects=[
                ProjectInfo(
                    name="portal",
                    path=r"D:\apps\portal",
                    registration_type="자동 검색",
                    project_type="Django 프로젝트",
                    python_version="3.13.14",
                    python_path=r"D:\apps\portal\.venv\Scripts\python.exe",
                    venv_path=r"D:\apps\portal\.venv",
                    django_version="5.1.4",
                    waitress_version="3.0.2",
                    libraries=[LibraryItem("Django", "5.1.4"), LibraryItem("waitress", "3.0.2")],
                    library_count=2,
                )
            ],
        )

        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "report.xlsx"
            export_snapshot_to_excel(snapshot, out_path)
            self.assertTrue(out_path.exists())

            wb = load_workbook(out_path)
            self.assertEqual(
                wb.sheetnames,
                [
                    "시스템 정보",
                    "Windows 업데이트",
                    "설치 프로그램",
                    "개발환경",
                    "프로젝트 정보",
                    "프로젝트별 라이브러리",
                ],
            )
            self.assertEqual(wb["Windows 업데이트"]["A2"].value, "KB5048685")
            self.assertEqual(wb["설치 프로그램"]["A2"].value, "Git")
            self.assertEqual(wb["개발환경"]["B2"].value, "Python")
            self.assertEqual([wb["개발환경"].cell(1, col).value for col in (4, 5)], ["실제 버전", "설치 등록 버전"])
            self.assertEqual([wb["개발환경"].cell(3, col).value for col in (4, 5)], ["17.10", "17.10-2"])
            self.assertEqual(wb["개발환경"]["E2"].value, "-")
            self.assertEqual(wb["프로젝트 정보"]["A2"].value, "portal")
            self.assertEqual(wb["프로젝트별 라이브러리"].max_row, 3)


if __name__ == "__main__":
    unittest.main()
