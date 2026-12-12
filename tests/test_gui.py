"""界面层测试（离屏运行，不需要真实显示器）。

运行：python -m unittest discover -s tests -v
"""

import os
import shutil
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

import ui.dialogs as dialogs  # noqa: E402
import ui.mainwindow as mainwindow  # noqa: E402
from app import control  # noqa: E402
from app.config import Config  # noqa: E402
from app.db import Database  # noqa: E402
from app.lock import hash_pin  # noqa: E402
from ui.clients import ClientsDialog  # noqa: E402
from ui.mainwindow import ExamApp  # noqa: E402

_APP = None
_BOX_CALLS = []


class _FakeBox:
    """测试里避免真实模态框阻塞。"""

    @staticmethod
    def warning(*args, **kwargs):
        _BOX_CALLS.append(("warning", args[2] if len(args) > 2 else ""))
        return 0

    @staticmethod
    def information(*args, **kwargs):
        _BOX_CALLS.append(("information", args[2] if len(args) > 2 else ""))
        return 0

    @staticmethod
    def critical(*args, **kwargs):
        _BOX_CALLS.append(("critical", args[2] if len(args) > 2 else ""))
        return 0

    @staticmethod
    def question(*args, **kwargs):
        return 0


def setUpModule():
    global _APP
    _APP = QApplication.instance() or QApplication([])
    dialogs.QMessageBox = _FakeBox
    mainwindow.QMessageBox = _FakeBox
    dialogs.set_autostart = lambda enabled: (True, "")


class GuiCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cfg = Config(os.path.join(self.tmp, "c.json"))
        self.db = Database(os.path.join(self.tmp, "e.db"))
        _BOX_CALLS.clear()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make_exam(self, name="期中考试"):
        return self.db.add_exam(
            name,
            [
                {"name": "语文", "start": "10:00", "end": "12:00", "date": ""},
                {"name": "数学", "start": "8:30", "end": "9:30", "date": ""},
            ],
        )


class ExamDialogTest(GuiCase):
    def test_add_rows_and_stats(self):
        dlg = dialogs.ExamDialog(None, self.cfg, self.db)
        dlg._add_row("", "A", "08:00", "09:00")
        dlg._add_row("", "B", "10:00", "11:30")
        self.assertEqual(dlg.subj_table.rowCount(), 2)
        self.assertIn("2 科", dlg.stats_label.text())
        self.assertIn("2 小时 30 分", dlg.stats_label.text())

    def test_on_ok_saves_normalized(self):
        dlg = dialogs.ExamDialog(None, self.cfg, self.db)
        dlg.name_edit.setText("新建")
        dlg._add_row("2026年6月7日", "语文", "8点30分", "10点")
        dlg.on_ok()
        self.assertEqual(dlg.result(), QDialog.Accepted)
        exam = self.db.get_exams()[-1]
        subs = self.db.get_subjects(exam["id"])
        self.assertEqual(subs[0]["start_time"], "08:30")
        self.assertEqual(subs[0]["subject_date"], "2026-06-07")

    def test_invalid_row_blocks_save(self):
        dlg = dialogs.ExamDialog(None, self.cfg, self.db)
        dlg.name_edit.setText("坏数据")
        dlg._add_row("", "语文", "abc", "10:00")
        dlg.on_ok()
        self.assertNotEqual(dlg.result(), QDialog.Accepted)
        self.assertEqual(self.db.get_exams(), [])

    def test_cell_editor_not_clipped(self):
        """双击编辑时输入框必须占满行高，否则文字会被上下切掉。"""
        from PySide6.QtWidgets import QLineEdit

        dlg = dialogs.ExamDialog(None, self.cfg, self.db)
        dlg._add_row("", "语文", "08:30", "10:00")
        dlg.show()
        _APP.processEvents()
        row_h = dlg.subj_table.rowHeight(0)
        dlg.subj_table.editItem(dlg.subj_table.item(0, 1))
        _APP.processEvents()
        editor = dlg.subj_table.findChild(QLineEdit)
        self.assertIsNotNone(editor)
        self.assertGreaterEqual(editor.height(), row_h - 2, (editor.height(), row_h))
        dlg.close()

    def test_duplicate_and_delete(self):
        dlg = dialogs.ExamDialog(None, self.cfg, self.db)
        dlg._add_row("", "A", "08:00", "09:00")
        dlg.subj_table.selectRow(0)
        dlg.duplicate_rows()
        self.assertEqual(dlg.subj_table.rowCount(), 2)
        dlg.subj_table.selectRow(0)
        dlg.delete_rows()
        self.assertEqual(dlg.subj_table.rowCount(), 1)

    def test_edit_keeps_rows(self):
        exam_id = self.make_exam()
        dlg = dialogs.ExamDialog(None, self.cfg, self.db, exam=self.db.get_exam(exam_id))
        self.assertEqual(dlg.subj_table.rowCount(), 2)
        dlg.subj_table.item(0, 2).setText("下午2点")
        self.assertEqual(dlg.subj_table.item(0, 2).text(), "14:00")
        dlg.on_ok()
        self.assertEqual(dlg.result(), QDialog.Accepted)
        self.assertEqual(len(self.db.get_subjects(exam_id)), 2)

    def test_batch_parse(self):
        dlg = dialogs.ExamDialog(None, self.cfg, self.db)
        subs, errs = dlg._parse_batch("A1 2026-06-07 09:00 11:30\nA2\nA3")
        self.assertEqual([s["name"] for s in subs], ["A1", "A2", "A3"])
        self.assertEqual(errs, [])
        subs, errs = dlg._parse_batch("A1\nA2 08:30 10:30")
        self.assertEqual([s["name"] for s in subs], ["A2"])
        self.assertEqual(len(errs), 1)


