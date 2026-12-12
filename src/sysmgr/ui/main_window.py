"""시스템 유지관리 도구 메인 GUI 윈도우."""

from __future__ import annotations

import threading
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox, ttk
from typing import Callable, Optional, TypeVar

from sysmgr import APP_NAME, __version__
from sysmgr.core.config_store import AppConfig, ConfigStore
from sysmgr.core.interfaces import ProgressCallback
from sysmgr.core.models import ProjectInfo, ScanSnapshot
from sysmgr.exporters.excel_exporter import export_snapshot_to_excel
from sysmgr.services.patch_service import PatchCache
from sysmgr.services.scan_service import ScanService
from sysmgr.ui.theme import COLORS, FONT_BODY, FONT_BODY_BOLD, FONT_SMALL, FONT_TITLE, apply_theme, enable_windows_dpi_awareness
from sysmgr.ui.views.dev_env_view import DevEnvView
from sysmgr.ui.views.patch_view import PatchView
from sysmgr.ui.views.projects_view import ProjectsView
from sysmgr.ui.views.system_view import SystemView
from sysmgr.ui.views.updates_apps_view import UpdatesAppsView
from sysmgr.ui.widgets.scrollable_frame import ScrollableFrame

_ScanResult = TypeVar("_ScanResult")


