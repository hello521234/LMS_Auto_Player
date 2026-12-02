"""Configuration and time-formatting utilities for the LMS auto-watcher."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from typing import Optional


@dataclass
class AppConfig:
    """Runtime settings for the LearningX sequential video watcher."""

    url: str = ""
    post_wait: int = 15
    poll_interval: float = 5.0
    stall_timeout: int = 180
    max_retries: int = 2
    profile_dir: str = "./browser_profile"
    browser: str = "auto"
    no_mute: bool = False
    keep_awake: bool = False
    inspect: bool = False
    dry_run: bool = False
    yes: bool = False


def parse_args(argv: Optional[list[str]] = None) -> AppConfig:
    """Parse command-line flags into an AppConfig instance."""
    parser = argparse.ArgumentParser(
        description="Canvas + LearningX 미시청 동영상 순차 자동 시청 프로그램 (1배속 정배속)"
    )
    parser.add_argument(
        "--url",
        default="",
        help="시작 시 바로 열 LMS 주소 (비워두면 안내 페이지에서 직접 이동)",
    )
    parser.add_argument(
        "--post-wait",
        type=int,
        default=15,
        help="영상 종료 후 출결 저장을 기다리는 시간(초) (기본값: 15)",
    )
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=5.0,
        help="재생 상태 확인 주기(초) (기본값: 5.0)",
    )
    parser.add_argument(
        "--stall-timeout",
        type=int,
        default=180,
        help="재생 시간이 멈춘 상태로 유지될 때 새로고침 복구까지 대기 시간(초) (기본값: 180)",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=2,
        help="시청 후 목록에서 여전히 미완료일 때 최대 재시도 횟수 (기본값: 2)",
    )
    parser.add_argument(
        "--profile-dir",
        default="./browser_profile",
        help="로그인 세션 유지용 브라우저 프로필 폴더 경로 (기본값: ./browser_profile)",
    )
    parser.add_argument(
        "--browser",
        choices=["auto", "chrome", "msedge", "chromium"],
        default="auto",
        help="사용할 브라우저 (기본값: auto - Chrome -> Edge -> Chromium 순)",
    )
    parser.add_argument(
        "--no-mute",
        action="store_true",
        help="브라우저 음소거를 끄고 소리를 재생합니다 (기본값: 음소거)",
    )
    parser.add_argument(
        "--keep-awake",
        action="store_true",
        help="실행 중 Windows PC 절전 모드 진입을 방지합니다",
    )
    parser.add_argument(
        "--inspect",
        action="store_true",
        help="현재 강의 목록 DOM 구조를 debug_dom.json으로 저장하고 종료합니다",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="실제 재생 없이 시청 대상과 건너뛸 항목만 미리 확인합니다",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="시청 대기열 확인 후 Enter 입력 없이 바로 재생을 시작합니다",
    )

    ns = parser.parse_args(argv)
    return AppConfig(
        url=ns.url,
        post_wait=max(0, ns.post_wait),
        poll_interval=max(1.0, ns.poll_interval),
        stall_timeout=max(15, ns.stall_timeout),
        max_retries=max(1, ns.max_retries),
        profile_dir=ns.profile_dir,
        browser=ns.browser,
        no_mute=ns.no_mute,
        keep_awake=ns.keep_awake,
        inspect=ns.inspect,
        dry_run=ns.dry_run,
        yes=ns.yes,
    )


def format_seconds(seconds: float) -> str:
    """Format a non-negative number of seconds as MM:SS or H:MM:SS."""
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def parse_duration_str(text: str) -> Optional[int]:
    """Parse 'MM:SS' or 'H:MM:SS' into total seconds; return None if invalid."""
    if not text:
        return None
    parts = text.strip().split(":")
    if len(parts) not in (2, 3):
        return None
    try:
        nums = [int(p) for p in parts]
    except ValueError:
        return None
    if any(n < 0 for n in nums):
        return None
    if len(nums) == 2:
        minutes, secs = nums
        if secs >= 60:
            return None
        return minutes * 60 + secs
    hours, minutes, secs = nums
    if minutes >= 60 or secs >= 60:
        return None
    return hours * 3600 + minutes * 60 + secs
