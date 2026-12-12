"""보안 상세 화면과 내부정보를 제외한 분석용 텍스트."""

from __future__ import annotations

import re
import socket
import tkinter as tk
import webbrowser
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from tkinter import ttk
from urllib.parse import parse_qsl, quote, unquote, urlsplit

from sysmgr.services.patch_service import DJANGO, NODE, NODE_SUPPORT, NVD_API, POSTGRES, PYPI, PYTHON, PYTHON_SUPPORT
from sysmgr.services.patch_service import LookupResult, ProductRow, UNCHECKED, support_date, support_expired, version_of
from sysmgr.ui.theme import COLORS, FONT_BODY_BOLD, monitor_work_area
from sysmgr.ui.widgets.scrollable_frame import ScrollableFrame

PUBLIC_HOSTS = {
    "www.postgresql.org", "www.python.org", "devguide.python.org", "pypi.org",
    "www.djangoproject.com", "docs.djangoproject.com",
    "nodejs.org", "osv.dev", "www.cve.org", "nvd.nist.gov", "mail.python.org",
}
CVE_ID = re.compile(r"CVE-\d{4}-\d+", re.I)
PYSEC_ID = re.compile(r"PYSEC-\d{4}-\d+", re.I)
OTHER_ID = re.compile(r"[A-Z][A-Z0-9]*(?:-[A-Z0-9][A-Z0-9_.:]*)+", re.I)
GHSA_ID = re.compile(r"\bGHSA-[A-Z0-9]+-[A-Z0-9]+-[A-Z0-9]+\b", re.I)
GITHUB_URL = re.compile(r"https?://(?:[\w.-]+\.)?(?:github\.com|githubusercontent\.com)\S*", re.I)
KST = timezone(timedelta(hours=9), "KST")
GITHUB_HOSTS = {"github.com", "api.github.com", "raw.githubusercontent.com"}
NVD_DOCUMENTATION = "https://nvd.nist.gov/developers/vulnerabilities"
LEGACY_NODE_SCHEDULE = "https://raw.githubusercontent.com/nodejs/Release/main/schedule.json"
SAME_FIX = "동일 계열 보안 수정 버전"
HIGHER_FIX = "상위 계열 보안 수정 버전"
RECOMMENDATION = "권장 패치 및 조치"
REVIEW_NEEDED = "검토 필요"
NO_RECOMMENDED_PATCH = "확인된 권장 패치 없음"
PARTIAL_SECURITY = "일부 보안정보 미확인"


def official_url(value: str) -> str:
    try:
        url = urlsplit(value)
        if url.scheme == "https" and url.netloc.lower() in PUBLIC_HOSTS:
            return value
    except ValueError:
        pass
    return ""


@dataclass
class Advisory:
    identifiers: list[str] = field(default_factory=list)
    fixed: list[str] = field(default_factory=list)
    applicable: list[str] = field(default_factory=list)
    affected: list[str] = field(default_factory=list)
    descriptions: list[str] = field(default_factory=list)
    severities: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)

    @property
    def identifier(self) -> str:
        for pattern in (CVE_ID, PYSEC_ID, OTHER_ID):
            for value in self.identifiers:
                if pattern.fullmatch(value) and not value.upper().startswith("GHSA-"):
                    return value.upper() if pattern is not OTHER_ID else value
        return "대표 번호 미확인"


def advisories(result: LookupResult) -> list[Advisory]:
    groups: list[Advisory] = []
    for finding in result.value("security", "findings", []):
        identifier = finding.get("identifier") or UNCHECKED
        aliases = list(finding.get("aliases") or ())
        identifiers = list(dict.fromkeys([identifier, *aliases]))
        tokens = {value.upper() for value in identifiers if OTHER_ID.fullmatch(value)}
        matches = [group for group in groups if tokens.intersection(value.upper() for value in group.identifiers)]
        group = matches[0] if matches else Advisory()
        if not matches:
            groups.append(group)
        fields = {
            "identifiers": identifiers, "fixed": finding.get("fixed") or (),
            "applicable": finding.get("fixed", ()) if finding.get("applicable_fixed") is None else finding["applicable_fixed"],
            "affected": [finding.get("affected")], "descriptions": [finding.get("description")],
            "severities": finding.get("severity") or (), "links": [finding.get("url"), *(finding.get("links") or ())],
        }
        for name, values in fields.items():
            combined = [*getattr(group, name), *values]
            for duplicate in matches[1:]:
                combined.extend(getattr(duplicate, name))
            setattr(group, name, list(dict.fromkeys(value for value in combined if value)))
        for duplicate in matches[1:]:
            groups.remove(duplicate)
    return groups


