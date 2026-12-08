"""Windows 보안 업데이트 및 전체 설치 프로그램 목록 화면."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from sysmgr.core.models import InstalledAppItem, WindowsUpdateItem
from sysmgr.ui.theme import COLORS, FONT_BODY_BOLD, FONT_SUBTITLE
from sysmgr.ui.widgets.sortable_table import ColumnDef, SortableTable


class UpdatesAppsView(ttk.Frame):
    """Windows 보안 업데이트(KB) 및 전체 설치 소프트웨어 조회 화면."""

    def __init__(self, master, on_copy: Optional[Callable[[str], None]] = None) -> None:
        super().__init__(master, style="TFrame")

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=16, pady=14)

        # 탭 1: Windows 보안 업데이트
        upd_tab = tk.Frame(self.notebook, bg=COLORS["surface"], padx=14, pady=12)
        self.notebook.add(upd_tab, text="Windows 보안 업데이트")

        upd_top = tk.Frame(upd_tab, bg=COLORS["surface"])
        upd_top.pack(fill="x", pady=(0, 6))
        tk.Label(
            upd_top,
            text="Windows 보안 업데이트 설치 내역",
            bg=COLORS["surface"],
            fg=COLORS["text"],
            font=FONT_SUBTITLE,
        ).pack(side="left")

        self.upd_badge_var = tk.StringVar(value="총 0건")
        tk.Label(
            upd_top,
            textvariable=self.upd_badge_var,
            bg=COLORS["primary_light"],
            fg=COLORS["primary_hover"],
            font=FONT_BODY_BOLD,
            padx=10,
            pady=3,
        ).pack(side="right")

        self.updates_table = SortableTable(
            upd_tab,
            columns=[
                ColumnDef("kb", "KB 번호", width=130, anchor="w"),
                ColumnDef("desc", "구분 / 설명", width=480, anchor="w"),
                ColumnDef("date", "설치일", width=130, anchor="center"),
                ColumnDef("source", "조회 출처", width=180, anchor="w"),
            ],
            show_toolbar=True,
            height=18,
            on_copy=on_copy,
        )
        self.updates_table.pack(fill="both", expand=True)

        # 탭 2: 전체 설치 프로그램
        apps_tab = tk.Frame(self.notebook, bg=COLORS["surface"], padx=14, pady=12)
        self.notebook.add(apps_tab, text="설치 프로그램 목록")

        apps_top = tk.Frame(apps_tab, bg=COLORS["surface"])
        apps_top.pack(fill="x", pady=(0, 6))
        tk.Label(
            apps_top,
            text="전체 설치 소프트웨어 목록",
            bg=COLORS["surface"],
            fg=COLORS["text"],
            font=FONT_SUBTITLE,
        ).pack(side="left")

        self.apps_badge_var = tk.StringVar(value="전체 설치 프로그램 수: 0개")
        tk.Label(
            apps_top,
            textvariable=self.apps_badge_var,
            bg=COLORS["success_bg"],
            fg=COLORS["success_fg"],
            font=FONT_BODY_BOLD,
            padx=10,
            pady=3,
        ).pack(side="right")

        self.apps_table = SortableTable(
            apps_tab,
            columns=[
                ColumnDef("name", "프로그램명", width=290, anchor="w"),
                ColumnDef("version", "버전", width=130, anchor="w"),
                ColumnDef("publisher", "제조사", width=180, anchor="w"),
                ColumnDef("install_date", "설치일", width=110, anchor="center"),
                ColumnDef("install_loc", "설치경로", width=270, anchor="w"),
                ColumnDef("arch", "구분", width=80, anchor="center"),
            ],
            show_toolbar=True,
            height=18,
            on_copy=on_copy,
        )
        self.apps_table.pack(fill="both", expand=True)

    def update_data(self, updates: list[WindowsUpdateItem], apps: list[InstalledAppItem]) -> None:
        self.upd_badge_var.set(f"총 {len(updates):,}건")
        self.updates_table.set_rows(
            [(u.kb_id, u.description, u.installed_on, u.source) for u in updates]
        )

        self.apps_badge_var.set(f"전체 설치 프로그램 수: {len(apps):,}개")
        self.apps_table.set_rows(
            [(a.name, a.version, a.publisher, a.install_date, a.install_location, a.arch) for a in apps]
        )
