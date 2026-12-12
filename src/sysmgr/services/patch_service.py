"""공식 패치 정보 조회와 설치 버전 비교."""

from __future__ import annotations

import json
import ntpath
import os
import re
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from threading import Event
from time import monotonic
from typing import Callable
from urllib.error import URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from packaging.utils import canonicalize_name, parse_sdist_filename, parse_wheel_filename
from packaging.version import InvalidVersion, Version

from sysmgr.core.models import NOT_INSTALLED, UNKNOWN, ScanSnapshot

UNCHECKED = "미확인"
POSTGRES = "https://www.postgresql.org"
PYTHON = "https://www.python.org"
PYTHON_SUPPORT = "https://devguide.python.org/versions/"
DJANGO = "https://www.djangoproject.com/download/"
PYPI = "https://pypi.org"
NODE = "https://nodejs.org"
NODE_SUPPORT = f"{NODE}/en/about/previous-releases"
NVD = "https://nvd.nist.gov/vuln"
NVD_API = "https://services.nvd.nist.gov/rest/json/cves/2.0"

# 공개 이름이 확인된 패키지만 요청한다. 미등록 이름은 로컬에만 표시한다.
PUBLIC_PACKAGES = frozenset("""
    django waitress psycopg psycopg-binary psycopg-c psycopg2 psycopg2-binary
    pip setuptools wheel packaging asgiref sqlparse tzdata typing-extensions
    requests urllib3 idna certifi charset-normalizer django-filter django-environ
    python-dotenv djangorestframework flask werkzeug jinja2 markupsafe click itsdangerous
    pyyaml numpy pandas scipy pillow openpyxl et-xmlfile python-dateutil pytz six
    psutil pywin32 pytest pluggy iniconfig colorama pygments
    cryptography cffi pycparser pyinstaller pyinstaller-hooks-contrib pefile pywin32-ctypes
    gunicorn uvicorn fastapi starlette pydantic pydantic-core anyio sniffio h11
    aiohttp httpx httpcore beautifulsoup4 lxml sqlalchemy alembic redis celery
    greenlet multipart python-multipart bcrypt argon2-cffi django-debug-toolbar whitenoise
""".split())


def version_of(value: str) -> Version | None:
    try:
        return Version(value)
    except InvalidVersion:
        return None


@dataclass(frozen=True)
class ProductKey:
    provider: str
    name: str
    version: str

    @property
    def installed(self) -> Version | None:
        return version_of(self.version)

    def series(self, version: Version) -> tuple[int, ...]:
        release = version.release + (0, 0)
        parts = 1 if (self.provider == "node" or self.provider == "postgres" and release[0] >= 10) else 2
        return release[:parts]


@dataclass(frozen=True)
class ProductRow:
    name: str
    key: ProductKey
    registered: str = "-"
    project: str = ""
    location: str = ""
    runtime_version: str = ""
    related_projects: tuple[str, ...] = ()


def product_rows(snapshot: ScanSnapshot) -> list[ProductRow]:
    providers = {"Python": "python", "PostgreSQL": "postgres", "Node.js": "node"}
    projects_by_python: dict[str, list[str]] = {}
    for project in snapshot.projects:
        if ntpath.isabs(project.python_path):
            projects_by_python.setdefault(ntpath.normcase(ntpath.normpath(project.python_path)), []).append(project.name)
    rows = [
        ProductRow(item.product_name, make_key(providers.get(item.product_name, ""), item.product_name, item.version),
                   item.registered_version, location=item.install_path,
                   related_projects=tuple(projects_by_python.get(ntpath.normcase(ntpath.normpath(item.install_path)), ()))
                   if item.product_name == "Python" else ())
        for item in snapshot.dev_envs
        if item.installed and not item.is_tool_runtime
    ]
    for project in snapshot.projects:
        if project.venv_path in ("", "-", UNKNOWN, NOT_INSTALLED):
            continue
        libraries = {canonicalize_name(lib.name): (lib.name, lib.version) for lib in project.libraries}
        for name, value in (("Django", project.django_version), ("Waitress", project.waitress_version)):
            if value not in ("", "-", UNKNOWN, NOT_INSTALLED):
                libraries.setdefault(name.lower(), (name, value))
        for canonical, (name, value) in libraries.items():
            if value != NOT_INSTALLED:
                provider = "pypi" if canonical in PUBLIC_PACKAGES else ""
                rows.append(ProductRow(name, make_key(provider, canonical, value), project=project.name,
                                       location=project.venv_path, runtime_version=project.python_version))
    return rows


