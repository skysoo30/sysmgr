"""Windows 보안 업데이트 및 핫픽스 이력 읽기 전용 수집기."""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Optional

from sysmgr.core.interfaces import BaseCollector, ProgressCallback
from sysmgr.core.models import UNKNOWN, WindowsUpdateItem
from sysmgr.core.safety import safe_run_command

_KB_PATTERN = re.compile(r"\b(KB\d{4,9})\b", re.IGNORECASE)


def _normalize_date(raw: object) -> str:
    """다양한 날짜 포맷을 YYYY-MM-DD 형태로 통일한다."""
    if raw is None:
        return UNKNOWN
    if isinstance(raw, datetime):
        return raw.strftime("%Y-%m-%d")

    text = str(raw).strip()
    if not text:
        return UNKNOWN

    # pywintypes.datetime 등 ISO 형태 처리
    m_iso = re.match(r"^(\d{4})-(\d{2})-(\d{2})", text)
    if m_iso:
        return f"{m_iso.group(1)}-{m_iso.group(2)}-{m_iso.group(3)}"

    for fmt in ("%m/%d/%Y", "%Y/%m/%d", "%Y.%m.%d", "%Y%m%d", "%m/%d/%Y %I:%M:%S %p"):
        try:
            return datetime.strptime(text.split(" ")[0], fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue

    # 16진수 FILETIME 문자열이 들어온 경우 처리
    if re.fullmatch(r"[0-9a-fA-F]{16}", text):
        try:
            filetime = int(text, 16)
            unix_ts = (filetime - 116444736000000000) / 10_000_000
            if unix_ts > 0:
                return datetime.fromtimestamp(unix_ts).strftime("%Y-%m-%d")
        except (OSError, ValueError):
            pass

    return text


def _collect_qfe_via_wmi() -> list[WindowsUpdateItem]:
    items: list[WindowsUpdateItem] = []
    try:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        try:
            def _query() -> list[WindowsUpdateItem]:
                out_items: list[WindowsUpdateItem] = []
                wmi = win32com.client.GetObject(r"winmgmts:\\.\root\cimv2")
                for row in wmi.ExecQuery("SELECT HotFixID, Description, InstalledOn FROM Win32_QuickFixEngineering"):
                    kb = str(getattr(row, "HotFixID", "") or "").strip().upper()
                    if not kb:
                        continue
                    desc = str(getattr(row, "Description", "") or "").strip() or "보안/시스템 업데이트"
                    installed_on = _normalize_date(getattr(row, "InstalledOn", None))
                    out_items.append(
                        WindowsUpdateItem(
                            kb_id=kb,
                            description=desc,
                            installed_on=installed_on,
                            source="Win32_QuickFixEngineering",
                        )
                    )
                return out_items

            items = _query()
        finally:
            pythoncom.CoUninitialize()
    except Exception:
        pass
    return items


def _collect_qfe_via_powershell() -> list[WindowsUpdateItem]:
    items: list[WindowsUpdateItem] = []
    cmd = [
        "powershell",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-Command",
        "Get-HotFix | Select-Object HotFixID, Description, @{N='InstalledOnStr';E={if($_.InstalledOn){$_.InstalledOn.ToString('yyyy-MM-dd')}else{''}}} | ConvertTo-Json -Compress",
    ]
    code, out, _ = safe_run_command(cmd, timeout=12.0)
    if code != 0 or not out:
        return items
    try:
        data = json.loads(out)
        if isinstance(data, dict):
            data = [data]
        for row in data:
            kb = str(row.get("HotFixID", "") or "").strip().upper()
            if not kb:
                continue
            desc = str(row.get("Description", "") or "").strip() or "보안/시스템 업데이트"
            installed_on = _normalize_date(row.get("InstalledOnStr"))
            items.append(
                WindowsUpdateItem(
                    kb_id=kb,
                    description=desc,
                    installed_on=installed_on,
                    source="Get-HotFix",
                )
            )
    except (ValueError, TypeError):
        pass
    return items


def _collect_wua_history_offline() -> list[WindowsUpdateItem]:
    """로컬 Windows Update 이력 DB만 읽기 전용으로 조회한다(인터넷 연결 없음)."""
    items: list[WindowsUpdateItem] = []
    try:
        import pythoncom
        import win32com.client.dynamic

        pythoncom.CoInitialize()
        try:
            def _query() -> list[WindowsUpdateItem]:
                out_items: list[WindowsUpdateItem] = []
                session = win32com.client.dynamic.Dispatch("Microsoft.Update.Session")
                searcher = session.CreateUpdateSearcher()
                total = int(searcher.GetTotalHistoryCount())
                if total <= 0:
                    return out_items
                fetch_count = min(total, 200)
                history = searcher.QueryHistory(0, fetch_count)
                for entry in history:
                    # ResultCode: 2 == Succeeded
                    if int(getattr(entry, "ResultCode", 0)) != 2:
                        continue
                    title = str(getattr(entry, "Title", "") or "").strip()
                    match = _KB_PATTERN.search(title)
                    if not match:
                        continue
                    kb = match.group(1).upper()
                    date_val = getattr(entry, "Date", None)
                    installed_on = _normalize_date(date_val)
                    out_items.append(
                        WindowsUpdateItem(
                            kb_id=kb,
                            description=title,
                            installed_on=installed_on,
                            source="Windows Update 이력",
                        )
                    )
                return out_items

            items = _query()
        finally:
            pythoncom.CoUninitialize()
    except Exception:
        pass
    return items


class WindowsUpdatesCollector(BaseCollector):
    """Windows 보안 업데이트 및 핫픽스 설치 내역을 조회한다."""

    name = "windows_updates"

    def collect(self, progress_cb: Optional[ProgressCallback] = None) -> list[WindowsUpdateItem]:
        if progress_cb:
            progress_cb("Windows 보안 업데이트 내역 조회 중...", 2, 5)

        qfe_items = _collect_qfe_via_wmi()
        if not qfe_items:
            qfe_items = _collect_qfe_via_powershell()

        wua_items = _collect_wua_history_offline()

        merged: dict[str, WindowsUpdateItem] = {}
        for item in qfe_items + wua_items:
            key = item.kb_id.upper()
            if key not in merged:
                merged[key] = item
            else:
                existing = merged[key]
                if existing.installed_on == UNKNOWN and item.installed_on != UNKNOWN:
                    existing.installed_on = item.installed_on
                if len(item.description) > len(existing.description) and existing.description in (
                    UNKNOWN,
                    "Update",
                    "Security Update",
                    "보안/시스템 업데이트",
                ):
                    existing.description = item.description

        result = list(merged.values())
        result.sort(
            key=lambda x: (x.installed_on if x.installed_on != UNKNOWN else "0000-00-00", x.kb_id),
            reverse=True,
        )
        return result
