"""Tkinter GUI 렌더링, 검색, 정렬, 복사, 프로젝트 펼치기/접기 테스트."""

from __future__ import annotations

import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from tkinter import font, ttk
from unittest.mock import patch

from sysmgr.core.config_store import ConfigStore
from sysmgr.core.models import (
    INSTALLED,
    NOT_INSTALLED,
    UNKNOWN,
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
from sysmgr.ui.widgets.scrollable_frame import ScrollableFrame


def descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from descendants(child)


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
                        DevEnvItem(
                            "Database", "PostgreSQL", True, INSTALLED, "17.10",
                            service_name="postgresql-test", registered_version="17.10-2",
                        ),
                        DevEnvItem("Runtime", "Java", False, NOT_INSTALLED),
                        DevEnvItem("Runtime", "Node.js", False, UNKNOWN, version=UNKNOWN),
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

                dev_view = win.views["dev_env"]
                dev_table = dev_view.table

                def shown_products():
                    return [dev_table.tree.set(row, "product") for row in dev_table.tree.get_children()]

                filters = {
                    button.cget("value"): button
                    for button in descendants(dev_view)
                    if isinstance(button, ttk.Radiobutton)
                }
                self.assertEqual(dev_view.filter_var.get(), "installed")
                self.assertEqual(shown_products(), ["Python", "PostgreSQL"])
                for mode, expected in (
                    ("all", ["Python", "PostgreSQL", "Java", "Node.js"]),
                    ("not_installed", ["Java"]),
                    ("service", ["PostgreSQL"]),
                    ("installed", ["Python", "PostgreSQL"]),
                ):
                    with self.subTest(mode=mode):
                        filters[mode].invoke()
                        self.assertEqual(shown_products(), expected)
                dev_table.search_var.set("17.10-2")
                row, = dev_table.tree.get_children()
                self.assertEqual(dev_table.tree.item(row, "values")[3:5], ("17.10", "17.10-2"))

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

        label = next(
            w for w in descendants(view)
            if isinstance(w, tk.Label) and str(w.cget("textvariable")) == str(view.kpi_cpu["val"])
        )
        self.assertLess(int(label.cget("wraplength")), label.winfo_width())
        self.assertGreater(label.winfo_height(), font.Font(root=self.root, font=label.cget("font")).metrics("linespace"))

    def test_drive_dialog_selection_cancel_and_duplicate_paths(self) -> None:
        self.root.deiconify()
        self.win.app_config.search_roots = ["c:/"]
        self.store.save(self.win.app_config)

        def open_dialog():
            with patch("sysmgr.ui.views.projects_view._get_available_drives", return_value=["C:\\", "D:\\", "E:\\", "F:\\"]):
                self.projects._pick_drive_dialog()
            return next(child for child in self.root.winfo_children() if isinstance(child, tk.Toplevel))

        dialog = open_dialog()
        controls = {w.cget("text"): w for w in descendants(dialog) if isinstance(w, (ttk.Button, ttk.Checkbutton))}
        self.assertTrue(controls["C:\\ (등록됨)"].instate(["disabled", "selected"]))
        self.assertTrue(controls["선택 추가"].instate(["disabled"]))
        controls["전체 선택"].invoke()
        self.assertTrue(all(controls[drive].instate(["selected"]) for drive in ("D:\\", "E:\\", "F:\\")))
        controls["전체 선택"].invoke()
        self.assertTrue(controls["선택 추가"].instate(["disabled"]))
        controls["D:\\"].invoke()
        controls["F:\\"].invoke()
        controls["선택 추가"].invoke()
        self.assertEqual(self.store.load().search_roots, ["c:/", "D:\\", "F:\\"])

        dialog = open_dialog()
        controls = {w.cget("text"): w for w in descendants(dialog) if isinstance(w, (ttk.Button, ttk.Checkbutton))}
        controls["전체 선택"].invoke()
        controls["취소"].invoke()
        self.assertEqual(self.store.load().search_roots, ["c:/", "D:\\", "F:\\"])

    def test_drive_dialog_layout_on_small_work_area_and_high_tk_scaling(self) -> None:
        self.root.geometry("1080x700+0+0")
        self.root.deiconify()
        self.root.update_idletasks()
        drives = [f"{letter}:\\" for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"]
        original_scaling = float(self.root.tk.call("tk", "scaling"))
        self.addCleanup(lambda: self.root.tk.call("tk", "scaling", original_scaling))
        for scaling, bounds in [(1.33, (0, 0, 1280, 900)), (2.67, (0, 0, 800, 460))]:
            with self.subTest(scaling=scaling):
                listed_drives = drives[:10] if scaling == 1.33 else drives
                self.root.tk.call("tk", "scaling", scaling)
                with patch("sysmgr.ui.views.projects_view._work_area", return_value=bounds), patch(
                    "sysmgr.ui.views.projects_view._get_available_drives", return_value=listed_drives
                ):
                    self.projects._pick_drive_dialog()
                dialog = next(child for child in self.root.winfo_children() if isinstance(child, tk.Toplevel))
                self.root.update()
                if scaling == 1.33:
                    self.assertAlmostEqual(
                        dialog.winfo_x() + dialog.winfo_width() / 2,
                        self.root.winfo_x() + self.root.winfo_width() / 2,
                        delta=2,
                    )
                    self.assertAlmostEqual(
                        dialog.winfo_y() + dialog.winfo_height() / 2,
                        self.root.winfo_y() + self.root.winfo_height() / 2,
                        delta=2,
                    )
                button_names = [w for w in descendants(dialog) if isinstance(w, ttk.Button)]
                self.assertEqual({w.cget("text") for w in button_names}, {"선택 추가", "취소"})
                for button in button_names:
                    self.assertTrue(button.winfo_ismapped())
                    self.assertGreaterEqual(button.winfo_height(), button.winfo_reqheight())
                    self.assertLessEqual(button.winfo_rooty() + button.winfo_height(), dialog.winfo_rooty() + dialog.winfo_height())
                scrolling = next(w for w in descendants(dialog) if isinstance(w, ScrollableFrame))
                self.assertEqual(len(scrolling.inner.winfo_children()), len(listed_drives))
                self.assertGreater(scrolling.canvas.winfo_height(), 1)
                self.assertLess(scrolling.canvas.yview()[1], 1.0)
                self.assertTrue(scrolling.v_scroll.winfo_ismapped())
                if scaling == 1.33:
                    width, height = dialog.winfo_width(), dialog.winfo_height()
                    self.assertEqual(dialog.resizable(), (False, True))
                    grip = next(w for w in descendants(dialog) if isinstance(w, ttk.Sizegrip))
                    self.assertTrue(grip.winfo_ismapped())
                    x, y = grip.winfo_rootx(), grip.winfo_rooty()
                    grip.event_generate("<Button-1>", rootx=x, rooty=y)
                    grip.event_generate("<B1-Motion>", rootx=x, rooty=y + 220)
                    grip.event_generate("<ButtonRelease-1>", rootx=x, rooty=y + 220)
                    self.root.update()
                    self.assertEqual(dialog.winfo_width(), width)
                    self.assertGreater(dialog.winfo_height(), height)
                    self.assertEqual(scrolling.canvas.yview(), (0.0, 1.0))
                    self.assertFalse(scrolling.v_scroll.winfo_ismapped())
                    dialog.geometry(f"{width}x{height}")
                    self.root.update()
                    self.assertTrue(scrolling.v_scroll.winfo_ismapped())
                dialog.destroy()


if __name__ == "__main__":
    unittest.main()
