"""보안패치 안내 탭의 사용 절차와 복사 가능한 프롬프트."""

import tkinter as tk
import webbrowser
from tkinter import ttk

from sysmgr.ui.theme import COLORS, FONT_BODY_BOLD
from sysmgr.ui.views.patch_detail import section, wrapped
from sysmgr.ui.widgets.scrollable_frame import ScrollableFrame

CHATGPT_URL = "https://chatgpt.com/"

STEPS = (
    (
        "취약점 분석 및 조치 대상 확인",
        "보안패치 공문을 받았거나 취약점이 발견되었을 때 활용합니다.",
        """첨부한 설치환경 및 보안패치 조회 결과를 분석해 줘.

1. 현재 설치 버전의 취약점 해당 여부
2. 취약점 내용, 위험도 및 발생 조건
3. 해당 기능의 사용 여부를 확인하는 방법
4. 실제 업무 프로그램에 미치는 영향
5. 보안패치 필요성 및 조치 긴급성
6. 권장 패치 버전

공식 보안 권고문을 근거로 분석하고, 확인되지 않은 사항은 미확인으로 표시해 줘.
보안패치 요청 공문의 조치 기준과 기한이 제공된 경우 이를 우선 반영해 줘.""",
    ),
    (
        "보안패치 적용 방법",
        "패치 대상과 권장 버전을 확인한 후 활용.",
        """첨부한 설치환경 및 보안패치 조회 결과를 바탕으로 안전한 보안패치 방법을 알려 줘.

1. 권장 패치 버전 및 호환성 확인
2. 공식 설치파일 다운로드 주소
3. 필요한 설치파일 및 의존성 파일
4. 패치 전 백업 및 복구 준비 방법
5. 단계별 패치 명령어
6. 인터넷 연결 환경과 인터넷 차단 서버의 설치 방법

기존 운영환경에 미치는 영향을 최소화하고, 확인되지 않은 사항은 명확하게 표시해 줘.
명령어는 실행 컴퓨터, 실행 위치, 가상환경 및 대상을 구분하여 한 단계씩 안내해 줘.
각 단계의 실행 결과를 확인한 후 다음 단계로 진행할 수 있도록 안내해 줘.""",
    ),
    (
        "패치 결과 확인 및 장애 복구",
        "보안패치 완료 후 또는 오류 발생 시 활용합니다.",
        """보안패치 적용 후 다음 사항을 확인하는 방법을 알려 줘.

1. 실제 설치 버전 확인
2. 라이브러리 의존성 충돌 확인
3. 업무 프로그램 및 서비스 정상 작동 확인
4. 오류 발생 시 원인 분석
5. 기존 환경으로 복구하는 방법
6. 보안패치 조치 결과 정리

운영자료가 손실되지 않도록 주의하고, 서비스 정상 작동 여부를 단계별로 확인할 수 있도록 안내해 줘.""",
    ),
)

PRECAUTIONS = (
    "개인정보, 비공개 업무자료, 내부 IP, 계정 및 비밀번호 등 보안 관련 정보를 입력하지 않습니다.",
    "화면 캡처 및 공문 첨부 전 외부 제공 제한 정보를 확인하고 필요한 경우 가림 처리합니다.",
    "AI 답변은 공식 보안 권고문 및 배포 자료와 비교하여 확인합니다.",
    "운영 서버는 반드시 백업 및 사전 검증 후 패치를 적용합니다.",
    "보안패치 요청 공문의 조치 기준과 기한을 준수합니다.",
)


class PatchGuide(ttk.Frame):
    def __init__(self, master) -> None:
        super().__init__(master, padding=8)
        self.scroll = ScrollableFrame(self, auto_hide_scrollbar=True)
        self.scroll.pack(fill="both", expand=True)
        intro = section(self.scroll.inner, "AI 활용 보안패치 안내")
        wrapped(intro, "보안패치 요청 공문 또는 보안패치 조회 결과를 활용하여 생성형 AI의 도움을 받아 "
                       "안전하게 보안패치를 진행할 수 있습니다.").pack(fill="x")
        wrapped(intro, "STEP 01 취약점 분석  →  STEP 02 보안패치 적용  →  STEP 03 결과 확인 및 복구",
                emphasis=True, color=COLORS["primary"]).pack(fill="x", pady=6)
        wrapped(intro, "1. 설치환경 및 보안패치 조회 결과를 확인합니다.\n"
                       "2. 상세정보를 복사하거나 필요한 화면을 캡처합니다.\n"
                       "3. 외부 제공이 제한된 정보가 포함되어 있는지 확인합니다.\n"
                       "4. ChatGPT에 정보를 첨부하고 아래 단계별 프롬프트를 활용합니다.").pack(fill="x")
        ttk.Button(intro, text="ChatGPT 바로가기", style="Secondary.TButton",
                   command=lambda: webbrowser.open(CHATGPT_URL)).pack(anchor="w", pady=6)

        self.copy_status = tk.StringVar()
        for number, (title, purpose, prompt) in enumerate(STEPS, start=1):
            body = section(self.scroll.inner, title)
            header = tk.Frame(body, bg=COLORS["surface"])
            header.pack(fill="x")
            tk.Label(header, text=f"STEP {number:02d}", font=FONT_BODY_BOLD, bg=COLORS["surface"],
                     fg=COLORS["primary"]).pack(side="left", padx=(0, 8))
            wrapped(header, purpose).pack(side="left", fill="x", expand=True)
            ttk.Button(header, text=f"STEP {number:02d} 프롬프트 복사", style="Secondary.TButton",
                       command=lambda number=number, prompt=prompt: self.copy_prompt(number, prompt)).pack(side="right")
            prompt_label = wrapped(body, prompt)
            prompt_label.configure(bg=COLORS["surface_alt"], highlightbackground=COLORS["border_light"],
                                   highlightthickness=1, padx=7, pady=5)
            prompt_label.pack(fill="x", pady=(4, 2))

        caution = section(self.scroll.inner, "생성형 AI 이용 및 보안패치 유의사항")
        wrapped(caution, "\n".join(f"• {item}" for item in PRECAUTIONS)).pack(fill="x")
        ttk.Label(self, textvariable=self.copy_status).pack(fill="x")

    def copy_prompt(self, number: int, prompt: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(prompt)
        self.copy_status.set(f"STEP {number:02d} 프롬프트를 복사했습니다.")
