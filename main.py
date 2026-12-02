"""Main entry point for the Canvas + LearningX automated sequential video watcher."""

from __future__ import annotations

import contextlib
import ctypes
import sys
import time
from pathlib import Path
from typing import Iterator, Optional
from urllib.parse import parse_qs, urljoin, urlparse

from playwright.sync_api import BrowserContext, Page, Playwright, sync_playwright

from config import AppConfig, format_seconds, parse_args
from learningx import LectureItem, click_lecture_item, dump_dom_diagnostics, scan_module_items
from player import watch_video_to_completion

WELCOME_HTML = """<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="utf-8" />
  <title>LMS 자동 시청 준비</title>
  <style>
    body {
      font-family: "Malgun Gothic", "Apple SD Gothic Neo", sans-serif;
      max-width: 720px;
      margin: 60px auto;
      padding: 28px 32px;
      line-height: 1.7;
      color: #1f2937;
      background: #f9fafb;
    }
    .card {
      background: #ffffff;
      border: 1px solid #e5e7eb;
      border-radius: 12px;
      padding: 28px;
      box-shadow: 0 2px 10px rgba(0, 0, 0, 0.04);
    }
    h1 { margin-top: 0; font-size: 22px; color: #111827; }
    ol { padding-left: 20px; }
    li { margin-bottom: 10px; }
    code {
      background: #f3f4f6;
      padding: 2px 6px;
      border-radius: 4px;
      font-size: 13px;
    }
  </style>
</head>
<body>
  <div class="card">
    <h1>Canvas + LearningX 자동 시청 준비</h1>
    <ol>
      <li>주소창에 학교 LMS 주소를 입력해 <strong>직접 로그인</strong>하세요.</li>
      <li>시청할 과목으로 이동한 뒤 <strong>주차별 강의 목록(모듈/강의콘텐츠)</strong> 화면을 열어 주세요.</li>
      <li>목록이 화면에 보이면 터미널(검은 창)로 돌아와 <code>Enter</code>를 누르세요.</li>
    </ol>
    <p>프로그램이 자동으로 미시청 동영상만 골라 1배속 정배속으로 순서대로 시청합니다. (PDF 및 이미 완료된 영상은 건너뜁니다.)</p>
  </div>
</body>
</html>
"""


@contextlib.contextmanager
def windows_keep_awake(enabled: bool) -> Iterator[None]:
    """Prevent Windows from entering sleep mode while enabled."""
    if not enabled or sys.platform != "win32":
        yield
        return

    ES_CONTINUOUS = 0x80000000
    ES_SYSTEM_REQUIRED = 0x00000001
    ES_DISPLAY_REQUIRED = 0x00000002
    try:
        ctypes.windll.kernel32.SetThreadExecutionState(
            ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED
        )
        print("[절전 방지] Windows 절전 모드 진입 방지 활성화")
        yield
    finally:
        try:
            ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
        except Exception:
            pass


def launch_browser(playwright: Playwright, config: AppConfig) -> BrowserContext:
    """Launch a persistent non-headless browser context optimized for background video playback."""
    profile_path = Path(config.profile_dir).resolve()
    profile_path.mkdir(parents=True, exist_ok=True)

    args = [
        "--disable-background-timer-throttling",
        "--disable-backgrounding-occluded-windows",
        "--disable-renderer-backgrounding",
        "--autoplay-policy=no-user-gesture-required",
        "--disable-blink-features=AutomationControlled",
    ]
    if not config.no_mute:
        args.append("--mute-audio")

    channels: list[str | None]
    if config.browser == "auto":
        channels = ["chrome", "msedge", None]
    elif config.browser == "chromium":
        channels = [None]
    else:
        channels = [config.browser]

    last_error: Exception | None = None
    for ch in channels:
        kwargs: dict = {
            "user_data_dir": str(profile_path),
            "headless": False,
            "viewport": None,
            "args": args,
        }
        if ch is not None:
            kwargs["channel"] = ch
        try:
            label = ch or "chromium"
            print(f"[브라우저 실행] {label} (음소거: {'OFF' if config.no_mute else 'ON'})")
            return playwright.chromium.launch_persistent_context(**kwargs)
        except Exception as exc:
            last_error = exc
            continue

    raise RuntimeError(f"브라우저를 실행하지 못했습니다: {last_error}")


