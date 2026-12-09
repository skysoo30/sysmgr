"""PyInstaller를 이용한 단일 EXE 빌드 스크립트."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from uuid import uuid4


def _publish(source: Path, destination: Path) -> None:
    if sys.platform == "win32" and destination.exists():
        import ctypes
        from ctypes import wintypes

        replace_file = ctypes.WinDLL("kernel32", use_last_error=True).ReplaceFileW
        replace_file.argtypes = (
            wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR,
            wintypes.DWORD, wintypes.LPVOID, wintypes.LPVOID,
        )
        replace_file.restype = wintypes.BOOL
        if not replace_file(str(destination), str(source), None, 0, None, None):
            raise ctypes.WinError(ctypes.get_last_error(), f"교체 실패: {destination}")
    else:
        source.replace(destination)


def build() -> int:
    root = Path(__file__).resolve().parent
    dist = root / "dist"
    work = root / "build"
    executable = root / "SysMgr.exe"
    stage = work / f"publish-{uuid4().hex}"
    try:
        work.mkdir(exist_ok=True)
        dist.mkdir(exist_ok=True)
        stage.mkdir()
        try:
            cmd = [
                sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
                "--distpath", str(stage), "--workpath", str(work), str(root / "SysMgr.spec"),
            ]
            print("실행 명령:", " ".join(cmd), flush=True)
            result = subprocess.call(cmd, cwd=str(root))
            if result:
                return result

            built_executable = stage / executable.name
            if not built_executable.is_file():
                raise FileNotFoundError(f"빌드 결과를 찾을 수 없습니다: {built_executable}")

            test_env = os.environ.copy()
            test_env["PYTHONPATH"] = str(root / "src")
            test_env["SYSMGR_TEST_EXE"] = str(built_executable)
            test_env["LOCALAPPDATA"] = str(stage / "test-appdata")
            test_env["PYTHONDONTWRITEBYTECODE"] = "1"
            test_cmd = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"]
            print("자동 테스트 실행", flush=True)
            result = subprocess.call(test_cmd, cwd=str(root), env=test_env)
            if result:
                return result

            print("EXE 시작·종료 테스트 실행", flush=True)
            result = subprocess.call(
                [str(built_executable), "--smoke-gui"], cwd=str(root), env=test_env, timeout=90,
            )
            if result:
                return result

            staged_copy = stage / "SysMgr-user.exe"
            shutil.copy2(built_executable, staged_copy)
            _publish(built_executable, dist / executable.name)
            _publish(staged_copy, executable)
        finally:
            shutil.rmtree(stage)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"실행 파일 빌드·테스트·배치 실패: {exc}", file=sys.stderr)
        return 1

    print(f"사용자 실행 파일: {executable}")
    return 0


if __name__ == "__main__":
    raise SystemExit(build())
