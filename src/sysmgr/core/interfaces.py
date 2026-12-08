"""수집기 및 향후 확장 모듈을 위한 추상 인터페이스."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Callable, Optional

from sysmgr.core.models import ProjectInfo, ScanSnapshot

ProgressCallback = Callable[[str, int, int], None]


class BaseCollector(ABC):
    """읽기 전용 시스템 정보 수집기 기본 인터페이스."""

    name: str = "base"

    @abstractmethod
    def collect(self, progress_cb: Optional[ProgressCallback] = None) -> Any:
        """대상 정보를 읽기 전용으로 수집하여 반환한다."""


class BaseProjectInspector(ABC):
    """개별 프로젝트 검사기 인터페이스 (향후 Node.js, Java, .NET 확장용)."""

    inspector_type: str = "base"

    @abstractmethod
    def can_inspect(self, path: Path) -> bool:
        """해당 경로가 이 검사기의 대상 프로젝트인지 판별한다."""

    @abstractmethod
    def inspect(self, path: Path, registration_type: str = "자동 검색") -> Optional[ProjectInfo]:
        """프로젝트 메타데이터를 읽기 전용으로 조회한다."""


class BasePromptBuilder(ABC):
    """향후 조회 결과 기반 보안 패치용 프롬프트 생성기 확장 인터페이스 (2차 개발용)."""

    name: str = "base_prompt_builder"

    @abstractmethod
    def build_prompt(self, snapshot: ScanSnapshot) -> str:
        """조회 스냅샷을 기반으로 보안 패치 점검용 프롬프트 문자열을 생성한다."""


class BasePatchProvider(ABC):
    """향후 보안 패치 관리 기능 확장 인터페이스 (1차에서는 미구현)."""

    provider_name: str = "base_patch"

    @abstractmethod
    def analyze(self, snapshot: ScanSnapshot) -> list[dict[str, Any]]:
        """스냅샷 기반 패치 필요 항목을 분석한다."""
