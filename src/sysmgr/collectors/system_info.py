"""시스템 기본 정보(OS, CPU, 메모리, 디스크, 가동시간) 읽기 전용 수집기."""

from __future__ import annotations

import ctypes
import os
import platform
import socket
import time
import winreg
from datetime import datetime
from typing import Optional

import psutil

from sysmgr.core.interfaces import BaseCollector, ProgressCallback
from sysmgr.core.models import UNKNOWN, DiskInfo, SystemInfo
from sysmgr.core.safety import format_uptime


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def _read_reg_str(root: int, subkey: str, name: str) -> str:
    try:
        with winreg.OpenKey(root, subkey, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            val, _ = winreg.QueryValueEx(key, name)
            return str(val).strip()
    except OSError:
        return ""


def _get_wmi_os_info() -> dict[str, str]:
    """WMI Win32_OperatingSystem에서 OS 공식 명칭·버전·아키텍처를 조회한다."""
    info: dict[str, str] = {}
    try:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        try:
            def _query() -> dict[str, str]:
                res: dict[str, str] = {}
                wmi = win32com.client.GetObject(r"winmgmts:\\.\root\cimv2")
                for os_obj in wmi.ExecQuery("SELECT Caption, Version, BuildNumber, OSArchitecture FROM Win32_OperatingSystem"):
                    res["caption"] = str(getattr(os_obj, "Caption", "") or "").strip()
                    res["version"] = str(getattr(os_obj, "Version", "") or "").strip()
                    res["build"] = str(getattr(os_obj, "BuildNumber", "") or "").strip()
                    res["arch"] = str(getattr(os_obj, "OSArchitecture", "") or "").strip()
                    break
                return res

            info = _query()
        finally:
            pythoncom.CoUninitialize()
    except Exception:
        pass
    return info


class SystemInfoCollector(BaseCollector):
    """Windows PC 및 서버의 기본 시스템 사양을 조회한다."""

    name = "system_info"

    def collect(self, progress_cb: Optional[ProgressCallback] = None) -> SystemInfo:
        if progress_cb:
            progress_cb("시스템 기본 정보 조회 중...", 1, 5)

        hostname = os.environ.get("COMPUTERNAME") or socket.gethostname() or UNKNOWN

        # 레지스트리 및 WMI로 OS 정보 조회
        cv_key = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
        reg_product = _read_reg_str(winreg.HKEY_LOCAL_MACHINE, cv_key, "ProductName")
        reg_display_ver = _read_reg_str(winreg.HKEY_LOCAL_MACHINE, cv_key, "DisplayVersion") or _read_reg_str(
            winreg.HKEY_LOCAL_MACHINE, cv_key, "ReleaseId"
        )
        reg_build = _read_reg_str(winreg.HKEY_LOCAL_MACHINE, cv_key, "CurrentBuildNumber") or _read_reg_str(
            winreg.HKEY_LOCAL_MACHINE, cv_key, "CurrentBuild"
        )
        reg_ubr = _read_reg_str(winreg.HKEY_LOCAL_MACHINE, cv_key, "UBR")

        wmi_os = _get_wmi_os_info()
        os_name = wmi_os.get("caption") or reg_product or platform.platform() or UNKNOWN
        # Windows 11 레지스트리 ProductName 호환성 보정
        if reg_build.isdigit() and int(reg_build) >= 22000 and "Windows 10" in os_name and not wmi_os.get("caption"):
            os_name = os_name.replace("Windows 10", "Windows 11")

        os_version = wmi_os.get("version") or platform.version() or UNKNOWN
        if reg_display_ver and reg_display_ver not in os_version:
            os_version = f"{os_version} ({reg_display_ver})"

        build_num = wmi_os.get("build") or reg_build or UNKNOWN
        if build_num != UNKNOWN and reg_ubr:
            os_build = f"{build_num}.{reg_ubr}"
        else:
            os_build = build_num

        arch = wmi_os.get("arch") or os.environ.get("PROCESSOR_ARCHITECTURE") or platform.machine() or UNKNOWN

        cpu_name = _read_reg_str(
            winreg.HKEY_LOCAL_MACHINE,
            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            "ProcessorNameString",
        ) or platform.processor() or UNKNOWN
        cpu_name = " ".join(cpu_name.split())

        try:
            physical_cores = psutil.cpu_count(logical=False)
            logical_cores = psutil.cpu_count(logical=True)
        except Exception:
            physical_cores = None
            logical_cores = os.cpu_count()

        # 메모리 정보
        mem_total: Optional[int] = None
        mem_used: Optional[int] = None
        mem_percent: Optional[float] = None
        try:
            vm = psutil.virtual_memory()
            mem_total = int(vm.total)
            mem_used = int(vm.used)
            mem_percent = float(vm.percent)
        except Exception:
            try:
                stat = _MEMORYSTATUSEX()
                stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
                if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                    mem_total = int(stat.ullTotalPhys)
                    mem_used = int(stat.ullTotalPhys - stat.ullAvailPhys)
                    mem_percent = float(stat.dwMemoryLoad)
            except Exception:
                pass

        # 가동시간 및 부팅 일시
        uptime_seconds: Optional[int] = None
        boot_time_text = UNKNOWN
        try:
            tick_ms = ctypes.windll.kernel32.GetTickCount64()
            uptime_seconds = int(tick_ms // 1000)
            boot_ts = time.time() - uptime_seconds
            boot_time_text = datetime.fromtimestamp(boot_ts).strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            try:
                boot_ts = psutil.boot_time()
                uptime_seconds = max(0, int(time.time() - boot_ts))
                boot_time_text = datetime.fromtimestamp(boot_ts).strftime("%Y-%m-%d %H:%M:%S")
            except Exception:
                pass

        uptime_text = format_uptime(uptime_seconds)

        # 디스크 드라이브별 용량
        disks: list[DiskInfo] = []
        try:
            for part in psutil.disk_partitions(all=False):
                if "cdrom" in (part.opts or "").lower() and not part.fstype:
                    continue
                try:
                    usage = psutil.disk_usage(part.mountpoint)
                    disks.append(
                        DiskInfo(
                            drive=part.device,
                            mountpoint=part.mountpoint,
                            fstype=part.fstype or UNKNOWN,
                            total_bytes=int(usage.total),
                            used_bytes=int(usage.used),
                            free_bytes=int(usage.free),
                            percent=float(usage.percent),
                            status="정상",
                        )
                    )
                except OSError:
                    disks.append(
                        DiskInfo(
                            drive=part.device,
                            mountpoint=part.mountpoint,
                            fstype=part.fstype or UNKNOWN,
                            status=UNKNOWN,
                        )
                    )
        except Exception:
            pass

        return SystemInfo(
            hostname=hostname,
            os_name=os_name,
            os_version=os_version,
            os_build=os_build,
            architecture=arch,
            cpu_name=cpu_name,
            cpu_cores_physical=physical_cores,
            cpu_cores_logical=logical_cores,
            memory_total_bytes=mem_total,
            memory_used_bytes=mem_used,
            memory_percent=mem_percent,
            uptime_seconds=uptime_seconds,
            uptime_text=uptime_text,
            boot_time_text=boot_time_text,
            disks=disks,
        )
