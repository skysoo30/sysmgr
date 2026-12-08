"""Django 프로젝트 및 Python 가상환경 읽기 전용 검사기."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Optional

from sysmgr.core.interfaces import BaseProjectInspector
from sysmgr.core.models import NOT_INSTALLED, UNKNOWN, LibraryItem, ProjectInfo
from sysmgr.core.safety import is_sensitive_path, is_tool_runtime_path, safe_run_command

_COMMON_VENV_NAMES = (".venv", "venv", "env", "virtualenv")


def _parse_pyvenv_cfg(venv_dir: Path) -> dict[str, str]:
    cfg_path = venv_dir / "pyvenv.cfg"
    info: dict[str, str] = {}
    if not cfg_path.exists() or is_sensitive_path(cfg_path):
        return info
    try:
        for line in cfg_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                info[k.strip().lower()] = v.strip()
    except OSError:
        pass
    return info


def _find_venv_python(venv_dir: Path) -> Optional[Path]:
    for rel in (Path("Scripts") / "python.exe", Path("bin") / "python", Path("python.exe")):
        cand = venv_dir / rel
        if cand.exists() and cand.is_file():
            return cand
    return None


def _read_dist_info_libraries(venv_dir: Path) -> list[LibraryItem]:
    """가상환경 코드를 실행하지 않고 dist-info METADATA에서 설치 라이브러리를 안전하게 읽는다."""
    site_packages_dirs = [
        venv_dir / "Lib" / "site-packages",
        venv_dir / "lib" / "site-packages",
    ]
    # POSIX 형태 레이아웃 지원
    if (venv_dir / "lib").exists():
        for child in (venv_dir / "lib").glob("python*/site-packages"):
            site_packages_dirs.append(child)

    libs: dict[str, LibraryItem] = {}
    for sp in site_packages_dirs:
        if not sp.exists() or not sp.is_dir():
            continue
        try:
            entries = list(os.scandir(sp))
        except OSError:
            continue

        for entry in entries:
            name_lower = entry.name.lower()
            if name_lower.endswith(".dist-info") and entry.is_dir():
                meta_file = Path(entry.path) / "METADATA"
                if not meta_file.exists() or is_sensitive_path(meta_file):
                    continue
                pkg_name, pkg_ver = _parse_metadata_header(meta_file)
                if pkg_name:
                    libs[pkg_name.lower()] = LibraryItem(name=pkg_name, version=pkg_ver or UNKNOWN)
            elif name_lower.endswith(".egg-info"):
                meta_file = Path(entry.path) / "PKG-INFO" if entry.is_dir() else Path(entry.path)
                if meta_file.exists() and meta_file.is_file() and not is_sensitive_path(meta_file):
                    pkg_name, pkg_ver = _parse_metadata_header(meta_file)
                    if pkg_name and pkg_name.lower() not in libs:
                        libs[pkg_name.lower()] = LibraryItem(name=pkg_name, version=pkg_ver or UNKNOWN)

    result = list(libs.values())
    result.sort(key=lambda item: item.name.lower())
    return result


def _parse_metadata_header(meta_path: Path) -> tuple[str, str]:
    pkg_name = ""
    pkg_ver = ""
    try:
        with meta_path.open("r", encoding="utf-8", errors="replace") as f:
            for idx, line in enumerate(f):
                if idx > 40 or not line.strip():
                    break
                if line.startswith("Name:"):
                    pkg_name = line.split(":", 1)[1].strip()
                elif line.startswith("Version:"):
                    pkg_ver = line.split(":", 1)[1].strip()
                if pkg_name and pkg_ver:
                    break
    except OSError:
        pass
    return pkg_name, pkg_ver


def _detect_venv_in_project(project_dir: Path) -> Optional[Path]:
    # 1) 현재 폴더 자체가 가상환경인 경우
    if (project_dir / "pyvenv.cfg").exists():
        return project_dir

    # 2) 일반적인 내부 가상환경 폴더명 확인
    for name in _COMMON_VENV_NAMES:
        cand = project_dir / name
        if (cand / "pyvenv.cfg").exists() and not is_tool_runtime_path(cand):
            return cand

    # 3) 직계 하위 폴더 중 pyvenv.cfg가 있는 가상환경 탐색
    try:
        for entry in os.scandir(project_dir):
            if entry.is_dir(follow_symlinks=False):
                cand = Path(entry.path)
                if (cand / "pyvenv.cfg").exists() and not is_tool_runtime_path(cand):
                    return cand
    except OSError:
        pass
    return None


def _is_django_project_dir(project_dir: Path) -> bool:
    if (project_dir / "manage.py").is_file():
        return True
    # Django 표준 구조 확인 (settings.py 내용은 절대 읽지 않음)
    try:
        for entry in os.scandir(project_dir):
            if entry.is_dir(follow_symlinks=False):
                sub = Path(entry.path)
                if (sub / "wsgi.py").is_file() or (sub / "asgi.py").is_file():
                    return True
    except OSError:
        pass
    return False


class PythonDjangoInspector(BaseProjectInspector):
    """Django 프로젝트 및 Python 가상환경 검사기."""

    inspector_type = "python_django"

    def can_inspect(self, path: Path) -> bool:
        if not path.exists() or not path.is_dir() or is_tool_runtime_path(path):
            return False
        if (path / "pyvenv.cfg").is_file():
            return True
        if _is_django_project_dir(path):
            return True
        if (path / "requirements.txt").is_file() or (path / "pyproject.toml").is_file():
            return True
        if _detect_venv_in_project(path) is not None:
            return True
        return False

    def inspect(self, path: Path, registration_type: str = "자동 검색") -> Optional[ProjectInfo]:
        if is_tool_runtime_path(path):
            return None

        is_self_venv = (path / "pyvenv.cfg").is_file()
        is_django = _is_django_project_dir(path)
        venv_dir = _detect_venv_in_project(path)

        project_type = "Python 프로젝트"
        if is_django:
            project_type = "Django 프로젝트"
        elif is_self_venv:
            project_type = "Python 가상환경"

        py_ver = UNKNOWN
        py_exe_str = UNKNOWN
        venv_str = str(venv_dir) if venv_dir else NOT_INSTALLED
        libraries: list[LibraryItem] = []

        if venv_dir is not None:
            cfg = _parse_pyvenv_cfg(venv_dir)
            if "version" in cfg:
                py_ver = cfg["version"]
            elif "version_info" in cfg:
                py_ver = cfg["version_info"]

            py_exe = _find_venv_python(venv_dir)
            if py_exe:
                py_exe_str = str(py_exe)
                if py_ver == UNKNOWN:
                    rc, out, err = safe_run_command([str(py_exe), "--version"], timeout=3.0)
                    if rc == 0:
                        m = re.search(r"(\d+\.\d+\.\d+)", out or err)
                        if m:
                            py_ver = m.group(1)

            libraries = _read_dist_info_libraries(venv_dir)

        django_ver = NOT_INSTALLED
        waitress_ver = NOT_INSTALLED
        for lib in libraries:
            lname = lib.name.lower()
            if lname == "django":
                django_ver = lib.version
            elif lname == "waitress":
                waitress_ver = lib.version

        notes_parts: list[str] = []
        if is_django and venv_dir is None:
            notes_parts.append("프로젝트 내 가상환경 미감지")
        if is_self_venv:
            notes_parts.append("단독 가상환경")

        return ProjectInfo(
            name=path.name or str(path),
            path=str(path),
            registration_type=registration_type,
            project_type=project_type,
            python_version=py_ver,
            python_path=py_exe_str,
            venv_path=venv_str,
            django_version=django_ver,
            waitress_version=waitress_ver,
            libraries=libraries,
            library_count=len(libraries),
            notes=", ".join(notes_parts),
        )