class MainWindow:
    """메인 윈도우 컨트롤러 및 화면 전환 관리."""

    def __init__(self, root: tk.Tk, auto_scan: bool = True, config_store: Optional[ConfigStore] = None) -> None:
        self.root = root
        self.config_store = config_store or ConfigStore()
        self.app_config: AppConfig = self.config_store.load()
        self.scan_service = ScanService()
        self.snapshot: Optional[ScanSnapshot] = None
        self._is_busy = False
        self._current_view_key = "system"

        apply_theme(self.root)
        self.root.title(f"{APP_NAME} v{__version__}")
        self.root.geometry("1320x840")
        self.root.minsize(1080, 700)

        self._build_layout()
        self._set_busy(False)
        self._bind_mousewheel()
        self._switch_view("system")

        if auto_scan:
            self.root.after(150, self.start_full_scan)

    def _build_layout(self) -> None:
        # 1. 상단 공통 헤더
        header = tk.Frame(
            self.root,
            bg=COLORS["surface"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
            padx=18,
            pady=12,
        )
        header.pack(fill="x", side="top")

        top_row = tk.Frame(header, bg=COLORS["surface"])
        top_row.pack(fill="x")

        title_area = tk.Frame(top_row, bg=COLORS["surface"])
        title_area.pack(side="left")

        tk.Label(title_area, text=APP_NAME, bg=COLORS["surface"], fg=COLORS["text"], font=FONT_TITLE).pack(side="left")
        tk.Label(
            title_area,
            text=f" v{__version__} ",
            bg=COLORS["primary_light"],
            fg=COLORS["primary_hover"],
            font=FONT_BODY_BOLD,
            padx=8,
            pady=2,
        ).pack(side="left", padx=(10, 8))

        self.host_var = tk.StringVar(value="대상 PC: 조회 중...")
        tk.Label(title_area, textvariable=self.host_var, bg=COLORS["surface"], fg=COLORS["text_muted"], font=FONT_BODY).pack(
            side="left", padx=6
        )

        btn_area = tk.Frame(top_row, bg=COLORS["surface"])
        btn_area.pack(side="right")

        self.scan_time_var = tk.StringVar(value="조회 일시: -")
        tk.Label(
            btn_area,
            textvariable=self.scan_time_var,
            bg=COLORS["surface"],
            fg=COLORS["text_muted"],
            font=FONT_SMALL,
        ).pack(side="left", padx=(0, 14))

        self.refresh_btn = ttk.Button(btn_area, text="다시 조회", style="Primary.TButton", command=self.start_full_scan)
        self.refresh_btn.pack(side="left", padx=(0, 8))

        self.export_btn = ttk.Button(
            btn_area,
            text="엑셀 내려받기 (.xlsx)",
            style="Secondary.TButton",
            command=self.export_to_excel,
        )
        self.export_btn.pack(side="left")

        # 진행 상태 바
        progress_row = tk.Frame(header, bg=COLORS["surface"])
        progress_row.pack(fill="x", pady=(10, 0))

        self.progress_bar = ttk.Progressbar(progress_row, orient="horizontal", mode="determinate", maximum=100)

        self.status_var = tk.StringVar(value="조회 준비 완료 (읽기 전용 모드)")
        tk.Label(
            progress_row,
            textvariable=self.status_var,
            bg=COLORS["surface"],
            fg=COLORS["text_muted"],
            font=FONT_SMALL,
            width=46,
            anchor="e",
        ).pack(side="right")

        # 2. 중단 본문 (좌측 내비게이션 + 우측 화면 스택)
        body = tk.Frame(self.root, bg=COLORS["bg"])
        body.pack(fill="both", expand=True)

        sidebar = tk.Frame(
            body,
            bg=COLORS["surface_alt"],
            width=225,
            highlightbackground=COLORS["border"],
            highlightthickness=1,
        )
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)

        tk.Label(
            sidebar,
            text="점검 메뉴",
            bg=COLORS["surface_alt"],
            fg=COLORS["text_muted"],
            font=FONT_SMALL,
            anchor="w",
            padx=16,
            pady=12,
        ).pack(fill="x")

        self.nav_buttons: dict[str, ttk.Button] = {}
        nav_items = [
            ("system", "1. 시스템 정보"),
            ("updates_apps", "2. 업데이트 · 설치 프로그램"),
            ("dev_env", "3. 개발 · 서버 환경"),
            ("projects", "4. 개별 프로젝트"),
            ("patches", "5. 보안 패치 관리"),
        ]
        for key, label in nav_items:
            btn = ttk.Button(
                sidebar,
                text=label,
                style="Nav.TButton",
                command=lambda k=key: self._switch_view(k),
            )
            btn.pack(fill="x", padx=8, pady=3)
            self.nav_buttons[key] = btn

        # 하단 안내(읽기 전용 / 확장 구조)
        footer_box = tk.Frame(sidebar, bg=COLORS["surface_alt"], padx=14, pady=12)
        footer_box.pack(side="bottom", fill="x")
        tk.Label(
            footer_box,
            text="안전 점검 모드 (읽기 전용)\n• 환경설정/업무DB 변경 없음\n• .env/비밀번호 미열람\n• 오프라인 독립 실행",
            bg=COLORS["surface_alt"],
            fg=COLORS["text_muted"],
            font=FONT_SMALL,
            justify="left",
            anchor="w",
        ).pack(fill="x")

        # 우측 콘텐츠 영역
        self.content_area = tk.Frame(body, bg=COLORS["bg"])
        self.content_area.pack(side="left", fill="both", expand=True)

        self.patch_view = PatchView(
            self.content_area, PatchCache(self.config_store.config_path.with_name("patch_cache.json")),
        )
        self.views: dict[str, ttk.Frame] = {
            "system": SystemView(self.content_area, on_copy=self._notify_status),
            "updates_apps": UpdatesAppsView(self.content_area, on_copy=self._notify_status),
            "dev_env": DevEnvView(self.content_area, on_copy=self._notify_status),
            "projects": ProjectsView(
                self.content_area,
                config=self.app_config,
                on_save_config=self.config_store.save,
                on_scan_projects=self.start_project_scan,
                on_copy=self._notify_status,
            ),
            "patches": self.patch_view,
        }

    def _switch_view(self, view_key: str) -> None:
        self._current_view_key = view_key
        for k, frame in self.views.items():
            if k == view_key:
                frame.pack(fill="both", expand=True)
            else:
                frame.pack_forget()

        for k, btn in self.nav_buttons.items():
            btn.configure(style="NavActive.TButton" if k == view_key else "Nav.TButton")

    def _bind_mousewheel(self) -> None:
        def _on_mousewheel(event) -> None:
            widget = event.widget
            # Treeview / Listbox 자체 스크롤 우선
            if isinstance(widget, (ttk.Treeview, tk.Listbox)):
                return
            # 상위 부모 중 ScrollableFrame 탐색
            parent = widget
            while parent is not None:
                if isinstance(parent, ScrollableFrame):
                    parent.scroll_by_wheel(event.delta)
                    return
                parent = getattr(parent, "master", None)

        self.root.bind_all("<MouseWheel>", _on_mousewheel)

    def _notify_status(self, message: str) -> None:
        self.status_var.set(message)

    def _set_busy(self, busy: bool) -> None:
        self._is_busy = busy
        if busy:
            self.progress_bar.pack(side="left", fill="x", expand=True, padx=(0, 12))
        else:
            self.progress_bar.pack_forget()
        state = "disabled" if busy else "normal"
        self.refresh_btn.configure(state=state)
        self.export_btn.configure(state="disabled" if busy or self.snapshot is None else "normal")
        proj_view = self.views["projects"]
        if isinstance(proj_view, ProjectsView):
            proj_view.set_busy(busy)

    def _run_scan(
        self,
        scan: Callable[[ProgressCallback], _ScanResult],
        on_complete: Callable[[_ScanResult], None],
        progress_range: tuple[int, int],
        failure_message: str,
    ) -> None:
        start, span = progress_range

        def progress_cb(message: str, step: int, total: int) -> None:
            percent = start + int((step / max(1, total)) * span)
            self.root.after(0, self._update_progress, message, percent)

        def finish(result: _ScanResult) -> None:
            try:
                on_complete(result)
            finally:
                self._set_busy(False)

        def fail() -> None:
            self._set_busy(False)
            self.status_var.set(failure_message)

        def worker() -> None:
            try:
                result = scan(progress_cb)
            except Exception:
                self.root.after(0, fail)
            else:
                self.root.after(0, finish, result)

        try:
            threading.Thread(target=worker, daemon=True).start()
        except RuntimeError:
            fail()

    def start_full_scan(self) -> None:
        """전체 시스템·업데이트·설치프로그램·개발환경·프로젝트 조회를 백그라운드에서 실행한다."""
        if self._is_busy:
            return
        self._set_busy(True)
        self.progress_bar["value"] = 5
        self.status_var.set("전체 시스템 조회를 시작합니다...")

        roots = list(self.app_config.search_roots)
        depth = self.app_config.search_depth
        manuals = list(self.app_config.manual_projects)

        self._run_scan(
            lambda progress_cb: self.scan_service.run_full_scan(
                search_roots=roots,
                search_depth=depth,
                manual_projects=manuals,
                progress_cb=progress_cb,
            ),
            self._on_full_scan_complete,
            (0, 90),
            "전체 조회 중 오류가 발생했습니다.",
        )

    def _update_progress(self, message: str, percent: int) -> None:
        self.status_var.set(message)
        self.progress_bar["value"] = max(0, min(100, percent))

    def _on_full_scan_complete(self, snapshot: ScanSnapshot) -> None:
        self.apply_snapshot(snapshot)
        if snapshot.errors:
            self.status_var.set(f"조회 완료 (일부 경고 {len(snapshot.errors)}건)")
        else:
            self.status_var.set("전체 조회가 완료되었습니다.")

    def apply_snapshot(self, snapshot: ScanSnapshot) -> None:
        """조회 스냅샷 데이터를 모든 화면에 반영한다."""
        self.snapshot = snapshot
        self.scan_time_var.set(f"조회 일시: {snapshot.collected_at}")
        if snapshot.system_info:
            self.host_var.set(f"대상 PC: {snapshot.system_info.hostname}")

        self.views["system"].update_data(snapshot.system_info)  # type: ignore[attr-defined]
        self.views["updates_apps"].update_data(snapshot.updates, snapshot.installed_apps)  # type: ignore[attr-defined]
        self.views["dev_env"].update_data(snapshot.dev_envs)  # type: ignore[attr-defined]
        self.views["projects"].update_data(snapshot.projects)  # type: ignore[attr-defined]
        self.patch_view.update_data(snapshot)
        if not self._is_busy:
            self.export_btn.configure(state="normal")

    def start_project_scan(self, search_roots: list[str], depth: int, manual_projects: list[str]) -> None:
        """개별 프로젝트만 선택적으로 다시 탐색한다."""
        if self._is_busy:
            return
        self._set_busy(True)
        self.progress_bar["value"] = 10
        self.status_var.set("개별 프로젝트 탐색 중...")

        self._run_scan(
            lambda progress_cb: self.scan_service.run_project_scan(
                search_roots=search_roots,
                search_depth=depth,
                manual_projects=manual_projects,
                progress_cb=progress_cb,
            ),
            self._on_project_scan_complete,
            (10, 85),
            "프로젝트 탐색 중 오류가 발생했습니다.",
        )

    def _on_project_scan_complete(self, projects: list[ProjectInfo]) -> None:
        if self.snapshot is None:
            self.snapshot = ScanSnapshot(
                collected_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                app_version=__version__,
            )
        self.snapshot.projects = projects
        self.views["projects"].update_data(projects)  # type: ignore[attr-defined]
        self.patch_view.update_data(self.snapshot)
        self.status_var.set(f"프로젝트 탐색 완료 ({len(projects)}건)")

    def export_to_excel(self) -> None:
        """현재 스냅샷을 6개 시트 엑셀(.xlsx) 파일로 저장한다."""
        if self.snapshot is None:
            messagebox.showinfo("엑셀 내려받기", "먼저 시스템 조회를 실행해 주세요.", parent=self.root)
            return

        hostname = self.snapshot.system_info.hostname if self.snapshot.system_info else "PC"
        safe_host = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in hostname)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        default_name = f"시스템점검결과_{safe_host}_{stamp}.xlsx"

        file_path = filedialog.asksaveasfilename(
            parent=self.root,
            title="엑셀 파일로 저장",
            defaultextension=".xlsx",
            initialfile=default_name,
            filetypes=[("Excel 통합 문서 (*.xlsx)", "*.xlsx")],
        )
        if not file_path:
            return

        try:
            saved = export_snapshot_to_excel(self.snapshot, file_path)
            self.status_var.set(f"엑셀 저장 완료: {saved.name}")
            messagebox.showinfo("엑셀 내려받기 완료", f"조회 결과를 저장했습니다.\n\n{saved}", parent=self.root)
        except Exception as exc:
            messagebox.showerror("엑셀 저장 오류", f"엑셀 파일을 저장하는 중 오류가 발생했습니다.\n\n{exc}", parent=self.root)


def run_gui(auto_scan: bool = True) -> None:
    """Tkinter GUI 애플리케이션을 실행한다."""
    enable_windows_dpi_awareness()
    root = tk.Tk()
    MainWindow(root, auto_scan=auto_scan)
    root.mainloop()
