"""Unit tests for list URL validation, return_url resolution, and return navigation."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from main import _return_to_list, is_http_url, resolve_return_url


class _FakePage:
    def __init__(self, url: str, closed: bool = False) -> None:
        self.url = url
        self._closed = closed
        self.calls: list[tuple[str, str | None]] = []

    def is_closed(self) -> bool:
        return self._closed

    def goto(self, url: str, **_: object) -> None:
        self.calls.append(("goto", url))
        self.url = url

    def reload(self, **_: object) -> None:
        self.calls.append(("reload", self.url))

    def go_back(self, **_: object) -> None:
        self.calls.append(("go_back", None))


class TestUrlHelpers(unittest.TestCase):
    def test_is_http_url(self) -> None:
        self.assertTrue(is_http_url("https://canvas.example.edu/courses/12345/external_tools/71"))
        self.assertTrue(is_http_url("http://localhost:8000/modules"))
        self.assertFalse(is_http_url("about:blank"))
        self.assertFalse(is_http_url("about:blank#blocked"))
        self.assertFalse(is_http_url("javascript:void(0)"))
        self.assertFalse(is_http_url(""))

    def test_resolve_return_url_prefers_saved_http_url(self) -> None:
        saved = "https://canvas.example.edu/courses/12345/external_tools/71"
        current = "https://canvas.example.edu/courses/12345/modules/items/987654?return_url=/courses/12345/external_tools/99"
        self.assertEqual(resolve_return_url(current, saved), saved)

    def test_resolve_return_url_falls_back_to_query_param(self) -> None:
        current = "https://canvas.example.edu/courses/12345/modules/items/987654?return_url=/courses/12345/external_tools/71"
        expected = "https://canvas.example.edu/courses/12345/external_tools/71"
        self.assertEqual(resolve_return_url(current, "about:blank"), expected)
        self.assertEqual(resolve_return_url(current, ""), expected)

    def test_resolve_return_url_rejects_non_http_query_param(self) -> None:
        current = "https://canvas.example.edu/courses/12345/modules/items/987654?return_url=javascript:alert(1)"
        self.assertIsNone(resolve_return_url(current, "about:blank"))

    @patch("main.time.sleep", return_value=None)
    def test_return_to_list_navigates_to_external_tools(self, _sleep: object) -> None:
        item_url = "https://canvas.example.edu/courses/12345/modules/items/987654?return_url=/courses/12345/external_tools/71"
        list_url = "https://canvas.example.edu/courses/12345/external_tools/71"

        page_with_saved = _FakePage(item_url)
        _return_to_list(page_with_saved, list_url)  # type: ignore[arg-type]
        self.assertEqual(page_with_saved.calls, [("goto", list_url)])

        page_with_about_blank = _FakePage(item_url)
        _return_to_list(page_with_about_blank, "about:blank")  # type: ignore[arg-type]
        self.assertEqual(page_with_about_blank.calls, [("goto", list_url)])

    @patch("main.time.sleep", return_value=None)
    def test_return_to_list_reloads_when_already_on_list(self, _sleep: object) -> None:
        list_url = "https://canvas.example.edu/courses/12345/external_tools/71"
        page = _FakePage(list_url)
        _return_to_list(page, list_url)  # type: ignore[arg-type]
        self.assertEqual(page.calls, [("reload", list_url)])

    @patch("main.time.sleep", return_value=None)
    def test_return_to_list_uses_go_back_when_no_valid_url(self, _sleep: object) -> None:
        page = _FakePage("about:blank")
        _return_to_list(page, "about:blank")  # type: ignore[arg-type]
        self.assertEqual(page.calls, [("go_back", None)])


if __name__ == "__main__":
    unittest.main()
