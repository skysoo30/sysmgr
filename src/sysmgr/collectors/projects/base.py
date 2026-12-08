"""개별 프로젝트 자동 탐색 및 확장 가능한 검사기 오케스트레이션."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from sysmgr.core.interfaces import BaseProjectInspector, ProgressCallback
from sysmgr.core.models import ProjectInfo
from sysmgr.core.safety import is_excluded_dir, is_tool_runtime_path


class ProjectDiscoveryEngine:
    """사용자 지정 경로 내에서 깊이 제한을 두고 프로젝트를 안전하게 탐색한다."""

    def __init__(self, inspectors: list[BaseProjectInspector]) -> None:
        self.inspectors = inspectors

    def discover(
        self,
        search_roots: list[str],
        max_depth: int = 4,
        manual_paths: Optional[list[str]] = None,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> list[ProjectInfo]:
        max_depth = max(1, min(int(max_depth), 10))
        results: list[ProjectInfo] = []
        seen_paths: set[str] = set()

        # 1) 수동 등록 프로젝트 우선 검사
        for raw_path in manual_paths or []:
            p = Path(raw_path)
            if not p.exists() or not p.is_dir():
                results.append(
                    ProjectInfo(
                        name=p.name or raw_path,
                        path=str(p),
                        registration_type="수동 등록",
                        project_type="경로 확인 불가",
                        notes="폴더가 존재하지 않거나 접근할 수 없습니다.",
                    )
                )
                continue

            norm = os.path.normcase(str(p.resolve()))
            seen_paths.add(norm)
            info = self._inspect_with_any(p, "수동 등록")
            if info:
                results.append(info)
            else:
                results.append(
                    ProjectInfo(
                        name=p.name,
                        path=str(p),
                        registration_type="수동 등록",
                        project_type="일반 폴더 (Python/가상환경 미감지)",
                    )
                )

        # 2) 선택된 검색 대상 드라이브/폴더 내 제한 깊이 자동 검색
        valid_roots = [Path(r) for r in search_roots if r and Path(r).exists() and Path(r).is_dir()]
        total_roots = max(1, len(valid_roots))
        for idx, root in enumerate(valid_roots, start=1):
            if progress_cb:
                progress_cb(f"프로젝트 탐색 중: {root}", idx, total_roots)
            self._walk_limited(root, 0, max_depth, seen_paths, results)

        results.sort(key=lambda item: (0 if item.registration_type == "수동 등록" else 1, item.name.lower(), item.path.lower()))
        return results

    def _inspect_with_any(self, path: Path, registration_type: str) -> Optional[ProjectInfo]:
        for inspector in self.inspectors:
            if inspector.can_inspect(path):
                info = inspector.inspect(path, registration_type=registration_type)
                if info is not None:
                    return info
        return None

    def _walk_limited(
        self,
        current: Path,
        depth: int,
        max_depth: int,
        seen_paths: set[str],
        results: list[ProjectInfo],
    ) -> None:
        if depth > max_depth:
            return
        if is_tool_runtime_path(current):
            return

        try:
            norm = os.path.normcase(str(current.resolve()))
        except OSError:
            return

        # 이미 검사된 경로(또는 수동 등록 경로)이면 하위 중복 탐색 방지 판단
        if norm not in seen_paths:
            info = self._inspect_with_any(current, "자동 검색")
            if info is not None:
                seen_paths.add(norm)
                if info.venv_path and info.venv_path != "확인 불가":
                    try:
                        seen_paths.add(os.path.normcase(str(Path(info.venv_path).resolve())))
                    except OSError:
                        pass
                results.append(info)
                # 프로젝트 루트를 찾았으면 그 내부 하위 폴더(venv 포함) 재귀는 건너뜀
                return

        if depth == max_depth:
            return

        try:
            with os.scandir(current) as it:
                entries = sorted(it, key=lambda e: e.name.lower())
        except OSError:
            return

        for entry in entries:
            try:
                if not entry.is_dir(follow_symlinks=False):
                    continue
            except OSError:
                continue
            if is_excluded_dir(entry.name):
                continue
            self._walk_limited(Path(entry.path), depth + 1, max_depth, seen_paths, results)