def recommended_patch(row: ProductRow, result: LookupResult, issues: list[Advisory]) -> str:
    key = row.key
    installed = key.installed
    support = display_support_status(result)
    ended = support == "지원 종료"
    transfer = "지원 중인 계열로 전환 검토 · 호환성 검토 필요"
    if (installed is None or set(result.failed).intersection({"security", "release", "support"})
            or result.value("security", "coverage") != "확인"):
        return transfer if ended else REVIEW_NEEDED
    if not issues:
        return transfer if ended else NO_RECOMMENDED_PATCH

    current = key.series(installed)

    def covers_all(version, *, same_series: bool) -> bool:
        series = key.series(version)
        for issue in issues:
            fixes = issue.applicable if same_series else issue.fixed
            confirmed = [fixed for value in fixes if (fixed := version_of(value)) is not None
                         and key.series(fixed) == series and fixed > installed]
            if not confirmed or version < max(confirmed):
                return False
        return True

    patch = version_of(result.value("release", "patch"))
    if (not ended and support in ("지원 중", "보안 수정만 지원") and patch is not None
            and not patch.is_prerelease and key.series(patch) == current and covers_all(patch, same_series=True)):
        return str(patch)
    if not ended:
        return REVIEW_NEEDED

    releases = [*result.value("release", "series_releases", {}).values(), result.value("release", "latest")]
    supported = result.value("support", "supported_series", {})
    candidates = sorted({value for text in releases if (value := version_of(text)) is not None
                         and not value.is_prerelease and key.series(value) > current})
    for version in candidates:
        name = ".".join(map(str, key.series(version)))
        if name in supported and not support_expired(supported[name]) and covers_all(version, same_series=False):
            return f"지원 중인 계열로 전환 검토 ({version}) · 호환성 검토 필요"
    return transfer


def date_label(value: str) -> str:
    parsed = support_date(value)
    return ".".join(f"{part:02d}" for part in parsed) if parsed else value


def display_support_status(result: LookupResult) -> str:
    if support_expired(result.value("support", "end", "")):
        return "지원 종료"
    return result.value("support", "status")


