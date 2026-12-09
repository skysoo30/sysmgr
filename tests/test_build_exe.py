"""EXE 빌드 결과 배치와 실패 시 기존 배포본 보존을 검증한다."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import build_exe


class TestBuildExe(unittest.TestCase):
    def test_successful_build_publishes_the_dist_executable(self) -> None:
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "build").mkdir()
            (root / "dist").mkdir()
            built_executable = root / "dist" / "SysMgr.exe"
            built_executable.write_bytes(b"old dist executable")
            published_executable = root / "SysMgr.exe"
            published_executable.write_bytes(b"previous executable")

            with patch.object(build_exe, "__file__", str(root / "build_exe.py")), patch.object(
                build_exe.subprocess, "call", side_effect=self.build_candidate
            ) as call:
                self.assertEqual(build_exe.build(), 0)

            build_call, tests_call, smoke_call = call.call_args_list
            candidate = Path(build_call.args[0][build_call.args[0].index("--distpath") + 1]) / "SysMgr.exe"
            self.assertEqual(tests_call.kwargs["env"]["SYSMGR_TEST_EXE"], str(candidate))
            self.assertEqual(tests_call.kwargs["env"]["LOCALAPPDATA"], str(candidate.parent / "test-appdata"))
            self.assertEqual(smoke_call.args[0], [str(candidate), "--smoke-gui"])
            self.assertEqual(built_executable.read_bytes(), b"new executable")
            self.assertEqual(published_executable.read_bytes(), b"new executable")

    def test_failed_tests_preserve_both_previous_executables(self) -> None:
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "dist").mkdir()
            dist_executable = root / "dist" / "SysMgr.exe"
            published_executable = root / "SysMgr.exe"
            dist_executable.write_bytes(b"old dist executable")
            published_executable.write_bytes(b"previous executable")

            for test_command in ("unittest", "--smoke-gui"):
                def fail_test(command, **kwargs):
                    if test_command in command:
                        return 3
                    return self.build_candidate(command, **kwargs)

                with self.subTest(test_command=test_command), patch.object(
                    build_exe, "__file__", str(root / "build_exe.py")
                ), patch.object(build_exe.subprocess, "call", side_effect=fail_test):
                    self.assertEqual(build_exe.build(), 3)
                    self.assertEqual(dist_executable.read_bytes(), b"old dist executable")
                    self.assertEqual(published_executable.read_bytes(), b"previous executable")

    def test_failed_build_or_missing_artifact_preserves_the_existing_executable(self) -> None:
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "build").mkdir()
            published_executable = root / "SysMgr.exe"
            published_executable.write_bytes(b"previous executable")

            for build_status in (1, 0):
                with self.subTest(build_status=build_status), patch.object(
                    build_exe, "__file__", str(root / "build_exe.py")
                ), patch.object(build_exe.subprocess, "call", return_value=build_status):
                    self.assertEqual(build_exe.build(), 1)
                    self.assertEqual(published_executable.read_bytes(), b"previous executable")

    @staticmethod
    def build_candidate(command, **_kwargs):
        if "--distpath" in command:
            stage = Path(command[command.index("--distpath") + 1])
            (stage / "SysMgr.exe").write_bytes(b"new executable")
        return 0
