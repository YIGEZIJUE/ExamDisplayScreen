"""核心层单元测试（不依赖 Qt）。

运行：python -m unittest discover -s tests -v
"""

import json
import logging
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
import unittest.mock as mock

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from app import control, paths  # noqa: E402
from app.config import Config  # noqa: E402
from app.db import Database  # noqa: E402
from ui import theme  # noqa: E402

logging.disable(logging.CRITICAL)
from app.timeutil import (  # noqa: E402
    exam_date_range,
    exam_today_status,
    format_clock,
    format_date,
    next_tick_delay,
    normalize_date,
    normalize_hhmm,
    parse_minutes,
    sort_subjects,
    subject_minutes,
    subject_status,
    validate_date,
)


def read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class TempDirMixin:
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def path(self, name):
        return os.path.join(self.tmp, name)


class TimeParsingTest(unittest.TestCase):
    def test_parse_minutes(self):
        cases = {
            "08:30": 510, "8:30": 510, "08:30:00": 510, "08：30": 510,
            "０８：３０": 510, "8点30分": 510, "8点半": 510,
            "下午2:30": 870, "下午2点30": 870, "上午12:05": 5,
            "24:00": None, "": None, "abc": None, "2026": None,
        }
        for text, want in cases.items():
            self.assertEqual(parse_minutes(text), want, text)

    def test_normalize_hhmm(self):
        self.assertEqual(normalize_hhmm("8:30"), "08:30")
        self.assertEqual(normalize_hhmm("０８：３０"), "08:30")
        self.assertEqual(normalize_hhmm("8点30分"), "08:30")
        self.assertIsNone(normalize_hhmm("abc"))

    def test_normalize_date(self):
        cases = {
            "2026年6月7日": "2026-06-07",
            "2026/6/7": "2026-06-07",
            "２０２６／６／７": "2026-06-07",
            "20260607": "2026-06-07",
            "": "",
        }
        for text, want in cases.items():
            self.assertEqual(normalize_date(text), want, text)
        self.assertTrue(validate_date("2026-06-07"))
        self.assertTrue(validate_date(""))
        self.assertFalse(validate_date("2026-13-45"))


class SubjectStatusTest(unittest.TestCase):
    def _st(self, start, end, date, when):
        from datetime import datetime

        return subject_status(
            {"start_time": start, "end_time": end, "subject_date": date},
            datetime.strptime(when, "%Y-%m-%d %H:%M"),
        )

    def test_overnight_with_date(self):
        self.assertEqual(self._st("22:00", "02:00", "2026-11-10", "2026-11-11 01:00"), "进行中")
        self.assertEqual(self._st("22:00", "02:00", "2026-11-10", "2026-11-10 23:00"), "进行中")
        self.assertEqual(self._st("22:00", "02:00", "2026-11-10", "2026-11-11 03:00"), "已结束")

    def test_plain(self):
        self.assertEqual(self._st("09:00", "11:30", "2026-11-10", "2026-11-10 10:00"), "进行中")
        self.assertEqual(self._st("09:00", "11:30", "2026-12-01", "2026-11-10 10:00"), "未开始")
        self.assertEqual(self._st("09:00", "11:30", "2026-11-01", "2026-11-10 10:00"), "已结束")
        self.assertEqual(self._st("09:00", "09:00", "", "2026-11-10 09:00"), "未知")

    def test_sort(self):
        rows = [
            {"id": 1, "name": "A", "start_time": "10:00", "end_time": "11:00", "subject_date": ""},
            {"id": 2, "name": "B", "start_time": "8:30", "end_time": "9:30", "subject_date": ""},
            {"id": 3, "name": "C", "start_time": "8点30分", "end_time": "9:30", "subject_date": "2026-06-08"},
            {"id": 4, "name": "D", "start_time": "07:00", "end_time": "08:00", "subject_date": "2026-06-07"},
        ]
        self.assertEqual([s["name"] for s in sort_subjects(rows)], ["B", "A", "D", "C"])

    def test_helpers(self):
        self.assertEqual(exam_date_range([{"subject_date": "2026年6月7日"}, {"subject_date": "2026-06-09"}]), "06-07 ~ 06-09")
        self.assertEqual(exam_date_range([]), "每日")
        self.assertEqual(subject_minutes({"start_time": "08:00", "end_time": "10:30"}), 150)
        self.assertEqual(subject_minutes({"start_time": "22:00", "end_time": "02:00"}), 240)
        self.assertEqual(exam_today_status([], None), "未安排")


class ClockFormatTest(unittest.TestCase):
    def test_format_clock(self):
        from datetime import datetime

        now = datetime(2026, 11, 12, 14, 5, 9)
        self.assertEqual(format_clock(now, True, True), "14:05:09")
        self.assertEqual(format_clock(now, True, False), "14:05")
        self.assertEqual(format_clock(now, False, True), "下午 2:05:09")
        self.assertEqual(format_clock(datetime(2026, 11, 12, 0, 5, 9), False, False), "上午 12:05")
        self.assertEqual(format_date(now), "2026年11月12日  星期四")

    def test_next_tick_delay(self):
        from datetime import datetime

        now = datetime(2026, 11, 12, 14, 5, 9, 500000)
        self.assertEqual(next_tick_delay(now, True), 500)
        self.assertEqual(next_tick_delay(now, False), 50500)


