"""개발 및 서버 환경(다중 버전 및 관련 서비스 상태 포함) 읽기 전용 수집기."""

from __future__ import annotations

import json
import os
import re
import winreg
import zipfile
from pathlib import Path
from typing import Optional

import psutil

from sysmgr.collectors.installed_apps import InstalledVersion, read_installed_versions
from sysmgr.core.interfaces import BaseCollector, ProgressCallback
from sysmgr.core.models import INSTALLED, NOT_INSTALLED, UNKNOWN, DevEnvItem
from sysmgr.core.safety import get_tool_runtime_roots, is_tool_runtime_path, safe_run_command

_VERSION_RE = re.compile(r"(\d+\.\d+(?:\.\d+)*(?:[-+._a-zA-Z0-9]*)?)")
_REGISTRATION_NAMES = {
    "Python": r"Python\s+\d.*", "PostgreSQL": r"PostgreSQL(?:\s+\d.*)?",
    "IIS": r"(?:Microsoft\s+)?(?:IIS|Internet Information Services)(?:\s+\d.*)?",
    "Java": r"(?:Java|JDK|JRE|OpenJDK|Eclipse Temurin|Microsoft Build of OpenJDK|Zulu|Amazon Corretto|BellSoft Liberica).*",
    "Node.js": r"Node\.js(?:\s+\d.*)?", "npm": r"npm(?:\s+\d.*)?", "Git": r"Git(?:\s+(?:version\s+)?\d.*)?",
    "Apache HTTP Server": r"Apache(?: HTTP Server| Lounge| HTTPD)(?:\s+.*)?",
    "Apache Tomcat": r"Apache Tomcat(?:\s+.*)?", "MySQL": r"MySQL Server(?:\s+.*)?",
    "MariaDB": r"MariaDB(?:\s+\d.*| Server.*)?", "PHP": r"PHP(?:\s+\d.*)?",
    ".NET SDK": r"(?:Microsoft\s+)?\.NET SDK(?:\s+.*)?",
    ".NET Runtime (Microsoft.NETCore.App)": r"(?:Microsoft\s+)?\.NET Runtime(?:\s+.*)?",
    ".NET Runtime (Microsoft.WindowsDesktop.App)": r"(?:Microsoft\s+)?(?:Windows Desktop Runtime|\.NET Desktop Runtime|\.NET Windows Desktop Runtime)(?:\s+.*)?",
    ".NET Runtime (Microsoft.AspNetCore.App)": r"(?:Microsoft\s+)?ASP\.NET Core(?: Runtime| Shared Framework)(?:\s+.*)?",
    ".NET Framework": r"(?:Microsoft\s+)?\.NET Framework(?:\s+\d.*)?",
    "Nginx": r"nginx(?:\s+.*)?", "Docker": r"Docker(?: Desktop)?(?:\s+\d.*)?",
    "Go": r"Go(?: Programming Language)?(?:\s+go?\d.*|\s+\d.*)?", "CMake": r"CMake(?:\s+.*)?",
    "OpenSSL": r"(?:OpenSSL|Win(?:32|64) OpenSSL)(?:\s+.*)?", "Redis": r"Redis(?:\s+.*)?",
}


def _norm(path: Path | str) -> str:
    try:
        return os.path.normcase(os.path.abspath(str(Path(path).resolve())))
    except OSError:
        return os.path.normcase(os.path.abspath(str(path)))


def _read_reg_str(root: int, subkey: str, value_name: str, wow_flag: int = winreg.KEY_WOW64_64KEY) -> str:
    try:
        with winreg.OpenKey(root, subkey, 0, winreg.KEY_READ | wow_flag) as key:
            val, _ = winreg.QueryValueEx(key, value_name)
            return str(val).strip()
    except OSError:
        return ""


def _read_reg_dword(root: int, subkey: str, value_name: str, wow_flag: int = winreg.KEY_WOW64_64KEY) -> Optional[int]:
    try:
        with winreg.OpenKey(root, subkey, 0, winreg.KEY_READ | wow_flag) as key:
            val, _ = winreg.QueryValueEx(key, value_name)
            return int(val)
    except (OSError, ValueError, TypeError):
        return None


def _read_registered_version(root: int, subkey: str, value_name: str, wow_flag: int) -> str:
    try:
        with winreg.OpenKey(root, subkey, 0, winreg.KEY_READ | wow_flag) as key:
            value, _ = winreg.QueryValueEx(key, value_name)
            return str(value or "").strip() or "-"
    except FileNotFoundError:
        return "-"
    except OSError:
        return UNKNOWN


def _enum_subkeys(root: int, subkey: str, wow_flag: int = winreg.KEY_WOW64_64KEY) -> list[str]:
    result: list[str] = []
    try:
        with winreg.OpenKey(root, subkey, 0, winreg.KEY_READ | wow_flag) as key:
            count, _, _ = winreg.QueryInfoKey(key)
            for idx in range(count):
                result.append(winreg.EnumKey(key, idx))
    except OSError:
        pass
    return result