def checked_time(stamp: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(stamp)
        return parsed if parsed.utcoffset() is not None else None
    except ValueError:
        return None


def local_time(stamp: str) -> str:
    parsed = checked_time(stamp)
    return parsed.astimezone(KST).strftime("%Y-%m-%d %H:%M:%S KST") if parsed else "-"


def artifact_value(result: LookupResult, field: str, value: str) -> str:
    artifact = result.parts.get(f"artifact_{field}")
    version = result.value("release", field)
    if artifact and artifact.values.get("version") == version and artifact.values.get(value) not in (None, UNCHECKED):
        return artifact.values[value]
    return result.value("release", f"{value}_{field}")


def distribution_label(value: str) -> str:
    return "설치파일 있음(범용)" if value == "범용 휠 있음" else value


IMPACT = (("관련 기능 사용 여부", "미확인"), ("실제 업무 영향", "분석 필요"), ("조치 긴급성", "분석 필요"))


def compatibility(row: ProductRow, result: LookupResult) -> tuple[tuple[str, str], ...]:
    distribution = distribution_label(artifact_value(result, "patch", "windows"))
    if distribution == UNCHECKED:
        latest = distribution_label(artifact_value(result, "latest", "windows"))
        distribution = f"전체 최신 · {latest}" if latest != UNCHECKED else UNCHECKED
    runtime = (("가상환경 Python 버전", row.runtime_version),) if version_of(row.runtime_version) else ()
    return (*runtime, ("실행환경 버전 호환성", "미확인"), ("배포 파일 존재 여부", distribution),
            ("라이브러리 의존성 충돌", "분석 필요"), ("기존 업무 프로그램", "테스트 필요"),
            ("실제 설치 가능 여부", "미확인"))


def lookup_status(result: LookupResult, fresh: bool, now: datetime | None = None) -> tuple[str, str, str, str]:
    part = result.parts.get("security")
    stamp = checked_time(part.checked_at) if part else None
    age = None
    notes = []
    if part:
        method = "인터넷 조회" if fresh and "security" not in result.failed else "저장된 보안정보 사용"
        elapsed = (now or datetime.now(timezone.utc)) - stamp if stamp else None
        if elapsed is not None and elapsed >= timedelta(0):
            age = elapsed.days
        else:
            notes.append("조회시각 확인 필요")
        if age is not None and age >= 30:
            notes.append("조회 후 30일 경과 · 재조회 필요")
    else:
        method = "저장된 보안정보 없음"
    names = {"security": "보안", "release": "버전", "support": "지원 일정",
             "artifact_patch": "동일 계열 배포", "artifact_latest": "전체 최신 배포"}
    if result.failed:
        failures = "·".join(names.get(key, key) for key in result.failed)
        notes.insert(0, f"최근 조회 실패 ({failures})")
    if part and result.value("security", "coverage") != "확인":
        notes.append(PARTIAL_SECURITY)
    if part is None and "security" not in result.failed:
        notes.append("보안정보 미확인" if result.parts else "미조회")
    return (local_time(part.checked_at) if part else "-", method, f"{age:,}일" if age is not None else "-",
            " · ".join(notes) or "정상")


def cache_status(result: LookupResult, fresh: bool) -> str:
    _, method, _, status = lookup_status(result, fresh)
    return f"{method} · {status}"


def readable_url(value: str) -> str:
    """알려진 데이터 응답 주소와 GitHub 링크를 클릭 링크에서 제외한다."""
    url = urlsplit(official_url(value))
    if not url.netloc or url.netloc.lower() in GITHUB_HOSTS:
        return ""
    if (GHSA_ID.search(unquote(value)) or url.path.lower().rstrip("/").endswith(("/json", ".json", ".xml"))
            or url.path.startswith(("/api/", "/rest/", "/simple/", "/developers/"))
            or url.netloc == "pypi.org" and not url.path.startswith("/project/")):
        return ""
    return value


def advisory_urls(issue: Advisory) -> list[str]:
    links = {}
    for address in issue.links:
        if url := readable_url(address):
            parsed = urlsplit(url)
            host, path = parsed.netloc.lower(), parsed.path.rstrip("/")
            known_detail = (
                host == "www.cve.org" and path == "/CVERecord"
                and any(key == "id" and re.fullmatch(r"CVE-\d{4}-\d+", val, flags=re.I)
                        for key, val in parse_qsl(parsed.query))
                or host == "osv.dev" and path.startswith("/vulnerability/")
                or host == "nvd.nist.gov" and re.fullmatch(r"/vuln/detail/CVE-\d{4}-\d+", path, flags=re.I)
                or host == "www.postgresql.org" and re.fullmatch(r"/support/security/CVE-\d{4}-\d+", path, flags=re.I)
                or host == "www.djangoproject.com" and path.startswith("/weblog/")
                or host == "mail.python.org" and "/thread/" in path
                or host == "nodejs.org" and path.startswith("/en/blog/vulnerability/")
            )
            if not known_detail:
                continue
            links.setdefault((parsed.netloc.lower(), parsed.path.rstrip("/"), parsed.query, parsed.fragment), url)
    if not links and CVE_ID.fullmatch(issue.identifier) and any(
        official_url(address) and urlsplit(address).netloc == "osv.dev" and GHSA_ID.search(address)
        for address in issue.links
    ):
        return [f"https://www.cve.org/CVERecord?id={issue.identifier}"]
    return list(links.values())


@dataclass(frozen=True)
class Reference:
    url: str
    fetched_from: str


def reference_rows(row: ProductRow, result: LookupResult) -> tuple[tuple[str, tuple[Reference, ...]], ...]:
    """실제로 사용한 데이터 출처에 연결되는 사람이 읽을 수 있는 주소만 표시한다."""
    key = row.key
    project = f"{PYPI}/project/{key.name}/"
    pypi_security = f"{PYPI}/pypi/{key.name}/{quote(key.version, safe='')}/json"
    mappings = {
        "security": {pypi_security: f"{project}{quote(key.version, safe='')}/", NVD_API: "https://nvd.nist.gov/vuln",
                     NVD_DOCUMENTATION: "https://nvd.nist.gov/vuln",
                     f"{POSTGRES}/support/security/": f"{POSTGRES}/support/security/"},
        "release": {f"{PYPI}/simple/{key.name}/": project, f"{NODE}/dist/index.json": f"{NODE}/en/download",
                    f"{POSTGRES}/support/versioning/": f"{POSTGRES}/support/versioning/",
                    f"{PYTHON}/downloads/": f"{PYTHON}/downloads/"},
        "support": {LEGACY_NODE_SCHEDULE: NODE_SUPPORT, NODE_SUPPORT: NODE_SUPPORT, DJANGO: DJANGO,
                    PYTHON_SUPPORT: PYTHON_SUPPORT, f"{POSTGRES}/support/versioning/": f"{POSTGRES}/support/versioning/"},
    }
    output = []
    for part, label in (("security", "보안 취약점"), ("release", "버전 및 배포 정보"), ("support", "기술지원 일정")):
        record = result.parts.get(part)
        links = {}
        if record:
            actual = NVD_API if record.source == NVD_DOCUMENTATION else record.source
            if actual == LEGACY_NODE_SCHEDULE:
                actual = "Node.js 공식 릴리스 일정 데이터 (기존 저장 자료)"
            url = readable_url(mappings[part].get(record.source, record.source))
            if url:
                links[url] = Reference(url, actual)
            if part == "release" and (url := readable_url(record.values.get("download", ""))):
                links.setdefault(url, Reference(url, actual))
        if part == "release":
            for name in ("artifact_patch", "artifact_latest"):
                artifact = result.parts.get(name)
                if artifact and (url := readable_url(artifact.values.get("download", ""))):
                    links.setdefault(url, Reference(url, url))
        output.append((label, tuple(links.values())))
    return tuple(output)


def _scrub(text: str, sensitive: tuple[str, ...]) -> str:
    for value in sorted(set(sensitive), key=len, reverse=True):
        if value and value != "-":
            text = re.sub(rf"(?<![\w]){re.escape(value)}(?![\w])", "[제외]", text, flags=re.I)
    patterns = (
        r"https?://[^\s<>\"']+", r"\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b",
        r"(?<!\d)(?:\d{1,3}\.){3}\d{1,3}(?!\d)",
        r"(?<![\w:])(?:[\da-f]{0,4}:){2,}[\da-f:.]+",
        r"(?i)\b[\w.-]+\.(?:local|internal|lan|corp|intranet)\b",
        r"(?i)(?:[a-z]:\\|\\\\|/(?:home|users|srv|mnt|opt|var|etc|root)/)[^\r\n,;<>]+",
        r"(?i)\b(?:user(?:name)?|account|password|passwd|token|api[_ -]?key|secret|계정|비밀번호)\s*[:=]\s*[^\s,;]+",
    )
    for pattern in patterns:
        text = re.sub(pattern, "[제외]", text, flags=re.I)
    return text


def public_description(text: str) -> str:
    text = GITHUB_URL.sub("", text)
    text = re.sub(r"https?://[^\s<>]+", lambda match: "" if GHSA_ID.search(match[0]) else match[0], text)
    return GHSA_ID.sub("", text).strip()


def analysis_text(row: ProductRow, result: LookupResult, fresh: bool) -> str:
    issues = advisories(result)
    name = row.name if row.key.provider or not row.project else "프로젝트 라이브러리"
    sensitive = (socket.gethostname(), row.project, row.location, *row.related_projects)
    security = result.parts.get("security")
    lines = [
        f"제품명: {name}", f"현재 버전: {row.key.version}",
        f"동일 계열 최신: {result.value('release', 'patch')}",
        f"전체 최신 안정: {result.value('release', 'latest')}",
        f"{SAME_FIX}: {result.value('security', 'same_series_fix', '') or UNCHECKED}",
        f"{HIGHER_FIX}: {result.value('security', 'higher_series_fix', '') or UNCHECKED}",
        f"{RECOMMENDATION}: {recommended_patch(row, result, issues)}",
        f"지원 상태: {display_support_status(result)}",
        f"지원 종료 일정: {date_label(result.value('support', 'end', '') or UNCHECKED)}",
        f"보안정보 조회 일시: {local_time(security.checked_at) if security else UNCHECKED}",
        f"조회 자료: {cache_status(result, fresh)}",
        f"확인된 취약점: {len(issues)}건 · " +
        ("보안정보 확인" if result.value("security", "coverage") == "확인" and "security" not in result.failed
         else PARTIAL_SECURITY),
    ]
    lines = [_scrub(line, sensitive) for line in lines]
    # 버전은 구조화된 값만 허용해 IPv4 형태의 정상 제품 버전을 보존한다.
    if version_of(row.key.version) is not None:
        lines[1] = f"현재 버전: {row.key.version}"
    for issue in issues:
        versions = ", ".join(value for value in issue.fixed if version_of(value) is not None)
        lines += [f"\n취약점: {issue.identifier}", f"위험도: {_scrub(' / '.join(issue.severities), sensitive) or UNCHECKED}",
                  f"수정 버전: {versions or UNCHECKED}",
                  f"설명: {_scrub(public_description(' / '.join(issue.descriptions)), sensitive) or UNCHECKED}"]
        for link in advisory_urls(issue):
            parsed = urlsplit(link)
            query = parse_qsl(parsed.query)
            path = unquote(parsed.path)
            # 복사 링크는 공개 권고·취약점 식별자로 구성된 공식 주소만 포함한다.
            if (_scrub(path, sensitive) == path and not parsed.fragment
                    and (not parsed.query or len(query) == 1 and query[0][0] == "id"
                         and CVE_ID.fullmatch(query[0][1]))
                    and (CVE_ID.search(path) or PYSEC_ID.search(path) or query)):
                lines.append(f"출처: {link}")
    known_sources = {f"{POSTGRES}/support/security/", NVD_API, NVD_DOCUMENTATION}
    if row.key.provider == "pypi":
        known_sources.add(f"https://pypi.org/pypi/{row.key.name}/{quote(row.key.version, safe='')}/json")
    if security and security.source in known_sources:
        lines.append(f"보안정보 조회 출처: {security.source}")
    lines += ["\n실제 업무 영향", *(f"{label}: {value}" for label, value in IMPACT),
              "\n설치 호환성", *(f"{label}: {_scrub(value, sensitive)}" for label, value in compatibility(row, result))]
    return "\n".join(lines)


def tone(value: str) -> str:
    if any(word in value for word in ("심각", "지원 종료", "높음")):
        return "#991B1B"
    if any(word in value for word in ("패치 필요", "분석 필요", "검토 필요", "취약점 확인", "중간", "실패")):
        return COLORS["warn_fg"]
    if value in ("정상", "지원 중", "버전 최신", "최신 상태", "확인된 호환"):
        return COLORS["success_fg"]
    if any(word in value for word in ("미확인", "미조회", "테스트 필요")):
        return COLORS["muted_fg"]
    return COLORS["text"]


def section(parent, title: str) -> tk.Frame:
    outer = tk.Frame(parent, bg=COLORS["surface"], highlightbackground=COLORS["border_light"], highlightthickness=1)
    tk.Label(outer, text=title, bg=COLORS["surface"], fg=COLORS["text"], font=FONT_BODY_BOLD,
             anchor="w").pack(fill="x", padx=12, pady=(7, 4))
    body = tk.Frame(outer, bg=COLORS["surface"], padx=12, pady=4)
    body.pack(fill="both", expand=True)
    outer.pack(fill="both", expand=True, pady=(0, 8))
    return body


def wrapped(parent, value: str, *, emphasis=False, color=None) -> tk.Label:
    label = tk.Label(parent, text=value, bg=COLORS["surface"], fg=color or tone(value),
                     anchor="w", justify="left", **({"font": FONT_BODY_BOLD} if emphasis else {}))
    label.bind("<Configure>", lambda event: label.configure(wraplength=max(40, event.width - 4)))
    return label


def field_rows(parent, rows) -> None:
    parent.grid_columnconfigure(1, weight=1)
    for index, (label, value) in enumerate(rows):
        tk.Label(parent, text=label, bg=COLORS["surface"], fg=COLORS["text_muted"], anchor="w").grid(
            row=index, column=0, sticky="w", pady=3, padx=(0, 7))
        result = wrapped(parent, value)
        result.configure(anchor="e", justify="right")
        result.grid(row=index, column=1, sticky="ew", pady=3)


class LinkLabel(tk.Label):
    """URL을 필요할 때만 줄바꿈하고 전체 주소를 마우스 도움말에 표시한다."""

    def __init__(self, parent, url: str, *, right: bool = False, fetched_from: str = "") -> None:
        shortened = url.removeprefix("https://").removeprefix("www.")
        super().__init__(parent, text=shortened, bg=COLORS["surface"], fg=COLORS["primary"],
                         cursor="hand2", takefocus=True, anchor="e" if right else "w",
                         justify="right" if right else "left")
        self.url = url
        self.tip: tk.Toplevel | None = None
        self.timer: str | None = None
        if urlsplit(fetched_from).netloc.lower() in GITHUB_HOSTS:
            fetched_from = "Node.js 공식 릴리스 일정 데이터"
        self.tip_text = url
        if fetched_from and fetched_from != url:
            self.tip_text += f"\n실제 조회 출처  {fetched_from}"
        self.bind("<Configure>", lambda event: self.configure(wraplength=max(24, event.width - 4)))
        self.bind("<Enter>", self.schedule_tip)
        self.bind("<Leave>", self.hide_tip)
        self.bind("<Destroy>", self.hide_tip)
        self.bind("<Button-1>", self.open)
        self.bind("<Return>", self.open)
        self.bind("<space>", self.open)

    def open(self, _event=None):
        self.hide_tip()
        webbrowser.open(self.url)
        return "break"

    def schedule_tip(self, _event) -> None:
        self.hide_tip()
        self.timer = self.after(400, self.show_tip)

    def show_tip(self) -> None:
        self.timer = None
        x, y = self.winfo_pointerxy()
        self.tip = tk.Toplevel(self)
        self.tip.wm_overrideredirect(True)
        self.tip.transient(self.winfo_toplevel())
        label = tk.Label(self.tip, text=self.tip_text, bg=COLORS["surface"], fg=COLORS["text"],
                         highlightbackground=COLORS["border"], highlightthickness=1, padx=6, pady=4,
                         justify="left", wraplength=500)
        label.pack()
        left, top, right, bottom = monitor_work_area(self)
        x = max(left, min(x + 12, right - label.winfo_reqwidth()))
        y = max(top, min(y + 19, bottom - label.winfo_reqheight()))
        self.tip.geometry(f"+{x}+{y}")

    def hide_tip(self, _event=None) -> None:
        if self.timer is not None:
            self.after_cancel(self.timer)
            self.timer = None
        if self.tip is not None:
            self.tip.destroy()
            self.tip = None


def source_fields(parent, rows) -> None:
    parent.grid_columnconfigure(1, weight=1)
    for index, (label, references) in enumerate(rows):
        tk.Label(parent, text=label, bg=COLORS["surface"], fg=COLORS["text_muted"], anchor="w").grid(
            row=index, column=0, sticky="nw", padx=(0, 7), pady=2)
        values = tk.Frame(parent, bg=COLORS["surface"])
        values.grid(row=index, column=1, sticky="ew", pady=2)
        for reference in references:
            LinkLabel(values, reference.url, right=True, fetched_from=reference.fetched_from).pack(fill="x")
        if not references:
            unknown = wrapped(values, UNCHECKED)
            unknown.configure(anchor="e")
            unknown.pack(fill="x")


def paired_sections(parent, titles: tuple[str, str], row: int) -> tuple[tk.Frame, tk.Frame]:
    boxes = []
    for index, title in enumerate(titles):
        box = tk.Frame(parent, bg=COLORS["bg"])
        box.grid(row=row, column=index, sticky="nsew", padx=(0, 4) if index == 0 else (4, 0))
        boxes.append(section(box, title))
    return boxes[0], boxes[1]


def columns(parent) -> tuple[tk.Frame, tk.Frame]:
    layout = tk.Frame(parent, bg=COLORS["surface"])
    layout.pack(fill="x")
    layout.grid_columnconfigure((0, 2), weight=1, uniform="details")
    left = tk.Frame(layout, bg=COLORS["surface"])
    right = tk.Frame(layout, bg=COLORS["surface"])
    left.grid(row=0, column=0, sticky="nsew", padx=(0, 15))
    ttk.Separator(layout, orient="vertical").grid(row=0, column=1, sticky="ns")
    right.grid(row=0, column=2, sticky="nsew", padx=(15, 0))
    return left, right


def open_details(parent, row: ProductRow, result: LookupResult, flags: tuple[str, ...], fresh: bool) -> tk.Toplevel:
    window = tk.Toplevel(parent, bg=COLORS["bg"])
    window.title(f"{row.name} 보안 패치 상세정보")
    owner = parent.winfo_toplevel()
    window.transient(owner)
    left, top, right, bottom = monitor_work_area(owner)
    width, height = min(1100, max(1, right - left - 36)), min(770, max(1, bottom - top - 64))
    x = max(left, min(right - width - 18, owner.winfo_rootx() + (owner.winfo_width() - width) // 2))
    y = max(top, min(bottom - height - 46, owner.winfo_rooty() + (owner.winfo_height() - height) // 2))
    window.geometry(f"{width}x{height}+{x}+{y}")
    window.minsize(min(width, 790), min(height, 370))
    frame = ttk.Frame(window, padding=12)
    frame.pack(fill="both", expand=True)
    footer = ttk.Frame(frame)
    footer.pack(side="bottom", fill="x", pady=(8, 0))
    copied = tk.StringVar()

    def copy() -> None:
        window.clipboard_clear()
        window.clipboard_append(analysis_text(row, result, fresh))
        copied.set("AI 분석용 정보를 복사했습니다.")

    ttk.Label(footer, textvariable=copied).pack(side="left")
    ttk.Button(footer, text="닫기", style="Secondary.TButton", command=window.destroy).pack(side="right")
    ttk.Button(footer, text="AI 분석용 정보 복사", style="Primary.TButton", command=copy).pack(side="right", padx=8)
    scroll = ScrollableFrame(frame, auto_hide_scrollbar=True)
    scroll.pack(fill="both", expand=True)
    issues = advisories(result)

    body = section(scroll.inner, "기본 설치정보")
    wrapped(body, f"{row.name}  ·  {' · '.join(flags)}", emphasis=True).pack(fill="x")
    left, right = columns(body)
    support = display_support_status(result)
    field_rows(left, ([("프로젝트", row.project)] if row.project else []) + [("지원 상태", support)])
    end = result.value("support", "end", "")
    field_rows(right, [("현재 버전", row.key.version)] + (
        [("지원 종료일" if support == "지원 종료" else "지원 종료 예정", date_label(end))]
        if end and end != "-" else []))
    if row.related_projects:
        wrapped(body, f"관련 프로젝트  {', '.join(row.related_projects)}").pack(fill="x")
    if row.location not in ("", "-"):
        wrapped(body, f"설치 위치  {row.location}").pack(fill="x", pady=(3, 0))

    body = section(scroll.inner, "버전 및 패치 정보")
    left, right = columns(body)
    for column, label, release, fix in ((left, "동일 계열", "patch", "same_series_fix"),
                                        (right, "전체 최신", "latest", "higher_series_fix")):
        field_rows(column, [
            ("동일 계열 최신" if release == "patch" else "전체 최신 안정", result.value("release", release)),
            (SAME_FIX if release == "patch" else HIGHER_FIX,
             result.value("security", fix, "") or UNCHECKED),
            (f"{label} 배포 파일", distribution_label(artifact_value(result, release, "windows"))),
        ])
    ttk.Separator(body).pack(fill="x", pady=5)
    recommendation = recommended_patch(row, result, issues)
    if support == "지원 종료":
        background, foreground = "#FCE8E8", "#B91C1C"
    elif recommendation == REVIEW_NEEDED:
        background, foreground = "#FFF8E1", "#946200"
    elif recommendation == NO_RECOMMENDED_PATCH:
        background, foreground = "#EFFAF5", "#2F7D57"
    else:
        background, foreground = "#FFF1EE", "#B85C4A"
    action_line = tk.Label(body, text=f"{RECOMMENDATION}  {recommendation}", font=FONT_BODY_BOLD,
                           bg=background, fg=foreground, anchor="w", justify="left", padx=12, pady=7)
    action_line.bind("<Configure>", lambda event: action_line.configure(wraplength=max(1, event.width - 28)))
    action_line.pack(fill="x")

    body = section(scroll.inner, "보안 취약점 정보")
    if issues:
        impact = "해당 확인" if "security" not in result.failed else "마지막 정상 조회에서 해당 확인"
    elif result.value("security", "coverage") == "확인" and "security" not in result.failed:
        impact = "조회 출처에서 확인된 취약점 없음"
    else:
        impact = UNCHECKED
    wrapped(body, f"현재 버전 {row.key.version}  ·  {impact}  ·  확인된 취약점 {len(issues):,}건",
            emphasis=True).pack(fill="x")
    if issues and result.value("security", "coverage") != "확인":
        wrapped(body, "일부 취약점의 적용 여부는 미확인입니다.").pack(fill="x")
    if issues:
        table = tk.Frame(body, bg=COLORS["surface"])
        table.pack(fill="x", pady=(4, 0))
        for index, (header, weight) in enumerate(zip(
            ("취약점 번호", "위험도", "취약점 해당 버전", "수정 버전", "상세정보"), (2, 2, 2, 2, 4)
        )):
            table.grid_columnconfigure(index, weight=weight, uniform="security")
            tk.Label(table, text=header, bg=COLORS["row_odd"], font=FONT_BODY_BOLD,
                     anchor="w", padx=4).grid(row=0, column=index, sticky="ew")
        for index, issue in enumerate(issues):
            line = index * 3 + 1
            affected = " / ".join(value for value in issue.affected if value != row.key.version)
            cells = ((0, issue.identifier),
                     (2, f"{row.key.version} · {affected}" if affected else row.key.version),
                     (3, ", ".join(issue.fixed) or UNCHECKED))
            for col, value in cells:
                wrapped(table, value).grid(row=line, column=col, sticky="new", padx=3, pady=(4, 0))
            risks = tk.Frame(table, bg=COLORS["surface"])
            risks.grid(row=line, column=1, sticky="new", padx=3, pady=(4, 0))
            for severity in issue.severities or (UNCHECKED,):
                wrapped(risks, severity).pack(fill="x")
            links = tk.Frame(table, bg=COLORS["surface"])
            links.grid(row=line, column=4, sticky="new", padx=3, pady=(4, 0))
            valid = advisory_urls(issue)
            for url in valid:
                LinkLabel(links, url).pack(fill="x")
            if not valid:
                wrapped(links, UNCHECKED).pack(fill="x")
            description = public_description("\n".join(issue.descriptions)) or UNCHECKED
            wrapped(table, f"설명  {description}").grid(row=line + 1, column=0, columnspan=5, sticky="ew", padx=3, pady=4)
            ttk.Separator(table).grid(row=line + 2, column=0, columnspan=5, sticky="ew")

    pair = tk.Frame(scroll.inner, bg=COLORS["bg"])
    pair.pack(fill="x")
    pair.grid_columnconfigure((0, 1), weight=1, uniform="impact")
    impact_box, compatibility_box = paired_sections(pair, ("실제 업무 영향", "설치 호환성"), 0)
    field_rows(impact_box, IMPACT)
    field_rows(compatibility_box, compatibility(row, result))
    query_box, sources_box = paired_sections(pair, ("보안정보 조회 현황", "공식 배포 및 정보 출처"), 1)
    field_rows(query_box, zip(("최근 정상 조회일시", "조회 방식", "조회 경과 일수", "조회 상태"),
                             lookup_status(result, fresh)))
    source_fields(sources_box, reference_rows(row, result))
    window.bind("<Escape>", lambda _event: window.destroy())
    return window
