"""개별 프로젝트 상세정보 접기/펼치기 카드 위젯."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from sysmgr.core.models import ProjectInfo
from sysmgr.ui.theme import COLORS, FONT_BODY, FONT_BODY_BOLD, FONT_SMALL, FONT_SUBTITLE
from sysmgr.ui.widgets.sortable_table import ColumnDef, SortableTable


class ProjectCard(tk.Frame):
    """프로젝트 요약 헤더 및 펼치기/접기 상세정보(라이브러리 목록 포함) 카드."""

    def __init__(
        self,
        master,
        project: ProjectInfo,
        expanded: bool = False,
        on_copy: Optional[Callable[[str], None]] = None,
    ) -> None:
        super().__init__(
            master,
            bg=COLORS["surface"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
            bd=0,
        )
        self.project = project
        self.on_copy = on_copy
        self._expanded = expanded

        # 헤더 영역
        self.header = tk.Frame(self, bg=COLORS["surface"], padx=14, pady=10, cursor="hand2")
        self.header.pack(fill="x")

        top_row = tk.Frame(self.header, bg=COLORS["surface"])
        top_row.pack(fill="x")

        self.toggle_btn = ttk.Button(
            top_row,
            text="▼ 접기" if expanded else "▶ 펼치기",
            style="Secondary.TButton",
            command=self.toggle,
            width=9,
        )
        self.toggle_btn.pack(side="left", padx=(0, 10))

        self.title_lbl = tk.Label(
            top_row,
            text=project.name,
            bg=COLORS["surface"],
            fg=COLORS["text"],
            font=FONT_SUBTITLE,
        )
        self.title_lbl.pack(side="left")

        reg_bg = "#DBEAFE" if project.registration_type == "수동 등록" else "#F1F5F9"
        reg_fg = "#1E40AF" if project.registration_type == "수동 등록" else "#334155"
        self.reg_badge = tk.Label(
            top_row,
            text=f" {project.registration_type} ",
            bg=reg_bg,
            fg=reg_fg,
            font=FONT_SMALL,
            padx=6,
            pady=2,
        )
        self.reg_badge.pack(side="left", padx=(8, 4))

        self.type_badge = tk.Label(
            top_row,
            text=f" {project.project_type} ",
            bg="#EEF2FF",
            fg="#3730A3",
            font=FONT_SMALL,
            padx=6,
            pady=2,
        )
        self.type_badge.pack(side="left", padx=4)

        self.lib_badge = tk.Label(
            top_row,
            text=f" 라이브러리 {project.library_count}개 ",
            bg=COLORS["success_bg"] if project.library_count > 0 else COLORS["muted_bg"],
            fg=COLORS["success_fg"] if project.library_count > 0 else COLORS["muted_fg"],
            font=FONT_BODY_BOLD,
            padx=8,
            pady=2,
        )
        self.lib_badge.pack(side="right")

        summary_text = (
            f"경로: {project.path}    |    Python: {project.python_version}    |    "
            f"Django: {project.django_version}    |    Waitress: {project.waitress_version}"
        )
        self.summary_lbl = tk.Label(
            self.header,
            text=summary_text,
            bg=COLORS["surface"],
            fg=COLORS["text_muted"],
            font=FONT_SMALL,
            anchor="w",
            justify="left",
        )
        self.summary_lbl.pack(fill="x", pady=(6, 0))

        for widget in (self.header, self.title_lbl, self.summary_lbl):
            widget.bind("<Button-1>", lambda _e: self.toggle())

        # 상세 영역 (펼쳤을 때만 표시)
        self.body = tk.Frame(self, bg=COLORS["surface_alt"], padx=14, pady=12)
        self._build_body()

        if self._expanded:
            self.body.pack(fill="x")

    def _build_body(self) -> None:
        p = self.project
        meta_frame = tk.Frame(self.body, bg=COLORS["surface_alt"])
        meta_frame.pack(fill="x", pady=(0, 10))

        details = [
            ("프로젝트 경로", p.path),
            ("Python 버전 / 실행경로", f"{p.python_version}  ({p.python_path})"),
            ("가상환경 경로", p.venv_path),
            ("Django / Waitress", f"Django: {p.django_version}   |   Waitress: {p.waitress_version}"),
        ]
        if p.notes:
            details.append(("비고", p.notes))

        for r_idx, (label, value) in enumerate(details):
            tk.Label(
                meta_frame,
                text=f"{label}:",
                bg=COLORS["surface_alt"],
                fg=COLORS["text_muted"],
                font=FONT_BODY_BOLD,
                width=20,
                anchor="w",
            ).grid(row=r_idx, column=0, sticky="w", pady=2)
            tk.Label(
                meta_frame,
                text=value,
                bg=COLORS["surface_alt"],
                fg=COLORS["text"],
                font=FONT_BODY,
                anchor="w",
                justify="left",
            ).grid(row=r_idx, column=1, sticky="w", pady=2)

        meta_frame.grid_columnconfigure(1, weight=1)

        lib_header = tk.Frame(self.body, bg=COLORS["surface_alt"])
        lib_header.pack(fill="x", pady=(4, 4))
        tk.Label(
            lib_header,
            text=f"설치 라이브러리 목록 (총 {p.library_count}개)",
            bg=COLORS["surface_alt"],
            fg=COLORS["text"],
            font=FONT_BODY_BOLD,
        ).pack(side="left")

        table_height = min(max(len(p.libraries), 3), 10)
        self.lib_table = SortableTable(
            self.body,
            columns=[
                ColumnDef("name", "라이브러리명", width=360, anchor="w"),
                ColumnDef("version", "버전", width=180, anchor="w"),
            ],
            show_toolbar=True,
            height=table_height,
            on_copy=self.on_copy,
        )
        self.lib_table.pack(fill="both", expand=True)
        self.lib_table.set_rows([(lib.name, lib.version) for lib in p.libraries])

    def set_expanded(self, expanded: bool) -> None:
        if self._expanded == expanded:
            return
        self._expanded = expanded
        if expanded:
            self.toggle_btn.configure(text="▼ 접기")
            self.body.pack(fill="x")
        else:
            self.toggle_btn.configure(text="▶ 펼치기")
            self.body.pack_forget()

    def toggle(self) -> None:
        self.set_expanded(not self._expanded)
