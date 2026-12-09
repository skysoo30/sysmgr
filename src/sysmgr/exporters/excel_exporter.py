"""openpyxl 기반 다중 시트 엑셀(.xlsx) 내보내기 모듈."""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from sysmgr.core.models import UNKNOWN, ScanSnapshot
from sysmgr.core.safety import format_bytes

_HEADER_FILL = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
_HEADER_FONT = Font(name="맑은 고딕", size=10, bold=True, color="FFFFFF")
_SUBHEADER_FILL = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
_SUBHEADER_FONT = Font(name="맑은 고딕", size=10, bold=True, color="0F172A")
_BODY_FONT = Font(name="맑은 고딕", size=10, color="1E293B")
_THIN_BORDER = Border(
    left=Side(style="thin", color="CBD5E1"),
    right=Side(style="thin", color="CBD5E1"),
    top=Side(style="thin", color="CBD5E1"),
    bottom=Side(style="thin", color="CBD5E1"),
)


def _style_header_row(ws: Worksheet, row_idx: int, col_count: int) -> None:
    for col in range(1, col_count + 1):
        cell = ws.cell(row=row_idx, column=col)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = _THIN_BORDER
    ws.row_dimensions[row_idx].height = 24


def _style_body_rows(ws: Worksheet, start_row: int, end_row: int, col_count: int) -> None:
    for r in range(start_row, end_row + 1):
        for c in range(1, col_count + 1):
            cell = ws.cell(row=r, column=c)
            cell.font = _BODY_FONT
            cell.alignment = Alignment(vertical="center", wrap_text=False)
            cell.border = _THIN_BORDER


def _autofit_columns(ws: Worksheet, min_width: int = 12, max_width: int = 60) -> None:
    for col in ws.columns:
        col_letter = get_column_letter(col[0].column)
        max_len = 0
        for cell in col:
            val = str(cell.value or "")
            # 한글 폭 가중치 보정
            weight = sum(1.7 if ord(ch) > 127 else 1.0 for ch in val)
            if weight > max_len:
                max_len = int(weight)
        ws.column_dimensions[col_letter].width = max(min_width, min(max_len + 4, max_width))


