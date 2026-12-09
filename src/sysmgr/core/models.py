"""공통 도메인 데이터 모델."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

UNKNOWN = "확인 불가"
NOT_INSTALLED = "미설치"
INSTALLED = "설치됨"


@dataclass
class DiskInfo:
    """디스크 드라이브 용량 정보."""

    drive: str
    mountpoint: str
    fstype: str
    total_bytes: Optional[int] = None
    used_bytes: Optional[int] = None
    free_bytes: Optional[int] = None
    percent: Optional[float] = None
    status: str = "정상"


@dataclass
class SystemInfo:
    """시스템 하드웨어 및 OS 기본 정보."""

    hostname: str = UNKNOWN
    os_name: str = UNKNOWN
    os_version: str = UNKNOWN
    os_build: str = UNKNOWN
    architecture: str = UNKNOWN
    cpu_name: str = UNKNOWN
    cpu_cores_physical: Optional[int] = None
    cpu_cores_logical: Optional[int] = None
    memory_total_bytes: Optional[int] = None
    memory_used_bytes: Optional[int] = None
    memory_percent: Optional[float] = None
    uptime_seconds: Optional[int] = None
    uptime_text: str = UNKNOWN
    boot_time_text: str = UNKNOWN
    disks: list[DiskInfo] = field(default_factory=list)


@dataclass
class WindowsUpdateItem:
    """Windows 보안 업데이트 항목."""

    kb_id: str
    description: str = UNKNOWN
    installed_on: str = UNKNOWN
    source: str = UNKNOWN


@dataclass
class InstalledAppItem:
    """설치된 소프트웨어 항목."""

    name: str
    version: str = UNKNOWN
    publisher: str = UNKNOWN
    install_date: str = UNKNOWN
    install_location: str = UNKNOWN
    arch: str = UNKNOWN
    source: str = UNKNOWN


@dataclass
class DevEnvItem:
    """개발 및 서버 환경 항목."""

    category: str
    product_name: str
    installed: bool
    status_text: str
    version: str = NOT_INSTALLED
    install_path: str = "-"
    service_name: str = "-"
    service_status: str = "-"
    notes: str = ""
    is_tool_runtime: bool = False
    registered_version: str = "-"


@dataclass
class LibraryItem:
    """프로젝트에 설치된 라이브러리 항목."""

    name: str
    version: str = UNKNOWN


@dataclass
class ProjectInfo:
    """개별 프로젝트 정보."""

    name: str
    path: str
    registration_type: str = "자동 검색"
    project_type: str = "Python 프로젝트"
    python_version: str = UNKNOWN
    python_path: str = UNKNOWN
    venv_path: str = UNKNOWN
    django_version: str = NOT_INSTALLED
    waitress_version: str = NOT_INSTALLED
    libraries: list[LibraryItem] = field(default_factory=list)
    library_count: int = 0
    notes: str = ""


@dataclass
class ScanSnapshot:
    """전체 시스템 조회 스냅샷."""

    collected_at: str = ""
    app_version: str = "1.0.0"
    system_info: Optional[SystemInfo] = None
    updates: list[WindowsUpdateItem] = field(default_factory=list)
    installed_apps: list[InstalledAppItem] = field(default_factory=list)
    dev_envs: list[DevEnvItem] = field(default_factory=list)
    projects: list[ProjectInfo] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
