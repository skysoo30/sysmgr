"""개발 및 서버 환경(다중 버전 및 관련 서비스 포함) 조회 화면."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from sysmgr.core.models import NOT_INSTALLED, UNKNOWN, DevEnvItem
from sysmgr.ui.theme import COLORS, FONT_BODY_BOLD, FONT_SMALL, FONT_SUBTITLE
from sysmgr.ui.widgets.sortable_table import ColumnDef, SortableTable


class DevEnvView(ttk.Frame):
    """개발 및 서버 환경 탐지 결과 화면."""

    def __init__(self, master, on_copy: Optional[Callable[[str], None]] = None) -> None:
        super().__init__(master, style="TFrame")
        self._all_items: list[DevEnvItem] = []
        self.filter_var = tk.StringVar(value="installed")

        card = tk.Frame(
            self,
            bg=COLORS["surface"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
            padx=14,
            pady=12,
        )
        card.pack(fill="both", expand=True, padx=16, pady=14)

        header = tk.Frame(card, bg=COLORS["surface"])
        header.pack(fill="x", pady=(0, 8))

        tk.Label(
            header,
            text="개발 및 서버 환경 조회 (다중 버전 개별 표시)",
            bg=COLORS["surface"],
            fg=COLORS["text"],
            font=FONT_SUBTITLE,
        ).pack(side="left")

        self.summary_var = tk.StringVar(value="설치됨 0건 / 전체 0건")
        tk.Label(
            header,
            textvariable=self.summary_var,
            bg=COLORS["primary_light"],
            fg=COLORS["primary_hover"],
            font=FONT_BODY_BOLD,
            padx=10,
            pady=3,
        ).pack(side="right")

        # 상태 필터 바
        filter_bar = tk.Frame(card, bg=COLORS["surface_alt"], padx=10, pady=6)
        filter_bar.pack(fill="x", pady=(0, 8))

        tk.Label(filter_bar, text="상태 필터:", bg=COLORS["surface_alt"], fg=COLORS["text_muted"], font=FONT_SMALL).pack(
            side="left", padx=(0, 8)
        )
        for val, label in (
            ("all", "전체 보기"),
            ("installed", "설치됨만"),
            ("not_installed", "미설치만"),
            ("service", "관련 서비스 있음"),
        ):
            rb = ttk.Radiobutton(
                filter_bar,
                text=label,
                value=val,
                variable=self.filter_var,
                command=self._apply_status_filter,
            )
            rb.pack(side="left", padx=6)

        tk.Label(
            filter_bar,
            text="※ 프로젝트 가상환경과 관리 도구 자체 Python은 제외합니다.",
            bg=COLORS["surface_alt"],
            fg=COLORS["text_muted"],
            font=FONT_SMALL,
        ).pack(side="right")

        self.table = SortableTable(
            card,
            columns=[
                ColumnDef("category", "구분", width=110, anchor="w"),
                ColumnDef("product", "제품명", width=180, anchor="w"),
                ColumnDef("status", "설치 여부", width=90, anchor="center"),
                ColumnDef("version", "실제 버전", width=130, anchor="w"),
                ColumnDef("registered_version", "설치 등록 버전", width=130, anchor="w"),
                ColumnDef("path", "설치 경로", width=290, anchor="w"),
                ColumnDef("svc_name", "관련 서비스명", width=150, anchor="w"),
                ColumnDef("svc_status", "서비스 상태", width=150, anchor="w"),
                ColumnDef("notes", "비고", width=140, anchor="w"),
            ],
            show_toolbar=True,
            height=19,
            on_copy=on_copy,
        )
        self.table.pack(fill="both", expand=True)

    def update_data(self, items: list[DevEnvItem]) -> None:
        self._all_items = list(items)
        installed_cnt = sum(1 for item in items if item.installed)
        self.summary_var.set(f"설치 확인 {installed_cnt}건 / 전체 {len(items)}행")
        self._apply_status_filter()

    def _apply_status_filter(self) -> None:
        mode = self.filter_var.get()
        filtered: list[DevEnvItem] = []
        for item in self._all_items:
            if mode == "installed" and not item.installed:
                continue
            if mode == "not_installed" and (item.installed or item.status_text != NOT_INSTALLED):
                continue
            if mode == "service" and item.service_name in ("-", "", UNKNOWN):
                continue
            filtered.append(item)

        rows: list[tuple[str, ...]] = []
        tags: list[str] = []
        for item in filtered:
            rows.append(
                (
                    item.category,
                    item.product_name,
                    item.status_text,
                    item.version,
                    item.registered_version,
                    item.install_path,
                    item.service_name,
                    item.service_status,
                    item.notes,
                )
            )
            if item.installed:
                tags.append("installed")
            elif item.status_text == UNKNOWN:
                tags.append("unknown")
            else:
                tags.append("not_installed")

        self.table.set_rows(rows, tags=tags)
