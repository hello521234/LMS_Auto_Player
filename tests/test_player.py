"""Unit and Playwright integration tests for intro detection and confirmation modals."""

from __future__ import annotations

import unittest

from playwright.sync_api import sync_playwright

from player import drain_in_page_modals, handle_in_page_modals, is_intro_clip


class TestIntroClipDetection(unittest.TestCase):
    def test_is_intro_clip_cases(self) -> None:
        self.assertTrue(is_intro_clip(4.0, 1544))
        self.assertTrue(is_intro_clip(15.0, 600))
        self.assertFalse(is_intro_clip(1544.0, 1544))
        self.assertFalse(is_intro_clip(4.0, 4))
        self.assertFalse(is_intro_clip(4.0, None))
        self.assertFalse(is_intro_clip(0.0, 1544))


class TestInPageModalHandling(unittest.TestCase):
    def _launch_headless(self, playwright):
        try:
            return playwright.chromium.launch(headless=True)
        except Exception:
            return playwright.chromium.launch(channel="chrome", headless=True)

    def test_progress_check_modal_clicks_confirm_div(self) -> None:
        with sync_playwright() as p:
            browser = self._launch_headless(p)
            try:
                page = browser.new_page()
                page.set_content('<iframe id="player"></iframe>')
                frame = page.locator("#player").element_handle().content_frame()
                frame.set_content(
                    """
                    <div id="overlay" style="width: 360px; padding: 20px; background: #333; color: #fff;">
                      <p>본 콘텐츠의 진도체크를 시작합니다.<br>실행중인 다른 콘텐츠의 진도체크는 중단됩니다.</p>
                      <div style="display:flex; gap:10px;">
                        <div id="ok" onclick="window.__clicked='ok'" style="width:80px;height:32px;background:blue;">확인</div>
                        <div id="cancel" onclick="window.__clicked='cancel'" style="width:80px;height:32px;background:#fff;">취소</div>
                      </div>
                    </div>
                    """
                )
                clicked = handle_in_page_modals(page)
                self.assertEqual(clicked, "확인")
                self.assertEqual(frame.evaluate("window.__clicked"), "ok")
            finally:
                browser.close()

    def test_resume_modal_clicks_yes_plain_div(self) -> None:
        with sync_playwright() as p:
            browser = self._launch_headless(p)
            try:
                page = browser.new_page()
                page.set_content('<iframe id="player"></iframe>')
                frame = page.locator("#player").element_handle().content_frame()
                frame.set_content(
                    """
                    <div style="width: 360px; padding: 20px; background: #333; color: #fff;">
                      <p>이전에 시청했던 00:02부터 이어서 보시겠습니까?</p>
                      <div style="display:flex; gap:10px;">
                        <div id="yes" onclick="window.__clicked='yes'" style="width:80px;height:32px;background:blue;">예</div>
                        <div id="no" onclick="window.__clicked='no'" style="width:80px;height:32px;background:#fff;">아니오</div>
                      </div>
                    </div>
                    """
                )
                clicked = handle_in_page_modals(page)
                self.assertEqual(clicked, "예")
                self.assertEqual(frame.evaluate("window.__clicked"), "yes")
            finally:
                browser.close()

    def test_chained_modals_both_dismissed(self) -> None:
        with sync_playwright() as p:
            browser = self._launch_headless(p)
            try:
                page = browser.new_page()
                page.set_content(
                    """
                    <div id="m1" style="width: 360px; padding: 20px; background: #333; color: #fff;">
                      <p>본 콘텐츠의 진도체크를 시작합니다. 실행중인 다른 콘텐츠의 진도체크는 중단됩니다.</p>
                      <div id="ok" onclick="window.__log.push('ok'); document.getElementById('m1').style.display='none'; document.getElementById('m2').style.display='block';" style="width:80px;height:32px;">확인</div>
                      <div id="cancel" onclick="window.__log.push('cancel');" style="width:80px;height:32px;">취소</div>
                    </div>
                    <div id="m2" style="display:none; width: 360px; padding: 20px; background: #333; color: #fff;">
                      <p>이전에 시청했던 00:02부터 이어서 보시겠습니까?</p>
                      <div id="yes" onclick="window.__log.push('yes'); document.getElementById('m2').style.display='none';" style="width:80px;height:32px;">예</div>
                      <div id="no" onclick="window.__log.push('no');" style="width:80px;height:32px;">아니오</div>
                    </div>
                    <script>window.__log = [];</script>
                    """
                )
                clicked = drain_in_page_modals(page, max_clicks=3, delay_sec=0.05)
                self.assertEqual(clicked, ["확인", "예"])
                self.assertEqual(page.evaluate("window.__log"), ["ok", "yes"])
            finally:
                browser.close()

    def test_unrelated_yes_text_not_clicked(self) -> None:
        with sync_playwright() as p:
            browser = self._launch_headless(p)
            try:
                page = browser.new_page()
                page.set_content(
                    """
                    <div style="width: 360px; padding: 20px;">
                      <p>강의 소개 안내 문구입니다.</p>
                      <div id="yes" onclick="window.__clicked='yes'" style="width:80px;height:32px;">예</div>
                    </div>
                    """
                )
                clicked = handle_in_page_modals(page)
                self.assertIsNone(clicked)
                self.assertIsNone(page.evaluate("window.__clicked || null"))
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
