# -*- coding: utf-8 -*-
"""v5 新增能力的核心层测试：场次时间窗、uid 同步、密文保留、集控 v2、天气缓存。"""

import json
import os
import shutil
import socket
import sqlite3
import sys
import tempfile
import unittest
import unittest.mock as mock
from datetime import datetime

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from app import control, elevation, schedule  # noqa: E402
from app.config import Config  # noqa: E402
from app.db import Database  # noqa: E402
from app.timeutil import (  # noqa: E402
    session_state,
    subject_end_datetime,
    subject_status,
    subject_window,
)
from app.weather import WeatherFetcher  # noqa: E402


def free_port():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class TempDir(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def path(self, name):
        return os.path.join(self.tmp, name)


class SessionWindowTest(unittest.TestCase):
    def test_overnight_remaining(self):
        subj = {"name": "机考", "start_time": "22:00", "end_time": "02:00", "subject_date": "2026-12-04"}
        now = datetime(2026, 12, 5, 1, 0)
        self.assertEqual(subject_status(subj, now), "进行中")
        end = subject_end_datetime(subj, now)
        self.assertEqual(int((end - now).total_seconds() // 60), 60)
        start, _ = subject_window(subj, now)
        self.assertEqual(start, datetime(2026, 12, 4, 22, 0))

    def test_daily_overnight(self):
        subj = {"name": "晚自习", "start_time": "22:00", "end_time": "02:00", "subject_date": ""}
        now = datetime(2026, 12, 5, 1, 0)
        self.assertEqual(subject_status(subj, now), "进行中")
        self.assertEqual(int((subject_end_datetime(subj, now) - now).total_seconds() // 60), 60)
        # 白天不在任何一场里，应算“未开始”
        self.assertEqual(subject_status(subj, datetime(2026, 12, 5, 12, 0)), "未开始")

    def test_session_state(self):
        subs = [
            {"name": "语文", "start_time": "09:00", "end_time": "11:00", "subject_date": "2026-12-05"},
            {"name": "数学", "start_time": "14:00", "end_time": "16:00", "subject_date": "2026-12-05"},
        ]
        state = session_state(subs, datetime(2026, 12, 5, 10, 0))
        self.assertEqual(state["current"]["name"], "语文")
        self.assertEqual(state["remaining"], 60)
        self.assertEqual(state["next"]["name"], "数学")
        self.assertEqual(state["until_next"], 240)


class ScheduleTest(unittest.TestCase):
    def test_display_filters(self):
        subs = [
            {"name": "昨天", "start_time": "09:00", "end_time": "10:00", "subject_date": "2026-12-04"},
            {"name": "今天", "start_time": "09:00", "end_time": "10:00", "subject_date": "2026-12-05"},
            {"name": "明天", "start_time": "09:00", "end_time": "10:00", "subject_date": "2026-12-06"},
        ]
        now = datetime(2026, 12, 5, 12, 0)
        self.assertEqual(len(schedule.display_subjects(subs, now, "all")), 3)
        names = [s["name"] for s in schedule.display_subjects(subs, now, "today")]
        self.assertIn("今天", names)
        self.assertNotIn("昨天", names)
        # 今天没有场次时退化为“最近一场”
        empty = [subs[2]]
        self.assertEqual(
            [s["name"] for s in schedule.display_subjects(empty, now, "today")], ["明天"]
        )

    def test_pick_exam(self):
        exams = [{"id": 1, "uid": "a", "name": "甲"}, {"id": 2, "uid": "b", "name": "乙"}]
        grouped = {
            1: [{"name": "语文", "start_time": "09:00", "end_time": "11:00", "subject_date": "2026-12-05"}],
            2: [{"name": "数学", "start_time": "14:00", "end_time": "16:00", "subject_date": "2026-12-05"}],
        }
        now = datetime(2026, 12, 5, 10, 0)
        exam, state = schedule.pick_exam(exams, grouped, now)
        self.assertEqual(exam["uid"], "a")
        self.assertEqual(state["current"]["name"], "语文")


class DbV5Test(TempDir):
    def test_uid_and_room_note(self):
        db = Database(self.path("e.db"))
        exam_id = db.add_exam(
            "期中",
            [{"name": "语文", "room": "第3考场", "start": "09:00", "end": "11:00", "date": "2026-12-05", "note": "开卷"}],
        )
        exam = db.get_exam(exam_id)
        self.assertTrue(exam["uid"])
        subject = db.get_subjects(exam_id)[0]
        self.assertEqual(subject["room"], "第3考场")
        self.assertEqual(subject["note"], "开卷")
        uid = exam["uid"]
        db.close()
        again = Database(self.path("e.db"))
        self.assertEqual(again.get_exams()[0]["uid"], uid)
        again.close()

    def test_legacy_migration(self):
        path = self.path("legacy.db")
        conn = sqlite3.connect(path)
        conn.executescript(
            """
CREATE TABLE exams (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE);
CREATE TABLE subjects (id INTEGER PRIMARY KEY AUTOINCREMENT, exam_id INTEGER NOT NULL,
  name TEXT NOT NULL, start_time TEXT NOT NULL, end_time TEXT NOT NULL, subject_date TEXT DEFAULT '');
INSERT INTO exams(name) VALUES('Legacy');
INSERT INTO subjects(exam_id,name,start_time,end_time,subject_date) VALUES
 (1,'语文','7：40','10：10','2026-11-12');
"""
        )
        conn.commit()
        conn.close()
        db = Database(path)
        exam = db.get_exams()[0]
        self.assertTrue(exam["uid"])
        subject = db.get_subjects(exam["id"])[0]
        self.assertEqual(subject["start_time"], "07:40")
        self.assertEqual(subject["room"], "")
        db.close()

    def test_replace_preserves_ids_and_uid(self):
        db = Database(self.path("e.db"))
        exam_id = db.add_exam("期中", [{"name": "语文", "start": "09:00", "end": "11:00", "date": ""}])
        uid = db.get_exam(exam_id)["uid"]
        db.replace_all(
            [{"uid": uid, "name": "期中改名", "subjects": [{"name": "数学", "start": "09:00", "end": "10:00", "date": ""}]}]
        )
        rows = db.get_exams()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], exam_id)
        self.assertEqual(rows[0]["uid"], uid)
        self.assertEqual(rows[0]["name"], "期中改名")
        self.assertEqual(db.get_subjects(exam_id)[0]["name"], "数学")
        db.close()

    def test_duplicate_name(self):
        db = Database(self.path("e.db"))
        db.add_exam("期中", [{"name": "语文", "start": "09:00", "end": "10:00", "date": ""}])
        self.assertTrue(db.exam_name_exists("期中"))
        with self.assertRaises(sqlite3.IntegrityError):
            db.add_exam("期中", [{"name": "数学", "start": "09:00", "end": "10:00", "date": ""}])
        db.close()


class ConfigV5Test(TempDir):
    def test_unattended_keys_removed(self):
        from app.config import DEFAULT_UI

        for key in ("kiosk", "pin_hash", "auto_follow"):
            self.assertNotIn(key, DEFAULT_UI)

    def test_undecryptable_secret_survives_update(self):
        path = self.path("c.json")
        cfg = Config(path)
        cfg.update({"weather_key": "real", "weather_host": "host.example.com"})
        data = json.loads(open(path, encoding="utf-8").read())
        data["weather_key"] = "enc$v1$AAAA"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        loaded = Config(path)
        self.assertEqual(loaded.get("weather_key"), "")
        loaded.update({"window_width": 1000})
        self.assertEqual(json.loads(open(path, encoding="utf-8").read())["weather_key"], "enc$v1$AAAA")
        # 设置页提交空密钥也不能清掉原密文
        loaded.update({"weather_key": "", "weather_host": ""})
        self.assertEqual(json.loads(open(path, encoding="utf-8").read())["weather_key"], "enc$v1$AAAA")
        loaded.clear_secret("weather_key")
        self.assertEqual(json.loads(open(path, encoding="utf-8").read())["weather_key"], "")

    def test_token_encrypted(self):
        path = self.path("c.json")
        cfg = Config(path)
        cfg.set_section("control", {"token": "s3cret"})
        text = open(path, encoding="utf-8").read()
        self.assertNotIn('"s3cret"', text)
        self.assertIn("enc$v1$", text)
        again = Config(path)
        self.assertEqual(again.section("control")["token"], "s3cret")

    def test_device_id(self):
        cfg = Config(self.path("c.json"))
        self.assertTrue(cfg.section("control")["device_id"])
        again = Config(self.path("c.json"))
        self.assertEqual(again.section("control")["device_id"], cfg.section("control")["device_id"])


class ControlV5Test(TempDir):
    def _db(self):
        db = Database(self.path("e.db"))
        db.add_exam(
            "期中",
            [{"name": "语文", "room": "第3考场", "start": "09:00", "end": "11:00", "date": "2026-12-05"}],
        )
        return db

    def test_snapshot_v2(self):
        db = self._db()
        cfg = Config(self.path("c.json"))
        snap = control.build_snapshot(cfg, db.path)
        self.assertEqual(snap["version"], 2)
        for key in ("hash", "exams_hash", "ui_hash", "app_version", "exams"):
            self.assertIn(key, snap)
        self.assertTrue(snap["exams"][0]["uid"])
        self.assertEqual(snap["exams"][0]["subjects"][0]["room"], "第3考场")
        db.close()

    def test_apply_ui_only_does_not_touch_db(self):
        db = self._db()
        cfg = Config(self.path("c.json"))

        def boom(_exams):
            raise AssertionError("只改外观时不应写库")

        db.replace_all = boom
        snap = {
            "app": control.APP_TAG,
            "version": 2,
            "hash": "ui-only",
            "ui": {"theme": "light"},
            "exams": db.export_exams(),
            "exams_hash": control._hash(db.export_exams()),
        }
        # 先让 exams_hash 与本地一致
        cfg.section("control")["last_exams_hash"] = snap["exams_hash"]
        ok, msg = control.apply_snapshot(snap, cfg, db)
        self.assertTrue(ok, msg)
        self.assertEqual(cfg.section("ui")["theme"], "light")
        db.close()

    def test_failure_does_not_record_hash(self):
        db = self._db()
        cfg = Config(self.path("c.json"))
        snap = control.build_snapshot(cfg, db.path)

        def boom(_exams):
            raise RuntimeError("database is locked")

        db.replace_all = boom
        ok, msg = control.apply_snapshot(snap, cfg, db)
        self.assertFalse(ok)
        self.assertIn("database is locked", msg)
        self.assertEqual(cfg.section("control").get("last_hash"), "")
        self.assertEqual(cfg.section("control").get("last_exams_hash"), "")
        db.close()

    def test_server_restart_on_token_change(self):
        db = self._db()
        cfg = Config(self.path("c.json"))
        provider = lambda: control.build_snapshot(cfg, db.path)  # noqa: E731
        server = control.ControlServer()
        port = free_port()
        ok, err = server.start(port, "old", provider)
        self.assertTrue(ok, err)
        try:
            snap = control.fetch_snapshot("127.0.0.1:%d" % port, "old", timeout=5)
            self.assertEqual(len(snap["exams"]), 1)
            ok, err = server.start(port, "new", provider)
            self.assertTrue(ok, err)
            control.fetch_snapshot("127.0.0.1:%d" % port, "new", timeout=5)
            with self.assertRaises(Exception):
                control.fetch_snapshot("127.0.0.1:%d" % port, "old", timeout=5)
        finally:
            server.stop()
            db.close()

    def test_clients_and_command(self):
        db = self._db()
        cfg = Config(self.path("c.json"))
        server = control.ControlServer()
        ok, err = server.start(0, "", lambda: control.build_snapshot(cfg, db.path))
        self.assertTrue(ok, err)
        try:
            info = {
                "client_id": "dev-1",
                "name": "一号楼",
                "version": "5.0.0",
                "current_exam": "期中",
                "command_seq": 0,
            }
            snap = control.fetch_snapshot("127.0.0.1:%d" % server.port, "", client_info=info)
            self.assertNotIn("command", snap)
            clients = server.clients_snapshot()
            self.assertEqual(len(clients), 1)
            self.assertEqual(clients[0]["name"], "一号楼")

            server.queue_command("refresh")
            info["command_seq"] = 0
            snap = control.fetch_snapshot("127.0.0.1:%d" % server.port, "", client_info=info)
            self.assertEqual(snap["command"]["action"], "refresh")
            info["command_seq"] = snap["command"]["seq"]
            snap = control.fetch_snapshot("127.0.0.1:%d" % server.port, "", client_info=info)
            self.assertNotIn("command", snap)
        finally:
            server.stop()
            db.close()

    def test_ip_allow(self):
        self.assertTrue(control.ip_allowed("192.168.1.5", ""))
        self.assertTrue(control.ip_allowed("192.168.1.5", "192.168.1.0/24"))
        self.assertFalse(control.ip_allowed("10.0.0.5", "192.168.1.0/24"))


class WeatherV5Test(TempDir):
    def _fetcher(self, location="北京"):
        class Cfg:
            def __init__(self, loc):
                self.data = {"weather_location": loc, "weather_key": "k", "weather_host": "h.example.com"}

            def get(self, key, default=None):
                return self.data.get(key, default)

        fetcher = WeatherFetcher(Cfg(location), cache_path=self.path("w.json"))
        fetcher.calls = []
        return fetcher

    def test_location_change_re_resolves(self):
        fetcher = self._fetcher("北京")

        def request(url, timeout=8):
            fetcher.calls.append(url)
            if "city/lookup" in url:
                loc = "101010100" if "%E5%8C%97%E4%BA%AC" in url else "101999999"
                return {"code": "200", "location": [{"id": loc}]}
            if "/weather/now" in url:
                return {"code": "200", "now": {"temp": "10", "text": "晴", "windDir": "北风", "windScale": "2", "humidity": "40", "obsTime": "2026-12-05T10:00"}}
            return {"code": "200", "now": {"aqi": "50", "category": "优"}}

        fetcher._request = request
        first = fetcher.fetch()
        self.assertEqual(first["temp"], "10")
        fetcher.config.data["weather_location"] = "上海"
        fetcher.fetch()
        lookups = [u for u in fetcher.calls if "city/lookup" in u]
        self.assertEqual(len(lookups), 2)

    def test_offline_cache(self):
        fetcher = self._fetcher()

        def ok_request(url, timeout=8):
            if "city/lookup" in url:
                return {"code": "200", "location": [{"id": "101010100"}]}
            if "/weather/now" in url:
                return {"code": "200", "now": {"temp": "10", "text": "晴", "windDir": "北风", "windScale": "2", "humidity": "40", "obsTime": "2026-12-05T10:00"}}
            return {"code": "200", "now": {"aqi": "50", "category": "优"}}

        fetcher._request = ok_request
        self.assertEqual(fetcher.fetch()["temp"], "10")

        def fail_request(url, timeout=8):
            return {"error": "network down"}

        fetcher._request = fail_request
        data = fetcher.fetch()
        self.assertIn("error", data)
        self.assertEqual((data.get("cached") or {}).get("temp"), "10")


class RuntimeCleanupV5Test(unittest.TestCase):
    def test_only_marked_runtime_dirs_are_removed(self):
        import unittest.mock as mock

        from app import paths

        tmp = tempfile.mkdtemp()
        try:
            ours = os.path.join(tmp, "_MEIours")
            other = os.path.join(tmp, "_MEIother")
            os.makedirs(ours)
            os.makedirs(other)
            with open(os.path.join(ours, paths.RUNTIME_MARKER), "w") as f:
                f.write("x")
            with mock.patch.dict(os.environ, {"LOCALAPPDATA": tmp}):
                with mock.patch.object(paths.sys, "_MEIPASS", os.path.join(tmp, "_MEIcurrent"), create=True):
                    removed = paths.cleanup_stale_runtime()
            self.assertEqual(removed, 1)
            self.assertFalse(os.path.exists(ours))
            self.assertTrue(os.path.exists(other))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class ElevationTest(unittest.TestCase):
    def test_is_admin_returns_bool(self):
        self.assertIsInstance(elevation.is_admin(), bool)

    def test_ensure_admin_starts_elevated_copy(self):
        with mock.patch.object(elevation, "is_admin", return_value=False):
            with mock.patch.object(elevation, "_runas", return_value=42) as runas:
                self.assertFalse(elevation.ensure_admin(["main.py"]))
                self.assertEqual(runas.call_count, 1)
                exe, params = runas.call_args[0]
                self.assertTrue(exe)
                self.assertIn("main.py", params)

    def test_ensure_admin_skips_when_already_admin(self):
        with mock.patch.object(elevation, "is_admin", return_value=True):
            with mock.patch.object(elevation, "_runas") as runas:
                self.assertTrue(elevation.ensure_admin(["main.py"]))
                runas.assert_not_called()

    def test_ensure_admin_falls_back_when_uac_cancelled(self):
        with mock.patch.object(elevation, "is_admin", return_value=False):
            with mock.patch.object(elevation, "_runas", return_value=5):
                self.assertTrue(elevation.ensure_admin(["main.py"]))

    def test_relaunch_command_contains_args(self):
        exe, params = elevation.relaunch_command(["main.py", "--foo", "bar baz"])
        self.assertTrue(exe)
        self.assertIn("main.py", params)
        self.assertIn("--foo", params)
        self.assertIn("bar baz", params)

    def test_touch_stylesheet(self):
        from ui import theme

        pal = theme.palette("dark")
        normal = theme.build_stylesheet(pal, touch=False)
        touch = theme.build_stylesheet(pal, touch=True)
        self.assertNotIn("min-height: 42px", normal)
        self.assertIn("min-height: 42px", touch)
        self.assertIn("18px", touch)


if __name__ == "__main__":
    unittest.main(verbosity=2)
