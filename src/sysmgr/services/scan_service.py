"""전체 시스템 및 프로젝트 조회 오케스트레이션 서비스."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sysmgr import __version__
from sysmgr.collectors.dev_env import DevEnvCollector
from sysmgr.collectors.installed_apps import InstalledAppsCollector
from sysmgr.collectors.projects.registry import create_discovery_engine
from sysmgr.collectors.system_info import SystemInfoCollector
from sysmgr.collectors.windows_updates import WindowsUpdatesCollector
from sysmgr.core.interfaces import ProgressCallback
from sysmgr.core.models import ProjectInfo, ScanSnapshot


class ScanService:
    """모든 읽기 전용 수집기를 순차 실행하여 스냅샷을 구성한다."""

    def __init__(self) -> None:
        self.system_collector = SystemInfoCollector()
        self.updates_collector = WindowsUpdatesCollector()
        self.apps_collector = InstalledAppsCollector()
        self.dev_env_collector = DevEnvCollector()
        self.project_engine = create_discovery_engine()

    def run_full_scan(
        self,
        search_roots: Optional[list[str]] = None,
        search_depth: int = 4,
        manual_projects: Optional[list[str]] = None,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> ScanSnapshot:
        """전체 시스템·업데이트·설치프로그램·개발환경·프로젝트 조회를 수행한다."""
        errors: list[str] = []
        total_steps = 5

        def emit(msg: str, step: int) -> None:
            if progress_cb:
                progress_cb(msg, step, total_steps)

        emit("시스템 기본 정보 조회 중...", 1)
        sys_info = None
        try:
            sys_info = self.system_collector.collect()
        except Exception as exc:
            errors.append(f"시스템 정보 조회 오류: {exc}")

        emit("Windows 보안 업데이트 조회 중...", 2)
        updates = []
        try:
            updates = self.updates_collector.collect()
        except Exception as exc:
            errors.append(f"Windows 업데이트 조회 오류: {exc}")

        emit("설치된 프로그램 목록 조회 중...", 3)
        apps = []
        try:
            apps = self.apps_collector.collect()
        except Exception as exc:
            errors.append(f"설치 프로그램 조회 오류: {exc}")

        emit("개발 및 서버 환경 조회 중...", 4)
        dev_envs = []
        try:
            dev_envs = self.dev_env_collector.collect()
        except Exception as exc:
            errors.append(f"개발환경 조회 오류: {exc}")

        emit("개별 프로젝트 정보 조회 중...", 5)
        projects: list[ProjectInfo] = []
        try:
            if search_roots or manual_projects:
                projects = self.project_engine.discover(
                    search_roots=search_roots or [],
                    max_depth=search_depth,
                    manual_paths=manual_projects or [],
                )
        except Exception as exc:
            errors.append(f"프로젝트 조회 오류: {exc}")

        collected_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        return ScanSnapshot(
            collected_at=collected_at,
            app_version=__version__,
            system_info=sys_info,
            updates=updates,
            installed_apps=apps,
            dev_envs=dev_envs,
            projects=projects,
            errors=errors,
        )

    def run_project_scan(
        self,
        search_roots: list[str],
        search_depth: int = 4,
        manual_projects: Optional[list[str]] = None,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> list[ProjectInfo]:
        """선택된 드라이브/폴더 및 수동 등록 경로만 프로젝트 탐색을 수행한다."""
        return self.project_engine.discover(
            search_roots=search_roots,
            max_depth=search_depth,
            manual_paths=manual_projects or [],
            progress_cb=progress_cb,
        )