def _print_scan_summary(items: list[LectureItem]) -> tuple[list[LectureItem], list[LectureItem], list[LectureItem]]:
    """Print categorized items and return (unwatched, watched, non_video)."""
    unwatched = [i for i in items if i.status == "unwatched_video"]
    watched = [i for i in items if i.status == "watched_video"]
    non_video = [i for i in items if i.status == "non_video"]

    total_sec = sum(i.duration_seconds or 0 for i in unwatched)
    print("\n" + "=" * 68)
    print(
        f"스캔 결과: 총 {len(items)}개 | "
        f"시청 예정 {len(unwatched)}개 | "
        f"이미 완료 {len(watched)}개 | "
        f"PDF/비영상 제외 {len(non_video)}개"
    )
    if unwatched:
        print(f"예상 총 영상 재생 시간(대기 시간 제외): {format_seconds(total_sec)}")
    print("=" * 68)

    if unwatched:
        print("\n[시청 예정 목록]")
        for n, item in enumerate(unwatched, start=1):
            wk = f"[{item.week}] " if item.week else ""
            dur = item.duration_text or "시간 미상"
            print(f"  {n:2d}. {wk}{item.title} ({dur})")

    if watched:
        print("\n[이미 시청 완료 - 건너뜀]")
        for item in watched:
            wk = f"[{item.week}] " if item.week else ""
            print(f"  - {wk}{item.title} -> {item.reason}")

    if non_video:
        print("\n[PDF / 비영상 항목 - 건너뜀]")
        for item in non_video:
            wk = f"[{item.week}] " if item.week else ""
            print(f"  - {wk}{item.title} -> {item.reason}")

    print()
    return unwatched, watched, non_video


def is_http_url(url: str) -> bool:
    """Return True if url is a non-empty http(s) URL with a network location."""
    cleaned = (url or "").strip()
    if not cleaned:
        return False
    parsed = urlparse(cleaned)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def resolve_return_url(current_url: str, saved_list_url: str) -> Optional[str]:
    """
    Determine the safest http(s) module-list URL to return to.

    Prefers the saved list URL when valid; otherwise extracts Canvas's
    `return_url` query parameter from `current_url`.
    """
    if is_http_url(saved_list_url):
        return saved_list_url.strip()

    if is_http_url(current_url):
        query = parse_qs(urlparse(current_url).query)
        values = query.get("return_url")
        if values and values[0].strip():
            candidate = urljoin(current_url, values[0].strip())
            if is_http_url(candidate):
                return candidate

    return None


def _pick_active_list_page(context: BrowserContext, current: Page) -> Page:
    """Return the active LMS tab if the initial welcome tab is still on about:blank."""
    if current.is_closed() or not is_http_url(current.url):
        http_pages = [p for p in context.pages if not p.is_closed() and is_http_url(p.url)]
        if http_pages:
            return http_pages[-1]
    if not current.is_closed():
        return current
    return context.pages[-1]


def _return_to_list(list_page: Page, list_url: str) -> None:
    """Navigate back to the saved weekly module list and reload it."""
    if list_page.is_closed():
        raise RuntimeError("목록 페이지 창이 닫혔습니다.")

    target_url = resolve_return_url(list_page.url, list_url)
    if target_url is None:
        print("[목록 복귀 경고] 저장된 목록 URL이 유효하지 않아 뒤로가기를 시도합니다.")
        try:
            list_page.go_back(wait_until="domcontentloaded", timeout=20000)
        except Exception:
            pass
        time.sleep(1.5)
        return

    try:
        if list_page.url.rstrip("/") == target_url.rstrip("/"):
            list_page.reload(wait_until="domcontentloaded", timeout=20000)
        else:
            list_page.goto(target_url, wait_until="domcontentloaded", timeout=20000)
    except Exception:
        list_page.goto(target_url, wait_until="domcontentloaded", timeout=20000)
    time.sleep(1.5)


