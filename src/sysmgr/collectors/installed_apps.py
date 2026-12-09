"""Windows 레지스트리 기반 전체 설치 소프트웨어 목록 읽기 전용 수집기."""

from __future__ import annotations

import re
import winreg
from pathlib import PureWindowsPath
from typing import NamedTuple, Optional

from sysmgr.core.interfaces import BaseCollector, ProgressCallback
from sysmgr.core.models import UNKNOWN, InstalledAppItem

_UNINSTALL_PATHS = [
    (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", winreg.KEY_WOW64_64KEY, "64-bit", "HKLM(64)"),
    (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", winreg.KEY_WOW64_32KEY, "32-bit", "HKLM(32)"),
    (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", 0, "사용자", "HKCU"),
]


class InstalledVersion(NamedTuple):
    name: str
    version: str
    location: str


def _registration_location(key: winreg.HKEYType) -> str:
    location = _read_value(key, "InstallLocation")
    if location:
        return location
    icon = re.fullmatch(r'\s*"?([^"\r\n]+?\.exe)"?(?:\s*,\s*-?\d+)?\s*', _read_value(key, "DisplayIcon"), re.IGNORECASE)
    if icon and PureWindowsPath(icon.group(1)).is_absolute():
        return str(PureWindowsPath(icon.group(1)).parent)
    return ""


def read_installed_versions() -> tuple[list[InstalledVersion], bool]:
    """프로그램 등록 버전을 읽고 레지스트리 조회가 불완전했는지 반환한다."""
    entries: list[InstalledVersion] = []
    incomplete = False
    for hive, subkey_path, wow_flag, _, _ in _UNINSTALL_PATHS:
        access = winreg.KEY_READ | wow_flag
        try:
            with winreg.OpenKey(hive, subkey_path, 0, access) as root:
                for index in range(winreg.QueryInfoKey(root)[0]):
                    try:
                        with winreg.OpenKey(root, winreg.EnumKey(root, index), 0, access) as key:
                            name = _read_value(key, "DisplayName")
                            if not name or _read_value(key, "ParentKeyName"):
                                continue
                            if _read_value(key, "ReleaseType").lower() in {"update", "hotfix", "security update"}:
                                continue
                            try:
                                version, _ = winreg.QueryValueEx(key, "DisplayVersion")
                                version = str(version or "").strip() or "-"
                            except FileNotFoundError:
                                version = "-"
                            except OSError:
                                version = UNKNOWN
                            entries.append(InstalledVersion(name, version, _registration_location(key)))
                    except FileNotFoundError:
                        continue
                    except OSError:
                        incomplete = True
        except FileNotFoundError:
            continue
        except OSError:
            incomplete = True
    return entries, incomplete


def _read_value(key: winreg.HKEYType, name: str) -> str:
    try:
        val, _ = winreg.QueryValueEx(key, name)
        if val is None:
            return ""
        return str(val).strip()
    except OSError:
        return ""


def _read_dword(key: winreg.HKEYType, name: str) -> int:
    try:
        val, _ = winreg.QueryValueEx(key, name)
        return int(val)
    except (OSError, ValueError, TypeError):
        return 0


def _format_install_date(raw: str) -> str:
    raw = raw.strip()
    if re.fullmatch(r"\d{8}", raw):
        return f"{raw[0:4]}-{raw[4:6]}-{raw[6:8]}"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        return raw
    return raw or UNKNOWN


class InstalledAppsCollector(BaseCollector):
    """설치된 전체 프로그램 목록(프로그램명, 버전, 제조사, 설치일, 설치경로)을 조회한다."""

    name = "installed_apps"

    def collect(self, progress_cb: Optional[ProgressCallback] = None) -> list[InstalledAppItem]:
        if progress_cb:
            progress_cb("설치된 프로그램 목록 조회 중...", 2, 5)

        dedup: dict[tuple[str, str, str], InstalledAppItem] = {}

        for hive, subkey_path, wow_flag, arch, source_label in _UNINSTALL_PATHS:
            access = winreg.KEY_READ | wow_flag
            try:
                root_key = winreg.OpenKey(hive, subkey_path, 0, access)
            except OSError:
                continue

            with root_key:
                try:
                    subkey_count, _, _ = winreg.QueryInfoKey(root_key)
                except OSError:
                    continue

                for idx in range(subkey_count):
                    try:
                        sub_name = winreg.EnumKey(root_key, idx)
                        with winreg.OpenKey(root_key, sub_name, 0, access) as app_key:
                            if _read_dword(app_key, "SystemComponent") == 1:
                                continue
                            if _read_value(app_key, "ParentKeyName"):
                                continue
                            release_type = _read_value(app_key, "ReleaseType").lower()
                            if release_type in {"update", "hotfix", "security update"}:
                                continue

                            display_name = _read_value(app_key, "DisplayName")
                            if not display_name:
                                continue

                            version = _read_value(app_key, "DisplayVersion") or UNKNOWN
                            publisher = _read_value(app_key, "Publisher") or UNKNOWN
                            install_date = _format_install_date(_read_value(app_key, "InstallDate"))
                            install_loc = _read_value(app_key, "InstallLocation") or UNKNOWN

                            key = (display_name.lower(), version.lower(), arch)
                            candidate = InstalledAppItem(
                                name=display_name,
                                version=version,
                                publisher=publisher,
                                install_date=install_date,
                                install_location=install_loc,
                                arch=arch,
                                source=source_label,
                            )
                            if key not in dedup:
                                dedup[key] = candidate
                            else:
                                existing = dedup[key]
                                if existing.install_location == UNKNOWN and candidate.install_location != UNKNOWN:
                                    existing.install_location = candidate.install_location
                                if existing.publisher == UNKNOWN and candidate.publisher != UNKNOWN:
                                    existing.publisher = candidate.publisher
                                if existing.install_date == UNKNOWN and candidate.install_date != UNKNOWN:
                                    existing.install_date = candidate.install_date
                    except OSError:
                        continue

        items = list(dedup.values())
        items.sort(key=lambda x: (x.name.lower(), x.version.lower()))
        return items