def _where_all(executable_name: str) -> list[Path]:
    """PATH에서 실행 파일의 모든 경로를 조회한다."""
    code, out, _ = safe_run_command(["where.exe", executable_name], timeout=3.0)
    if code != 0 or not out:
        return []
    paths: list[Path] = []
    for line in out.splitlines():
        line = line.strip()
        if not line:
            continue
        p = Path(line)
        if p.exists() and p.is_file():
            paths.append(p)
    return paths


def _collect_windows_services() -> list[dict[str, str]]:
    """Windows 서비스 목록과 상태·실행경로를 읽기 전용으로 조회한다."""
    services: list[dict[str, str]] = []
    status_map = {
        "running": "실행 중",
        "stopped": "중지됨",
        "paused": "일시중지",
        "start_pending": "시작 중",
        "stop_pending": "중지 중",
    }
    try:
        for svc in psutil.win_service_iter():
            try:
                info = svc.as_dict()
                raw_status = str(info.get("status") or "").lower()
                services.append(
                    {
                        "name": str(info.get("name") or ""),
                        "display_name": str(info.get("display_name") or ""),
                        "status": status_map.get(raw_status, raw_status or UNKNOWN),
                        "binpath": str(info.get("binpath") or ""),
                    }
                )
            except Exception:
                continue
        if services:
            return services
    except Exception:
        pass

    # WMI 폴백
    try:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        try:
            def _query() -> list[dict[str, str]]:
                out_svcs: list[dict[str, str]] = []
                wmi = win32com.client.GetObject(r"winmgmts:\\.\root\cimv2")
                for row in wmi.ExecQuery("SELECT Name, DisplayName, State, PathName FROM Win32_Service"):
                    state = str(getattr(row, "State", "") or "").lower()
                    out_svcs.append(
                        {
                            "name": str(getattr(row, "Name", "") or ""),
                            "display_name": str(getattr(row, "DisplayName", "") or ""),
                            "status": status_map.get(state, state or UNKNOWN),
                            "binpath": str(getattr(row, "PathName", "") or ""),
                        }
                    )
                return out_svcs

            services = _query()
        finally:
            pythoncom.CoUninitialize()
    except Exception:
        pass
    return services


def _match_services(services: list[dict[str, str]], keywords: tuple[str, ...]) -> tuple[str, str]:
    """키워드와 일치하는 서비스명/상태 문자열을 반환한다."""
    matched: list[dict[str, str]] = []
    for svc in services:
        haystack = f"{svc['name']} {svc['display_name']} {svc['binpath']}".lower()
        if any(kw in haystack for kw in keywords):
            matched.append(svc)
    if not matched:
        return "-", "-"
    names = ", ".join(s["name"] for s in matched[:3])
    statuses = ", ".join(f"{s['name']}({s['status']})" for s in matched[:3])
    if len(matched) > 3:
        names += f" 외 {len(matched) - 3}건"
    return names, statuses


def _extract_version(text: str) -> str:
    m = _VERSION_RE.search(text or "")
    return m.group(1) if m else UNKNOWN


def _postgres_version(base_dir: str) -> str:
    if base_dir in ("-", UNKNOWN):
        return UNKNOWN
    executable = Path(base_dir) / "bin" / "postgres.exe"
    if not executable.is_file():
        return UNKNOWN
    code, stdout, stderr = safe_run_command([str(executable), "--version"], timeout=3.0)
    return _extract_version(stdout or stderr) if code == 0 else UNKNOWN


def _actual_file_version(executable: Path) -> str:
    import win32api

    try:
        info = win32api.GetFileVersionInfo(str(executable), "\\")
    except (OSError, win32api.error):
        return UNKNOWN
    version_ms, version_ls = info["FileVersionMS"], info["FileVersionLS"]
    if not (version_ms or version_ls):
        return UNKNOWN
    return f"{version_ms >> 16}.{version_ms & 0xffff}.{version_ls >> 16}.{version_ls & 0xffff}"


def _match_registered_version(item: DevEnvItem, entries: list[InstalledVersion], incomplete: bool) -> str:
    """동일 제품의 등록 정보를 경로로 연결하고, 경로가 없으면 일치하는 버전만 사용한다."""
    pattern = _REGISTRATION_NAMES.get(item.product_name)
    if not pattern:
        return "-"
    install_path = Path(_norm(item.install_path)) if item.install_path not in ("-", "", UNKNOWN) else None
    matched_paths: dict[int, set[str]] = {}
    matched_versions: set[str] = set()
    for entry in entries:
        if not re.fullmatch(pattern, entry.name, re.IGNORECASE):
            continue
        if entry.location and install_path is not None:
            registered_path = Path(_norm(entry.location.strip('"')))
            if install_path.is_relative_to(registered_path):
                matched_paths.setdefault(len(registered_path.parts), set()).add(entry.version)
        elif entry.version not in ("-", UNKNOWN) and entry.version.casefold() == item.version.casefold():
            matched_versions.add(entry.version)

    versions = matched_paths[max(matched_paths)] if matched_paths else matched_versions
    if item.version in versions:
        return item.version
    if len(versions) == 1:
        return next(iter(versions))
    return UNKNOWN if versions or incomplete else "-"


