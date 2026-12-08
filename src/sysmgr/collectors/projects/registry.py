"""프로젝트 검사기 레지스트리 (향후 타 언어 프로젝트 검사기 플러그인 등록 지점)."""

from __future__ import annotations

from sysmgr.collectors.projects.base import ProjectDiscoveryEngine
from sysmgr.collectors.projects.python_django import PythonDjangoInspector
from sysmgr.core.interfaces import BaseProjectInspector


def get_default_inspectors() -> list[BaseProjectInspector]:
    """1차 개발 기본 등록 검사기 목록. 향후 Node/Java/.NET 검사기를 추가할 수 있다."""
    return [
        PythonDjangoInspector(),
    ]


def create_discovery_engine() -> ProjectDiscoveryEngine:
    """기본 프로젝트 탐색 엔진 인스턴스를 생성한다."""
    return ProjectDiscoveryEngine(inspectors=get_default_inspectors())