def make_key(provider: str, name: str, version: str) -> ProductKey:
    parsed = version_of(version)
    return ProductKey(provider, name, str(parsed) if parsed is not None else version)


@dataclass(frozen=True)
class Finding:
    identifier: str
    fixed: tuple[str, ...] = ()
    url: str = ""
    affected: str = ""
    aliases: tuple[str, ...] = ()
    description: str = ""
    severity: tuple[str, ...] = ()
    applicable_fixed: tuple[str, ...] | None = None


@dataclass(frozen=True)
class ResultPart:
    checked_at: str
    source: str
    # 원격 결과는 경로와 PC 정보 없이 JSON으로 저장할 수 있다.
    values: dict


@dataclass
class LookupResult:
    parts: dict[str, ResultPart] = field(default_factory=dict)
    failed: tuple[str, ...] = ()

    @property
    def checked_at(self) -> str:
        return max((part.checked_at for part in self.parts.values()), default="-")

    def value(self, part: str, key: str, default=UNCHECKED):
        record = self.parts.get(part)
        return record.values.get(key, default) if record else default

    def flags(self, key: ProductKey) -> tuple[str, ...]:
        flags = []
        if self.value("security", "same_series_fix", False):
            flags.append("보안 패치 필요")
        elif self.value("security", "findings", []):
            flags.append("취약점 확인")
        installed = key.installed
        patch = version_of(self.value("release", "patch"))
        latest = version_of(self.value("release", "latest"))
        if installed is not None and patch is not None and patch > installed and "보안 패치 필요" not in flags:
            clear = self.value("security", "coverage") == "확인" and not self.value("security", "findings", [])
            flags.append("일반 업데이트 있음" if clear else "업데이트 있음")
        if installed is not None and latest is not None and latest > installed and key.series(latest) != key.series(installed):
            flags.append("상위 계열 있음")
        if self.value("support", "status") == "지원 종료":
            flags.append("지원 종료")
        if installed is not None and patch is not None and patch == installed and not self.value("security", "findings", []):
            flags.append("최신 상태")
        return tuple(flags) or (UNCHECKED,)


