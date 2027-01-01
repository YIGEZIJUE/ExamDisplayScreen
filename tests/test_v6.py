# -*- coding: utf-8 -*-
"""v6 重构新增的纯逻辑测试：大屏摘要、进度条、科目卡片文案。"""

import os
import sys
import unittest
from datetime import datetime

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from app import schedule  # noqa: E402


class ScheduleViewTest(unittest.TestCase):
    def setUp(self):
        self.subjects = [
            {"name": "语文", "start_time": "09:00", "end_time": "11:00", "subject_date": "2026-12-05"},
            {"name": "数学", "start_time": "14:00", "end_time": "16:00", "subject_date": "2026-12-05"},
        ]

    def test_format_minutes(self):
        self.assertEqual(schedule.format_minutes(0), "不到 1 分钟")
        self.assertEqual(schedule.format_minutes(45), "45 分钟")
        self.assertEqual(schedule.format_minutes(60), "1 小时 00 分")
        self.assertEqual(schedule.format_minutes(130), "2 小时 10 分")
        self.assertEqual(schedule.format_minutes(None), "-")

    def test_summary_running(self):
        text = schedule.summary_text(self.subjects, datetime(2026, 12, 5, 10, 30))
        self.assertEqual(text, "考试进行中 · 当前科目：语文 · 剩余 30 分钟")

    def test_summary_next(self):
        text = schedule.summary_text(self.subjects, datetime(2026, 12, 5, 11, 30))
        self.assertIn("休息时段", text)
        self.assertIn("下一场：数学", text)
        self.assertIn("今天 14:00 开始", text)
        self.assertIn("还有 2 小时 30 分", text)

    def test_summary_finished(self):
        self.assertEqual(
            schedule.summary_text(self.subjects, datetime(2026, 12, 5, 18, 0)),
            "本场考试已全部结束",
        )

    def test_progress_view(self):
        view = schedule.progress_view(self.subjects, datetime(2026, 12, 5, 10, 0))
        self.assertEqual(view["percent"], 50)
        self.assertEqual(view["remaining"], 60)
        self.assertEqual(view["label"], "剩余 1 小时 00 分")
        self.assertIsNone(schedule.progress_view(self.subjects, datetime(2026, 12, 5, 8, 0)))

    def test_subject_texts(self):
        texts = schedule.subject_texts(
            {"name": "语文", "start_time": "09:00", "end_time": "11:00",
             "subject_date": "2026-12-05", "room": "第3考场", "note": "开卷"}
        )
        self.assertEqual(texts["name"], "语文")
        self.assertEqual(texts["time"], "12-05  09:00 - 11:00 · 第3考场")
        self.assertEqual(texts["note"], "开卷")

        overnight = schedule.subject_texts(
            {"name": "机考", "start_time": "22:00", "end_time": "02:00", "subject_date": "2026-12-05"}
        )
        self.assertIn("次日 02:00", overnight["time"])

        daily = schedule.subject_texts(
            {"name": "晨读", "start_time": "07:30", "end_time": "08:00", "subject_date": ""}
        )
        self.assertTrue(daily["time"].startswith("每日  "))
        self.assertEqual(daily["note"], "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