def run() -> int:
    """Run the interactive LMS auto-watching session."""
    config = parse_args()

    with windows_keep_awake(config.keep_awake):
        with sync_playwright() as p:
            context = launch_browser(p, config)
            list_page = context.pages[0] if context.pages else context.new_page()

            if config.url:
                print(f"[페이지 이동] {config.url}")
                list_page.goto(config.url, wait_until="domcontentloaded", timeout=30000)
            else:
                list_page.set_content(WELCOME_HTML, wait_until="domcontentloaded")

            print("\n브라우저에서 학교 LMS 로그인 후, 주차별 강의 목록 화면으로 이동해 주세요.")
            input("주차별 강의 목록이 보이면 여기에서 Enter를 누르세요...")

            list_page = _pick_active_list_page(context, list_page)
            frame, items = scan_module_items(list_page, timeout_ms=15000)
            if is_http_url(list_page.url):
                list_url = list_page.url
                print(f"[목록 URL 저장] {list_url}")
            else:
                list_url = ""
            if config.inspect:
                dump_path = dump_dom_diagnostics(list_page)
                print(f"\n[진단 완료] DOM 구조가 저장되었습니다: {dump_path}")
                if items:
                    _print_scan_summary(items)
                else:
                    print("감지된 강의 항목이 0개입니다. debug_dom.json 내용을 확인해 주세요.")
                input("\nEnter를 누르면 브라우저를 종료합니다...")
                context.close()
                return 0

            if frame is None or not items:
                dump_path = dump_dom_diagnostics(list_page)
                print("\n[오류] 현재 페이지에서 주차별 강의 목록을 찾지 못했습니다.")
                print(f"원인 파악을 위해 DOM 구조를 {dump_path}에 저장했습니다.")
                print("과목의 '모듈' 또는 '강의콘텐츠' 주차 목록 화면이 맞는지 확인해 주세요.")
                input("\nEnter를 누르면 브라우저를 종료합니다...")
                context.close()
                return 1

            unwatched, _, _ = _print_scan_summary(items)
            if config.dry_run:
                print("[미리보기(--dry-run) 모드] 실제 재생 없이 종료합니다.")
                input("\nEnter를 누르면 브라우저를 종료합니다...")
                context.close()
                return 0

            if not unwatched:
                print("시청할 미완료 동영상이 없습니다. 모든 영상이 이미 완료 상태입니다!")
                input("\nEnter를 누르면 브라우저를 종료합니다...")
                context.close()
                return 0

            if not config.yes:
                ans = input("위 미시청 영상들을 1배속으로 순서대로 자동 시청할까요? (Enter=시작, q=취소): ").strip().lower()
                if ans in ("q", "n", "no", "취소"):
                    print("사용자에 의해 취소되었습니다.")
                    context.close()
                    return 0

            attempts: dict[str, int] = {}
            completed_count = 0

            try:
                while True:
                    eligible = [
                        item for item in unwatched if attempts.get(item.key, 0) < config.max_retries
                    ]
                    if not eligible:
                        break

                    target = eligible[0]
                    attempts[target.key] = attempts.get(target.key, 0) + 1
                    attempt_no = attempts[target.key]

                    wk = f"[{target.week}] " if target.week else ""
                    dur_label = target.duration_text or "시간 미상"
                    print(
                        f"\n>>> 시청 시작 (시도 {attempt_no}/{config.max_retries}): "
                        f"{wk}{target.title} ({dur_label})"
                    )

                    video_page = click_lecture_item(list_page, frame, target)
                    result = watch_video_to_completion(
                        video_page=video_page,
                        title=target.title,
                        expected_duration=target.duration_seconds,
                        config=config,
                    )
                    print(f"\n[재생 결과] {result.reason}")

                    if video_page != list_page and not video_page.is_closed():
                        if not is_http_url(list_url):
                            fallback = resolve_return_url(video_page.url, list_url)
                            if fallback:
                                list_url = fallback
                        try:
                            video_page.close()
                        except Exception:
                            pass

                    print("[목록 복귀] 완료 상태를 다시 확인합니다...")
                    _return_to_list(list_page, list_url)

                    frame, items = scan_module_items(list_page, timeout_ms=20000)
                    if frame is None or not items:
                        print("[경고] 목록을 다시 불러오지 못해 한 번 더 새로고침합니다.")
                        _return_to_list(list_page, list_url)
                        frame, items = scan_module_items(list_page, timeout_ms=20000)
                        if frame is None or not items:
                            dump_path = dump_dom_diagnostics(list_page)
                            print(f"[오류] 목록 복귀 실패. 진단 파일 저장: {dump_path}")
                            break

                    if is_http_url(list_page.url) and list_page.url != list_url:
                        list_url = list_page.url

                    refreshed_match = next((i for i in items if i.key == target.key), None)
                    if refreshed_match is None or refreshed_match.status == "watched_video":
                        completed_count += 1
                        print(f"[확인 완료] '{target.title}' 시청 완료 반영됨! (누적 {completed_count}개 완료)")
                    else:
                        print(
                            f"[미반영 경고] '{target.title}'이(가) 아직 미완료 상태입니다 "
                            f"({attempt_no}/{config.max_retries}회 시도)."
                        )

                    unwatched = [i for i in items if i.status == "unwatched_video"]
                    remaining_eligible = [
                        i for i in unwatched if attempts.get(i.key, 0) < config.max_retries
                    ]
                    print(f"[진행 현황] 남은 시청 대상: {len(remaining_eligible)}개")

            except KeyboardInterrupt:
                print("\n\n[중단] 사용자가 Ctrl+C로 실행을 중단했습니다.")

            print("\n" + "=" * 68)
            print(f"작업 종료 요약: 이번 실행에서 완료 확인된 영상 {completed_count}개")
            stuck = [i for i in unwatched if attempts.get(i.key, 0) >= config.max_retries]
            if stuck:
                print(f"최대 재시도({config.max_retries}회) 후에도 미완료로 남은 항목 {len(stuck)}개:")
                for item in stuck:
                    print(f"  - [{item.week}] {item.title}")
            else:
                print("남은 미시청 동영상이 없습니다!")
            print("=" * 68)

            input("\n브라우저에서 출석/완료 표시를 확인한 뒤 Enter를 누르면 종료됩니다...")
            context.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
