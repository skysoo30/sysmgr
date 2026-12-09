"""마우스 휠과 창 크기 조절에 대응하는 스크롤 가능 컨테이너 위젯."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from sysmgr.ui.theme import COLORS


class ScrollableFrame(ttk.Frame):
    """수직 스크롤이 가능한 반응형 컨테이너 프레임."""

    def __init__(self, master, bg: str | None = None, *, auto_hide_scrollbar: bool = False, **kwargs) -> None:
        super().__init__(master, **kwargs)
        bg_color = bg or COLORS["bg"]
        self.canvas = tk.Canvas(self, bg=bg_color, highlightthickness=0, borderwidth=0)
        self.v_scroll = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = tk.Frame(self.canvas, bg=bg_color) if bg else ttk.Frame(self.canvas, style="TFrame")

        self._window_id = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self._auto_scrollbar if auto_hide_scrollbar else self.v_scroll.set)

        self.canvas.pack(side="left", fill="both", expand=True)
        if not auto_hide_scrollbar:
            self.v_scroll.pack(side="right", fill="y")

        self.inner.bind("<Configure>", self._on_inner_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)

    def _auto_scrollbar(self, first: str, last: str) -> None:
        self.v_scroll.set(first, last)
        if float(first) == 0 and float(last) == 1:
            self.v_scroll.pack_forget()
        elif not self.v_scroll.winfo_manager():
            self.v_scroll.pack(side="right", fill="y", before=self.canvas)

    def _on_inner_configure(self, _event=None) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event) -> None:
        self.canvas.itemconfigure(self._window_id, width=event.width)

    def scroll_by_wheel(self, delta: int) -> None:
        """컨텐츠가 캔버스보다 클 때만 마우스 휠 스크롤을 적용한다."""
        bbox = self.canvas.bbox("all")
        if not bbox:
            return
        content_height = bbox[3] - bbox[1]
        if content_height <= self.canvas.winfo_height():
            return
        step = -1 if delta > 0 else 1
        self.canvas.yview_scroll(step * 2, "units")