class ConfigTest(TempDirMixin, unittest.TestCase):
    def test_defaults_and_sections(self):
        cfg = Config(self.path("config.json"))
        self.assertEqual(cfg.section("ui")["theme"], "dark")
        self.assertEqual(cfg.section("control")["mode"], "standalone")
        cfg.set_section("ui", {"theme": "light", "font_scale": 1.3})
        again = Config(self.path("config.json"))
        self.assertEqual(again.section("ui")["theme"], "light")
        self.assertEqual(again.section("ui")["font_scale"], 1.3)
        # 未知字段不应写入
        again.section("ui")["hacked"] = 1
        again.save()
        self.assertNotIn("hacked", json.loads(read_text(self.path("config.json")))["ui"])

    def test_bom_and_unknown_keys(self):
        raw = json.dumps({"ui": {"theme": "green"}, "unknown": 1}, ensure_ascii=False)
        with open(self.path("config.json"), "wb") as f:
            f.write(b"\xef\xbb\xbf" + raw.encode("utf-8"))
        cfg = Config(self.path("config.json"))
        self.assertEqual(cfg.section("ui")["theme"], "green")
        self.assertNotIn("unknown", cfg.data)

    def test_bad_json_falls_back(self):
        with open(self.path("config.json"), "w", encoding="utf-8") as f:
            f.write("{not json")
        cfg = Config(self.path("config.json"))
        self.assertEqual(cfg.get("weather_location"), "北京")

    def test_secret_encryption_roundtrip(self):
        cfg = Config(self.path("config.json"))
        cfg.update({"weather_key": "my-key", "weather_host": "abc.example.com"})
        text = read_text(self.path("config.json"))
        self.assertIn("enc$v1$", text)
        self.assertNotIn("my-key", text)
        again = Config(self.path("config.json"))
        self.assertEqual(again.get("weather_key"), "my-key")

    def test_undecryptable_secret_is_preserved(self):
        cfg = Config(self.path("config.json"))
        cfg.update({"weather_key": "k", "weather_host": "h"})
        data = json.loads(read_text(self.path("config.json")))
        bogus = "enc$v1$AAAA"
        data["weather_key"] = bogus
        with open(self.path("config.json"), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        loaded = Config(self.path("config.json"))
        self.assertEqual(loaded.get("weather_key"), "")
        loaded.update({"window_width": 1024})
        after = json.loads(read_text(self.path("config.json")))
        self.assertEqual(after["weather_key"], bogus)


class DatabaseTest(TempDirMixin, unittest.TestCase):
    def _legacy_db(self):
        path = self.path("legacy.db")
        conn = sqlite3.connect(path)
        conn.executescript(
            """
CREATE TABLE exams (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE);
CREATE TABLE subjects (id INTEGER PRIMARY KEY AUTOINCREMENT, exam_id INTEGER NOT NULL,
  name TEXT NOT NULL, start_time TEXT NOT NULL, end_time TEXT NOT NULL, subject_date TEXT DEFAULT '');
INSERT INTO exams(name) VALUES('Legacy');
INSERT INTO subjects(exam_id,name,start_time,end_time,subject_date) VALUES
 (1,'语文','7：40','10：10','2026-11-12'),
 (1,'物理','10：30','11：45','2026-11-12'),
 (1,'数学','8点','9点','2026年11月13日');
"""
        )
        conn.commit()
        conn.close()
        return path

    def test_migration(self):
        db = Database(self._legacy_db())
        rows = db.get_subjects(1)
        self.assertEqual([r["start_time"] for r in rows], ["07:40", "10:30", "08:00"])
        self.assertEqual(rows[2]["subject_date"], "2026-11-13")
        db.close()

    def test_crud_and_export(self):
        db = Database(self.path("e.db"))
        eid = db.add_exam("期中", [{"name": "语文", "start": "8点", "end": "10:00", "date": ""}])
        self.assertEqual(db.get_subjects(eid)[0]["start_time"], "08:00")
        db.update_exam(eid, "期中（改）", [{"name": "数学", "start": "9:00", "end": "11:00", "date": ""}])
        self.assertEqual(db.get_exam(eid)["name"], "期中（改）")
        exported = db.export_exams()
        self.assertEqual(exported[0]["subjects"][0]["name"], "数学")
        db.delete_exam(eid)
        self.assertEqual(db.get_exams(), [])
        db.close()

    def test_replace_all(self):
        db = Database(self.path("e.db"))
        db.add_exam("旧考试", [{"name": "旧科目", "start": "08:00", "end": "09:00", "date": ""}])
        n = db.replace_all(
            [
                {"name": "新考试", "subjects": [{"name": "语文", "start": "9:00", "end": "11:00", "date": ""}]},
                {"name": "新考试", "subjects": [{"name": "重复名应被忽略", "start": "09:00", "end": "10:00", "date": ""}]},
            ]
        )
        self.assertEqual(n, 1)
        self.assertEqual([e["name"] for e in db.get_exams()], ["新考试"])
        self.assertEqual(len(db.get_subjects(db.get_exams()[0]["id"])), 1)
        db.close()


class ControlTest(TempDirMixin, unittest.TestCase):
    def test_snapshot_hash_stable(self):
        db = Database(self.path("e.db"))
        db.add_exam("期中", [{"name": "语文", "start": "9:00", "end": "11:00", "date": ""}])
        cfg = Config(self.path("c.json"))
        snap1 = control.build_snapshot(cfg, db.path)
        snap2 = control.build_snapshot(cfg, db.path)
        self.assertEqual(snap1["hash"], snap2["hash"])
        cfg.set_section("ui", {"theme": "light"})
        snap3 = control.build_snapshot(cfg, db.path)
        self.assertNotEqual(snap1["hash"], snap3["hash"])
        self.assertTrue(snap1["exams"])
        db.close()

    def test_apply_snapshot(self):
        db = Database(self.path("e.db"))
        cfg = Config(self.path("c.json"))
        snap = {
            "app": "ExamDisplayScreen",
            "hash": "abc123",
            "ui": {"theme": "green", "banner": "某中学", "unknown": 1},
            "weather": {"location": "上海"},
            "exams": [{"name": "期末", "subjects": [{"name": "数学", "start": "9:00", "end": "11:00", "date": ""}]}],
        }
        ok, msg = control.apply_snapshot(snap, cfg, db)
        self.assertTrue(ok, msg)
        self.assertEqual(cfg.section("ui")["theme"], "green")
        self.assertEqual(cfg.section("ui")["banner"], "某中学")
        self.assertNotIn("unknown", cfg.section("ui"))
        self.assertEqual(cfg.get("weather_location"), "上海")
        self.assertEqual([e["name"] for e in db.get_exams()], ["期末"])
        self.assertEqual(cfg.section("control")["last_hash"], "abc123")
        db.close()

    def test_server_roundtrip_and_token(self):
        db = Database(self.path("e.db"))
        db.add_exam("期中", [{"name": "语文", "start": "9:00", "end": "11:00", "date": ""}])
        cfg = Config(self.path("c.json"))
        cfg.set_section("control", {"token": "s3cret"})
        server = control.ControlServer()
        ok, err = server.start(0, "s3cret", lambda: control.build_snapshot(cfg, db.path))
        self.assertTrue(ok, err)
        try:
            snap = control.fetch_snapshot("127.0.0.1:%d" % server.port, "s3cret", timeout=5)
            self.assertEqual(len(snap["exams"]), 1)
            with self.assertRaises(Exception):
                control.fetch_snapshot("127.0.0.1:%d" % server.port, "wrong", timeout=5)
        finally:
            server.stop()
        self.assertFalse(server.running)
        db.close()


class RuntimeCleanupTest(unittest.TestCase):
    def test_removes_stale_keeps_current(self):
        tmp = tempfile.mkdtemp()
        base = os.path.join(tmp, "ExamDisplayScreen", "runtime")
        os.makedirs(base)
        keep = os.path.join(base, "_MEIkeep")
        stale = os.path.join(base, "_MEIstale")
        os.makedirs(keep)
        os.makedirs(stale)
        with open(os.path.join(stale, "x"), "w") as f:
            f.write("x")
        other = os.path.join(base, "keep.txt")
        with open(other, "w") as f:
            f.write("x")
        try:
            with mock.patch.dict(os.environ, {"LOCALAPPDATA": tmp}):
                with mock.patch.object(paths.sys, "_MEIPASS", keep, create=True):
                    removed = paths.cleanup_stale_runtime()
            self.assertEqual(removed, 1)
            self.assertTrue(os.path.isdir(keep))
            self.assertFalse(os.path.isdir(stale))
            self.assertTrue(os.path.exists(other))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_no_runtime_dir(self):
        tmp = tempfile.mkdtemp()
        try:
            with mock.patch.dict(os.environ, {"LOCALAPPDATA": tmp}):
                self.assertEqual(paths.cleanup_stale_runtime(), 0)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class ThemeTest(unittest.TestCase):
    def test_stylesheet_contains_theme_colors(self):
        for name in theme.THEME_ORDER:
            pal = theme.palette(name)
            qss = theme.build_stylesheet(pal, scale=1.0)
            self.assertIn(pal["bg"], qss, name)
            self.assertIn(pal["accent"], qss, name)
        self.assertEqual(theme.palette("unknown")["theme"], "dark")

    def test_scale_and_accent_override(self):
        pal = theme.palette("dark", "#ff0000")
        qss = theme.build_stylesheet(pal, scale=1.5)
        self.assertIn("#ff0000", qss)
        self.assertIn("18pt", qss)  # 12pt * 1.5

    def test_contrast_text(self):
        self.assertEqual(theme.contrast_text("#ffffff"), "#04121f")
        self.assertEqual(theme.contrast_text("#000000"), "#ffffff")


if __name__ == "__main__":
    unittest.main(verbosity=2)
