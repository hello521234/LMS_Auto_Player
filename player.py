"""Xinics / Commons / HTML5 video playback controller for 1x sequential watching."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Optional

from playwright.sync_api import Dialog, Frame, Page

from config import AppConfig, format_seconds, parse_duration_str

PLAY_BUTTON_SELECTORS = [
    ".vc-front-screen-play-btn",
    ".vc-play-btn",
    ".vjs-big-play-button",
    ".vc-pctrl-play-pause-btn",
    'button[aria-label*="Play" i]',
    'button[title*="재생"]',
]

DIRECT_CONFIRM_BUTTON_SELECTORS = [
    ".confirm-ok-btn",
    ".confirm-yes-btn",
    ".vc-confirm-ok-btn",
    "#confirm-dialog .confirm-ok-btn",
]

MODAL_CONTAINER_SELECTORS = [
    ".vc-confirm-dialog",
    ".confirm-dialog",
    ".confirm-msg-box",
    ".modal-footer",
    ".ui-dialog-buttonset",
    '[role="dialog"]',
    '[role="alertdialog"]',
]

MODAL_PROMPT_KEYWORDS = (
    "진도체크",
    "이어서 보시겠습니까",
    "이전에 시청했던",
    "이어보기",
    "중단됩니다",
    "시청하시겠습니까",
)

MODAL_CONFIRM_LABELS = ("확인", "예", "이어보기", "계속", "OK", "Yes")
MODAL_CANCEL_LABELS = ("취소", "아니오", "Cancel", "No")

_ATTACHED_PAGES: set[int] = set()


@dataclass
class PlaybackResult:
    """Outcome of watching a single video."""

    completed: bool
    reason: str
    watched_seconds: float
    duration_seconds: float


def is_intro_clip(video_duration: float, expected_duration: Optional[int]) -> bool:
    """Return True when the active clip is a short pre-lecture intro/bumper video."""
    if video_duration <= 0 or expected_duration is None or expected_duration < 30:
        return False
    return video_duration <= 60 and video_duration < expected_duration * 0.5


def attach_dialog_handler(page: Page) -> None:
    """Attach a one-time native alert/confirm handler to accept resume prompts."""
    page_id = id(page)
    if page_id in _ATTACHED_PAGES:
        return
    _ATTACHED_PAGES.add(page_id)

    def _on_dialog(dialog: Dialog) -> None:
        msg = dialog.message.strip()
        print(f"\n[알림창 자동 처리] ({dialog.type}) {msg}")
        try:
            dialog.accept()
        except Exception:
            pass

    page.on("dialog", _on_dialog)


def _get_element_label(locator) -> str:
    """Return trimmed text or input value for a Playwright locator."""
    try:
        text = (locator.inner_text(timeout=1000) or "").strip()
        if text:
            return text
        val = locator.get_attribute("value", timeout=1000)
        return (val or "").strip()
    except Exception:
        return ""


def _click_confirm_via_context_scan(frame: Frame) -> Optional[str]:
    """
    Locate a visible confirmation dialog containing known prompt keywords
    and click its exact confirm button (even when rendered as plain <div>/<span>).
    """
    try:
        found_label = frame.evaluate(
            """({ keywords, confirmLabels, cancelLabels }) => {
                document.querySelectorAll('[data-autolms-modal-confirm]').forEach((el) => {
                    el.removeAttribute('data-autolms-modal-confirm');
                });

                const isVisible = (el) => {
                    if (!el || !el.isConnected) return false;
                    const style = window.getComputedStyle(el);
                    if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') {
                        return false;
                    }
                    const rect = el.getBoundingClientRect();
                    return rect.width > 0 && rect.height > 0;
                };

                const containers = [];
                const allEls = Array.from(document.querySelectorAll('div, section, dialog, aside, form'));
                for (const el of allEls) {
                    const tag = el.tagName.toLowerCase();
                    if (tag === 'html' || tag === 'body') continue;
                    if (!isVisible(el)) continue;
                    const rect = el.getBoundingClientRect();
                    if (rect.width < 80 || rect.height < 40) continue;
                    const txt = (el.innerText || '').trim();
                    if (!txt || txt.length > 350) continue;
                    if (keywords.some((kw) => txt.includes(kw))) {
                        containers.push({
                            el,
                            area: rect.width * rect.height,
                            len: txt.length,
                        });
                    }
                }

                containers.sort((a, b) => (a.area - b.area) || (a.len - b.len));

                const getLabel = (node) => {
                    const t = (node.innerText || '').trim();
                    if (t) return t;
                    if (node.tagName && node.tagName.toLowerCase() === 'input') {
                        return (node.value || '').trim();
                    }
                    return '';
                };

                for (const item of containers) {
                    const candidates = Array.from(
                        item.el.querySelectorAll('button, a, div, span, input[type="button"], [role="button"]')
                    ).filter((node) => {
                        if (!isVisible(node)) return false;
                        const label = getLabel(node);
                        if (!label || cancelLabels.includes(label)) return false;
                        return confirmLabels.includes(label);
                    });

                    if (candidates.length === 0) continue;
                    // Prefer leaf elements so we don't click an outer button wrapper
                    const leaf = candidates.find(
                        (c) => !candidates.some((other) => other !== c && c.contains(other))
                    ) || candidates[0];

                    leaf.setAttribute('data-autolms-modal-confirm', '1');
                    return getLabel(leaf);
                }
                return null;
            }""",
            {
                "keywords": list(MODAL_PROMPT_KEYWORDS),
                "confirmLabels": list(MODAL_CONFIRM_LABELS),
                "cancelLabels": list(MODAL_CANCEL_LABELS),
            },
        )
        if not found_label:
            return None
        target = frame.locator('[data-autolms-modal-confirm="1"]').first
        if target.count() > 0 and target.is_visible():
            target.click(timeout=3000)
            return str(found_label)
    except Exception:
        return None
    return None


def handle_in_page_modals(page: Page) -> Optional[str]:
    """Check all frames for Xinics/HTML resume or progress-check modals and click confirm."""
    for frame in page.frames:
        if frame.is_detached():
            continue

        # Strategy 1a: Explicit confirm button classes
        for selector in DIRECT_CONFIRM_BUTTON_SELECTORS:
            try:
                loc = frame.locator(selector)
                count = loc.count()
                for i in range(count):
                    btn = loc.nth(i)
                    if not btn.is_visible():
                        continue
                    label = _get_element_label(btn)
                    if label in MODAL_CANCEL_LABELS:
                        continue
                    if not label or label in MODAL_CONFIRM_LABELS:
                        btn.click(timeout=3000)
                        return label or selector
            except Exception:
                continue

        # Strategy 1b: Known modal containers (including clickable div/span/a buttons)
        for container_sel in MODAL_CONTAINER_SELECTORS:
            try:
                loc = frame.locator(
                    f'{container_sel} button, {container_sel} a, {container_sel} div, '
                    f'{container_sel} span, {container_sel} input[type="button"], '
                    f'{container_sel} [role="button"]'
                )
                count = loc.count()
                for i in range(count):
                    btn = loc.nth(i)
                    if not btn.is_visible():
                        continue
                    label = _get_element_label(btn)
                    if label in MODAL_CONFIRM_LABELS and label not in MODAL_CANCEL_LABELS:
                        btn.click(timeout=3000)
                        return label
            except Exception:
                continue

        # Strategy 2: Context-aware overlay scan by prompt keywords
        clicked_label = _click_confirm_via_context_scan(frame)
        if clicked_label:
            return clicked_label

    return None


def drain_in_page_modals(page: Page, max_clicks: int = 3, delay_sec: float = 0.8) -> list[str]:
    """Dismiss chained confirmation modals (e.g., progress-check '확인' -> resume '예')."""
    clicked: list[str] = []
    for _ in range(max_clicks):
        label = handle_in_page_modals(page)
        if not label:
            break
        clicked.append(label)
        print(f"\n[모달 자동 처리] '{label}' 클릭")
        time.sleep(delay_sec)
    return clicked


def _frame_has_player(frame: Frame) -> bool:
    """Return True if the frame contains a <video> element or known play button."""
    try:
        return bool(
            frame.evaluate(
                """(selectors) => {
                    if (document.querySelector('video')) return true;
                    return selectors.some((sel) => document.querySelector(sel) !== null);
                }""",
                PLAY_BUTTON_SELECTORS,
            )
        )
    except Exception:
        return False


def find_video_frame(page: Page, timeout_ms: int = 30000) -> Optional[Frame]:
    """Poll all frames on the page until a video player frame is located."""
    deadline = time.monotonic() + (timeout_ms / 1000.0)
    while True:
        for frame in page.frames:
            if frame.is_detached():
                continue
            if _frame_has_player(frame):
                return frame
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.5)


def click_play_button(frame: Frame) -> bool:
    """
    Click a visible UI play button so LearningX/Commons starts attendance tracking.

    Falls back to HTML5 video.play() only if no clickable UI button is visible.
    Never modifies playbackRate or currentTime.
    """
    for selector in PLAY_BUTTON_SELECTORS:
        try:
            btn = frame.locator(selector).first
            if btn.count() > 0 and btn.is_visible():
                # Avoid toggling pause if play-pause button already says pause
                if selector == ".vc-pctrl-play-pause-btn":
                    cls = btn.get_attribute("class") or ""
                    title_attr = btn.get_attribute("title") or ""
                    aria_attr = btn.get_attribute("aria-label") or ""
                    combined = f"{cls} {title_attr} {aria_attr}".lower()
                    if "pause" in combined and "play" not in title_attr.lower() and "재생" not in title_attr:
                        continue
                btn.click(timeout=5000)
                return True
        except Exception:
            continue

    try:
        return bool(
            frame.evaluate(
                """() => {
                    const videos = Array.from(document.querySelectorAll('video'));
                    if (videos.length === 0) return false;
                    const target = videos.find((v) => Number.isFinite(v.duration) && v.duration > 0) || videos[0];
                    if (target.paused) {
                        const p = target.play();
                        if (p && typeof p.catch === 'function') p.catch(() => {});
                    }
                    return true;
                }"""
            )
        )
    except Exception:
        return False


def get_playback_state(frame: Frame) -> dict[str, Any]:
    """Read HTML5 <video> metrics and Xinics UI clock strings from the player frame."""
    try:
        return frame.evaluate(
            """() => {
                const videos = Array.from(document.querySelectorAll('video'));
                let chosen = null;
                for (const v of videos) {
                    const dur = Number.isFinite(v.duration) ? v.duration : 0;
                    if (!chosen) {
                        chosen = v;
                    } else {
                        const chosenDur = Number.isFinite(chosen.duration) ? chosen.duration : 0;
                        if (dur > chosenDur) chosen = v;
                    }
                }
                const currEl = document.querySelector('.vc-pctrl-curr-time');
                const totalEl = document.querySelector('.vc-pctrl-total-time');
                return {
                    has_video: chosen !== null,
                    current_time: chosen ? Number(chosen.currentTime || 0) : 0,
                    duration: chosen && Number.isFinite(chosen.duration) ? Number(chosen.duration) : 0,
                    paused: chosen ? Boolean(chosen.paused) : true,
                    ended: chosen ? Boolean(chosen.ended) : false,
                    ready_state: chosen ? Number(chosen.readyState || 0) : 0,
                    playback_rate: chosen ? Number(chosen.playbackRate || 1) : 1,
                    ui_curr_text: currEl ? (currEl.innerText || '').trim() : '',
                    ui_total_text: totalEl ? (totalEl.innerText || '').trim() : '',
                };
            }"""
        )
    except Exception:
        return {
            "has_video": False,
            "current_time": 0.0,
            "duration": 0.0,
            "paused": True,
            "ended": False,
            "ready_state": 0,
            "playback_rate": 1.0,
            "ui_curr_text": "",
            "ui_total_text": "",
        }


def _wait_post_end(seconds: int) -> None:
    """Wait after video completion so LMS attendance heartbeats finish saving."""
    if seconds <= 0:
        return
    print(f"\n[출결 저장 대기] {seconds}초 대기 중...")
    for remaining in range(seconds, 0, -1):
        print(f"\r  남은 대기 시간: {remaining:2d}초 ", end="", flush=True)
        time.sleep(1)
    print("\r  출결 저장 대기 완료!        ")


def watch_video_to_completion(
    video_page: Page,
    title: str,
    expected_duration: Optional[int],
    config: AppConfig,
) -> PlaybackResult:
    """Play a single video at 1x speed until completion and wait for attendance sync."""
    attach_dialog_handler(video_page)

    video_frame = find_video_frame(video_page, timeout_ms=30000)
    if video_frame is None:
        return PlaybackResult(
            completed=False,
            reason="플레이어 프레임을 찾지 못했습니다.",
            watched_seconds=0.0,
            duration_seconds=float(expected_duration or 0),
        )

    drain_in_page_modals(video_page)

    clicked = click_play_button(video_frame)
    if clicked:
        time.sleep(1.0)
        # Xinics frequently opens progress-check / resume dialogs right after clicking play
        drain_in_page_modals(video_page)

    last_current_time = -1.0
    last_progress_ts = time.monotonic()
    ui_end_hits = 0
    near_end_hits = 0
    reloaded_once = False
    last_observed_time = 0.0
    last_observed_dur = float(expected_duration or 0)
    prev_actual_dur = 0.0
    short_ended_since: Optional[float] = None

    while True:
        if video_page.is_closed():
            return PlaybackResult(
                completed=False,
                reason="재생 중 영상 창이 닫혔습니다.",
                watched_seconds=last_observed_time,
                duration_seconds=last_observed_dur,
            )

        if video_frame.is_detached():
            re_found = find_video_frame(video_page, timeout_ms=10000)
            if re_found is None:
                return PlaybackResult(
                    completed=False,
                    reason="플레이어 프레임이 분리되었습니다.",
                    watched_seconds=last_observed_time,
                    duration_seconds=last_observed_dur,
                )
            video_frame = re_found

        # Check modals on every poll so dialogs appearing after the 4s intro are handled right away
        modal_msg = handle_in_page_modals(video_page)
        if modal_msg:
            print(f"\n[모달 자동 처리] '{modal_msg}' 클릭")
            time.sleep(0.8)
            drain_in_page_modals(video_page)
            click_play_button(video_frame)
            last_progress_ts = time.monotonic()
            time.sleep(0.5)
            continue

        state = get_playback_state(video_frame)
        curr = float(state.get("current_time") or 0.0)
        raw_video_dur = float(state.get("duration") or 0.0)
        paused = bool(state.get("paused", True))
        ended = bool(state.get("ended", False))
        ui_curr_sec = parse_duration_str(str(state.get("ui_curr_text") or ""))
        ui_total_sec = parse_duration_str(str(state.get("ui_total_text") or ""))

        if curr <= 0 and ui_curr_sec is not None:
            curr = float(ui_curr_sec)

        actual_dur = raw_video_dur if raw_video_dur > 0 else float(ui_total_sec or 0)
        in_intro = is_intro_clip(actual_dur, expected_duration)
        now = time.monotonic()

        if prev_actual_dur > 0 and actual_dur > 0 and abs(actual_dur - prev_actual_dur) > 10:
            print(
                f"\n[본 강의 전환] {format_seconds(prev_actual_dur)} -> {format_seconds(actual_dur)}"
            )
            last_current_time = -1.0
            last_progress_ts = now
            near_end_hits = 0
            ui_end_hits = 0
            short_ended_since = None

        if actual_dur > 0:
            prev_actual_dur = actual_dur

        display_dur = actual_dur if actual_dur > 0 else float(expected_duration or 0)
        last_observed_time = max(last_observed_time, curr)
        last_observed_dur = max(last_observed_dur, display_dur)

        if in_intro:
            print(
                f"\r[안내 영상] {title[:32]} | {format_seconds(curr)} / {format_seconds(actual_dur)} (본 강의 대기 중...)   ",
                end="",
                flush=True,
            )
            near_end_hits = 0
            ui_end_hits = 0
            short_ended_since = None
        else:
            pct = (curr / display_dur * 100.0) if display_dur > 0 else 0.0
            pct = min(100.0, max(0.0, pct))
            dur_label = format_seconds(display_dur) if display_dur > 0 else "??:??"
            print(
                f"\r[재생중] {title[:36]} | {format_seconds(curr)} / {dur_label} ({pct:5.1f}%)   ",
                end="",
                flush=True,
            )

            # Only check completion once real video metadata is loaded (actual_dur > 0)
            if actual_dur > 0:
                if expected_duration is None and 0 < actual_dur <= 20 and ended:
                    if short_ended_since is None:
                        short_ended_since = now
                    elif now - short_ended_since >= 8.0:
                        _wait_post_end(config.post_wait)
                        return PlaybackResult(True, "정상 재생 완료(단편 영상 종료)", curr, actual_dur)
                else:
                    short_ended_since = None

                    if ended:
                        _wait_post_end(config.post_wait)
                        return PlaybackResult(True, "정상 재생 완료(ended)", curr, actual_dur)

                    if actual_dur > 10 and curr >= actual_dur - 1.5:
                        near_end_hits += 1
                        if near_end_hits >= 2 or paused:
                            _wait_post_end(config.post_wait)
                            return PlaybackResult(True, "정상 재생 완료(끝 지점 도달)", curr, actual_dur)
                    else:
                        near_end_hits = 0

                    if (
                        ui_total_sec
                        and ui_total_sec > 10
                        and not is_intro_clip(float(ui_total_sec), expected_duration)
                        and ui_curr_sec is not None
                        and ui_curr_sec >= ui_total_sec
                    ):
                        ui_end_hits += 1
                        if ui_end_hits >= 2:
                            _wait_post_end(config.post_wait)
                            return PlaybackResult(
                                True,
                                "정상 재생 완료(UI 시간 일치)",
                                float(ui_curr_sec),
                                float(ui_total_sec),
                            )
                    else:
                        ui_end_hits = 0

        # Track forward movement
        if curr > last_current_time + 0.3:
            last_current_time = curr
            last_progress_ts = now
        else:
            if paused and (now - last_progress_ts) >= min(15.0, config.poll_interval * 2):
                click_play_button(video_frame)

            if (now - last_progress_ts) >= config.stall_timeout:
                if not reloaded_once:
                    reloaded_once = True
                    print(f"\n[멈춤 복구] {config.stall_timeout}초 동안 진행이 없어 페이지를 새로고침합니다.")
                    try:
                        video_page.reload(wait_until="domcontentloaded", timeout=20000)
                        new_frame = find_video_frame(video_page, timeout_ms=20000)
                        if new_frame is not None:
                            video_frame = new_frame
                        drain_in_page_modals(video_page)
                        click_play_button(video_frame)
                        time.sleep(1.0)
                        drain_in_page_modals(video_page)
                        last_progress_ts = time.monotonic()
                        continue
                    except Exception as exc:
                        return PlaybackResult(
                            completed=False,
                            reason=f"새로고침 복구 실패: {exc}",
                            watched_seconds=last_observed_time,
                            duration_seconds=last_observed_dur,
                        )
                return PlaybackResult(
                    completed=False,
                    reason=f"재생 멈춤({config.stall_timeout}초 초과)",
                    watched_seconds=last_observed_time,
                    duration_seconds=last_observed_dur,
                )

        sleep_sec = 1.0 if (in_intro or paused or curr < 10) else config.poll_interval
        time.sleep(sleep_sec)
