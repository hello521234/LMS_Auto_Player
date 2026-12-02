"""Unit tests for LearningX lecture duration parsing and item classification."""

from __future__ import annotations

import unittest

from config import format_seconds, parse_duration_str
from learningx import classify_item, extract_video_duration


class TestDurationHelpers(unittest.TestCase):
    def test_parse_and_format_durations(self) -> None:
        self.assertEqual(parse_duration_str("38:25"), 38 * 60 + 25)
        self.assertEqual(parse_duration_str("1:05:20"), 3600 + 5 * 60 + 20)
        self.assertIsNone(parse_duration_str("12:99"))
        self.assertIsNone(parse_duration_str(""))
        self.assertEqual(format_seconds(38 * 60 + 25), "38:25")
        self.assertEqual(format_seconds(3600 + 5 * 60 + 20), "1:05:20")

    def test_extract_video_duration_ignores_schedule_clock_times(self) -> None:
        pdf_row_text = (
            "4주차_강의자료_PPT 시작 9월 1일 오전 00:00 - 마감 12월 14일 오후 11:59 "
            "종료 12월 14일 오후 11:59 4주차 | 1차시 | 동영상 강의 완료 ✓"
        )
        self.assertIsNone(extract_video_duration(pdf_row_text))

        video_row_text = (
            "샘플 강의 제4강 개론 및 핵심 개념 "
            "시작 9월 1일 오전 00:00 - 마감 12월 14일 오후 11:59 "
            "종료 12월 14일 오후 11:59 | 38:25 4주차 | 1차시 | 동영상 강의 - D-11 -"
        )
        self.assertEqual(extract_video_duration(video_row_text), "38:25")

        long_video_text = "시작 9월 1일 AM 09:00 종료 12월 14일 PM 11:59 | 1:05:20"
        self.assertEqual(extract_video_duration(long_video_text), "1:05:20")


class TestClassifyItem(unittest.TestCase):
    def test_unwatched_video_from_screenshot(self) -> None:
        raw = (
            "샘플 강의 제4강 개론 및 핵심 개념 "
            "시작 9월 1일 오전 00:00 - 마감 12월 14일 오후 11:59 "
            "종료 12월 14일 오후 11:59 | 38:25 4주차 | 1차시 | 동영상 강의 - D-11 -"
        )
        status, _, duration = classify_item(
            title="샘플 강의 제4강 개론 및 핵심 개념",
            raw_text=raw,
            icon_hint="xnmb-module_item-icon mp4",
            attendance_text="-",
            completion_text="-",
            explicit_duration="11:59 | 38:25",
        )
        self.assertEqual(status, "unwatched_video")
        self.assertEqual(duration, "38:25")

    def test_watched_video_with_attendance_and_complete(self) -> None:
        raw = (
            "샘플 강의 제5강 사례 분석과 토론 "
            "시작 9월 1일 오전 00:00 - 마감 12월 14일 오후 11:59 "
            "종료 12월 14일 오후 11:59 | 27:52 5주차 | 1차시 | 동영상 강의 출석 D-11 완료 ✓"
        )
        status, _, duration = classify_item(
            title="샘플 강의 제5강 사례 분석과 토론",
            raw_text=raw,
            icon_hint="xnmb-module_item-icon movie",
            attendance_text="출석",
            completion_text="완료 ✓",
            explicit_duration="27:52",
        )
        self.assertEqual(status, "watched_video")
        self.assertEqual(duration, "27:52")

    def test_completed_pdf_with_dongyoungsang_label_is_skipped(self) -> None:
        raw = (
            "4주차_강의자료_PPT 시작 9월 1일 오전 00:00 - 마감 12월 14일 오후 11:59 "
            "종료 12월 14일 오후 11:59 4주차 | 1차시 | 동영상 강의 완료 ✓"
        )
        status, _, _ = classify_item(
            title="4주차_강의자료_PPT",
            raw_text=raw,
            icon_hint="xnmb-module_item-icon pdf",
            attendance_text="",
            completion_text="완료 ✓",
        )
        self.assertEqual(status, "non_video")

    def test_uncompleted_pdf_with_dongyoungsang_label_is_still_skipped(self) -> None:
        raw = (
            "7주차_강의자료_PPT 시작 9월 1일 오전 00:00 - 마감 12월 14일 오후 11:59 "
            "종료 12월 14일 오후 11:59 7주차 | 1차시 | 동영상 강의 -"
        )
        status, _, _ = classify_item(
            title="7주차_강의자료_PPT",
            raw_text=raw,
            icon_hint="xnmb-module_item-icon pdf",
            attendance_text="-",
            completion_text="-",
        )
        self.assertEqual(status, "non_video")

    def test_title_containing_completion_word_is_not_false_positive(self) -> None:
        raw = "미완료 과제 안내 영상 시작 9월 1일 오전 00:00 종료 12월 14일 오후 11:59 | 15:13"
        status, _, duration = classify_item(
            title="미완료 과제 안내 영상",
            raw_text=raw,
            icon_hint="xnmb-module_item-icon video",
            attendance_text="",
            completion_text="",
        )
        self.assertEqual(status, "unwatched_video")
        self.assertEqual(duration, "15:13")


if __name__ == "__main__":
    unittest.main()