def _program_roots() -> list[Path]:
    roots: list[Path] = []
    for env_var in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "LOCALAPPDATA", "APPDATA"):
        val = os.environ.get(env_var)
        if val and Path(val).exists():
            roots.append(Path(val))
    sys_drive = os.environ.get("SystemDrive", "C:") + os.sep
    if Path(sys_drive).exists():
        roots.append(Path(sys_drive))
    return roots


class DevEnvCollector(BaseCollector):
    """주요 개발 및 서버 환경(다중 버전·서비스 포함)을 조회한다."""

    name = "dev_env"

    def collect(self, progress_cb: Optional[ProgressCallback] = None) -> list[DevEnvItem]:
        if progress_cb:
            progress_cb("개발 및 서버 환경 조회 중...", 3, 5)

        services = _collect_windows_services()
        runtime_roots = get_tool_runtime_roots()
        items: list[DevEnvItem] = []

        items.extend(self._collect_python(runtime_roots))
        items.extend(self._collect_postgresql(services))
        items.extend(self._collect_iis(services))
        items.extend(self._collect_java())
        node_items, npm_items = self._collect_node_and_npm()
        items.extend(node_items)
        items.extend(npm_items)
        items.extend(self._collect_git())
        items.extend(self._collect_apache_httpd(services))
        items.extend(self._collect_apache_tomcat(services))
        items.extend(self._collect_mysql(services))
        items.extend(self._collect_mariadb(services))
        items.extend(self._collect_php())
        items.extend(self._collect_dotnet())
        items.extend(self._collect_other_tools(services))

        registrations, incomplete = read_installed_versions()
        for item in items:
            if item.installed and item.registered_version == "-":
                item.registered_version = _match_registered_version(item, registrations, incomplete)

        return items

    def _collect_python(self, runtime_roots: set[str]) -> list[DevEnvItem]:
        candidates: list[Path] = []
        registrations: dict[str, str] = {}

        # 1) py launcher (-0p)
        code, out, _ = safe_run_command(["py.exe", "-0p"], timeout=3.0)
        if code == 0 and out:
            for line in out.splitlines():
                parts = line.strip().split(None, 1)
                if len(parts) == 2 and parts[1].lower().endswith(".exe"):
                    candidates.append(Path(parts[1].strip()))

        # 2) where python
        candidates.extend(_where_all("python.exe"))

        # 3) Registry PythonCore
        for hive, wow in (
            (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY),
            (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY),
            (winreg.HKEY_CURRENT_USER, 0),
        ):
            for base in (r"SOFTWARE\Python\PythonCore",):
                for ver in _enum_subkeys(hive, base, wow):
                    exe_path = _read_reg_str(hive, rf"{base}\{ver}\InstallPath", "ExecutablePath", wow)
                    if not exe_path:
                        folder = _read_reg_str(hive, rf"{base}\{ver}\InstallPath", "", wow)
                        if folder:
                            exe_path = str(Path(folder) / "python.exe")
                    if exe_path:
                        candidates.append(Path(exe_path))
                        version = _read_registered_version(hive, rf"{base}\{ver}", "Version", wow)
                        key = _norm(exe_path)
                        if registrations.get(key, "-") in ("-", UNKNOWN):
                            registrations[key] = version

        # 4) 일반적인 사용자/시스템 경로 패턴
        local_app = os.environ.get("LOCALAPPDATA", "")
        if local_app:
            py_dir = Path(local_app) / "Programs" / "Python"
            if py_dir.exists():
                for child in py_dir.glob("Python*/python.exe"):
                    candidates.append(child)
        for env_dir in (os.environ.get("ProgramFiles", ""), os.environ.get("SystemDrive", "C:") + os.sep):
            if env_dir and Path(env_dir).exists():
                for child in Path(env_dir).glob("Python*/python.exe"):
                    candidates.append(child)

        seen: set[str] = set()
        results: list[DevEnvItem] = []
        for exe in candidates:
            if not exe.exists() or not exe.is_file():
                continue
            norm = _norm(exe)
            # Microsoft Store 앱 실행 별칭(WindowsApps) 제외
            if "microsoft\\windowsapps" in norm:
                continue
            # 관리 도구 자체에 포함된 Python / 전용 가상환경 제외
            if is_tool_runtime_path(exe, runtime_roots):
                continue
            if any((directory / "pyvenv.cfg").is_file() for directory in (exe.parent, exe.parent.parent)):
                continue
            if norm in seen:
                continue
            seen.add(norm)

            rc, v_out, v_err = safe_run_command([str(exe), "--version"], timeout=3.0)
            ver = _extract_version(v_out or v_err) if rc == 0 else UNKNOWN
            results.append(
                DevEnvItem(
                    category="Python",
                    product_name="Python",
                    installed=True,
                    status_text=INSTALLED,
                    version=ver,
                    registered_version=registrations.get(norm, "-"),
                    install_path=str(exe),
                )
            )

        if not results:
            results.append(
                DevEnvItem(
                    category="Python",
                    product_name="Python",
                    installed=False,
                    status_text=NOT_INSTALLED,
                    notes="관리 도구 내장 Python은 제외됨",
                )
            )
        return results

    def _collect_postgresql(self, services: list[dict[str, str]]) -> list[DevEnvItem]:
        found: dict[str, DevEnvItem] = {}
        svc_name, svc_status = _match_services(services, ("postgresql", "postgres"))

        for wow in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            base = r"SOFTWARE\PostgreSQL\Installations"
            for sub in _enum_subkeys(winreg.HKEY_LOCAL_MACHINE, base, wow):
                ver = _read_registered_version(winreg.HKEY_LOCAL_MACHINE, rf"{base}\{sub}", "Version", wow)
                bdir = _read_reg_str(winreg.HKEY_LOCAL_MACHINE, rf"{base}\{sub}", "Base Directory", wow) or "-"
                key = _norm(bdir) if bdir != "-" else sub
                existing = found.get(key)
                if existing and ver in ("-", UNKNOWN):
                    continue
                found[key] = DevEnvItem(
                    category="Database",
                    product_name="PostgreSQL",
                    installed=True,
                    status_text=INSTALLED,
                    version=UNKNOWN,
                    registered_version=ver,
                    install_path=bdir,
                    service_name=svc_name,
                    service_status=svc_status,
                )

        # PATH 및 표준 경로 보완
        candidates = list(_where_all("postgres.exe")) + list(_where_all("psql.exe"))
        for pf in (os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", "")):
            if pf and (Path(pf) / "PostgreSQL").exists():
                candidates.extend((Path(pf) / "PostgreSQL").glob("*/bin/postgres.exe"))

        for exe in candidates:
            if not exe.exists():
                continue
            base_dir = exe.parent.parent
            key = _norm(base_dir)
            if key in found:
                continue
            found[key] = DevEnvItem(
                category="Database",
                product_name="PostgreSQL",
                installed=True,
                status_text=INSTALLED,
                version=UNKNOWN,
                install_path=str(base_dir),
                service_name=svc_name,
                service_status=svc_status,
            )

        if not found:
            return [
                DevEnvItem(
                    category="Database",
                    product_name="PostgreSQL",
                    installed=False,
                    status_text=NOT_INSTALLED,
                    service_name=svc_name,
                    service_status=svc_status,
                )
            ]
        for item in found.values():
            item.version = _postgres_version(item.install_path)
        return list(found.values())

    def _collect_iis(self, services: list[dict[str, str]]) -> list[DevEnvItem]:
        ver = _read_reg_str(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\InetStp", "VersionString")
        major = _read_reg_dword(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\InetStp", "MajorVersion")
        minor = _read_reg_dword(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\InetStp", "MinorVersion")
        install_path = _read_reg_str(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\InetStp", "InstallPath")
        if not install_path:
            inetsrv = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "inetsrv"
            if (inetsrv / "w3wp.exe").exists() or (inetsrv / "InetMgr.exe").exists():
                install_path = str(inetsrv)

        svc_name, svc_status = _match_services(services, ("w3svc", "was", "iisadmin"))
        if ver or major is not None:
            ver_str = _extract_version(ver) if ver else f"{major}.{minor or 0}"
            return [
                DevEnvItem(
                    category="Web Server",
                    product_name="IIS",
                    installed=True,
                    status_text=INSTALLED,
                    version=_actual_file_version(Path(install_path) / "w3wp.exe") if install_path else UNKNOWN,
                    registered_version=ver_str,
                    install_path=install_path or "-",
                    service_name=svc_name,
                    service_status=svc_status,
                )
            ]
        return [
            DevEnvItem(
                category="Web Server",
                product_name="IIS",
                installed=False,
                status_text=NOT_INSTALLED,
                service_name=svc_name,
                service_status=svc_status,
            )
        ]

    def _collect_java(self) -> list[DevEnvItem]:
        candidates: list[Path] = []
        candidates.extend(_where_all("java.exe"))
        java_home = os.environ.get("JAVA_HOME")
        if java_home:
            candidates.append(Path(java_home) / "bin" / "java.exe")

        for reg_base in (
            r"SOFTWARE\JavaSoft\JDK",
            r"SOFTWARE\JavaSoft\Java Development Kit",
            r"SOFTWARE\JavaSoft\Java Runtime Environment",
        ):
            for ver in _enum_subkeys(winreg.HKEY_LOCAL_MACHINE, reg_base):
                jhome = _read_reg_str(winreg.HKEY_LOCAL_MACHINE, rf"{reg_base}\{ver}", "JavaHome")
                if jhome:
                    candidates.append(Path(jhome) / "bin" / "java.exe")

        for pf in (os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", "")):
            if not pf:
                continue
            for vendor_dir in ("Java", "Eclipse Adoptium", "Microsoft", "Zulu", "Amazon Corretto", "BellSoft"):
                base = Path(pf) / vendor_dir
                if base.exists():
                    candidates.extend(base.glob("*/bin/java.exe"))

        seen: set[str] = set()
        results: list[DevEnvItem] = []
        for exe in candidates:
            if not exe.exists() or not exe.is_file():
                continue
            norm = _norm(exe)
            if "javapath" in norm or norm in seen:
                continue
            seen.add(norm)
            rc, out, err = safe_run_command([str(exe), "-version"], timeout=4.0)
            raw = err or out
            ver = _extract_version(raw) if rc == 0 else UNKNOWN
            results.append(
                DevEnvItem(
                    category="Runtime",
                    product_name="Java",
                    installed=True,
                    status_text=INSTALLED,
                    version=ver,
                    install_path=str(exe.parent.parent),
                )
            )

        if not results:
            results.append(
                DevEnvItem(
                    category="Runtime",
                    product_name="Java",
                    installed=False,
                    status_text=NOT_INSTALLED,
                )
            )
        return results

    def _collect_node_and_npm(self) -> tuple[list[DevEnvItem], list[DevEnvItem]]:
        node_candidates: list[Path] = []
        node_candidates.extend(_where_all("node.exe"))

        for base in (
            os.environ.get("ProgramFiles", ""),
            os.environ.get("ProgramFiles(x86)", ""),
            str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs"),
        ):
            if base and (Path(base) / "nodejs" / "node.exe").exists():
                node_candidates.append(Path(base) / "nodejs" / "node.exe")

        for nvm_dir in (os.environ.get("NVM_HOME", ""), str(Path(os.environ.get("APPDATA", "")) / "nvm")):
            if nvm_dir and Path(nvm_dir).exists():
                node_candidates.extend(Path(nvm_dir).glob("v*/node.exe"))

        seen_node: set[str] = set()
        node_items: list[DevEnvItem] = []
        npm_items: list[DevEnvItem] = []
        seen_npm: set[str] = set()

        for exe in node_candidates:
            if not exe.exists() or not exe.is_file():
                continue
            norm = _norm(exe)
            if norm in seen_node:
                continue
            seen_node.add(norm)

            rc, out, err = safe_run_command([str(exe), "--version"], timeout=3.0)
            ver = _extract_version(out or err) if rc == 0 else UNKNOWN
            node_items.append(
                DevEnvItem(
                    category="Runtime",
                    product_name="Node.js",
                    installed=True,
                    status_text=INSTALLED,
                    version=ver,
                    install_path=str(exe),
                )
            )

            # 같은 Node 폴더의 npm 버전 확인 (package.json 직접 조회로 빠르고 안전하게 확인)
            npm_pkg = exe.parent / "node_modules" / "npm" / "package.json"
            npm_cmd = exe.parent / "npm.cmd"
            if npm_pkg.exists():
                try:
                    pkg_data = json.loads(npm_pkg.read_text(encoding="utf-8"))
                    npm_ver = str(pkg_data.get("version") or UNKNOWN)
                    npm_key = _norm(npm_cmd if npm_cmd.exists() else npm_pkg)
                    if npm_key not in seen_npm:
                        seen_npm.add(npm_key)
                        npm_items.append(
                            DevEnvItem(
                                category="Package Manager",
                                product_name="npm",
                                installed=True,
                                status_text=INSTALLED,
                                version=npm_ver,
                                install_path=str(npm_cmd if npm_cmd.exists() else npm_pkg.parent),
                            )
                        )
                except (OSError, ValueError):
                    pass

        for npm_cmd in _where_all("npm.cmd"):
            norm = _norm(npm_cmd)
            if norm in seen_npm:
                continue
            seen_npm.add(norm)
            npm_pkg = npm_cmd.parent / "node_modules" / "npm" / "package.json"
            npm_ver = UNKNOWN
            if npm_pkg.exists():
                try:
                    npm_ver = str(json.loads(npm_pkg.read_text(encoding="utf-8")).get("version") or UNKNOWN)
                except (OSError, ValueError):
                    pass
            if npm_ver == UNKNOWN:
                rc, out, _ = safe_run_command(["cmd.exe", "/c", str(npm_cmd), "--version"], timeout=4.0)
                if rc == 0 and out:
                    npm_ver = _extract_version(out)
            npm_items.append(
                DevEnvItem(
                    category="Package Manager",
                    product_name="npm",
                    installed=True,
                    status_text=INSTALLED,
                    version=npm_ver,
                    install_path=str(npm_cmd),
                )
            )

        if not node_items:
            node_items.append(DevEnvItem(category="Runtime", product_name="Node.js", installed=False, status_text=NOT_INSTALLED))
        if not npm_items:
            npm_items.append(DevEnvItem(category="Package Manager", product_name="npm", installed=False, status_text=NOT_INSTALLED))
        return node_items, npm_items

    def _collect_git(self) -> list[DevEnvItem]:
        candidates: list[Path] = list(_where_all("git.exe"))
        for wow in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            ipath = _read_reg_str(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\GitForWindows", "InstallPath", wow)
            if ipath:
                candidates.append(Path(ipath) / "cmd" / "git.exe")

        for base in (
            os.environ.get("ProgramFiles", ""),
            os.environ.get("ProgramFiles(x86)", ""),
            str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs"),
        ):
            if base:
                candidates.append(Path(base) / "Git" / "cmd" / "git.exe")

        seen: set[str] = set()
        results: list[DevEnvItem] = []
        for exe in candidates:
            if not exe.exists() or not exe.is_file():
                continue
            norm = _norm(exe)
            if norm in seen:
                continue
            seen.add(norm)
            rc, out, err = safe_run_command([str(exe), "--version"], timeout=3.0)
            ver = _extract_version(out or err) if rc == 0 else UNKNOWN
            results.append(
                DevEnvItem(
                    category="Dev Tool",
                    product_name="Git",
                    installed=True,
                    status_text=INSTALLED,
                    version=ver,
                    install_path=str(exe.parent.parent),
                )
            )

        if not results:
            results.append(DevEnvItem(category="Dev Tool", product_name="Git", installed=False, status_text=NOT_INSTALLED))
        return results

    def _collect_apache_httpd(self, services: list[dict[str, str]]) -> list[DevEnvItem]:
        svc_name, svc_status = _match_services(services, ("apache2", "httpd"))
        candidates: list[Path] = list(_where_all("httpd.exe"))
        for svc in services:
            if "httpd.exe" in svc["binpath"].lower():
                m = re.search(r'([A-Za-z]:\\[^"\r\n]+?httpd\.exe)', svc["binpath"], re.IGNORECASE)
                if m:
                    candidates.append(Path(m.group(1)))

        sys_drive = os.environ.get("SystemDrive", "C:") + os.sep
        for pattern in ("Apache*/bin/httpd.exe", "xampp/apache/bin/httpd.exe"):
            candidates.extend(Path(sys_drive).glob(pattern))
        for pf in (os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", "")):
            if pf and Path(pf).exists():
                candidates.extend(Path(pf).glob("Apache*/bin/httpd.exe"))

        seen: set[str] = set()
        results: list[DevEnvItem] = []
        for exe in candidates:
            if not exe.exists() or not exe.is_file():
                continue
            norm = _norm(exe)
            if norm in seen:
                continue
            seen.add(norm)
            rc, out, err = safe_run_command([str(exe), "-v"], timeout=3.0)
            ver = _extract_version(out or err) if rc == 0 else UNKNOWN
            results.append(
                DevEnvItem(
                    category="Web Server",
                    product_name="Apache HTTP Server",
                    installed=True,
                    status_text=INSTALLED,
                    version=ver,
                    install_path=str(exe.parent.parent),
                    service_name=svc_name,
                    service_status=svc_status,
                )
            )

        if not results:
            results.append(
                DevEnvItem(
                    category="Web Server",
                    product_name="Apache HTTP Server",
                    installed=False,
                    status_text=NOT_INSTALLED,
                    service_name=svc_name,
                    service_status=svc_status,
                )
            )
        return results

    def _collect_apache_tomcat(self, services: list[dict[str, str]]) -> list[DevEnvItem]:
        svc_name, svc_status = _match_services(services, ("tomcat",))
        candidate_dirs: list[Path] = []
        for env_key in ("CATALINA_HOME", "CATALINA_BASE"):
            val = os.environ.get(env_key)
            if val:
                candidate_dirs.append(Path(val))

        for wow in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            base = r"SOFTWARE\Apache Software Foundation\Tomcat"
            for major_ver in _enum_subkeys(winreg.HKEY_LOCAL_MACHINE, base, wow):
                for inst in _enum_subkeys(winreg.HKEY_LOCAL_MACHINE, rf"{base}\{major_ver}", wow):
                    ipath = _read_reg_str(winreg.HKEY_LOCAL_MACHINE, rf"{base}\{major_ver}\{inst}", "InstallPath", wow)
                    if ipath:
                        candidate_dirs.append(Path(ipath))

        for svc in services:
            if "tomcat" in f"{svc['name']} {svc['binpath']}".lower():
                m = re.search(r'([A-Za-z]:\\[^"\r\n]+?)\\bin\\tomcat\d*\.exe', svc["binpath"], re.IGNORECASE)
                if m:
                    candidate_dirs.append(Path(m.group(1)))

        for pf in (os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", "")):
            if pf and (Path(pf) / "Apache Software Foundation").exists():
                candidate_dirs.extend((Path(pf) / "Apache Software Foundation").glob("Tomcat*"))

        seen: set[str] = set()
        results: list[DevEnvItem] = []
        for tdir in candidate_dirs:
            catalina_jar = tdir / "lib" / "catalina.jar"
            if not tdir.exists() or not catalina_jar.exists():
                continue
            norm = _norm(tdir)
            if norm in seen:
                continue
            seen.add(norm)

            ver = UNKNOWN
            try:
                with zipfile.ZipFile(catalina_jar, "r") as zf:
                    for member in zf.namelist():
                        if member.endswith("ServerInfo.properties"):
                            content = zf.read(member).decode("utf-8", errors="replace")
                            m = re.search(r"server\.number\s*=\s*([^\r\n]+)", content)
                            if m:
                                ver = m.group(1).strip()
                            break
            except (OSError, zipfile.BadZipFile):
                pass

            results.append(
                DevEnvItem(
                    category="WAS",
                    product_name="Apache Tomcat",
                    installed=True,
                    status_text=INSTALLED,
                    version=ver,
                    install_path=str(tdir),
                    service_name=svc_name,
                    service_status=svc_status,
                )
            )

        if not results:
            results.append(
                DevEnvItem(
                    category="WAS",
                    product_name="Apache Tomcat",
                    installed=False,
                    status_text=NOT_INSTALLED,
                    service_name=svc_name,
                    service_status=svc_status,
                )
            )
        return results

    def _collect_mysql(self, services: list[dict[str, str]]) -> list[DevEnvItem]:
        svc_name, svc_status = _match_services(services, ("mysql",))
        candidates: list[Path] = []
        for exe in _where_all("mysqld.exe"):
            if "mariadb" not in str(exe).lower():
                candidates.append(exe)

        for wow in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            base = r"SOFTWARE\MySQL AB"
            for sub in _enum_subkeys(winreg.HKEY_LOCAL_MACHINE, base, wow):
                loc = _read_reg_str(winreg.HKEY_LOCAL_MACHINE, rf"{base}\{sub}", "Location", wow)
                if loc:
                    candidates.append(Path(loc) / "bin" / "mysqld.exe")

        for pf in (os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", "")):
            if pf and (Path(pf) / "MySQL").exists():
                candidates.extend((Path(pf) / "MySQL").glob("MySQL Server*/bin/mysqld.exe"))

        seen: set[str] = set()
        results: list[DevEnvItem] = []
        for exe in candidates:
            if not exe.exists() or not exe.is_file():
                continue
            norm = _norm(exe)
            if norm in seen:
                continue
            seen.add(norm)
            rc, out, err = safe_run_command([str(exe), "--version"], timeout=3.0)
            raw = out or err
            if "mariadb" in raw.lower():
                continue
            ver = _extract_version(raw) if rc == 0 else UNKNOWN
            results.append(
                DevEnvItem(
                    category="Database",
                    product_name="MySQL",
                    installed=True,
                    status_text=INSTALLED,
                    version=ver,
                    install_path=str(exe.parent.parent),
                    service_name=svc_name,
                    service_status=svc_status,
                )
            )

        if not results:
            results.append(
                DevEnvItem(
                    category="Database",
                    product_name="MySQL",
                    installed=False,
                    status_text=NOT_INSTALLED,
                    service_name=svc_name,
                    service_status=svc_status,
                )
            )
        return results

    def _collect_mariadb(self, services: list[dict[str, str]]) -> list[DevEnvItem]:
        svc_name, svc_status = _match_services(services, ("mariadb",))
        candidates: list[Path] = []
        for name in ("mariadbd.exe", "mysqld.exe"):
            for exe in _where_all(name):
                if "mariadb" in str(exe).lower() or name == "mariadbd.exe":
                    candidates.append(exe)

        for pf in (os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", "")):
            if pf and Path(pf).exists():
                candidates.extend(Path(pf).glob("MariaDB*/bin/mariadbd.exe"))
                candidates.extend(Path(pf).glob("MariaDB*/bin/mysqld.exe"))

        seen: set[str] = set()
        results: list[DevEnvItem] = []
        for exe in candidates:
            if not exe.exists() or not exe.is_file():
                continue
            base_norm = _norm(exe.parent.parent)
            if base_norm in seen:
                continue
            seen.add(base_norm)
            rc, out, err = safe_run_command([str(exe), "--version"], timeout=3.0)
            raw = out or err
            ver = _extract_version(raw) if rc == 0 else UNKNOWN
            results.append(
                DevEnvItem(
                    category="Database",
                    product_name="MariaDB",
                    installed=True,
                    status_text=INSTALLED,
                    version=ver,
                    install_path=str(exe.parent.parent),
                    service_name=svc_name,
                    service_status=svc_status,
                )
            )

        if not results:
            results.append(
                DevEnvItem(
                    category="Database",
                    product_name="MariaDB",
                    installed=False,
                    status_text=NOT_INSTALLED,
                    service_name=svc_name,
                    service_status=svc_status,
                )
            )
        return results

    def _collect_php(self) -> list[DevEnvItem]:
        candidates: list[Path] = list(_where_all("php.exe"))
        sys_drive = os.environ.get("SystemDrive", "C:") + os.sep
        for pattern in ("php*/php.exe", "xampp/php/php.exe"):
            candidates.extend(Path(sys_drive).glob(pattern))
        for pf in (os.environ.get("ProgramFiles", ""), os.environ.get("ProgramFiles(x86)", "")):
            if pf and Path(pf).exists():
                candidates.extend(Path(pf).glob("PHP*/php.exe"))

        seen: set[str] = set()
        results: list[DevEnvItem] = []
        for exe in candidates:
            if not exe.exists() or not exe.is_file():
                continue
            norm = _norm(exe)
            if norm in seen:
                continue
            seen.add(norm)
            rc, out, err = safe_run_command([str(exe), "-v"], timeout=3.0)
            ver = _extract_version(out or err) if rc == 0 else UNKNOWN
            results.append(
                DevEnvItem(
                    category="Runtime",
                    product_name="PHP",
                    installed=True,
                    status_text=INSTALLED,
                    version=ver,
                    install_path=str(exe.parent),
                )
            )

        if not results:
            results.append(DevEnvItem(category="Runtime", product_name="PHP", installed=False, status_text=NOT_INSTALLED))
        return results

    def _collect_dotnet(self) -> list[DevEnvItem]:
        results: list[DevEnvItem] = []
        dotnet_exes = list(_where_all("dotnet.exe"))
        pf_dotnet = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "dotnet" / "dotnet.exe"
        if pf_dotnet.exists():
            dotnet_exes.append(pf_dotnet)

        seen_exe: set[str] = set()
        for exe in dotnet_exes:
            if not exe.exists():
                continue
            norm = _norm(exe)
            if norm in seen_exe:
                continue
            seen_exe.add(norm)

            rc_sdk, out_sdk, _ = safe_run_command([str(exe), "--list-sdks"], timeout=4.0)
            if rc_sdk == 0 and out_sdk:
                for line in out_sdk.splitlines():
                    m = re.match(r"^([^\s]+)\s+\[(.+)\]", line.strip())
                    if m:
                        results.append(
                            DevEnvItem(
                                category="Runtime / SDK",
                                product_name=".NET SDK",
                                installed=True,
                                status_text=INSTALLED,
                                version=m.group(1),
                                install_path=m.group(2),
                            )
                        )

            rc_rt, out_rt, _ = safe_run_command([str(exe), "--list-runtimes"], timeout=4.0)
            if rc_rt == 0 and out_rt:
                for line in out_rt.splitlines():
                    m = re.match(r"^([^\s]+)\s+([^\s]+)\s+\[(.+)\]", line.strip())
                    if m:
                        results.append(
                            DevEnvItem(
                                category="Runtime / SDK",
                                product_name=f".NET Runtime ({m.group(1)})",
                                installed=True,
                                status_text=INSTALLED,
                                version=m.group(2),
                                install_path=m.group(3),
                            )
                        )

        # Classic .NET Framework 4.x (Windows 내장/설치)
        release = _read_reg_dword(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full",
            "Release",
        )
        if release is not None:
            fw_ver = _map_netfx_release(release)
            fw_path = _read_reg_str(
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full",
                "InstallPath",
            ) or str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Microsoft.NET" / "Framework64" / "v4.0.30319")
            results.append(
                DevEnvItem(
                    category="Runtime / SDK",
                    product_name=".NET Framework",
                    installed=True,
                    status_text=INSTALLED,
                    version=_actual_file_version(Path(fw_path) / "clr.dll"),
                    registered_version=fw_ver,
                    install_path=fw_path,
                )
            )

        if not results:
            results.append(
                DevEnvItem(
                    category="Runtime / SDK",
                    product_name=".NET",
                    installed=False,
                    status_text=NOT_INSTALLED,
                )
            )
        return results

    def _collect_other_tools(self, services: list[dict[str, str]]) -> list[DevEnvItem]:
        """설치된 기타 주요 개발/서버 도구를 추가 탐지한다."""
        specs = [
            ("Nginx", "nginx.exe", ("-v",), ("nginx",), "Web Server"),
            ("Docker", "docker.exe", ("--version",), ("docker",), "Container"),
            ("Go", "go.exe", ("version",), (), "Runtime"),
            ("CMake", "cmake.exe", ("--version",), (), "Build Tool"),
            ("OpenSSL", "openssl.exe", ("version",), (), "Security Tool"),
            ("Redis", "redis-server.exe", ("--version",), ("redis",), "Database"),
        ]
        results: list[DevEnvItem] = []
        for name, exe_name, ver_args, svc_kws, cat in specs:
            svc_name, svc_status = _match_services(services, svc_kws) if svc_kws else ("-", "-")
            seen: set[str] = set()
            for exe in _where_all(exe_name):
                norm = _norm(exe)
                if norm in seen:
                    continue
                seen.add(norm)
                rc, out, err = safe_run_command([str(exe), *ver_args], timeout=3.0)
                ver = _extract_version(out or err) if rc == 0 else UNKNOWN
                results.append(
                    DevEnvItem(
                        category=cat,
                        product_name=name,
                        installed=True,
                        status_text=INSTALLED,
                        version=ver,
                        install_path=str(exe),
                        service_name=svc_name,
                        service_status=svc_status,
                        notes="기타 주요 개발환경",
                    )
                )
        return results


def _map_netfx_release(release: int) -> str:
    table = [
        (533320, "4.8.1"),
        (528040, "4.8"),
        (461808, "4.7.2"),
        (461308, "4.7.1"),
        (460798, "4.7"),
        (394802, "4.6.2"),
        (394254, "4.6.1"),
        (393295, "4.6"),
        (379893, "4.5.2"),
        (378675, "4.5.1"),
        (378389, "4.5"),
    ]
    for threshold, label in table:
        if release >= threshold:
            return label
    return f"4.x (Release {release})"
