"""개별 프로젝트(Django 및 Python 가상환경) 탐색·수동 등록·상세정보 조회 화면."""

from __future__ import annotations

import string
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Callable, Optional

from sysmgr.core.config_store import AppConfig
from sysmgr.core.models import ProjectInfo
from sysmgr.ui.theme import COLORS, FONT_BODY, FONT_BODY_BOLD, FONT_SMALL, FONT_SUBTITLE
from sysmgr.ui.widgets.project_card import ProjectCard
from sysmgr.ui.widgets.scrollable_frame import ScrollableFrame


def _get_available_drives() -> list[str]:
    drives: list[str] = []
    for letter in string.ascii_uppercase:
        root = Path(f"{letter}:\\")
        if root.exists():
            drives.append(str(root))
    return drives


class ProjectsView(ttk.Frame):
    """Django 프로젝트 및 가상환경 자동 탐색/수동 추가/접기·펼치기 화면."""

    def __init__(
        self,
        master,
        config: AppConfig,
        on_save_config: Callable[[AppConfig], None],
        on_scan_projects: Callable[[list[str], int, list[str]], None],
        on_copy: Optional[Callable[[str], None]] = None,
    ) -> None:
        super().__init__(master, style="TFrame")
        self.config_data = config
        self.on_save_config = on_save_config
        self.on_scan_projects = on_scan_projects
        self.on_copy = on_copy

        self._projects: list[ProjectInfo] = []
        self._cards: list[ProjectCard] = []
        self.depth_var = tk.IntVar(value=max(1, min(config.search_depth, 10)))
        self.search_var = tk.StringVar()

        # 상단 탐색 설정 카드
        ctrl_card = tk.Frame(
            self,
            bg=COLORS["surface"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
            padx=14,
            pady=12,
        )
        ctrl_card.pack(fill="x", padx=16, pady=(14, 10))

        top_title = tk.Frame(ctrl_card, bg=COLORS["surface"])
        top_title.pack(fill="x", pady=(0, 8))
        tk.Label(
            top_title,
            text="개별 프로젝트 탐색 대상 및 수동 등록",
            bg=COLORS["surface"],
            fg=COLORS["text"],
            font=FONT_SUBTITLE,
        ).pack(side="left")

        tk.Label(
            top_title,
            text="※ 무제한 전체 디스크 검색 및 .env/비밀번호/업무자료 열람은 수행하지 않습니다.",
            bg=COLORS["surface"],
            fg=COLORS["text_muted"],
            font=FONT_SMALL,
        ).pack(side="right")

        lists_row = tk.Frame(ctrl_card, bg=COLORS["surface"])
        lists_row.pack(fill="x")
        lists_row.grid_columnconfigure(0, weight=1)
        lists_row.grid_columnconfigure(1, weight=1)

        # 좌측: 자동 검색 대상 폴더/드라이브
        left_box = tk.Frame(lists_row, bg=COLORS["surface_alt"], padx=10, pady=8)
        left_box.grid(row=0, column=0, sticky="nsew", padx=(0, 8))

        l_head = tk.Frame(left_box, bg=COLORS["surface_alt"])
        l_head.pack(fill="x", pady=(0, 4))
        tk.Label(l_head, text="자동 검색 대상 드라이브 / 폴더", bg=COLORS["surface_alt"], fg=COLORS["text"], font=FONT_BODY_BOLD).pack(
            side="left"
        )
        ttk.Button(l_head, text="선택 제거", style="Secondary.TButton", command=self._remove_search_root).pack(side="right")
        ttk.Button(l_head, text="드라이브 추가", style="Secondary.TButton", command=self._pick_drive_dialog).pack(
            side="right", padx=(0, 4)
        )
        ttk.Button(l_head, text="폴더 추가", style="Secondary.TButton", command=self._add_search_folder).pack(
            side="right", padx=(0, 4)
        )

        self.roots_listbox = tk.Listbox(left_box, height=3, font=FONT_BODY, selectmode="single", activestyle="none")
        self.roots_listbox.pack(fill="x")

        # 우측: 수동 등록 프로젝트
        right_box = tk.Frame(lists_row, bg=COLORS["surface_alt"], padx=10, pady=8)
        right_box.grid(row=0, column=1, sticky="nsew", padx=(8, 0))

        r_head = tk.Frame(right_box, bg=COLORS["surface_alt"])
        r_head.pack(fill="x", pady=(0, 4))
        tk.Label(r_head, text="수동 등록 프로젝트 경로", bg=COLORS["surface_alt"], fg=COLORS["text"], font=FONT_BODY_BOLD).pack(
            side="left"
        )
        ttk.Button(r_head, text="항목 제거", style="Secondary.TButton", command=self._remove_manual_project).pack(side="right")
        ttk.Button(r_head, text="프로젝트 수동 추가", style="Secondary.TButton", command=self._add_manual_project).pack(
            side="right", padx=(0, 4)
        )

        self.manual_listbox = tk.Listbox(right_box, height=3, font=FONT_BODY, selectmode="single", activestyle="none")
        self.manual_listbox.pack(fill="x")

        # 하단 실행 바 (탐색 깊이 + 검색 실행)
        action_row = tk.Frame(ctrl_card, bg=COLORS["surface"])
        action_row.pack(fill="x", pady=(10, 0))

        tk.Label(action_row, text="탐색 깊이(단계):", bg=COLORS["surface"], fg=COLORS["text"], font=FONT_BODY_BOLD).pack(
            side="left", padx=(0, 6)
        )
        self.depth_spin = ttk.Spinbox(action_row, from_=1, to=10, width=5, textvariable=self.depth_var)
        self.depth_spin.pack(side="left", padx=(0, 8))
        tk.Label(action_row, text="(기본 4단계, 1~10단계 조절 가능)", bg=COLORS["surface"], fg=COLORS["text_muted"], font=FONT_SMALL).pack(
            side="left"
        )

        self.scan_btn = ttk.Button(
            action_row,
            text="프로젝트 검색 실행",
            style="Primary.TButton",
            command=self._trigger_project_scan,
        )
        self.scan_btn.pack(side="right")

        # 결과 툴바
        toolbar = tk.Frame(
            self,
            bg=COLORS["surface"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
            padx=14,
            pady=8,
        )
        toolbar.pack(fill="x", padx=16, pady=(0, 8))

        tk.Label(toolbar, text="프로젝트 검색:", bg=COLORS["surface"], fg=COLORS["text_muted"], font=FONT_SMALL).pack(
            side="left", padx=(0, 6)
        )
        ttk.Entry(toolbar, textvariable=self.search_var, width=28).pack(side="left", padx=(0, 8))
        self.search_var.trace_add("write", lambda *_: self._render_cards())

        self.count_var = tk.StringVar(value="검색된 프로젝트 0건")
        tk.Label(toolbar, textvariable=self.count_var, bg=COLORS["surface"], fg=COLORS["primary"], font=FONT_BODY_BOLD).pack(
            side="left", padx=6
        )

        ttk.Button(toolbar, text="프로젝트 요약 복사", style="Secondary.TButton", command=self._copy_project_summary).pack(
            side="right", padx=(6, 0)
        )
        ttk.Button(toolbar, text="전체 접기", style="Secondary.TButton", command=lambda: self._set_all_expanded(False)).pack(
            side="right", padx=(6, 0)
        )
        ttk.Button(toolbar, text="전체 펼치기", style="Secondary.TButton", command=lambda: self._set_all_expanded(True)).pack(
            side="right"
        )

        # 스크롤 카드 영역
        self.cards_scroll = ScrollableFrame(self)
        self.cards_scroll.pack(fill="both", expand=True, padx=16, pady=(0, 14))

        self._refresh_listboxes()
        self._render_empty_hint()

    def _refresh_listboxes(self) -> None:
        self.roots_listbox.delete(0, "end")
        for p in self.config_data.search_roots:
            self.roots_listbox.insert("end", p)

        self.manual_listbox.delete(0, "end")
        for p in self.config_data.manual_projects:
            self.manual_listbox.insert("end", p)

    def _persist_config(self) -> None:
        try:
            depth = int(self.depth_var.get())
        except (ValueError, tk.TclError):
            depth = 4
        self.config_data.search_depth = max(1, min(depth, 10))
        self.depth_var.set(self.config_data.search_depth)
        self.on_save_config(self.config_data)

    def _add_search_folder(self) -> None:
        folder = filedialog.askdirectory(title="검색할 폴더 선택")
        if not folder:
            return
        norm = str(Path(folder))
        if norm not in self.config_data.search_roots:
            self.config_data.search_roots.append(norm)
            self._refresh_listboxes()
            self._persist_config()

    def _pick_drive_dialog(self) -> None:
        drives = _get_available_drives()
        if not drives:
            messagebox.showinfo("드라이브 선택", "사용 가능한 드라이브를 찾지 못했습니다.")
            return

        dlg = tk.Toplevel(self)
        dlg.title("검색 대상 드라이브 선택")
        dlg.geometry("320x260")
        dlg.transient(self.winfo_toplevel())
        dlg.grab_set()

        tk.Label(dlg, text="검색 대상에 추가할 드라이브를 선택하세요.", font=FONT_BODY_BOLD, pady=8).pack()
        lb = tk.Listbox(dlg, selectmode="multiple", font=FONT_BODY)
        lb.pack(fill="both", expand=True, padx=14, pady=4)
        for d in drives:
            lb.insert("end", d)

        def confirm() -> None:
            for idx in lb.curselection():
                drv = lb.get(idx)
                if drv not in self.config_data.search_roots:
                    self.config_data.search_roots.append(drv)
            self._refresh_listboxes()
            self._persist_config()
            dlg.destroy()

        ttk.Button(dlg, text="선택 추가", style="Primary.TButton", command=confirm).pack(pady=10)

    def _remove_search_root(self) -> None:
        sel = self.roots_listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        del self.config_data.search_roots[idx]
        self._refresh_listboxes()
        self._persist_config()

    def _add_manual_project(self) -> None:
        folder = filedialog.askdirectory(title="수동 등록할 프로젝트 또는 가상환경 폴더 선택")
        if not folder:
            return
        norm = str(Path(folder))
        if norm not in self.config_data.manual_projects:
            self.config_data.manual_projects.append(norm)
            self._refresh_listboxes()
            self._persist_config()
        self._trigger_project_scan()

    def _remove_manual_project(self) -> None:
        sel = self.manual_listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        del self.config_data.manual_projects[idx]
        self._refresh_listboxes()
        self._trigger_project_scan(require_target=False)

    def _trigger_project_scan(self, require_target: bool = True) -> None:
        self._persist_config()
        if require_target and not self.config_data.search_roots and not self.config_data.manual_projects:
            messagebox.showinfo(
                "검색 대상 선택",
                "안전한 탐색을 위해 검색 대상 드라이브/폴더를 추가하거나\n프로젝트를 수동으로 추가한 뒤 실행해 주세요.",
            )
            return
        self.on_scan_projects(
            list(self.config_data.search_roots),
            self.config_data.search_depth,
            list(self.config_data.manual_projects),
        )

    def set_busy(self, busy: bool) -> None:
        self.scan_btn.configure(state="disabled" if busy else "normal")

    def update_data(self, projects: list[ProjectInfo]) -> None:
        self._projects = list(projects)
        self._render_cards()

    def _render_empty_hint(self) -> None:
        container = self.cards_scroll.inner
        for child in container.winfo_children():
            child.destroy()
        hint = tk.Frame(
            container,
            bg=COLORS["surface"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
            padx=24,
            pady=28,
        )
        hint.pack(fill="x", pady=6)
        tk.Label(
            hint,
            text="검색 대상 폴더/드라이브를 선택하거나 '프로젝트 수동 추가' 후 [프로젝트 검색 실행]을 눌러주세요.",
            bg=COLORS["surface"],
            fg=COLORS["text_muted"],
            font=FONT_BODY,
        ).pack()

    def _render_cards(self) -> None:
        container = self.cards_scroll.inner
        for child in container.winfo_children():
            child.destroy()
        self._cards.clear()

        query = self.search_var.get().strip().lower()
        matched = [
            p
            for p in self._projects
            if not query
            or query in p.name.lower()
            or query in p.path.lower()
            or query in p.project_type.lower()
            or query in p.python_version.lower()
        ]

        self.count_var.set(f"표시 {len(matched)} / 전체 {len(self._projects)}건")
        if not self._projects:
            self._render_empty_hint()
            return

        if not matched:
            tk.Label(
                container,
                text="검색어와 일치하는 프로젝트가 없습니다.",
                bg=COLORS["bg"],
                fg=COLORS["text_muted"],
                font=FONT_BODY,
                pady=20,
            ).pack()
            return

        for proj in matched:
            card = ProjectCard(container, proj, expanded=False, on_copy=self.on_copy)
            card.pack(fill="x", pady=(0, 10))
            self._cards.append(card)

    def _set_all_expanded(self, expanded: bool) -> None:
        for card in self._cards:
            card.set_expanded(expanded)

    def _copy_project_summary(self) -> None:
        headers = [
            "프로젝트명",
            "프로젝트 경로",
            "등록 구분",
            "유형",
            "Python 버전",
            "Python 실행경로",
            "가상환경 경로",
            "Django 버전",
            "Waitress 버전",
            "라이브러리 수",
        ]
        lines = ["\t".join(headers)]
        for p in self._projects:
            lines.append(
                "\t".join(
                    [
                        p.name,
                        p.path,
                        p.registration_type,
                        p.project_type,
                        p.python_version,
                        p.python_path,
                        p.venv_path,
                        p.django_version,
                        p.waitress_version,
                        str(p.library_count),
                    ]
                )
            )
        self.clipboard_clear()
        self.clipboard_append("\n".join(lines))
        self.update_idletasks()
        if self.on_copy:
            self.on_copy(f"프로젝트 요약 {len(self._projects)}건을 클립보드에 복사했습니다.")
