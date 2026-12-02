"""Playwright headless DOM integration test for Canvas + LearningX module scanning."""

from __future__ import annotations

import unittest

from playwright.sync_api import sync_playwright

from learningx import scan_module_items

SYNTHETIC_IFRAME_HTML = """<!DOCTYPE html>
<html lang="ko">
<head><meta charset="utf-8" /></head>
<body>
  <div class="xnmb-module-outer-wrapper">
    <div class="xnmb-module-header">
      <span class="xnmb-module-title">4주차</span>
    </div>
    <div class="xnmb-module_item-outer-wrapper">
      <i class="xnmb-module_item-icon mp4"></i>
      <a class="xnmb-module_item-left-title" href="#v4">샘플 강의 제4강 개론 및 핵심 개념</a>
      <div class="xnmb-module_item-meta-data">
        시작 9월 1일 오전 00:00 - 마감 12월 14일 오후 11:59 종료 12월 14일 오후 11:59 | 38:25
      </div>
      <span class="xnmb-module_item-attendance-status">-</span>
      <span class="xnmb-module_item-complete">-</span>
    </div>
    <div class="xnmb-module_item-outer-wrapper">
      <i class="xnmb-module_item-icon pdf"></i>
      <a class="xnmb-module_item-left-title" href="#p4">4주차_강의자료_PPT</a>
      <div class="xnmb-module_item-meta-data">
        시작 9월 1일 오전 00:00 - 마감 12월 14일 오후 11:59 종료 12월 14일 오후 11:59 4주차 | 1차시 | 동영상 강의
      </div>
      <span class="xnmb-module_item-complete">완료 ✓</span>
    </div>
  </div>

  <div class="xnmb-module-outer-wrapper">
    <div class="xnmb-module-header">
      <span class="xnmb-module-title">5주차</span>
    </div>
    <div class="xnmb-module_item-outer-wrapper">
      <i class="xnmb-module_item-icon movie"></i>
      <a class="xnmb-module_item-left-title" href="#v5">샘플 강의 제5강 사례 분석과 토론</a>
      <div class="xnmb-module_item-meta-data">
        시작 9월 1일 오전 00:00 - 마감 12월 14일 오후 11:59 종료 12월 14일 오후 11:59 | 27:52
      </div>
      <span class="xnmb-module_item-attendance-status">출석</span>
      <span class="xnmb-module_item-complete">완료 ✓</span>
    </div>
  </div>

  <div class="xnmb-module-outer-wrapper">
    <div class="xnmb-module-header">
      <span class="xnmb-module-title">11주차</span>
    </div>
    <div class="xnmb-module_item-outer-wrapper">
      <i class="xnmb-module_item-icon mp4"></i>
      <a class="xnmb-module_item-left-title" href="#v11">샘플 강의 제11강 보충 영상</a>
      <div class="xnmb-module_item-meta-data">
        시작 9월 1일 오전 00:00 - 마감 12월 14일 오후 11:59 종료 12월 14일 오후 11:59 | 15:13
      </div>
      <span class="xnmb-module_item-attendance-status">-</span>
      <span class="xnmb-module_item-complete">-</span>
    </div>
    <div class="xnmb-module_item-outer-wrapper">
      <i class="xnmb-module_item-icon pdf"></i>
      <a class="xnmb-module_item-left-title" href="#p11">11주차_강의자료_PPT</a>
      <div class="xnmb-module_item-meta-data">
        시작 9월 1일 오전 00:00 - 마감 12월 14일 오후 11:59 종료 12월 14일 오후 11:59 11주차 | 1차시 | 동영상 강의
      </div>
      <span class="xnmb-module_item-attendance-status">-</span>
      <span class="xnmb-module_item-complete">-</span>
    </div>
  </div>
</body>
</html>
"""


class TestDomScanner(unittest.TestCase):
    def test_scan_module_items_inside_canvas_iframe(self) -> None:
        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(headless=True)
            except Exception:
                browser = p.chromium.launch(channel="chrome", headless=True)

            try:
                page = browser.new_page()
                page.set_content(
                    '<html><body><h1>Canvas Shell</h1>'
                    '<iframe id="tool_content"></iframe></body></html>'
                )
                iframe_el = page.locator("#tool_content").element_handle()
                self.assertIsNotNone(iframe_el)
                child_frame = iframe_el.content_frame()
                self.assertIsNotNone(child_frame)
                child_frame.set_content(SYNTHETIC_IFRAME_HTML)

                found_frame, items = scan_module_items(page, timeout_ms=5000)
                self.assertIsNotNone(found_frame)
                self.assertEqual(len(items), 5)

                by_title = {item.title: item for item in items}

                v4 = by_title["샘플 강의 제4강 개론 및 핵심 개념"]
                self.assertEqual(v4.week, "4주차")
                self.assertEqual(v4.status, "unwatched_video")
                self.assertEqual(v4.duration_text, "38:25")
                self.assertEqual(v4.duration_seconds, 38 * 60 + 25)

                p4 = by_title["4주차_강의자료_PPT"]
                self.assertEqual(p4.status, "non_video")

                v5 = by_title["샘플 강의 제5강 사례 분석과 토론"]
                self.assertEqual(v5.week, "5주차")
                self.assertEqual(v5.status, "watched_video")

                v11 = by_title["샘플 강의 제11강 보충 영상"]
                self.assertEqual(v11.week, "11주차")
                self.assertEqual(v11.status, "unwatched_video")
                self.assertEqual(v11.duration_text, "15:13")

                p11 = by_title["11주차_강의자료_PPT"]
                self.assertEqual(p11.status, "non_video")

                tagged_count = found_frame.locator("[data-autolms-idx]").count()
                self.assertEqual(tagged_count, 5)
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
