"""PyInstaller를 이용한 단일 EXE 빌드 스크립트."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def build() -> int:
    root = Path(__file__).resolve().parent
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        str(root / "SysMgr.spec"),
    ]
    print("실행 명령:", " ".join(cmd))
    return subprocess.call(cmd, cwd=str(root))


if __name__ == "__main__":
    raise SystemExit(build())
