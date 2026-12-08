"""검색, 열 제목 클릭 정렬, 클립보드 복사 기능을 갖춘 공통 테이블 위젯."""

from __future__ import annotations

import re
import tkinter as tk
from dataclasses import dataclass
from tkinter import ttk
from typing import Callable, Optional

from sysmgr.ui.theme import COLORS, FONT_BODY_BOLD, FONT_SMALL


@dataclass(frozen=True)
class ColumnDef:
    """테이블 열 정의."""

    key: str
    title: str
    width: int = 140
    anchor: str = "w"


def _smart_sort_key(value: str) -> tuple[int, object]:
    """숫자, 용량(GB/MB), 날짜, 버전 문자열을 자연스럽게 정렬한다."""
    text = (value or "").strip()
    if not text or text in ("-", "확인 불가", "미설치"):
        return (2, text)

    # ISO 날짜
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", text):
        return (0, text)

    # 용량 문자열 (GB/MB/KB)
    m_size = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)\s*(KB|MB|GB|TB|%)", text, re.IGNORECASE)
    if m_size:
        num = float(m_size.group(1))
        unit = m_size.group(2).upper()
        mult = {"KB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12, "%": 1.0}.get(unit, 1.0)
        return (0, num * mult)

    # 순수 숫자
    if re.fullmatch(r"-?\d+(?:\.\d+)?", text):
        return (0, float(text))

    return (1, text.lower())


class SortableTable(ttk.Frame):
    """열 정렬, 검색, 행 선택/전체 복사를 지원하는 공통 Treeview 테이블."""

    def __init__(
        self,
        master,
        columns: list[ColumnDef],
        show_toolbar: bool = True,
        height: int = 14,
        on_copy: Optional[Callable[[str], None]] = None,
    ) -> None:
        super().__init__(master, style="Card.TFrame")
        self.columns = columns
        self.on_copy = on_copy
        self._all_rows: list[tuple[tuple[str, ...], str]] = []
        self._filtered_rows: list[tuple[tuple[str, ...], str]] = []
        self._sort_col: Optional[str] = None
        self._sort_desc: bool = False

        self.search_var = tk.StringVar()
        self.count_var = tk.StringVar(value="0건")

        if show_toolbar:
            toolbar = tk.Frame(self, bg=COLORS["surface"], pady=6)
            toolbar.pack(fill="x", padx=2)

            tk.Label(toolbar, text="검색:", bg=COLORS["surface"], fg=COLORS["text_muted"], font=FONT_SMALL).pack(
                side="left", padx=(0, 6)
            )
            self.search_entry = ttk.Entry(toolbar, textvariable=self.search_var, width=28)
            self.search_entry.pack(side="left", padx=(0, 8))
            self.search_var.trace_add("write", lambda *_: self.apply_filter())

            ttk.Button(toolbar, text="초기화", style="Secondary.TButton", command=self.clear_search).pack(
                side="left", padx=(0, 10)
            )

            tk.Label(toolbar, textvariable=self.count_var, bg=COLORS["surface"], fg=COLORS["primary"], font=FONT_BODY_BOLD).pack(
                side="left"
            )

            ttk.Button(toolbar, text="전체 복사", style="Secondary.TButton", command=self.copy_all).pack(
                side="right", padx=(6, 0)
            )
            ttk.Button(toolbar, text="선택 복사", style="Secondary.TButton", command=self.copy_selected).pack(
                side="right"
            )

        tree_wrap = tk.Frame(self, bg=COLORS["surface"])
        tree_wrap.pack(fill="both", expand=True)

        col_ids = [c.key for c in columns]
        self.tree = ttk.Treeview(tree_wrap, columns=col_ids, show="headings", height=height, selectmode="extended")
        v_scroll = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.tree.yview)
        h_scroll = ttk.Scrollbar(tree_wrap, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=v_scroll.set, xscrollcommand=h_scroll.set)

        self.tree.grid(row=0, column=0, sticky="nsew")
        v_scroll.grid(row=0, column=1, sticky="ns")
        h_scroll.grid(row=1, column=0, sticky="ew")
        tree_wrap.grid_rowconfigure(0, weight=1)
        tree_wrap.grid_columnconfigure(0, weight=1)

        for col in columns:
            self.tree.heading(col.key, text=col.title, command=lambda k=col.key: self.sort_by(k))
            self.tree.column(col.key, width=col.width, minwidth=max(60, min(col.width, 100)), anchor=col.anchor, stretch=True)

        # 상태별 행 태그 스타일
        self.tree.tag_configure("even", background=COLORS["row_even"])
        self.tree.tag_configure("odd", background=COLORS["row_odd"])
        self.tree.tag_configure("installed", background="#F0FDF4", foreground="#166534")
        self.tree.tag_configure("not_installed", background="#F8FAFC", foreground="#64748B")
        self.tree.tag_configure("unknown", background="#FFFBEB", foreground="#92400E")

        self.tree.bind("<Control-c>", lambda _e: self.copy_selected())

    def set_rows(self, rows: list[tuple[str, ...]], tags: Optional[list[str]] = None) -> None:
        """테이블 전체 데이터를 갱신한다."""
        self._all_rows = []
        for idx, row in enumerate(rows):
            tag = tags[idx] if tags and idx < len(tags) else ""
            self._all_rows.append((tuple(str(v) for v in row), tag))
        self.apply_filter()

    def clear_search(self) -> None:
        self.search_var.set("")

    def apply_filter(self) -> None:
        query = self.search_var.get().strip().lower()
        if not query:
            self._filtered_rows = list(self._all_rows)
        else:
            self._filtered_rows = [
                pair for pair in self._all_rows if any(query in cell.lower() for cell in pair[0])
            ]

        if self._sort_col is not None:
            self._sort_filtered_inplace(self._sort_col, self._sort_desc)
        self._render_rows()

    def sort_by(self, col_key: str) -> None:
        """열 제목 클릭 시 오름차순/내림차순 정렬을 전환한다."""
        if self._sort_col == col_key:
            self._sort_desc = not self._sort_desc
        else:
            self._sort_col = col_key
            self._sort_desc = False

        self._sort_filtered_inplace(col_key, self._sort_desc)
        self._update_heading_indicators()
        self._render_rows()

    def _sort_filtered_inplace(self, col_key: str, descending: bool) -> None:
        col_idx = next((i for i, c in enumerate(self.columns) if c.key == col_key), 0)
        self._filtered_rows.sort(
            key=lambda pair: _smart_sort_key(pair[0][col_idx]),
            reverse=descending,
        )

    def _update_heading_indicators(self) -> None:
        for col in self.columns:
            suffix = ""
            if col.key == self._sort_col:
                suffix = " ▼" if self._sort_desc else " ▲"
            self.tree.heading(col.key, text=f"{col.title}{suffix}")

    def _render_rows(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for idx, (row, custom_tag) in enumerate(self._filtered_rows):
            stripe_tag = "even" if idx % 2 == 0 else "odd"
            tags = (custom_tag,) if custom_tag else (stripe_tag,)
            self.tree.insert("", "end", values=row, tags=tags)

        total = len(self._all_rows)
        shown = len(self._filtered_rows)
        if total == shown:
            self.count_var.set(f"{total:,}건")
        else:
            self.count_var.set(f"{shown:,} / {total:,}건")

    def copy_selected(self) -> int:
        selected = self.tree.selection()
        if not selected:
            return self.copy_all()
        rows = [tuple(str(v) for v in self.tree.item(iid, "values")) for iid in selected]
        return self._copy_rows_to_clipboard(rows)

    def copy_all(self) -> int:
        rows = [pair[0] for pair in self._filtered_rows]
        return self._copy_rows_to_clipboard(rows)

    def _copy_rows_to_clipboard(self, rows: list[tuple[str, ...]]) -> int:
        headers = "\t".join(col.title for col in self.columns)
        lines = [headers] + ["\t".join(row) for row in rows]
        text = "\n".join(lines)
        self.clipboard_clear()
        self.clipboard_append(text)
        self.update_idletasks()
        if self.on_copy:
            self.on_copy(f"클립보드에 {len(rows)}개 행을 복사했습니다.")
        return len(rows)
