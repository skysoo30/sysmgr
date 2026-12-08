"""읽기 전용 안전장치 및 도구 런타임 격리 유틸리티."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Iterable, Optional, Sequence

# 열람/접근 금지 민감 파일명 및 확장자
SENSITIVE_FILENAMES = {
    ".env",
    ".env.local",
    ".env.prod",
    ".env.production",
    ".env.dev",
    ".env.development",
    ".env.staging",
    "secrets.json",
    "secrets.yml",
    "secrets.yaml",
    "credentials.json",
    "id_rsa",
    "id_ed25519",
}

SENSITIVE_KEYWORDS = (
    ".env.",
    "secret",
    "password",
    "passwd",
    "credential",
    "private_key",
)

SENSITIVE_EXTENSIONS = {
    ".key",
    ".pem",
    ".pfx",
    ".p12",
    ".kdbx",
    ".sqlite",
    ".sqlite3",
    ".db",
}

# 프로젝트 탐색 시 무제한 검색 및 불필요한 시스템/대용량 폴더 접근 방지
EXCLUDED_DIR_NAMES = {
    "windows",
    "$recycle.bin",
    "system volume information",
    "programdata",
    "recovery",
    "perflogs",
    "msocache",
    "node_modules",
    ".git",
    ".svn",
    ".hg",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".tox",
    ".nox",
    "appdata",
    "winsxs",
    "$windows.~bt",
    "$windows.~ws",
}


def is_sensitive_path(path: Path) -> bool:
    """비밀번호, .env, DB 파일 등 열람 금지 대상인지 검사한다."""
    name_lower = path.name.lower()
    if name_lower in SENSITIVE_FILENAMES or name_lower.startswith(".env"):
        return True
    if path.suffix.lower() in SENSITIVE_EXTENSIONS:
        return True
    return any(keyword in name_lower for keyword in SENSITIVE_KEYWORDS)


def is_excluded_dir(dir_name: str) -> bool:
    """탐색 대상에서 제외할 시스템/캐시 폴더인지 확인한다."""
    return dir_name.strip().lower() in EXCLUDED_DIR_NAMES


def _normalize_path(path: Path | str) -> str:
    try:
        return os.path.normcase(os.path.abspath(str(Path(path).resolve())))
    except OSError:
        return os.path.normcase(os.path.abspath(str(path)))


def get_tool_runtime_roots() -> set[str]:
    """관리 도구 자체에 포함된 Python/가상환경/임시 추출 경로를 반환한다.

    실제 PC에 설치된 Python(예: C:\\Python313)은 제외 대상에 넣지 않고,
    PyInstaller 번들 경로(_MEIPASS, frozen exe 폴더) 또는 도구가 실행 중인
    전용 가상환경(sys.prefix != sys.base_prefix)만 도구 런타임으로 식별한다.
    """
    roots: set[str] = set()
    is_frozen = bool(getattr(sys, "frozen", False))

    if is_frozen:
        exe_path = Path(sys.executable)
        roots.add(_normalize_path(exe_path))
        roots.add(_normalize_path(exe_path.parent))
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            roots.add(_normalize_path(meipass))
    else:
        # 소스 실행 시 도구가 전용 가상환경에서 실행 중이면 해당 가상환경만 도구 런타임으로 간주
        if sys.prefix != sys.base_prefix:
            roots.add(_normalize_path(sys.prefix))
            roots.add(_normalize_path(sys.executable))

    return roots


def is_tool_runtime_path(path: Path | str, runtime_roots: Optional[Iterable[str]] = None) -> bool:
    """주어진 경로가 관리 도구 자체 런타임에 속하는지 확인한다."""
    roots = set(runtime_roots) if runtime_roots is not None else get_tool_runtime_roots()
    if not roots:
        return False

    norm = _normalize_path(path)
    for root in roots:
        if norm == root or norm.startswith(root + os.sep):
            return True
    return False


def safe_run_command(
    args: Sequence[str],
    timeout: float = 4.0,
    cwd: Optional[str] = None,
) -> tuple[int, str, str]:
    """콘솔 창을 띄우지 않고 읽기 전용 명령을 안전하게 실행한다."""
    creationflags = 0
    if sys.platform == "win32":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

    try:
        proc = subprocess.run(
            list(args),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            cwd=cwd,
            creationflags=creationflags,
            shell=False,
        )
        return proc.returncode, (proc.stdout or "").strip(), (proc.stderr or "").strip()
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        return -1, "", str(exc)


def format_bytes(num_bytes: Optional[int]) -> str:
    """바이트 크기를 읽기 쉬운 GB/MB 문자열로 변환한다."""
    if num_bytes is None or num_bytes < 0:
        return "확인 불가"
    gib = 1024 ** 3
    mib = 1024 ** 2
    if num_bytes >= gib:
        return f"{num_bytes / gib:.2f} GB"
    if num_bytes >= mib:
        return f"{num_bytes / mib:.1f} MB"
    return f"{num_bytes / 1024:.1f} KB"


def format_uptime(seconds: Optional[int]) -> str:
    """초 단위 가동시간을 'N일 N시간 N분' 형태로 변환한다."""
    if seconds is None or seconds < 0:
        return "확인 불가"
    days, rem = divmod(int(seconds), 86400)
    hours, rem = divmod(rem, 3600)
    minutes, _ = divmod(rem, 60)
    parts: list[str] = []
    if days:
        parts.append(f"{days}일")
    if hours or days:
        parts.append(f"{hours}시간")
    parts.append(f"{minutes}분")
    return " ".join(parts)
