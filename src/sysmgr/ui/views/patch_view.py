"""설치 제품의 최신 버전 및 보안 정보 화면."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import font, ttk

from packaging.version import Version

from sysmgr.core.models import ScanSnapshot
from sysmgr.services.patch_service import (
    UNCHECKED, LookupResult, PatchCache, PatchLookup, ProductRow, product_rows, version_of,
)
from sysmgr.ui.theme import COLORS, FONT_BODY
from sysmgr.ui.views.patch_detail import HIGHER_FIX, PARTIAL_SECURITY, local_time, open_details
from sysmgr.ui.views.patch_guide import PatchGuide
from sysmgr.ui.widgets.sortable_table import ColumnDef, SortableTable

PATCH_NEEDED = "보안 패치 필요"
GENERAL_UPDATE = "일반 업데이트 있음"
END_OF_SUPPORT = "지원 종료"
NOT_QUERIED = "미조회"
UNKNOWN_FILTER = "미확인·미조회"
ALL_FILTER = "전체 보기"
STATUS_FILTERS = (PATCH_NEEDED, GENERAL_UPDATE, END_OF_SUPPORT, UNKNOWN_FILTER, ALL_FILTER)


def security_status(row: ProductRow, result: LookupResult | None) -> str:
    """보안 판정 여부를 릴리스 조회 결과와 구분한다."""
    if not row.key.provider or row.key.installed is None:
        return UNCHECKED
    if result is None:
        return NOT_QUERIED
    if (result.failed or result.value("security", "coverage") != "확인"
            or result.value("security", "findings", []) and not any(
                result.value("security", field, "") for field in ("same_series_fix", "higher_series_fix")
            )):
        return UNCHECKED
    return ""


def row_flags(row: ProductRow, result: LookupResult) -> tuple[str, ...]:
    flags = result.flags(row.key)
    if PATCH_NEEDED not in flags and result.value("security", "higher_series_fix", ""):
        return (PATCH_NEEDED, HIGHER_FIX, *(flag for flag in flags if flag != "취약점 확인"))
    return flags


def display_flags(flags: tuple[str, ...], security: str) -> tuple[str, ...]:
    if not security:
        return flags
    known = tuple("버전 최신" if flag == "최신 상태" else "업데이트 있음" if flag == GENERAL_UPDATE else flag
                  for flag in flags if flag != UNCHECKED)
    return (*known, (PARTIAL_SECURITY if security == UNCHECKED else f"보안 {security}") if known else security)


class PatchTable(SortableTable):
    def _sort_filtered_inplace(self, col_key: str, descending: bool) -> None:
        if col_key not in {"actual", "patch", "latest"}:
            super()._sort_filtered_inplace(col_key, descending)
            return
        index = next(i for i, column in enumerate(self.columns) if column.key == col_key)
        values = [(version_of(pair[0][index]), pair) for pair in self._filtered_rows]
        ordered = sorted((item for item in values if item[0] is not None),
                         key=lambda item: item[0] or Version("0"), reverse=descending)
        self._filtered_rows = [pair for _, pair in ordered]
        self._filtered_rows.extend(pair for version, pair in values if version is None)


class PatchTab(ttk.Frame):
    def __init__(self, parent, projects: bool, status_filter: tk.StringVar, changed, show_details) -> None:
        super().__init__(parent, padding=8, style="Card.TFrame")
        self.changed = changed
        self.show_details = show_details
        self.status_filter = status_filter
        self.rows: dict[str, ProductRow] = {}
        self.results = {}
        self.checked: set[str] = set()
        toolbar = ttk.Frame(self, style="Card.TFrame")
        toolbar.pack(fill="x", pady=(0, 8))
        self.search = tk.StringVar()
        self.search.trace_add("write", self.filter_rows)
        ttk.Label(toolbar, text="검색", style="Card.TLabel").pack(side="left")
        ttk.Entry(toolbar, textvariable=self.search, width=19).pack(side="left", padx=6)
        self.all_checked = tk.BooleanVar()
        ttk.Checkbutton(toolbar, text="표시 항목 전체 선택", variable=self.all_checked,
                        command=self.toggle_visible, style="Patch.TCheckbutton").pack(side="left", padx=6)
        self.count = tk.StringVar()
        ttk.Label(toolbar, textvariable=self.count, style="Muted.TLabel").pack(side="left", padx=5)
        ttk.Button(toolbar, text="상세정보", style="Secondary.TButton",
                   command=self.open_details).pack(side="right")
        self.empty_text = tk.StringVar()
        self.empty_label = ttk.Label(self, textvariable=self.empty_text, style="Muted.TLabel")

        columns = [ColumnDef("check", "선택", 60, "center"), ColumnDef("product", "제품명", 112)]
        if projects:
            columns.append(ColumnDef("project", "프로젝트", 110))
        columns.extend([
            ColumnDef("actual", "현재 버전", 116),
            ColumnDef("patch", "동일 계열 최신", 117),
            ColumnDef("latest", "전체 최신 안정", 117),
            ColumnDef("status", "상태", 170),
            ColumnDef("checked_at", "마지막 정상 조회 (KST)", 178),
            ColumnDef("id", "", 60),
        ])
        self.table = PatchTable(self, columns, show_toolbar=False, height=9)
        self.table.pack(fill="both", expand=True)
        self.tree = self.table.tree
        self.status_font = font.Font(root=self, font=FONT_BODY)
        self.tree.configure(displaycolumns=[col.key for col in columns if col.key != "id"], selectmode="browse")
        self.tree.column("check", stretch=False)
        self.tree.heading("check", command=self.toggle_visible_heading)
        self.tree.bind("<Button-1>", self.click_check)
        self.tree.bind("<space>", self.space_check)
        self.tree.bind("<Double-1>", self.double_click)
        self.tree.bind("<Return>", lambda _event: self.open_details())
        self.tree.unbind("<Control-c>")
        self.tree.tag_configure("patch_needed", background="#FEF3C7", foreground="#92400E")
        self.tree.tag_configure("patch_current", background="#F0FDF4", foreground="#166534")
        self.tree.tag_configure("patch_ended", background="#FEE2E2", foreground="#991B1B")
        self.tree.tag_configure("patch_update", background=COLORS["primary_light"], foreground=COLORS["primary_hover"])
        self.projects = projects

    def set_rows(self, rows: list[ProductRow], results) -> None:
        before = {self.rows[row_id] for row_id in self.checked if row_id in self.rows}
        self.rows = {str(index): row for index, row in enumerate(rows)}
        self.checked = {row_id for row_id, row in self.rows.items() if row in before}
        self.results = results
        self.render()

    def filter_rows(self, *_args) -> None:
        self.render()

    def visible_ids(self) -> list[str]:
        return [self.tree.set(iid, "id") for iid in self.tree.get_children()]

    def selected_rows(self) -> list[ProductRow]:
        return [self.rows[row_id] for row_id in self.visible_ids() if row_id in self.checked]

    def render(self) -> None:
        data, tags = [], []
        status_width = 170
        selected = self.tree.selection()
        previous_id = self.tree.set(selected[0], "id") if selected else None
        query = self.search.get().strip().casefold()
        mode = self.status_filter.get()
        matching = False
        for row_id, row in self.rows.items():
            saved = self.results.get(row.key)
            result = saved or LookupResult()
            flags = row_flags(row, result)
            security = security_status(row, saved)
            visible_flags = display_flags(flags, security)
            if mode != ALL_FILTER and not (security if mode == UNKNOWN_FILTER else mode in visible_flags):
                continue
            matching = True
            status = " · ".join(visible_flags)
            if result.failed:
                status += " · 이전 자료" if result.parts else " · 조회 실패"
            stamp = local_time(result.checked_at)
            values = [row.name, row.key.version, result.value("release", "patch"),
                      result.value("release", "latest"), status, stamp]
            if self.projects:
                values.insert(1, row.project)
            if query and not any(query in cell.casefold() for cell in values):
                continue
            status_width = max(status_width, self.status_font.measure(status) + 16)
            data.append(("☑" if row_id in self.checked else "☐", *values, row_id))
            if PATCH_NEEDED in flags or "취약점 확인" in flags:
                tags.append("patch_needed")
            elif END_OF_SUPPORT in flags:
                tags.append("patch_ended")
            elif "최신 상태" in flags:
                tags.append("patch_current")
            else:
                tags.append("patch_update" if any("있음" in flag for flag in flags) else "")
        self.tree.column("status", width=status_width, minwidth=status_width)
        self.table.set_rows(data, tags)
        self.update_empty_message(bool(data), matching)
        for iid in self.tree.get_children():
            if self.tree.set(iid, "id") == previous_id:
                self.tree.selection_set(iid)
                self.tree.focus(iid)
                break
        self.sync_controls()

    def update_empty_message(self, has_data: bool, matching: bool) -> None:
        if has_data:
            self.empty_label.pack_forget()
            self.empty_text.set("")
            return
        if not self.rows:
            message = "표시할 설치 항목이 없습니다."
        elif matching:
            message = "검색 조건과 일치하는 항목이 없습니다."
        elif self.status_filter.get() == PATCH_NEEDED:
            if not any(row.key in self.results for row in self.rows.values()):
                message = "아직 보안 정보를 조회하지 않았습니다. 전체 보안 정보 조회를 실행해 주세요."
            elif any(security_status(row, self.results.get(row.key)) for row in self.rows.values()):
                message = "확인된 보안 패치 대상이 없습니다. 미확인·미조회 항목이 남아 있습니다."
            else:
                message = "조회 결과 보안 패치가 필요한 항목이 없습니다."
        else:
            message = "선택한 상태에 해당하는 항목이 없습니다."
        self.empty_text.set(message)
        self.empty_label.pack(fill="x", pady=(0, 8), before=self.table)

    def sync_controls(self) -> None:
        ids = self.visible_ids()
        count = sum(row_id in self.checked for row_id in ids)
        self.all_checked.set(bool(ids) and count == len(ids))
        self.count.set(f"{len(ids):,}건 표시")
        self.changed()

    def toggle_visible(self) -> None:
        ids = self.visible_ids()
        if self.all_checked.get():
            self.checked.update(ids)
        else:
            self.checked.difference_update(ids)
        self.render()

    def toggle_visible_heading(self) -> None:
        self.all_checked.set(not self.all_checked.get())
        self.toggle_visible()

    def toggle_row(self, iid: str) -> None:
        row_id = self.tree.set(iid, "id")
        if row_id in self.checked:
            self.checked.remove(row_id)
            self.tree.set(iid, "check", "☐")
        else:
            self.checked.add(row_id)
            self.tree.set(iid, "check", "☑")
        self.tree.selection_set(iid)
        self.tree.focus(iid)
        self.sync_controls()

    def click_check(self, event):
        iid = self.tree.identify_row(event.y)
        if iid and self.tree.identify_region(event.x, event.y) == "cell" and self.tree.identify_column(event.x) == "#1":
            self.toggle_row(iid)
            return "break"

    def space_check(self, _event):
        if iid := self.tree.focus():
            self.toggle_row(iid)
        return "break"

    def double_click(self, event):
        if self.tree.identify_region(event.x, event.y) == "cell" and self.tree.identify_column(event.x) != "#1":
            self.open_details()

    def open_details(self) -> None:
        selection = self.tree.selection()
        if selection:
            self.show_details(self.rows[self.tree.set(selection[0], "id")])


class PatchView(ttk.Frame):
    def __init__(self, master, cache: PatchCache) -> None:
        super().__init__(master, padding=16)
        self.cache = cache
        self.results = cache.load()
        self.fresh_security = set()
        self.pending: queue.SimpleQueue = queue.SimpleQueue()
        self.stop_signal: threading.Event | None = None
        self.failures = 0
        self.last_count = 0

        style = ttk.Style(self)
        style.configure("Patch.TCheckbutton", background=COLORS["surface"])
        style.configure("Patch.TNotebook", tabmargins=(0, 0, 0, 0))
        style.configure("Patch.TNotebook.Tab", padding=(17, 8), background=COLORS["border_light"],
                        foreground=COLORS["text"], expand=(0, 0, 0, 0))
        style.map("Patch.TNotebook.Tab", background=[("selected", COLORS["primary"])],
                  foreground=[("selected", "#FFFFFF")], padding=[("selected", (17, 8))],
                  expand=[("selected", (0, 0, 0, 0))])
        header = ttk.Frame(self)
        header.pack(fill="x", pady=(0, 8))
        ttk.Label(header, text="보안 패치 관리", style="Section.TLabel").pack(side="left")
        self.stop_btn = ttk.Button(header, text="중지", style="Secondary.TButton",
                                   command=self.stop, state="disabled")
        self.stop_btn.pack(side="right", padx=(6, 0))
        self.query_btn = ttk.Button(header, text="선택 항목 최신 정보 조회", style="Primary.TButton",
                                    command=self.start, state="disabled")
        self.query_btn.pack(side="right")
        self.query_all_btn = ttk.Button(header, text="전체 보안 정보 조회", style="Secondary.TButton",
                                        command=lambda: self.start(all_items=True), state="disabled")
        self.query_all_btn.pack(side="right", padx=(6, 0))
        self.selection_text = tk.StringVar(value="0건 선택")
        ttk.Label(header, textvariable=self.selection_text).pack(side="right", padx=8)
        summary = ttk.Frame(self)
        summary.pack(fill="x", pady=(0, 8))
        ttk.Label(summary, text="상태 필터").pack(side="left")
        self.status_filter = tk.StringVar(value=PATCH_NEEDED)
        filter_box = ttk.Combobox(summary, textvariable=self.status_filter, values=STATUS_FILTERS, state="readonly", width=17)
        filter_box.pack(side="left", padx=(6, 14))
        self.summary_text = tk.StringVar()
        ttk.Label(summary, textvariable=self.summary_text).pack(side="left")
        self.status = tk.StringVar(value="전체 보안 정보 조회는 두 탭의 설치 항목을 확인합니다.")
        ttk.Label(self, textvariable=self.status).pack(anchor="w", pady=(0, 5))
        self.progress = ttk.Progressbar(self, mode="determinate", maximum=1)

        self.notebook = ttk.Notebook(self, style="Patch.TNotebook")
        self.notebook.pack(fill="both", expand=True)
        self.common = PatchTab(self.notebook, False, self.status_filter, self.sync_selection, self.show_details)
        self.projects = PatchTab(self.notebook, True, self.status_filter, self.sync_selection, self.show_details)
        self.guide = PatchGuide(self.notebook)
        self.notebook.add(self.common, text="공통 설치환경", padding=(0, 4, 0, 0))
        self.notebook.add(self.projects, text="개별 프로젝트", padding=(0, 4, 0, 0))
        self.notebook.add(self.guide, text="보안패치 안내", padding=(0, 4, 0, 0))
        self.notebook.bind("<<NotebookTabChanged>>", lambda _event: self.sync_selection())
        self.status_filter.trace_add("write", lambda *_args: self.refresh_results())
        self.bind("<Destroy>", self.destroy_view, add=True)
        self.update_summary()

    def active_tab(self) -> PatchTab:
        return self.projects if self.notebook.select() == str(self.projects) else self.common

    def sync_selection(self) -> None:
        guidance = self.notebook.select() == str(self.guide)
        selected = [] if guidance else self.active_tab().selected_rows()
        idle = self.stop_signal is None and not guidance
        self.selection_text.set(f"{len(selected):,}건 선택")
        self.query_btn.configure(state="normal" if selected and idle else "disabled")
        self.query_all_btn.configure(state="normal" if idle and (self.common.rows or self.projects.rows) else "disabled")

    def all_rows(self) -> list[ProductRow]:
        return [*self.common.rows.values(), *self.projects.rows.values()]

    def update_summary(self) -> None:
        counts = {status: 0 for status in (PATCH_NEEDED, END_OF_SUPPORT, UNCHECKED, NOT_QUERIED)}
        for row in self.all_rows():
            saved = self.results.get(row.key)
            if saved:
                for flag in row_flags(row, saved):
                    if flag in (PATCH_NEEDED, END_OF_SUPPORT):
                        counts[flag] += 1
            if status := security_status(row, saved):
                counts[status] += 1
        self.summary_text.set("두 탭 합계   " + "  ·  ".join(f"{status} {count:,}건" for status, count in counts.items()))

    def update_data(self, snapshot: ScanSnapshot) -> None:
        rows = product_rows(snapshot)
        self.common.set_rows([row for row in rows if not row.project], self.results)
        self.projects.set_rows([row for row in rows if row.project], self.results)
        self.update_summary()

    def start(self, *, all_items: bool = False) -> None:
        if self.stop_signal is not None:
            return
        rows = self.all_rows() if all_items else self.active_tab().selected_rows()
        keys = list(dict.fromkeys(row.key for row in rows))
        supported = [key for key in keys if key.provider and key.installed is not None]
        self.unsupported = len(keys) - len(supported)
        if not supported:
            self.status.set("조회 가능한 공개 제품 또는 실제 버전이 없습니다.")
            return
        stop = self.stop_signal = threading.Event()
        self.failures = self.last_count = 0
        self.progress.configure(maximum=len(supported), value=0)
        self.progress.pack(fill="x", pady=(0, 8), before=self.notebook)
        self.status.set("공식 배포 및 보안 정보를 조회하는 중입니다.")
        self.stop_btn.configure(state="normal")
        self.sync_selection()

        def work() -> None:
            updates = {}

            def done(step, total, key, result):
                updates[key] = result
                self.pending.put(("result", step, total, key, result))

            error = False
            cache_error = False
            try:
                PatchLookup(stop).run(supported, lambda *args: self.pending.put(("progress", *args)), done)
            except Exception:
                error = True
            try:
                if any(result.parts or result.failed for result in updates.values()):
                    self.cache.merge(updates)
            except OSError:
                cache_error = True
            finally:
                self.pending.put(("done", stop.is_set(), error, cache_error))

        try:
            threading.Thread(target=work, daemon=True).start()
        except RuntimeError:
            self.finish(False, True, False)
            return
        self.after(70, self.poll)

    def poll(self) -> None:
        dirty = False
        while True:
            try:
                event, *args = self.pending.get_nowait()
            except queue.Empty:
                break
            if event == "done":
                if dirty:
                    self.refresh_results()
                self.finish(*args)
                return
            if event == "progress" and not self.stop_signal.is_set():
                index, total, key = args
                self.status.set(f"조회 중 {index + 1} / {total}   {key.name} {key.version}")
            elif event == "result":
                step, _total, key, result = args
                previous = self.results.get(key, LookupResult())
                self.results[key] = LookupResult(previous.parts | result.parts, result.failed)
                if "security" in result.parts:
                    self.fresh_security.add(key)
                if "security" in result.failed:
                    self.fresh_security.discard(key)
                self.last_count = step
                self.failures += bool(result.failed)
                self.progress.configure(value=step)
                dirty = True
        if dirty:
            self.refresh_results()
        self.after(70, self.poll)

    def refresh_results(self) -> None:
        self.common.render()
        self.projects.render()
        self.update_summary()

    def stop(self) -> None:
        if self.stop_signal is not None:
            self.stop_signal.set()
            self.stop_btn.configure(state="disabled")
            self.status.set("중지 요청됨. 진행 중인 연결을 정리하고 있습니다.")

    def finish(self, stopped: bool, error: bool, cache_error: bool) -> None:
        self.stop_signal = None
        self.progress.pack_forget()
        self.stop_btn.configure(state="disabled")
        message = "조회 중지" if stopped else "조회 오류" if error else "조회 완료"
        details = [f"{self.last_count}건 처리"]
        if self.failures:
            details.append(f"{self.failures}건 일부 또는 전체 실패. 저장된 자료가 있는 경우 표시합니다")
        if self.unsupported:
            details.append(f"{self.unsupported}건 미확인")
        if cache_error:
            details.append("로컬 저장 실패")
        self.status.set(f"{message}  ·  " + "  ·  ".join(details))
        self.sync_selection()

    def destroy_view(self, event) -> None:
        if event.widget is self and self.stop_signal is not None:
            self.stop_signal.set()

    def show_details(self, row: ProductRow) -> tk.Toplevel:
        saved = self.results.get(row.key)
        result = saved or LookupResult()
        flags = display_flags(row_flags(row, result), security_status(row, saved))
        return open_details(self, row, result, flags, row.key in self.fresh_security)