class MainWindowTest(GuiCase):
    def test_display_order_and_visibility(self):
        exam_id = self.make_exam()
        win = ExamApp(self.cfg, self.db)
        win.show()
        _APP.processEvents()
        win.show_display(exam_id)
        _APP.processEvents()
        self.assertEqual([s["name"] for s in win.subjects], ["数学", "语文"])
        self.assertEqual(len(win.subject_rows), 2)
        self.assertTrue(win.clock_label.isVisible())

        self.cfg.set_section(
            "ui", {"show_clock": False, "show_date": False, "show_weather": False,
                   "show_subjects": True}
        )
        win.apply_ui()
        self.assertTrue(win.clock_box.isHidden())
        self.assertTrue(win.weather_card.isHidden())
        self.assertFalse(win.subject_card.isHidden())
        win.close()

    def test_display_title_centered_on_screen(self):
        """考试名称必须相对整屏居中：左右按钮宽度不同、集控角标出现都不能把它挤偏。"""
        from PySide6.QtCore import QPoint

        exam_id = self.make_exam()
        win = ExamApp(self.cfg, self.db)
        win.resize(1100, 700)
        win.show()
        _APP.processEvents()
        win.show_display(exam_id)
        _APP.processEvents()

        def offset():
            pos = win.display_title.mapTo(win, QPoint(0, 0))
            center = pos.x() + win.display_title.width() / 2.0
            return abs(center - win.width() / 2.0)

        self.assertLessEqual(offset(), 2.0)
        win._set_chip("测试", "12:00")   # 显示集控角标后仍然居中
        _APP.processEvents()
        self.assertTrue(win.display_sync_chip.isVisible())
        self.assertLessEqual(offset(), 2.0)
        win.close()

    def test_double_click_enters_display(self):
        """双击信号必须与槽参数匹配：这里曾因 itemDoubleClicked 只有 1 个参数而崩溃。"""
        self.make_exam()
        win = ExamApp(self.cfg, self.db)
        win.show()
        _APP.processEvents()
        self.assertEqual(win.exam_table.columnCount(), 4)
        win.exam_table.cellDoubleClicked.emit(0, 0)
        _APP.processEvents()
        self.assertTrue(win._in_display)
        self.assertIs(win.stack.currentWidget(), win.display_page)
        win.close()

    def test_enter_key_enters_display(self):
        self.make_exam()
        win = ExamApp(self.cfg, self.db)
        win.show()
        _APP.processEvents()
        win.exam_table.enterPressed.emit(0)
        _APP.processEvents()
        self.assertTrue(win._in_display)
        win.close()

    def test_theme_switch(self):
        win = ExamApp(self.cfg, self.db)
        self.cfg.set_section("ui", {"theme": "light", "accent": "#ff6b9a", "font_scale": 1.2})
        win.apply_ui()
        qss = _APP.styleSheet()
        self.assertIn("#ff6b9a", qss)
        self.assertIn("#eef2f8", qss)  # light 主题背景
        win.close()

    def test_settings_save_applies(self):
        win = ExamApp(self.cfg, self.db)
        dlg = dialogs.SettingsDialog(win, self.cfg, win)
        self.assertEqual(dlg.tabs.count(), 5)
        dlg.theme_combo.setCurrentIndex(dlg.theme_combo.findData("green"))
        dlg.mode_combo.setCurrentIndex(dlg.mode_combo.findData("client"))
        dlg.url_edit.setText("192.168.1.10:8765")
        dlg.on_save()
        self.assertEqual(self.cfg.section("ui")["theme"], "green")
        self.assertEqual(self.cfg.section("control")["mode"], "client")
        self.assertEqual(self.cfg.section("control")["client_url"], "192.168.1.10:8765")
        win.close()

    def test_control_server_inside_app(self):
        self.make_exam()
        win = ExamApp(self.cfg, self.db)
        self.cfg.section("control").update({"mode": "server", "server_port": 0, "token": "t0k"})
        win.reconfigure_control()
        self.assertTrue(win.control_server.running)
        snap = control.fetch_snapshot("127.0.0.1:%d" % win.control_server.port, "t0k", timeout=5)
        self.assertEqual(len(snap["exams"]), 1)
        self.assertEqual(win.control_server.requests, 1)
        win.close()

    def test_client_sync_updates_data(self):
        """控制端下发 → 显示端应用（用两个独立配置/库模拟两台机器）。"""
        host_db = Database(os.path.join(self.tmp, "host.db"))
        host_db.add_exam("统一下发", [{"name": "英语", "start": "09:00", "end": "11:00", "date": ""}])
        host_cfg = Config(os.path.join(self.tmp, "host.json"))
        host_cfg.set_section("ui", {"theme": "green", "banner": "某中学"})
        server = control.ControlServer()
        ok, err = server.start(0, "", lambda: control.build_snapshot(host_cfg, host_db.path))
        self.assertTrue(ok, err)

        client_cfg = Config(os.path.join(self.tmp, "client.json"))
        client_db = Database(os.path.join(self.tmp, "client.db"))
        snap = control.fetch_snapshot("127.0.0.1:%d" % server.port, "", timeout=5)
        ok, msg = control.apply_snapshot(snap, client_cfg, client_db)
        self.assertTrue(ok, msg)
        self.assertEqual([e["name"] for e in client_db.get_exams()], ["统一下发"])
        self.assertEqual(client_cfg.section("ui")["banner"], "某中学")
        self.assertEqual(client_cfg.section("ui")["theme"], "green")
        server.stop()
        host_db.close()
        client_db.close()

    def test_app_client_auto_sync(self):
        """主窗口作为显示端：sync_now → 后台线程 → 队列 → 写库。"""
        import time

        host_db = Database(os.path.join(self.tmp, "host2.db"))
        host_db.add_exam("统一下发", [{"name": "英语", "start": "09:00", "end": "11:00", "date": ""}])
        host_cfg = Config(os.path.join(self.tmp, "host2.json"))
        server = control.ControlServer()
        ok, err = server.start(0, "", lambda: control.build_snapshot(host_cfg, host_db.path))
        self.assertTrue(ok, err)

        win = ExamApp(self.cfg, self.db)
        self.cfg.section("control").update(
            {"mode": "client", "client_url": "127.0.0.1:%d" % server.port, "interval": 10}
        )
        win.reconfigure_control()
        win.sync_now()

        deadline = time.time() + 8
        while time.time() < deadline and win._sync_busy:
            _APP.processEvents()
            time.sleep(0.02)
        _APP.processEvents()
        names = [e["name"] for e in self.db.get_exams()]
        self.assertEqual(names, ["统一下发"])
        self.assertEqual(win.sync_chip.text().startswith("集控"), True)
        win.close()
        server.stop()
        host_db.close()


