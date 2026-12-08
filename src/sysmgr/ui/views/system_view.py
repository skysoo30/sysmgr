"""시스템 기본 정보, 메모리, 디스크 용량, 가동시간 조회 화면."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from sysmgr.core.models import UNKNOWN, SystemInfo
from sysmgr.core.safety import format_bytes
from sysmgr.ui.theme import COLORS, FONT_BODY, FONT_BODY_BOLD, FONT_KPI, FONT_SMALL, FONT_SUBTITLE
from sysmgr.ui.widgets.scrollable_frame import ScrollableFrame
from sysmgr.ui.widgets.sortable_table import ColumnDef, SortableTable


class SystemView(ttk.Frame):
    """시스템 정보 대시보드 및 상세/디스크 테이블 화면."""

    def __init__(self, master, on_copy: Optional[Callable[[str], None]] = None) -> None:
        super().__init__(master, style="TFrame")
        self.on_copy = on_copy

        self.scroll_container = ScrollableFrame(self)
        self.scroll_container.pack(fill="both", expand=True)
        root = self.scroll_container.inner

        # 상단 KPI 카드 4개
        kpi_row = tk.Frame(root, bg=COLORS["bg"])
        kpi_row.pack(fill="x", padx=16, pady=(14, 10))
        for i in range(4):
            kpi_row.grid_columnconfigure(i, weight=1, uniform="kpi")

        self.kpi_os = self._create_kpi_card(kpi_row, 0, "운영체제", "-")
        self.kpi_cpu = self._create_kpi_card(kpi_row, 1, "CPU", "-", wrap_value=True)
        self.kpi_mem = self._create_kpi_card(kpi_row, 2, "메모리 사용", "-")
        self.kpi_uptime = self._create_kpi_card(kpi_row, 3, "시스템 가동시간", "-")

        # 시스템 상세 정보 카드
        detail_card = tk.Frame(
            root,
            bg=COLORS["surface"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
            padx=14,
            pady=12,
        )
        detail_card.pack(fill="x", padx=16, pady=(0, 12))

        tk.Label(
            detail_card,
            text="시스템 상세 정보",
            bg=COLORS["surface"],
            fg=COLORS["text"],
            font=FONT_SUBTITLE,
            anchor="w",
        ).pack(fill="x", pady=(0, 4))

        self.info_table = SortableTable(
            detail_card,
            columns=[
                ColumnDef("group", "구분", width=130, anchor="w"),
                ColumnDef("item", "항목", width=210, anchor="w"),
                ColumnDef("value", "값", width=560, anchor="w"),
            ],
            show_toolbar=True,
            height=11,
            on_copy=on_copy,
        )
        self.info_table.pack(fill="both", expand=True)

        # 디스크별 용량 카드
        disk_card = tk.Frame(
            root,
            bg=COLORS["surface"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
            padx=14,
            pady=12,
        )
        disk_card.pack(fill="x", padx=16, pady=(0, 16))

        tk.Label(
            disk_card,
            text="디스크별 용량 현황",
            bg=COLORS["surface"],
            fg=COLORS["text"],
            font=FONT_SUBTITLE,
            anchor="w",
        ).pack(fill="x", pady=(0, 8))

        self.disk_bars_frame = tk.Frame(disk_card, bg=COLORS["surface"])
        self.disk_bars_frame.pack(fill="x", pady=(0, 10))

        self.disk_table = SortableTable(
            disk_card,
            columns=[
                ColumnDef("drive", "드라이브", width=100, anchor="w"),
                ColumnDef("fstype", "파일시스템", width=100, anchor="center"),
                ColumnDef("total", "전체 용량", width=120, anchor="e"),
                ColumnDef("used", "사용량", width=120, anchor="e"),
                ColumnDef("free", "여유 공간", width=120, anchor="e"),
                ColumnDef("percent", "사용률", width=90, anchor="e"),
                ColumnDef("status", "상태", width=90, anchor="center"),
            ],
            show_toolbar=True,
            height=5,
            on_copy=on_copy,
        )
        self.disk_table.pack(fill="both", expand=True)

    def _create_kpi_card(
        self, parent: tk.Frame, col: int, title: str, value: str, wrap_value: bool = False
    ) -> dict[str, tk.StringVar]:
        card = tk.Frame(
            parent,
            bg=COLORS["surface"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
            padx=14,
            pady=12,
        )
        pad_right = 0 if col == 3 else 10
        card.grid(row=0, column=col, sticky="nsew", padx=(0, pad_right))

        val_var = tk.StringVar(value=value)
        sub_var = tk.StringVar(value="")

        tk.Label(card, text=title, bg=COLORS["surface"], fg=COLORS["text_muted"], font=FONT_SMALL, anchor="w").pack(
            fill="x"
        )
        value_label = tk.Label(
            card, textvariable=val_var, bg=COLORS["surface"], fg=COLORS["text"], font=FONT_KPI, anchor="w", justify="left"
        )
        value_label.pack(fill="x", pady=(4, 2))
        if wrap_value:
            value_label.bind("<Configure>", lambda event: value_label.configure(wraplength=max(1, event.width - 4)))
        tk.Label(
            card,
            textvariable=sub_var,
            bg=COLORS["surface"],
            fg=COLORS["text_muted"],
            font=FONT_SMALL,
            anchor="w",
            wraplength=240,
            justify="left",
        ).pack(fill="x")
        return {"val": val_var, "sub": sub_var}

    def update_data(self, info: Optional[SystemInfo]) -> None:
        if info is None:
            return

        # KPI 갱신
        os_short = info.os_name.replace("Microsoft ", "")
        self.kpi_os["val"].set(os_short if len(os_short) <= 22 else os_short[:20] + "...")
        self.kpi_os["sub"].set(f"빌드 {info.os_build} ({info.architecture})")

        cores_text = (
            f"물리 {info.cpu_cores_physical}코어 / 논리 {info.cpu_cores_logical}스레드"
            if info.cpu_cores_physical and info.cpu_cores_logical
            else UNKNOWN
        )
        cpu_short = info.cpu_name
        self.kpi_cpu["val"].set(cores_text)
        self.kpi_cpu["sub"].set(cpu_short)

        if info.memory_percent is not None and info.memory_used_bytes is not None and info.memory_total_bytes is not None:
            self.kpi_mem["val"].set(f"{info.memory_percent:.1f}%")
            self.kpi_mem["sub"].set(
                f"{format_bytes(info.memory_used_bytes)} / {format_bytes(info.memory_total_bytes)}"
            )
        else:
            self.kpi_mem["val"].set(UNKNOWN)
            self.kpi_mem["sub"].set("")

        self.kpi_uptime["val"].set(info.uptime_text)
        self.kpi_uptime["sub"].set(f"부팅: {info.boot_time_text}")

        # 상세 표 갱신
        mem_summary = (
            f"사용 {format_bytes(info.memory_used_bytes)} / 전체 {format_bytes(info.memory_total_bytes)} ({info.memory_percent:.1f}%)"
            if info.memory_total_bytes is not None and info.memory_used_bytes is not None and info.memory_percent is not None
            else UNKNOWN
        )
        rows = [
            ("기본", "컴퓨터명", info.hostname),
            ("운영체제", "운영체제명", info.os_name),
            ("운영체제", "버전", info.os_version),
            ("운영체제", "빌드 번호", info.os_build),
            ("운영체제", "시스템 아키텍처", info.architecture),
            ("하드웨어", "CPU", info.cpu_name),
            ("하드웨어", "CPU 코어 / 스레드", cores_text),
            ("메모리", "전체 메모리", format_bytes(info.memory_total_bytes)),
            ("메모리", "사용 중인 메모리", format_bytes(info.memory_used_bytes)),
            ("메모리", "메모리 요약", mem_summary),
            ("가동 정보", "시스템 가동시간", info.uptime_text),
            ("가동 정보", "마지막 부팅 일시", info.boot_time_text),
        ]
        self.info_table.set_rows(rows)

        # 디스크 바 및 표 갱신
        for child in self.disk_bars_frame.winfo_children():
            child.destroy()

        disk_rows: list[tuple[str, ...]] = []
        for idx, d in enumerate(info.disks):
            pct_str = f"{d.percent:.1f}%" if d.percent is not None else UNKNOWN
            disk_rows.append(
                (
                    d.drive,
                    d.fstype,
                    format_bytes(d.total_bytes),
                    format_bytes(d.used_bytes),
                    format_bytes(d.free_bytes),
                    pct_str,
                    d.status,
                )
            )
            bar_row = tk.Frame(self.disk_bars_frame, bg=COLORS["surface_alt"], padx=10, pady=6)
            bar_row.pack(fill="x", pady=3)
            tk.Label(
                bar_row,
                text=f"{d.drive} ({d.fstype})",
                bg=COLORS["surface_alt"],
                fg=COLORS["text"],
                font=FONT_BODY_BOLD,
                width=16,
                anchor="w",
            ).pack(side="left")

            pb = ttk.Progressbar(bar_row, orient="horizontal", mode="determinate", maximum=100, length=240)
            pb["value"] = d.percent if d.percent is not None else 0
            pb.pack(side="left", padx=(6, 12))

            detail = (
                f"전체 {format_bytes(d.total_bytes)}  |  사용 {format_bytes(d.used_bytes)}  |  여유 {format_bytes(d.free_bytes)} ({pct_str})"
                if d.total_bytes is not None
                else d.status
            )
            tk.Label(
                bar_row,
                text=detail,
                bg=COLORS["surface_alt"],
                fg=COLORS["text_muted"],
                font=FONT_BODY,
                anchor="w",
            ).pack(side="left", fill="x", expand=True)

        self.disk_table.set_rows(disk_rows)