class PatchCache:
    """버전이 명시된 조회 자료 저장 형식. 경로와 설치 등록 자료는 저장하지 않는다."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> dict[ProductKey, LookupResult]:
        try:
            decoded = json.loads(self.path.read_text(encoding="utf-8"))
            if decoded["schema"] != 1:
                return {}
            output = {}
            for entry in decoded["results"]:
                key = ProductKey(**entry["product"])
                parts = {name: ResultPart(**part) for name, part in entry["parts"].items()}
                failed = entry.get("failed", [])
                if all(isinstance(part.values, dict) and isinstance(part.checked_at, str)
                       and isinstance(part.source, str) for part in parts.values()) and isinstance(failed, list):
                    output[key] = LookupResult(parts, tuple(name for name in failed if isinstance(name, str)))
            return output
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return {}

    def merge(self, updates: dict[ProductKey, LookupResult]) -> None:
        current = self.load()
        for key, result in updates.items():
            if not (result.parts or result.failed):
                continue
            previous = current.setdefault(key, LookupResult())
            for name, part in result.parts.items():
                if name not in previous.parts or part.checked_at >= previous.parts[name].checked_at:
                    previous.parts[name] = part
            previous.failed = result.failed
        payload = {"schema": 1, "results": [
            {"product": asdict(key), "parts": {name: asdict(part) for name, part in result.parts.items()},
             "failed": list(result.failed)}
            for key, result in current.items()
        ]}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent, delete=False) as file:
                temp_path = Path(file.name)
                json.dump(payload, file, ensure_ascii=False)
            os.replace(temp_path, self.path)
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)


class LookupStopped(Exception):
    pass


def fetch_document(url: str, accept: str, stop: Event | None = None) -> str:
    req = Request(url, headers={"Accept": accept, "User-Agent": "SysMgr"})
    deadline = monotonic() + 12
    with urlopen(req, timeout=6) as response:
        data = bytearray()
        while chunk := response.read1(64 * 1024):
            if stop is not None and stop.is_set():
                raise LookupStopped
            data.extend(chunk)
            if len(data) > 12 * 1024 * 1024 or monotonic() > deadline:
                raise ValueError("응답 크기 또는 대기 시간 초과")
        return data.decode("utf-8")


class Tables(HTMLParser):
    def __init__(self, html: str) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self.links: list[str] = []
        self.row: list[str] | None = None
        self.cell: list[str] | None = None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
        elif tag == "a":
            self.links.append(dict(attrs).get("href") or "")

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.row is not None and self.cell is not None:
            self.row.append(" ".join(" ".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = None


def release_values(key: ProductKey, releases: list[str], download: str) -> dict:
    versions = [version_of(value) for value in releases]
    stable = sorted({version for version in versions
                     if version is not None and not version.is_prerelease and not version.is_devrelease})
    if not stable:
        raise ValueError("안정 버전 목록 없음")
    installed = key.installed
    same = [version for version in stable if key.series(version) == key.series(installed)]
    by_series = {".".join(map(str, key.series(version))): str(version) for version in stable}
    return {"patch": str(same[-1]) if same else UNCHECKED, "latest": str(stable[-1]),
            "download": download, "series_releases": by_series}


def support_date(value: str) -> tuple[int, ...]:
    """공급자가 공개한 정밀도를 유지한다. 월 단위 일정에는 일자를 붙이지 않는다."""
    if not isinstance(value, str):
        return ()
    for pattern, has_day in (("%Y-%m-%d", True), ("%Y-%m", False),
                             ("%B %d, %Y", True), ("%B %Y", False),
                             ("%b %d, %Y", True), ("%b %Y", False)):
        try:
            parsed = datetime.strptime(value, pattern)
        except ValueError:
            continue
        return (parsed.year, parsed.month, parsed.day) if has_day else (parsed.year, parsed.month)
    return ()


def support_expired(deadline: str, today: date | None = None) -> bool:
    end = support_date(deadline)
    today = today or datetime.now(timezone(timedelta(hours=9))).date()
    return bool(end and (today.year, today.month, today.day)[:len(end)] > end)


def security_values(key: ProductKey, findings: list[Finding], complete: bool = True) -> dict:
    installed = key.installed
    fixed = {version for finding in findings
             for text in (finding.fixed if finding.applicable_fixed is None else finding.applicable_fixed)
             if (version := version_of(text)) is not None and version > installed}
    same = sorted(version for version in fixed if key.series(version) == key.series(installed))
    higher = sorted(version for version in fixed if key.series(version) > key.series(installed))
    return {
        "findings": [asdict(finding) for finding in findings],
        "coverage": "확인" if complete else UNCHECKED,
        "same_series_fix": str(same[-1]) if same else "",
        "higher_series_fix": str(higher[0]) if higher else "",
    }


class PatchLookup:
    """한 조회 작업에서 같은 공개 문서와 같은 제품·버전을 재사용한다."""

    def __init__(self, stop: Event, fetch: Callable[[str, str], str] | None = None) -> None:
        self.stop = stop
        self.fetch = fetch or (lambda url, accept: fetch_document(url, accept, stop))
        self.documents: dict[tuple[str, str], str | Exception] = {}

    def document(self, url: str, accept: str = "text/html") -> str:
        if self.stop.is_set():
            raise LookupStopped
        request = (url, accept)
        if request not in self.documents:
            try:
                self.documents[request] = self.fetch(url, accept)
            except (OSError, URLError, ValueError) as error:
                self.documents[request] = error
        if self.stop.is_set():
            raise LookupStopped
        value = self.documents[request]
        if isinstance(value, Exception):
            raise value
        return value

    def parse_json(self, url: str, accept: str = "application/json"):
        return json.loads(self.document(url, accept))

    def run(self, keys: list[ProductKey], progress: Callable, done: Callable) -> None:
        unique = list(dict.fromkeys(keys))
        for index, key in enumerate(unique):
            if self.stop.is_set():
                break
            progress(index, len(unique), key)
            try:
                result = self.lookup(key)
            except LookupStopped:
                break
            done(index + 1, len(unique), key, result)

    def lookup(self, key: ProductKey) -> LookupResult:
        if key.installed is None or not key.provider:
            return LookupResult()
        sources = self.sources(key)
        result = LookupResult()
        failures = []
        for part, source, fn in sources:
            try:
                value = fn()
                result.parts[part] = ResultPart(datetime.now(timezone.utc).isoformat(timespec="seconds"), source, value)
            except (OSError, URLError, ValueError, KeyError, TypeError, AttributeError, IndexError):
                failures.append(part)
        result.failed = tuple(failures)
        return result

    def sources(self, key: ProductKey):
        if key.provider == "pypi" and key.name in PUBLIC_PACKAGES:
            index = f"{PYPI}/simple/{key.name}/"
            source = f"{PYPI}/pypi/{key.name}/{quote(key.version, safe='')}/json"
            yield "release", index, lambda: self.pypi_release(key, index)
            yield "security", source, lambda: self.pypi_security(key, source)
            if key.name == "django":
                yield "support", DJANGO, lambda: self.django_support(key)
        elif key.provider == "postgres":
            policy = f"{POSTGRES}/support/versioning/"
            security = f"{POSTGRES}/support/security/"
            yield "release", policy, lambda: self.postgres_policy(key, policy)[0]
            yield "support", policy, lambda: self.postgres_policy(key, policy)[1]
            yield "security", security, lambda: self.postgres_security(key, security)
        elif key.provider == "python":
            downloads = f"{PYTHON}/downloads/"
            yield "release", downloads, lambda: self.python_release(key, downloads)
            yield "support", PYTHON_SUPPORT, lambda: self.python_support(key)
            yield "security", NVD_API, lambda: self.python_security(key)
            for field in ("patch", "latest"):
                yield f"artifact_{field}", f"{PYTHON}/downloads/windows/", (
                    lambda field=field: self.python_artifact(key, downloads, field)
                )
        elif key.provider == "node":
            index = f"{NODE}/dist/index.json"
            yield "release", index, lambda: self.node_release(key, index)
            yield "support", NODE_SUPPORT, lambda: self.node_support(key, NODE_SUPPORT)

    def pypi_release(self, key: ProductKey, url: str) -> dict:
        index = self.parse_json(url, "application/vnd.pypi.simple.v1+json")
        if canonicalize_name(index["name"]) != key.name:
            raise ValueError("패키지 이름 불일치")
        files = {}
        dates = {}
        for file in index["files"]:
            if file.get("yanked", False) is not False:
                continue
            filename = file["filename"]
            try:
                if filename.endswith(".whl"):
                    _, version, _, tags = parse_wheel_filename(filename)
                else:
                    _, version = parse_sdist_filename(filename)
                    tags = ()
            except ValueError:
                continue
            platform_tags = files.setdefault(str(version), set())
            platform_tags.update(tag.platform for tag in tags)
            if stamp := file.get("upload-time"):
                dates[str(version)] = min(stamp, dates.get(str(version), stamp))
        values = release_values(key, list(files), f"{PYPI}/project/{key.name}/")
        for field in ("patch", "latest"):
            tags = files.get(values[field], set())
            if values[field] in files:
                values[f"released_{field}"] = dates.get(values[field], UNCHECKED)
                values[f"windows_{field}"] = (
                    "Windows용 휠 있음" if any(tag.startswith("win") for tag in tags)
                    else "범용 휠 있음" if "any" in tags else "Windows용 휠 확인되지 않음"
                )
        return values

    def pypi_security(self, key: ProductKey, url: str) -> dict:
        data = self.parse_json(url)
        info = data["info"]
        if canonicalize_name(info["name"]) != key.name or version_of(info["version"]) != key.installed:
            raise ValueError("패키지 버전 불일치")
        findings = [
            Finding(next((alias for alias in row.get("aliases", []) if alias.startswith("CVE-")), row["id"]),
                    tuple(row.get("fixed_in") or ()), row.get("link") or "", key.version,
                    tuple(dict.fromkeys((row["id"], *(row.get("aliases") or ())))),
                    row.get("summary") or row.get("details") or "")
            for row in data["vulnerabilities"] if not row.get("withdrawn")
        ]
        return security_values(key, findings)

    def django_support(self, key: ProductKey) -> dict:
        target = ".".join(map(str, key.series(key.installed)))
        rows = Tables(self.document(DJANGO)).rows
        if not any(row and "extended support" in row[-1].lower() for row in rows):
            raise ValueError("Django 지원 표 없음")
        deadlines = {row[0].split()[0]: row[-1] for row in rows
                     if len(row) >= 4 and row[0].split() and version_of(row[1]) is not None
                     and support_date(row[-1])}
        deadline = deadlines.get(target)
        supported = {branch: end for branch, end in deadlines.items() if not support_expired(end)}
        return {"status": ("지원 중" if target in supported else "지원 종료") if deadline else UNCHECKED,
                "end": deadline or "", "supported_series": supported}

    def postgres_policy(self, key: ProductKey, url: str) -> tuple[dict, dict]:
        rows = [r for r in Tables(self.document(url)).rows
                if len(r) >= 5 and r[2] in ("Yes", "No") and re.fullmatch(r"\d+(?:\.\d+)?", r[0])]
        releases = release_values(key, [row[1] for row in rows], f"{POSTGRES}/download/windows/")
        matching = next((r for r in rows if tuple(map(int, r[0].split("."))) == key.series(key.installed)), None)
        support = {"status": UNCHECKED}
        if matching:
            support = {"status": "지원 중" if matching[2] == "Yes" else "지원 종료", "end": matching[4]}
        support["supported_series"] = {row[0]: row[4] for row in rows if row[2] == "Yes"}
        return releases, support

    def postgres_security(self, key: ProductKey, url: str) -> dict:
        rows = Tables(self.document(url)).rows
        findings = []
        seen = False
        target = ".".join(map(str, key.series(key.installed)))
        for row in rows:
            if len(row) < 3 or not (identifier := re.match(r"CVE-\d{4}-\d+", row[0])):
                continue
            seen = True
            affected = re.findall(r"\d+(?:\.\d+)?", row[1])
            fixed = re.findall(r"\d+(?:\.\d+)+", row[2])
            limit = next((value for value in fixed if (parsed := version_of(value)) is not None
                          and key.series(parsed) == key.series(key.installed)), None)
            if target in affected and (limit is None or key.installed < version_of(limit)):
                cve = identifier.group()
                score = re.search(r"(?<![\d.])(10\.0|[0-9]\.\d)(?![\d.])", row[3]) if len(row) > 3 else None
                severity = (cvss_label("CVSS v3", float(score[1])),) if score else ()
                description = re.sub(r"\s+more details\s*$", "", row[4]) if len(row) > 4 else ""
                findings.append(Finding(cve, tuple(fixed),
                                        f"{POSTGRES}/support/security/{cve}/",
                                        f"{target} 계열" + (f" {limit} 미만" if limit else ""),
                                        description=description, severity=severity,
                                        applicable_fixed=(limit,) if limit else ()))
        if not seen:
            raise ValueError("PostgreSQL 보안 표 없음")
        return security_values(key, findings)

    def python_release(self, key: ProductKey, url: str) -> dict:
        html = self.document(url)
        releases = re.findall(r"\bPython\s+(\d+\.\d+\.\d+)(?=[\s<])", html, re.IGNORECASE)
        return release_values(key, releases, f"{PYTHON}/downloads/windows/")

    def python_artifact(self, key: ProductKey, downloads: str, field: str) -> dict:
        value = self.python_release(key, downloads)[field]
        if value == UNCHECKED:
            return {"version": value, "windows": UNCHECKED}
        url = f"{PYTHON}/downloads/release/python-{value.replace('.', '')}/"
        html = self.document(url)
        windows = UNCHECKED
        if re.search(r"Windows installer \((?:32-bit|64-bit|ARM64)\)", html, re.IGNORECASE):
            windows = "Windows 설치 파일 있음"
        elif re.search(r"no installers|source[- ]only", html, re.IGNORECASE):
            windows = "Windows 설치 파일 없음"
        if windows == UNCHECKED:
            raise ValueError("Windows 설치 파일 정보 확인 실패")
        release_date = re.search(r"Release date:\s*(?:<[^>]+>\s*)*([A-Za-z]+ \d{1,2}, \d{4})", html)
        return {"version": value, "windows": windows, "download": url,
                "released": release_date[1] if release_date else UNCHECKED}

    def python_support(self, key: ProductKey) -> dict:
        rows = Tables(self.document(PYTHON_SUPPORT)).rows
        target = ".".join(map(str, key.series(key.installed)))
        supported = {row[0]: row[4] for row in rows
                     if len(row) >= 5 and row[2] in ("security", "bugfix")}
        for row in rows:
            if len(row) >= 5 and row[0] == target:
                status = {"end-of-life": "지원 종료", "security": "보안 수정만 지원", "bugfix": "지원 중"}
                return {"status": status.get(row[2], UNCHECKED), "end": row[4], "supported_series": supported}
        if not any(len(row) >= 5 and row[0] == "Branch" for row in rows):
            raise ValueError("Python 지원 표 없음")
        return {"status": UNCHECKED, "supported_series": supported}

    def python_security(self, key: ProductKey) -> dict:
        installed = key.installed
        if not re.fullmatch(r"\d+\.\d+\.\d+", key.version):
            return security_values(key, [], complete=False)
        prefix = "cpe:2.3:a:python:python:"
        cpe = f"{prefix}{key.version}:*:*:*:*:*:*:*"
        params = urlencode({"cpeName": cpe, "noRejected": "", "resultsPerPage": 2000})
        data = self.parse_json(f"{NVD_API}?{params}")
        entries = data["vulnerabilities"]
        complete = data["totalResults"] == len(entries)
        findings = []
        for entry in entries:
            cve = entry["cve"]
            matches = []
            for config in cve.get("configurations", []):
                if config.get("operator", "OR") != "OR" or config.get("negate"):
                    continue
                for node in config["nodes"]:
                    if node.get("operator") != "OR" or node.get("negate"):
                        continue
                    for match in node.get("cpeMatch", []):
                        criteria = match["criteria"]
                        if not criteria.startswith(prefix) or not match["vulnerable"]:
                            continue
                        attributes = criteria[len(prefix):].split(":")
                        if len(attributes) != 8 or any(value not in ("*", "-") for value in attributes[1:]):
                            continue
                        if attributes[0] != "*" and version_of(attributes[0]) != installed:
                            continue
                        bounds = {
                            "versionStartIncluding": (">=", lambda v: installed >= v),
                            "versionStartExcluding": (">", lambda v: installed > v),
                            "versionEndIncluding": ("<=", lambda v: installed <= v),
                            "versionEndExcluding": ("<", lambda v: installed < v),
                        }
                        limits = [(operator, version_of(match[name]), check)
                                  for name, (operator, check) in bounds.items() if name in match]
                        if all(value is not None and check(value) for _, value, check in limits):
                            matches.append((match.get("versionEndExcluding", ""),
                                            ", ".join(f"{op} {value}" for op, value, _ in limits) or key.version))
            if not matches:
                complete = False
                continue
            cve_id = cve["id"]
            # 서로 다른 영향 범위가 일치하면 가장 이른 경계로 패치를 단정하지 않는다.
            known = {fixed for fixed, _ in matches if fixed}
            fixes = tuple(known) if len(known) == 1 and all(fixed for fixed, _ in matches) else ()
            findings.append(Finding(cve_id, fixes, f"{NVD}/detail/{cve_id}",
                                    " 또는 ".join(dict.fromkeys(bounds for _, bounds in matches)),
                                    description=next((entry.get("value", "") for entry in cve.get("descriptions", [])
                                                      if entry.get("lang") == "en"), ""),
                                    severity=tuple(dict.fromkeys(
                                        cvss_label(f"CVSS v{metric['version']}", metric["baseScore"])
                                        for group in cve.get("metrics", {}).values() for entry in group
                                        if isinstance(metric := entry.get("cvssData"), dict)
                                        and isinstance(metric.get("baseScore"), (int, float))
                                        and metric.get("version")
                                    ))))
        return security_values(key, findings, complete)

    def node_release(self, key: ProductKey, url: str) -> dict:
        rows = self.parse_json(url)
        releases = release_values(key, [row["version"] for row in rows], f"{NODE}/en/download")
        versions = {str(version_of(row["version"])): row for row in rows}
        for field in ("patch", "latest"):
            if row := versions.get(releases[field]):
                releases[f"released_{field}"] = row.get("date") or UNCHECKED
                releases[f"windows_{field}"] = (
                    "Windows 설치 파일 있음" if any("win-" in name and name.endswith("-msi")
                                                for name in row["files"]) else "Windows 설치 파일 없음"
                )
        return releases

    def node_support(self, key: ProductKey, url: str) -> dict:
        rows = {match[1]: row[4] for row in Tables(self.document(url)).rows
                if len(row) >= 5 and (match := re.fullmatch(r"v\s*(\d+)", row[0]))}
        if not rows:
            raise ValueError("Node.js 공식 지원 표 없음")
        supported = {branch: "" for branch, status in rows.items()
                     if status.upper() in ("CURRENT", "LTS", "ACTIVE LTS", "MAINTENANCE", "MAINTENANCE LTS")}
        major = str(key.installed.major)
        status = "지원 중" if major in supported else "지원 종료" if rows.get(major, "").upper() == "EOL" else UNCHECKED
        return {"status": status, "supported_series": supported}


def cvss_label(standard: str, score: float) -> str:
    level = ("심각" if score >= 9 and standard != "CVSS v2.0" else "높음" if score >= 7 else
             "중간" if score >= 4 else "낮음" if score > 0 else "없음")
    return f"{standard} {level} {score:.1f}"
