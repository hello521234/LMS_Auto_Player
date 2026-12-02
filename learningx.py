"""Canvas + LearningX module scanner and lecture item classifier."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from playwright.sync_api import Frame, Page

from config import parse_duration_str

NON_VIDEO_ICON_KEYWORDS = (
    "pdf",
    "file",
    "document",
    "doc",
    "ppt",
    "assignment",
    "quiz",
    "discussion",
    "board",
    "wiki",
    "page",
    "external_url",
    "link",
    "zoom",
    "webex",
    "survey",
    "exam",
)

VIDEO_ICON_KEYWORDS = (
    "mp4",
    "movie",
    "video",
    "everlec",
    "screenlecture",
    "commons",
    "media",
    "play",
    "vod",
    "lecture_video",
    "cms",
)

DOCUMENT_EXTENSIONS = (
    ".pdf",
    ".ppt",
    ".pptx",
    ".doc",
    ".docx",
    ".hwp",
    ".zip",
    ".xlsx",
)

MODULE_ITEM_SELECTORS = [
    ".xnmb-module_item-outer-wrapper",
    ".xnmb-module_item-wrapper",
    ".xnct-content-item",
    ".xnl-module-item",
    ".context_module_item",
]

_SCHEDULE_TIME_RE = re.compile(
    r"(?:\d{4}[-./]\d{1,2}[-./]\d{1,2}\s+)?(?:오전|오후|AM|PM)\s*\d{1,2}:\d{2}",
    re.IGNORECASE,
)
_PIPE_DURATION_RE = re.compile(r"\|\s*(\d{1,3}:\d{2}(?::\d{2})?)")
_STANDALONE_DURATION_RE = re.compile(r"\b(\d{1,3}:\d{2}(?::\d{2})?)\b")


@dataclass
class LectureItem:
    """A single row discovered in the LearningX weekly module list."""

    index: int
    week: str
    title: str
    duration_text: Optional[str]
    duration_seconds: Optional[int]
    icon_hint: str
    attendance_text: str
    completion_text: str
    raw_text: str
    status: str  # "unwatched_video" | "watched_video" | "non_video"
    reason: str

    @property
    def key(self) -> str:
        """Stable identifier used to track retries across page reloads."""
        return f"{self.week}::{self.title}::{self.duration_text or ''}"


def extract_video_duration(text: str) -> Optional[str]:
    """Extract video duration ('MM:SS' or 'H:MM:SS') while ignoring schedule clock times."""
    if not text:
        return None
    cleaned = _SCHEDULE_TIME_RE.sub(" ", text)

    for pattern in (_PIPE_DURATION_RE, _STANDALONE_DURATION_RE):
        for match in pattern.finditer(cleaned):
            candidate = match.group(1)
            if parse_duration_str(candidate) is not None:
                return candidate
    return None


def _contains_token_keyword(hint_lower: str, keywords: tuple[str, ...]) -> Optional[str]:
    """Return the matching keyword if found as an icon token or substring."""
    tokens = [t for t in re.split(r"[^a-z0-9_]+", hint_lower) if t]
    for kw in keywords:
        if kw in tokens or kw in hint_lower:
            return kw
    return None


def classify_item(
    title: str,
    raw_text: str,
    icon_hint: str,
    attendance_text: str,
    completion_text: str,
    explicit_duration: Optional[str] = None,
) -> tuple[str, str, Optional[str]]:
    """
    Classify a LearningX module row into ('unwatched_video' | 'watched_video' | 'non_video').

    Important: LearningX displays '동영상 강의' even on PDF rows as the session label,
    so never treat '동영상 강의' alone as proof that an item is a video.
    """
    title_norm = (title or "").strip()
    title_lower = title_norm.lower()
    hint_lower = (icon_hint or "").lower()

    duration = None
    if explicit_duration:
        duration = extract_video_duration(explicit_duration)
    if duration is None:
        duration = extract_video_duration(raw_text)

    # 1. Non-video check FIRST so uncompleted PDFs/documents are always excluded.
    non_video_kw = _contains_token_keyword(hint_lower, NON_VIDEO_ICON_KEYWORDS)
    if non_video_kw is not None:
        return "non_video", f"비영상 아이콘({non_video_kw})", duration

    for ext in DOCUMENT_EXTENSIONS:
        if title_lower.endswith(ext):
            return "non_video", f"문서 파일명({ext})", duration

    # 2. Require positive video evidence: video icon hint OR valid playback duration.
    video_kw = _contains_token_keyword(hint_lower, VIDEO_ICON_KEYWORDS)
    if video_kw is None and duration is None:
        return "non_video", "영상 아이콘/재생시간 없음", None

    # 3. Completion check on dedicated badge text first; fall back to raw_text without title.
    att_norm = (attendance_text or "").strip()
    comp_norm = (completion_text or "").strip()
    status_pool = f"{comp_norm} {att_norm}".strip()
    if not status_pool:
        status_pool = raw_text.replace(title_norm, " ") if title_norm else raw_text

    if "완료" in status_pool or "출석" in status_pool or "100%" in status_pool:
        label = comp_norm or att_norm or "완료/출석"
        return "watched_video", f"시청 완료({label})", duration

    return "unwatched_video", "미시청 동영상", duration


def _score_frame_for_module_list(frame: Frame) -> tuple[int, str]:
    """Return a match score for whether a frame holds the LearningX module list."""
    try:
        result = frame.evaluate(
            """(selectors) => {
                for (const sel of selectors) {
                    const count = document.querySelectorAll(sel).length;
                    if (count > 0) {
                        return { score: 100 + count, reason: sel + ':' + count };
                    }
                }
                const text = document.body ? (document.body.innerText || '') : '';
                const hasWeek = /\\d+주차/.test(text);
                const hasSchedule = text.includes('시작') && (text.includes('종료') || text.includes('마감'));
                if (hasWeek && hasSchedule) {
                    return { score: 50, reason: 'heuristic_week_schedule' };
                }
                return { score: 0, reason: '' };
            }""",
            MODULE_ITEM_SELECTORS,
        )
        return int(result.get("score", 0)), str(result.get("reason", ""))
    except Exception:
        return 0, ""


def find_module_list_frame(page: Page, timeout_ms: int = 15000) -> Optional[Frame]:
    """Poll all frames on the page and return the frame containing the module list."""
    deadline = time.monotonic() + (timeout_ms / 1000.0)
    while True:
        best_frame: Optional[Frame] = None
        best_score = 0
        for frame in page.frames:
            if frame.is_detached():
                continue
            score, _ = _score_frame_for_module_list(frame)
            if score > best_score:
                best_score = score
                best_frame = frame
        if best_frame is not None:
            return best_frame
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.5)


def expand_collapsed_weeks(frame: Frame) -> int:
    """Expand any collapsed week sections without clicking individual lecture items."""
    try:
        clicked = frame.evaluate(
            """() => {
                let count = 0;
                // 1. Try explicit 'Expand All' button if visible
                const allButtons = Array.from(document.querySelectorAll('button, a, [role="button"]'));
                for (const btn of allButtons) {
                    const txt = (btn.innerText || '').trim();
                    if (txt === '모두 펼치기' || txt === '전체 펼치기') {
                        const style = window.getComputedStyle(btn);
                        if (style.display !== 'none' && style.visibility !== 'hidden') {
                            btn.click();
                            return 1;
                        }
                    }
                }
                // 2. Click collapsed week headers (never module item rows)
                const collapsedHeaders = document.querySelectorAll(
                    '.xnmb-module-header.collapsed, ' +
                    '.xnmb-module-outer-wrapper.collapsed .xnmb-module-header, ' +
                    '.xnmb-module-header [aria-expanded="false"], ' +
                    '.context_module .ig-header [aria-expanded="false"]'
                );
                for (const el of collapsedHeaders) {
                    if (el.closest('.xnmb-module_item-outer-wrapper, .xnmb-module_item-wrapper, .context_module_item')) {
                        continue;
                    }
                    el.click();
                    count += 1;
                }
                return count;
            }"""
        )
        if clicked > 0:
            time.sleep(0.6)
        return int(clicked)
    except Exception:
        return 0


_DOM_EXTRACT_JS = """(selectors) => {
    // Clear old tags first
    document.querySelectorAll('[data-autolms-idx]').forEach((el) => {
        el.removeAttribute('data-autolms-idx');
    });

    let rows = [];
    for (const sel of selectors) {
        const found = Array.from(document.querySelectorAll(sel));
        if (found.length > 0) {
            rows = found;
            break;
        }
    }

    // Heuristic fallback if standard selectors matched nothing
    if (rows.length === 0) {
        const candidates = Array.from(document.querySelectorAll('li, tr, div'));
        const matched = [];
        for (const el of candidates) {
            const txt = (el.innerText || '').trim();
            if (!txt || txt.length > 500) continue;
            if (!txt.includes('시작')) continue;
            if (!txt.includes('종료') && !txt.includes('마감')) continue;
            // Must not contain another candidate child row
            const hasChildRow = Array.from(el.querySelectorAll('li, div')).some((child) => {
                if (child === el) return false;
                const ct = (child.innerText || '').trim();
                return ct.includes('시작') && (ct.includes('종료') || ct.includes('마감')) && ct.length > 20;
            });
            if (!hasChildRow) {
                matched.push(el);
            }
        }
        rows = matched;
    }

    const getNearestWeek = (el) => {
        const moduleWrap = el.closest(
            '.xnmb-module-outer-wrapper, .xnmb-module-wrapper, .xnl-module, .context_module, section, [data-module-id]'
        );
        if (moduleWrap) {
            const header = moduleWrap.querySelector(
                '.xnmb-module-title, .xnmb-module-header-title, .xnmb-module-header, .ig-header-title, h2, h3, .name'
            );
            if (header) {
                const ht = (header.innerText || '').trim();
                const m = ht.match(/(\\d+\\s*주차|Week\\s*\\d+|[^\\n]+)/i);
                if (m) return m[1].trim();
            }
        }
        const rowMatch = (el.innerText || '').match(/(\\d+\\s*주차)/);
        return rowMatch ? rowMatch[1].replace(/\\s+/g, '') : '';
    };

    const getIconHints = (el) => {
        const parts = [];
        const iconNodes = el.querySelectorAll(
            'i, svg, img, span[class*="icon"], div[class*="icon"], [class*="xnmb-module_item-icon"], [class*="type-icon"]'
        );
        for (const node of iconNodes) {
            const cls = typeof node.className === 'string' ? node.className : (node.getAttribute('class') || '');
            if (cls) parts.push(cls);
            for (const attr of ['src', 'alt', 'title', 'aria-label', 'data-type', 'data-icon', 'data-file-type']) {
                const val = node.getAttribute(attr);
                if (val) parts.push(val);
            }
        }
        // Also inspect row data attributes / classes
        if (typeof el.className === 'string' && el.className) parts.push(el.className);
        for (const attr of ['data-type', 'data-content-type', 'data-item-type']) {
            const val = el.getAttribute(attr);
            if (val) parts.push(val);
        }
        return parts.join(' ');
    };

    const pickText = (el, selectorList) => {
        for (const s of selectorList) {
            const node = el.querySelector(s);
            if (node) {
                const t = (node.innerText || node.textContent || '').trim();
                if (t) return t;
            }
        }
        return '';
    };

    return rows.map((el, idx) => {
        el.setAttribute('data-autolms-idx', String(idx));

        let title = pickText(el, [
            '.xnmb-module_item-left-title',
            '.xnmb-module_item-title',
            '.xnct-content-title',
            '.ig-title',
            'a.title',
            'a',
        ]);
        if (!title) {
            const firstLine = (el.innerText || '').split('\\n').map((s) => s.trim()).filter(Boolean)[0] || '';
            title = firstLine;
        }

        const attendanceText = pickText(el, [
            '.xnmb-module_item-attendance-status',
            '[class*="attendance"]',
            '[class*="status-badge"]',
        ]);

        const completionText = pickText(el, [
            '.xnmb-module_item-complete',
            '.xnmb-module_item-completed',
            '[class*="complete"]',
            '[class*="progress-status"]',
            '.xnmb-module_item-right-wrapper button',
            '.xnmb-module_item-right-wrapper span',
        ]);

        const explicitDuration = pickText(el, [
            '.xnmb-module_item-meta-data_period',
            '.xnmb-module_item-duration',
            '[class*="duration"]',
            '[class*="play-time"]',
        ]);

        return {
            index: idx,
            week: getNearestWeek(el),
            title: title.replace(/\\s+/g, ' ').trim(),
            icon_hint: getIconHints(el),
            attendance_text: attendanceText.replace(/\\s+/g, ' ').trim(),
            completion_text: completionText.replace(/\\s+/g, ' ').trim(),
            explicit_duration: explicitDuration.replace(/\\s+/g, ' ').trim(),
            raw_text: (el.innerText || '').replace(/\\s+/g, ' ').trim(),
        };
    });
}"""


def scan_module_items(page: Page, timeout_ms: int = 15000) -> tuple[Optional[Frame], list[LectureItem]]:
    """Locate the LearningX module list frame, expand collapsed weeks, and classify every row."""
    frame = find_module_list_frame(page, timeout_ms=timeout_ms)
    if frame is None:
        return None, []

    expand_collapsed_weeks(frame)
    raw_rows: list[dict[str, Any]] = frame.evaluate(_DOM_EXTRACT_JS, MODULE_ITEM_SELECTORS)

    items: list[LectureItem] = []
    for row in raw_rows:
        title = str(row.get("title", "")).strip()
        raw_text = str(row.get("raw_text", "")).strip()
        icon_hint = str(row.get("icon_hint", "")).strip()
        attendance_text = str(row.get("attendance_text", "")).strip()
        completion_text = str(row.get("completion_text", "")).strip()
        explicit_duration = str(row.get("explicit_duration", "")).strip() or None

        status, reason, duration_text = classify_item(
            title=title,
            raw_text=raw_text,
            icon_hint=icon_hint,
            attendance_text=attendance_text,
            completion_text=completion_text,
            explicit_duration=explicit_duration,
        )
        items.append(
            LectureItem(
                index=int(row["index"]),
                week=str(row.get("week", "")).strip(),
                title=title or f"항목 #{row['index']}",
                duration_text=duration_text,
                duration_seconds=parse_duration_str(duration_text) if duration_text else None,
                icon_hint=icon_hint,
                attendance_text=attendance_text,
                completion_text=completion_text,
                raw_text=raw_text,
                status=status,
                reason=reason,
            )
        )
    return frame, items


def click_lecture_item(page: Page, frame: Frame, item: LectureItem) -> Page:
    """Click the target lecture item and return the Page where the player opened."""
    context = page.context
    before_pages = list(context.pages)

    row_locator = frame.locator(f'[data-autolms-idx="{item.index}"]').first
    row_locator.scroll_into_view_if_needed(timeout=5000)

    target = row_locator.locator(
        ".xnmb-module_item-left-title, .xnmb-module_item-title, .xnct-content-title, a.title, a"
    ).first
    if target.count() > 0:
        target.click(timeout=10000)
    else:
        row_locator.click(timeout=10000)

    # Wait briefly to see if clicking spawned a popup/new tab
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        current_pages = list(context.pages)
        new_pages = [p for p in current_pages if p not in before_pages]
        if new_pages:
            new_page = new_pages[-1]
            try:
                new_page.wait_for_load_state("domcontentloaded", timeout=10000)
            except Exception:
                pass
            return new_page
        time.sleep(0.25)

    try:
        page.wait_for_load_state("domcontentloaded", timeout=5000)
    except Exception:
        pass
    return page


def dump_dom_diagnostics(page: Page, output_path: str = "debug_dom.json") -> str:
    """Write frame and DOM diagnostics to a UTF-8 JSON file for selector debugging."""
    frames_dump: list[dict[str, Any]] = []
    for idx, frame in enumerate(page.frames):
        entry: dict[str, Any] = {
            "frame_index": idx,
            "name": frame.name,
            "url": frame.url,
            "detached": frame.is_detached(),
        }
        if not frame.is_detached():
            try:
                entry["inspection"] = frame.evaluate(
                    """(selectors) => {
                        const selectorCounts = {};
                        for (const sel of selectors) {
                            selectorCounts[sel] = document.querySelectorAll(sel).length;
                        }
                        const xnClasses = new Set();
                        document.querySelectorAll('[class*="xn"], [class*="module_item"], [class*="vc-"]').forEach((el) => {
                            if (typeof el.className === 'string') {
                                el.className.split(/\\s+/).forEach((c) => {
                                    if (c) xnClasses.add(c);
                                });
                            }
                        });
                        const sampleRows = [];
                        for (const sel of selectors) {
                            const found = document.querySelectorAll(sel);
                            if (found.length > 0) {
                                for (let i = 0; i < Math.min(5, found.length); i++) {
                                    sampleRows.push({
                                        selector: sel,
                                        text: (found[i].innerText || '').trim().slice(0, 300),
                                        html: found[i].outerHTML.slice(0, 800),
                                    });
                                }
                                break;
                            }
                        }
                        return {
                            title: document.title,
                            selectorCounts,
                            xnClasses: Array.from(xnClasses).slice(0, 80),
                            sampleRows,
                            bodyPreview: (document.body ? document.body.innerText : '').trim().slice(0, 600),
                        };
                    }""",
                    MODULE_ITEM_SELECTORS,
                )
            except Exception as exc:
                entry["error"] = str(exc)
        frames_dump.append(entry)

    out_file = Path(output_path)
    out_file.write_text(
        json.dumps({"page_url": page.url, "frames": frames_dump}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return str(out_file.resolve())
