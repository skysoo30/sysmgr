"""사용자 설정(수동 등록 프로젝트 및 탐색 범위) 로컬 JSON 저장소."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class AppConfig:
    """로컬 사용자 설정 모델."""

    search_roots: list[str] = field(default_factory=list)
    search_depth: int = 4
    manual_projects: list[str] = field(default_factory=list)


def get_config_path() -> Path:
    """특정 PC명이나 드라이브에 종속되지 않는 설정 파일 경로를 반환한다."""
    base_dir = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base_dir) / "SysMgr" / "config.json"


class ConfigStore:
    """로컬 JSON 설정 파일 읽기/쓰기 관리."""

    def __init__(self, config_path: Path | None = None) -> None:
        self.config_path = config_path or get_config_path()

    def load(self) -> AppConfig:
        """설정 파일을 불러오며, 없거나 손상된 경우 기본값을 반환한다."""
        if not self.config_path.exists():
            return AppConfig()
        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
            depth = int(raw.get("search_depth", 4))
            depth = max(1, min(depth, 10))
            return AppConfig(
                search_roots=[str(p) for p in raw.get("search_roots", []) if str(p).strip()],
                search_depth=depth,
                manual_projects=[str(p) for p in raw.get("manual_projects", []) if str(p).strip()],
            )
        except (OSError, ValueError, TypeError):
            return AppConfig()

    def save(self, config: AppConfig) -> None:
        """설정 파일을 UTF-8 JSON으로 저장한다."""
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "search_roots": config.search_roots,
            "search_depth": max(1, min(int(config.search_depth), 10)),
            "manual_projects": config.manual_projects,
        }
        self.config_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
