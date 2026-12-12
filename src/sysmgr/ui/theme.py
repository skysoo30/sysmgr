"""Tkinter/ttk 현대적 라이트 테마 및 스타일 정의."""

from __future__ import annotations

import ctypes
import sys
from tkinter import ttk

COLORS = {
    "bg": "#F1F5F9",
    "surface": "#FFFFFF",
    "surface_alt": "#F8FAFC",
    "border": "#CBD5E1",
    "border_light": "#E2E8F0",
    "text": "#0F172A",
    "text_muted": "#475569",
    "primary": "#2563EB",
    "primary_hover": "#1D4ED8",
    "primary_light": "#EFF6FF",
    "success_bg": "#DCFCE7",
    "success_fg": "#166534",
    "warn_bg": "#FEF3C7",
    "warn_fg": "#92400E",
    "muted_bg": "#F1F5F9",
    "muted_fg": "#64748B",
    "row_even": "#FFFFFF",
    "row_odd": "#F8FAFC",
}

FONT_FAMILY = "맑은 고딕"
FONT_BODY = (FONT_FAMILY, 10)
FONT_BODY_BOLD = (FONT_FAMILY, 10, "bold")
FONT_SMALL = (FONT_FAMILY, 9)
FONT_TITLE = (FONT_FAMILY, 14, "bold")
FONT_SUBTITLE = (FONT_FAMILY, 11, "bold")
FONT_KPI = (FONT_FAMILY, 15, "bold")


def monitor_work_area(window) -> tuple[int, int, int, int]:
    """창이 위치한 모니터의 작업 표시줄을 제외한 영역."""
    if sys.platform == "win32":
        try:
            import win32api
        except ImportError:
            pass
        else:
            try:
                monitor = win32api.MonitorFromWindow(window.winfo_id(), 2)
                return win32api.GetMonitorInfo(monitor)["Work"]
            except win32api.error:
                pass
    x, y = window.winfo_vrootx(), window.winfo_vrooty()
    return x, y, x + window.winfo_vrootwidth(), y + window.winfo_vrootheight()


def enable_windows_dpi_awareness() -> None:
    """Windows 고해상도(High-DPI) 환경에서 글꼴 흐림 현상을 방지한다."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def apply_theme(root) -> ttk.Style:
    """깔끔하고 일관된 한글 UI ttk 스타일을 적용한다."""
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:
        pass

    root.configure(bg=COLORS["bg"])

    style.configure(".", font=FONT_BODY, background=COLORS["bg"], foreground=COLORS["text"])
    style.configure("TFrame", background=COLORS["bg"])
    style.configure("Card.TFrame", background=COLORS["surface"])
    style.configure("Header.TFrame", background=COLORS["surface"])
    style.configure("Sidebar.TFrame", background=COLORS["surface_alt"])

    style.configure("TLabel", background=COLORS["bg"], foreground=COLORS["text"], font=FONT_BODY)
    style.configure("Card.TLabel", background=COLORS["surface"], foreground=COLORS["text"], font=FONT_BODY)
    style.configure("Muted.TLabel", background=COLORS["surface"], foreground=COLORS["text_muted"], font=FONT_SMALL)
    style.configure("Title.TLabel", background=COLORS["surface"], foreground=COLORS["text"], font=FONT_TITLE)
    style.configure("Section.TLabel", background=COLORS["bg"], foreground=COLORS["text"], font=FONT_SUBTITLE)

    style.configure(
        "Primary.TButton",
        font=FONT_BODY_BOLD,
        foreground="#FFFFFF",
        background=COLORS["primary"],
        borderwidth=0,
        padding=(14, 7),
    )
    style.map(
        "Primary.TButton",
        background=[("active", COLORS["primary_hover"]), ("disabled", "#94A3B8")],
        foreground=[("disabled", "#F8FAFC")],
    )

    style.configure(
        "Secondary.TButton",
        font=FONT_BODY,
        foreground=COLORS["text"],
        background=COLORS["surface"],
        bordercolor=COLORS["border"],
        borderwidth=1,
        padding=(11, 6),
    )
    style.map(
        "Secondary.TButton",
        background=[("active", COLORS["surface_alt"]), ("disabled", COLORS["muted_bg"])],
    )

    style.configure(
        "Nav.TButton",
        font=FONT_BODY,
        foreground=COLORS["text"],
        background=COLORS["surface_alt"],
        anchor="w",
        borderwidth=0,
        padding=(14, 10),
    )
    style.map(
        "Nav.TButton",
        background=[("active", COLORS["primary_light"])],
        foreground=[("active", COLORS["primary_hover"])],
    )

    style.configure(
        "NavActive.TButton",
        font=FONT_BODY_BOLD,
        foreground=COLORS["primary_hover"],
        background=COLORS["primary_light"],
        anchor="w",
        borderwidth=0,
        padding=(14, 10),
    )

    style.configure("TNotebook", background=COLORS["bg"], borderwidth=0)
    style.configure("TNotebook.Tab", font=FONT_BODY_BOLD, padding=(16, 8), background=COLORS["border_light"], foreground=COLORS["text_muted"])
    style.map(
        "TNotebook.Tab",
        background=[("selected", COLORS["surface"])],
        foreground=[("selected", COLORS["primary"])],
    )

    style.configure(
        "Treeview",
        font=FONT_BODY,
        rowheight=28,
        background=COLORS["surface"],
        fieldbackground=COLORS["surface"],
        foreground=COLORS["text"],
        bordercolor=COLORS["border_light"],
        relief="flat",
    )
    style.configure(
        "Treeview.Heading",
        font=FONT_BODY_BOLD,
        background="#F1F5F9",
        foreground=COLORS["text"],
        bordercolor=COLORS["border"],
        padding=(8, 6),
        relief="flat",
    )
    style.map(
        "Treeview",
        background=[("selected", "#DBEAFE")],
        foreground=[("selected", "#1E3A8A")],
    )
    style.map(
        "Treeview.Heading",
        background=[("active", "#E2E8F0")],
    )

    style.configure(
        "TProgressbar",
        thickness=8,
        troughcolor=COLORS["border_light"],
        background=COLORS["primary"],
        borderwidth=0,
    )
    style.configure("TEntry", padding=(6, 5), font=FONT_BODY)
    style.configure("TSpinbox", padding=(4, 4), font=FONT_BODY)
    return style