class DisplayV5Test(GuiCase):
    def test_sync_keeps_display_and_uid(self):
        """控制端只改外观时，显示端必须仍停在大屏，且考试 uid 不变。"""
        import time

        exam_id = self.make_exam()
        self.cfg.update({"fullscreen": False})
        host_db = Database(os.path.join(self.tmp, "host-v5.db"))
        host_db.add_exam("期中考试", [{"name": "英语", "start": "09:00", "end": "11:00", "date": ""}])
        host_cfg = Config(os.path.join(self.tmp, "host-v5.json"))
        server = control.ControlServer()
        ok, err = server.start(0, "", lambda: control.build_snapshot(host_cfg, host_db.path))
        self.assertTrue(ok, err)

        win = ExamApp(self.cfg, self.db)
        win.show()
        _APP.processEvents()
        win.show_display(exam_id)
        _APP.processEvents()
        old_uid = win.current_uid
        self.assertTrue(old_uid)

        host_cfg.set_section("ui", {"theme": "light"})
        win.control_conf.update(
            {"mode": "client", "client_url": "127.0.0.1:%d" % server.port, "interval": 10}
        )
        win.reconfigure_control()
        win.sync_now()
        deadline = time.time() + 8
        while time.time() < deadline and win._sync_busy:
            _APP.processEvents()
            time.sleep(0.02)
        _APP.processEvents()
        self.assertTrue(win._in_display)
        self.assertIs(win.stack.currentWidget(), win.display_page)
        # 考试数据没变，uid 必须还在
        exam = self.db.get_exam_by_uid(old_uid)
        self.assertIsNotNone(exam)
        win.close()
        server.stop()
        host_db.close()

    def test_kiosk_hides_chrome(self):
        self.cfg.set_section("ui", {"kiosk": True, "pin_hash": hash_pin("1234")})
        exam_id = self.make_exam()
        win = ExamApp(self.cfg, self.db)
        win.show()
        _APP.processEvents()
        win.show_display(exam_id)
        _APP.processEvents()
        self.assertTrue(win._kiosk_active)
        self.assertTrue(win.display_header.isHidden())
        self.assertEqual(win.cursor().shape(), Qt.BlankCursor)
        win._deactivate_kiosk()
        win.close()

    def test_display_scale_and_notice(self):
        self.cfg.set_section(
            "ui", {"display_scale": "2.0", "notice": "因暴雨下午考试推迟", "fullscreen": False}
        )
        exam_id = self.make_exam()
        win = ExamApp(self.cfg, self.db)
        win.show()
        _APP.processEvents()
        win.show_display(exam_id)
        _APP.processEvents()
        self.assertGreaterEqual(win.subject_rows[0]["name"].font().pointSize(), 28)
        self.assertTrue(win.notice_frame.isVisible())
        self.assertIn("暴雨", win.notice_label.text())
        win.close()

    def test_duplicate_name_friendly(self):
        self.make_exam()
        dlg = dialogs.ExamDialog(None, self.cfg, self.db)
        dlg.name_edit.setText("期中考试")
        dlg._add_row("", "数学", "09:00", "10:00")
        dlg.on_ok()
        self.assertNotEqual(dlg.result(), QDialog.Accepted)
        self.assertTrue(any("已存在" in str(text) for _kind, text in _BOX_CALLS))

    def test_settings_keeps_undecryptable_secret(self):
        import json

        path = os.path.join(self.tmp, "secret.json")
        base = Config(path)
        base.update({"weather_key": "real", "weather_host": "host.example.com"})
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        data["weather_key"] = "enc$v1$AAAA"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        cfg = Config(path)
        dlg = dialogs.SettingsDialog(None, cfg, None)
        dlg.on_save()
        with open(path, encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual(saved["weather_key"], "enc$v1$AAAA")

    def test_pin_dialog(self):
        dlg = dialogs.PinDialog(None)
        dlg.edit.setText("1234")
        dlg._check()
        self.assertEqual(dlg.result(), QDialog.Accepted)
        self.assertEqual(dlg.pin(), "1234")

    def test_clients_dialog_lists_client(self):
        host_db = Database(os.path.join(self.tmp, "clients.db"))
        host_db.add_exam("期中", [{"name": "语文", "start": "09:00", "end": "11:00", "date": ""}])
        host_cfg = Config(os.path.join(self.tmp, "clients.json"))
        server = control.ControlServer()
        ok, err = server.start(0, "", lambda: control.build_snapshot(host_cfg, host_db.path))
        self.assertTrue(ok, err)
        control.fetch_snapshot(
            "127.0.0.1:%d" % server.port,
            "",
            client_info={"client_id": "c1", "name": "三号楼", "version": "5.0.0"},
        )
        dialog = ClientsDialog(None, server, host_db)
        self.assertEqual(dialog.table.rowCount(), 1)
        self.assertEqual(dialog.table.item(0, 1).text(), "三号楼")
        self.assertEqual(dialog.exam_combo.count(), 1)
        dialog.timer.stop()
        dialog.close()
        server.stop()
        host_db.close()


    def test_kiosk_unlock_with_pin(self):
        self.cfg.set_section("ui", {"kiosk": True, "pin_hash": hash_pin("1234")})
        exam_id = self.make_exam()
        win = ExamApp(self.cfg, self.db)
        win.show()
        _APP.processEvents()
        win.show_display(exam_id)
        _APP.processEvents()
        self.assertTrue(win._kiosk_active)

        class FakePin:
            Accepted = QDialog.Accepted

            def __init__(self, *args, **kwargs):
                pass

            def exec(self):
                return QDialog.Accepted

            def pin(self):
                return "1234"

        original = dialogs.PinDialog
        dialogs.PinDialog = FakePin
        try:
            win._request_unlock("main")
        finally:
            dialogs.PinDialog = original
        self.assertFalse(win._kiosk_active)
        self.assertIs(win.stack.currentWidget(), win.main_page)
        win.close()

    def test_remote_command_show(self):
        first = self.make_exam("第一场")
        second = self.db.add_exam("第二场", [{"name": "数学", "start": "09:00", "end": "10:00", "date": ""}])
        win = ExamApp(self.cfg, self.db)
        win.show()
        _APP.processEvents()
        win.show_display(first)
        _APP.processEvents()
        uid = self.db.get_exam(second)["uid"]
        win._handle_command({"seq": 7, "action": "show", "uid": uid})
        _APP.processEvents()
        self.assertEqual(win.current_exam_id, second)
        self.assertEqual(win.control_conf.get("last_command_seq"), 7)
        win.close()

    def test_weather_error_never_leaks_config(self):
        exam_id = self.make_exam()
        win = ExamApp(self.cfg, self.db)
        win.show()
        _APP.processEvents()
        win.show_display(exam_id)
        _APP.processEvents()
        win._apply_weather({"error": "未配置和风天气 API Key（请在设置中填写）"})
        self.assertNotIn("API Key", win.weather_label.text())
        self.assertIn("天气暂不可用", win.weather_label.text())
        cached = {
            "location": "北京",
            "text": "晴",
            "temp": "10",
            "wind_dir": "北风",
            "wind_scale": "2",
            "humidity": "40",
            "aqi": "50",
            "aqi_category": "优",
            "cached_at": "2026-12-05T10:00",
        }
        win._apply_weather({"error": "network down", "cached": cached})
        self.assertIn("10", win.weather_label.text())
        self.assertIn("缓存", win.weather_label.text())
        self.assertNotIn("network down", win.weather_label.text())
        win.close()

    def test_progress_bar_for_running_session(self):
        from datetime import datetime, timedelta

        now = datetime.now()
        start = (now - timedelta(minutes=30)).strftime("%H:%M")
        end = (now + timedelta(minutes=30)).strftime("%H:%M")
        exam_id = self.db.add_exam(
            "进行中",
            [{"name": "语文", "start": start, "end": end, "date": now.strftime("%Y-%m-%d")}],
        )
        win = ExamApp(self.cfg, self.db)
        win.show()
        _APP.processEvents()
        win.show_display(exam_id)
        _APP.processEvents()
        win._update_progress()
        self.assertTrue(win.progress_bar.isVisible())
        self.assertGreater(win.progress_bar.value(), 10)
        self.assertLess(win.progress_bar.value(), 90)
        win.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
