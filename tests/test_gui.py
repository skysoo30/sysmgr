"""Tkinter GUI 렌더링, 검색, 정렬, 복사, 프로젝트 펼치기/접기 테스트."""

from __future__ import annotations

import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from tkinter import font
from unittest.mock import patch

from sysmgr.core.config_store import ConfigStore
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
from sysmgr.ui.main_window import MainWindow


class TestGuiSmoke(unittest.TestCase):
    def test_gui_views_sort_search_copy_and_accordion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_store = ConfigStore(Path(tmp) / "config.json")
            root = tk.Tk()
            root.withdraw()
            try:
                win = MainWindow(root, auto_scan=False, config_store=cfg_store)
                snapshot = ScanSnapshot(
                    collected_at="2026-12-06 20:55:00",
                    app_version="1.0.0",
                    system_info=SystemInfo(
                        hostname="TEST-HOST",
                        os_name="Microsoft Windows 11 Pro",
                        os_version="10.0.22631",
                        os_build="22631",
                        architecture="64비트",
                        cpu_name="Test CPU",
                        cpu_cores_physical=4,
                        cpu_cores_logical=8,
                        memory_total_bytes=8 * 1024**3,
                        memory_used_bytes=4 * 1024**3,
                        memory_percent=50.0,
                        uptime_seconds=1200,
                        uptime_text="20분",
                        boot_time_text="2026-12-06 20:35:00",
                        disks=[DiskInfo("C:\\", "C:\\", "NTFS", 100 * 1024**3, 40 * 1024**3, 60 * 1024**3, 40.0)],
                    ),
                    updates=[
                        WindowsUpdateItem("KB1000002", "Update B", "2026-12-02", "WMI"),
                        WindowsUpdateItem("KB1000001", "Update A", "2026-11-01", "WMI"),
                    ],
                    installed_apps=[
                        InstalledAppItem("Zebra App", "2.0", "Vendor Z", "2026-01-01", "C:\\Z", "64-bit"),
                        InstalledAppItem("Alpha App", "1.0", "Vendor A", "2026-02-01", "C:\\A", "64-bit"),
                    ],
                    dev_envs=[
                        DevEnvItem("Python", "Python", True, INSTALLED, "3.13.14", r"C:\Python313\python.exe"),
                    ],
                    projects=[
                        ProjectInfo(
                            name="demo_django",
                            path=r"D:\demo_django",
                            registration_type="수동 등록",
                            project_type="Django 프로젝트",
                            python_version="3.13.14",
                            python_path=r"D:\demo_django\.venv\Scripts\python.exe",
                            venv_path=r"D:\demo_django\.venv",
                            django_version="5.1.4",
                            waitress_version="3.0.2",
                            libraries=[LibraryItem("Django", "5.1.4"), LibraryItem("waitress", "3.0.2")],
                            library_count=2,
                        )
                    ],
                )
                win.apply_snapshot(snapshot)
                root.update_idletasks()

                # 정렬 및 검색 테스트
                apps_table = win.views["updates_apps"].apps_table  # type: ignore[attr-defined]
                apps_table.sort_by("name")
                first_id = apps_table.tree.get_children()[0]
                self.assertEqual(apps_table.tree.item(first_id, "values")[0], "Alpha App")

                apps_table.search_var.set("Zebra")
                root.update_idletasks()
                self.assertEqual(len(apps_table.tree.get_children()), 1)

                copied_count = apps_table.copy_all()
                self.assertEqual(copied_count, 1)
                self.assertIn("Zebra App", root.clipboard_get())

                # 프로젝트 카드 펼치기/접기 테스트
                proj_view = win.views["projects"]  # type: ignore[attr-defined]
                self.assertEqual(len(proj_view._cards), 1)
                card = proj_view._cards[0]
                self.assertFalse(card._expanded)
                card.toggle()
                self.assertTrue(card._expanded)
                card.toggle()
                self.assertFalse(card._expanded)
            finally:
                root.destroy()