def export_snapshot_to_excel(snapshot: ScanSnapshot, output_path: Path | str) -> Path:
    """조회 스냅샷을 6개 시트(시스템 정보, Windows 업데이트, 설치 프로그램, 개발환경, 프로젝트 정보, 프로젝트별 라이브러리)로 저장한다."""
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)

    wb = Workbook()

    # 1. 시스템 정보 시트
    ws_sys = wb.active
    ws_sys.title = "시스템 정보"
    ws_sys.append(["구분", "항목", "값"])
    _style_header_row(ws_sys, 1, 3)

    ws_sys.append(["조회 메타", "조회 일시", snapshot.collected_at or UNKNOWN])
    ws_sys.append(["조회 메타", "도구 버전", f"v{snapshot.app_version}"])

    si = snapshot.system_info
    if si:
        core_label = (
            f"물리 {si.cpu_cores_physical}코어 / 논리 {si.cpu_cores_logical}스레드"
            if si.cpu_cores_physical and si.cpu_cores_logical
            else UNKNOWN
        )
        mem_text = (
            f"{format_bytes(si.memory_used_bytes)} / {format_bytes(si.memory_total_bytes)} ({si.memory_percent:.1f}%)"
            if si.memory_total_bytes is not None and si.memory_used_bytes is not None and si.memory_percent is not None
            else UNKNOWN
        )
        rows = [
            ("기본 정보", "컴퓨터명", si.hostname),
            ("운영체제", "운영체제명", si.os_name),
            ("운영체제", "버전", si.os_version),
            ("운영체제", "빌드 번호", si.os_build),
            ("운영체제", "시스템 아키텍처", si.architecture),
            ("하드웨어", "CPU", si.cpu_name),
            ("하드웨어", "CPU 코어/스레드", core_label),
            ("하드웨어", "전체 메모리", format_bytes(si.memory_total_bytes)),
            ("하드웨어", "사용 중인 메모리", format_bytes(si.memory_used_bytes)),
            ("하드웨어", "메모리 사용률", mem_text),
            ("가동 정보", "시스템 가동시간", si.uptime_text),
            ("가동 정보", "마지막 부팅 일시", si.boot_time_text),
        ]
        for row in rows:
            ws_sys.append(list(row))

        _style_body_rows(ws_sys, 2, ws_sys.max_row, 3)

        ws_sys.append([])
        disk_header_row = ws_sys.max_row + 1
        ws_sys.append(["드라이브", "파일시스템", "전체 용량", "사용량", "여유 공간", "사용률", "상태"])
        for col in range(1, 8):
            c = ws_sys.cell(row=disk_header_row, column=col)
            c.fill = _SUBHEADER_FILL
            c.font = _SUBHEADER_FONT
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.border = _THIN_BORDER
        for d in si.disks:
            ws_sys.append(
                [
                    d.drive,
                    d.fstype,
                    format_bytes(d.total_bytes),
                    format_bytes(d.used_bytes),
                    format_bytes(d.free_bytes),
                    f"{d.percent:.1f}%" if d.percent is not None else UNKNOWN,
                    d.status,
                ]
            )
        if si.disks:
            _style_body_rows(ws_sys, disk_header_row + 1, ws_sys.max_row, 7)
    else:
        ws_sys.append(["기본 정보", "상태", UNKNOWN])
        _style_body_rows(ws_sys, 2, ws_sys.max_row, 3)

    ws_sys.freeze_panes = "A2"
    _autofit_columns(ws_sys)

    # 2. Windows 업데이트 시트
    ws_upd = wb.create_sheet("Windows 업데이트")
    ws_upd.append(["KB 번호", "구분/설명", "설치일", "조회 출처"])
    _style_header_row(ws_upd, 1, 4)
    for item in snapshot.updates:
        ws_upd.append([item.kb_id, item.description, item.installed_on, item.source])
    if snapshot.updates:
        _style_body_rows(ws_upd, 2, ws_upd.max_row, 4)
    ws_upd.freeze_panes = "A2"
    _autofit_columns(ws_upd)

    # 3. 설치 프로그램 시트
    ws_apps = wb.create_sheet("설치 프로그램")
    ws_apps.append(["프로그램명", "버전", "제조사", "설치일", "설치경로", "아키텍처"])
    _style_header_row(ws_apps, 1, 6)
    for app in snapshot.installed_apps:
        ws_apps.append([app.name, app.version, app.publisher, app.install_date, app.install_location, app.arch])
    if snapshot.installed_apps:
        _style_body_rows(ws_apps, 2, ws_apps.max_row, 6)
    ws_apps.freeze_panes = "A2"
    _autofit_columns(ws_apps)

    # 4. 개발환경 시트
    ws_dev = wb.create_sheet("개발환경")
    ws_dev.append(["구분", "제품명", "설치 여부", "실제 버전", "설치 등록 버전", "설치 경로", "관련 서비스명", "서비스 상태", "비고"])
    _style_header_row(ws_dev, 1, 9)
    for env in snapshot.dev_envs:
        ws_dev.append(
            [
                env.category,
                env.product_name,
                env.status_text,
                env.version,
                env.registered_version,
                env.install_path,
                env.service_name,
                env.service_status,
                env.notes,
            ]
        )
    if snapshot.dev_envs:
        _style_body_rows(ws_dev, 2, ws_dev.max_row, 9)
    ws_dev.freeze_panes = "A2"
    _autofit_columns(ws_dev)

    # 5. 프로젝트 정보 시트
    ws_proj = wb.create_sheet("프로젝트 정보")
    ws_proj.append(
        [
            "프로젝트명",
            "프로젝트 경로",
            "등록 구분",
            "프로젝트 유형",
            "Python 버전",
            "Python 실행경로",
            "가상환경 경로",
            "Django 버전",
            "Waitress 버전",
            "설치 라이브러리 수",
            "비고",
        ]
    )
    _style_header_row(ws_proj, 1, 11)
    for proj in snapshot.projects:
        ws_proj.append(
            [
                proj.name,
                proj.path,
                proj.registration_type,
                proj.project_type,
                proj.python_version,
                proj.python_path,
                proj.venv_path,
                proj.django_version,
                proj.waitress_version,
                proj.library_count,
                proj.notes,
            ]
        )
    if snapshot.projects:
        _style_body_rows(ws_proj, 2, ws_proj.max_row, 11)
    ws_proj.freeze_panes = "A2"
    _autofit_columns(ws_proj)

    # 6. 프로젝트별 라이브러리 시트
    ws_libs = wb.create_sheet("프로젝트별 라이브러리")
    ws_libs.append(["프로젝트명", "프로젝트 경로", "라이브러리명", "버전"])
    _style_header_row(ws_libs, 1, 4)
    for proj in snapshot.projects:
        for lib in proj.libraries:
            ws_libs.append([proj.name, proj.path, lib.name, lib.version])
    if ws_libs.max_row > 1:
        _style_body_rows(ws_libs, 2, ws_libs.max_row, 4)
    ws_libs.freeze_panes = "A2"
    _autofit_columns(ws_libs)

    wb.save(target)
    return target