class TestGuiScanRegression(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.store = ConfigStore(self.folder / "config.json")
        self.root = tk.Tk()
        self.addCleanup(self.root.destroy)
        self.root.withdraw()
        self.win = MainWindow(self.root, auto_scan=False, config_store=self.store)
        self.projects = self.win.views["projects"]

    def wait_for_scan(self) -> None:
        def check() -> None:
            if self.win._is_busy:
                self.root.after(10, check)
            else:
                self.root.quit()

        deadline = self.root.after(3000, self.root.quit)
        self.root.after(0, check)
        self.root.mainloop()
        self.root.after_cancel(deadline)
        self.assertFalse(self.win._is_busy, "조회가 완료되지 않았습니다.")

    def assert_controls_recovered(self, has_snapshot: bool) -> None:
        self.assertEqual(self.win.progress_bar.winfo_manager(), "")
        self.assertFalse(self.win.refresh_btn.instate(["disabled"]))
        self.assertFalse(self.projects.scan_btn.instate(["disabled"]))
        self.assertEqual(self.win.export_btn.instate(["disabled"]), not has_snapshot)

    def test_project_search_and_path_add_remove(self) -> None:
        search_root = self.folder / "검색 대상"
        search_root.mkdir()
        manual = self.folder / "수동 프로젝트"
        manual.mkdir()
        (manual / "manage.py").touch()
        with patch("sysmgr.ui.views.projects_view.filedialog.askdirectory", return_value=str(search_root)):
            self.projects._add_search_folder()
        self.assertEqual(self.store.load().search_roots, [str(search_root)])

        with patch("sysmgr.ui.views.projects_view.filedialog.askdirectory", return_value=str(manual)):
            self.projects._add_manual_project()
        self.wait_for_scan()
        self.assertEqual(self.store.load().manual_projects, [str(manual)])
        self.assertEqual([project.path for project in self.win.snapshot.projects], [str(manual)])

        self.projects.scan_btn.invoke()
        self.assertEqual(self.win.progress_bar.winfo_manager(), "pack")
        self.wait_for_scan()
        self.assertIn("1건", self.win.status_var.get())
        self.assert_controls_recovered(has_snapshot=True)

        self.projects.roots_listbox.selection_set(0)
        self.projects._remove_search_root()
        self.assertEqual(self.store.load().search_roots, [])
        self.projects.manual_listbox.selection_set(0)
        self.projects._remove_manual_project()
        self.wait_for_scan()
        self.assertEqual(self.store.load().manual_projects, [])
        self.assertEqual(self.win.snapshot.projects, [])
        self.assert_controls_recovered(has_snapshot=True)

    def test_scan_errors_restore_controls_and_allow_retry(self) -> None:
        def fail(progress_cb, **_kwargs):
            progress_cb("조회 중", 1, 2)
            raise RuntimeError("시험용 오류")

        with patch.object(self.win.scan_service, "run_full_scan", side_effect=fail):
            self.win.refresh_btn.invoke()
            self.assertEqual(self.win.progress_bar.winfo_manager(), "pack")
            self.assertTrue(self.win.refresh_btn.instate(["disabled"]))
            self.wait_for_scan()
            self.assertIn("오류", self.win.status_var.get())
            self.assert_controls_recovered(has_snapshot=False)

        snapshot = ScanSnapshot(collected_at="2026-12-08 12:00:00", app_version="1.0.0")
        with patch.object(self.win.scan_service, "run_full_scan", return_value=snapshot):
            self.win.refresh_btn.invoke()
            self.wait_for_scan()
            self.assertIs(self.win.snapshot, snapshot)
            self.assertIn("완료", self.win.status_var.get())
            self.assert_controls_recovered(has_snapshot=True)

        with patch.object(self.win.scan_service, "run_project_scan", side_effect=fail):
            self.win.start_project_scan([], 4, [str(self.folder)])
            self.wait_for_scan()
            self.assertIs(self.win.snapshot, snapshot)
            self.assertIn("오류", self.win.status_var.get())
            self.assert_controls_recovered(has_snapshot=True)

    def test_cpu_card_wraps_at_minimum_window_width(self) -> None:
        self.root.geometry("1080x700")
        self.root.deiconify()
        view = self.win.views["system"]
        view.kpi_cpu["val"].set("물리 128코어 / 논리 256스레드")
        self.root.update()

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        label = next(
            w for w in descendants(view)
            if isinstance(w, tk.Label) and str(w.cget("textvariable")) == str(view.kpi_cpu["val"])
        )
        self.assertLess(int(label.cget("wraplength")), label.winfo_width())
        self.assertGreater(label.winfo_height(), font.Font(root=self.root, font=label.cget("font")).metrics("linespace"))


if __name__ == "__main__":
    unittest.main()
