"""主窗口（协调层）：数据读取、计时器、天气/集控后台任务与页面切换。

界面控件分别在 ``ui/exam_list_page.py`` 与 ``ui/display_page.py``；
本文件不再创建大屏/列表的具体控件，只负责把它们和业务状态连起来。
"""

import logging
import os
import queue
import socket
import sqlite3
import sys
import threading
from datetime import datetime

from PySide6.QtCore import QProcess, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox, QStackedWidget

from app import control, schedule
from app.config import Config
from app.db import Database
from app.paths import resource_path
from app.timeutil import exam_date_range, exam_today_status, format_clock, format_date, next_tick_delay
from app.util import as_bool, as_float, as_int
from app.version import APP_NAME, __version__
from app.weather import WeatherFetcher

from . import theme
from .common import apply_theme, build_fonts, display_scale_for, fade_in, load_icon, pick_family
from .display_page import DisplayPage
from .exam_list_page import ExamListPage

WEATHER_REFRESH_SEC = 1200
WEATHER_RETRY_SEC = 60


class ExamApp(QMainWindow):
    def __init__(self, cfg=None, db=None):
        super().__init__()
        self.config = cfg or Config()
        self.db = db or Database()
        self.ui_conf = self.config.section("ui")
        self.control_conf = self.config.section("control")
        self.family = pick_family()
        self.theme_palette = theme.palette(
            self.ui_conf.get("theme"), self.ui_conf.get("accent") or ""
        )
        self.scale = as_float(self.ui_conf.get("font_scale"), 1.0)
        self.display_scale = 1.0
        self.touch_mode = as_bool(self.ui_conf.get("touch_mode"), True)
        self.fonts = None
        self.weather = WeatherFetcher(self.config)
        self.control_server = control.ControlServer()

        self.current_exam_id = None
        self.current_uid = ""
        self.all_subjects = []
        self.subjects = []
        self._in_display = False
        self._closing = False
        self._display_filter_key = None
        self._weather_ok = False
        self._last_sync_error = ""
        self._sync_failures = 0
        self._command_seq = as_int(self.control_conf.get("last_command_seq"), 0)
        self._weather_queue = queue.Queue()
        self._weather_busy = False
        self._weather_fetch_loc = None
        self._sync_queue = queue.Queue()
        self._sync_busy = False
        self._last_deleted = None

        apply_theme(
            QApplication.instance(), self.theme_palette, self.scale, self.family, touch=self.touch_mode
        )
        self.setWindowTitle("%s %s" % (APP_NAME, __version__))
        self.setWindowIcon(load_icon(resource_path("assets", "app.ico")))
        self._normal_size = (
            as_int(self.config.get("window_width"), 1280),
            as_int(self.config.get("window_height"), 800),
        )
        self.resize(*self._normal_size)
        self.setMinimumSize(880, 600)

        self._compute_display_scale()
        self.fonts = build_fonts(self.family, self.scale, self.display_scale)

        # 定时器只创建一次，反复进出大屏时复用
        self.clock_timer = QTimer(self)
        self.clock_timer.setSingleShot(True)
        self.clock_timer.setTimerType(Qt.PreciseTimer)
        self.clock_timer.timeout.connect(self._tick)

        self.weather_poll_timer = QTimer(self)
        self.weather_poll_timer.setInterval(300)
        self.weather_poll_timer.timeout.connect(self._poll_weather)
        self.weather_poll_timer.start()

        self.weather_job_timer = QTimer(self)
        self.weather_job_timer.setSingleShot(True)
        self.weather_job_timer.timeout.connect(self._refresh_weather)

        self.sync_poll_timer = QTimer(self)
        self.sync_poll_timer.setInterval(250)
        self.sync_poll_timer.timeout.connect(self._poll_sync)
        self.sync_poll_timer.start()

        self.sync_job_timer = QTimer(self)
        self.sync_job_timer.setSingleShot(True)
        self.sync_job_timer.timeout.connect(lambda: self.sync_now())

        self._build_stack()
        self._setup_shortcuts()
        self._apply_visibility()
        self._apply_banner()
        self._apply_notice()
        self._update_chrome()
        self.statusBar().showMessage("就绪", 2000)
        if as_bool(self.config.get("fullscreen"), True) or (self.ui_conf.get("screen") or "").strip():
            self._apply_target_screen()
        if as_bool(self.config.get("fullscreen"), True):
            self.showFullScreen()
        if as_bool(self.config.get("auto_enter_display"), False):
            QTimer.singleShot(150, self._auto_enter_display)
        QTimer.singleShot(0, self.reconfigure_control)

    # ------------------------------------------------------------------ 构建界面
    def _build_stack(self):
        self.stack = QStackedWidget(self)
        self.stack.setObjectName("pageStack")
        self.setCentralWidget(self.stack)
        self.list_page = ExamListPage(self.theme_palette, self.fonts, self.touch_mode, self)
        self.display_page = DisplayPage(self.theme_palette, self.fonts, self.touch_mode, self)
        self.main_page = self.list_page
        self.stack.addWidget(self.list_page)
        self.stack.addWidget(self.display_page)

        page = self.list_page
        page.new_requested.connect(self.new_exam)
        page.edit_requested.connect(self.edit_exam)
        page.duplicate_requested.connect(self.duplicate_exam)
        page.delete_requested.connect(self.delete_exam)
        page.enter_requested.connect(self.enter_display)
        page.settings_requested.connect(self.open_settings)
        page.fullscreen_requested.connect(self.toggle_fullscreen)
        page.exit_requested.connect(self.close)
        page.sync_requested.connect(lambda: self.sync_now(True))
        page.clients_requested.connect(self.open_clients)
        page.filter_changed.connect(self.refresh_exam_list)
        page.exam_enter.connect(self._enter_row)

        display = self.display_page
        display.back_requested.connect(self.go_back)
        display.fullscreen_requested.connect(self.toggle_fullscreen)
        display.exit_requested.connect(self.close)

        self.show_main()

    def _setup_shortcuts(self):
        QShortcut(QKeySequence("F11"), self, self.toggle_fullscreen)
        QShortcut(QKeySequence("Escape"), self, self.go_back)
        QShortcut(QKeySequence("F12"), self, self.close)
        QShortcut(QKeySequence("Ctrl+,"), self, self.open_settings)
        QShortcut(QKeySequence("Ctrl+N"), self, self.new_exam)
        QShortcut(QKeySequence("Ctrl+F"), self, self.list_page.focus_filter)
        QShortcut(QKeySequence("Ctrl+Z"), self, self.undo_delete_exam)

    # ------------------------------------------------------------------ 屏幕 / 主题
    def _target_screen(self):
        name = (self.ui_conf.get("screen") or "").strip()
        if name:
            for screen in QApplication.screens():
                if screen.name() == name:
                    return screen
        return self.screen() or QApplication.primaryScreen()

    def _apply_target_screen(self):
        screen = self._target_screen()
        if screen is None:
            return
        try:
            self.setGeometry(screen.geometry())
            handle = self.windowHandle()
            if handle is not None:
                handle.setScreen(screen)
        except Exception:
            logging.debug("切换输出屏幕失败", exc_info=True)

    def _compute_display_scale(self):
        try:
            self.display_scale = display_scale_for(
                self._target_screen(), self.ui_conf.get("display_scale", "auto")
            )
        except Exception:
            self.display_scale = 1.0

    def _refresh_display_style(self):
        """按当前屏幕倍率重建大屏页字体与样式。"""
        self._compute_display_scale()
        self.fonts = build_fonts(self.family, self.scale, self.display_scale)
        self.display_page.apply_style(self.theme_palette, self.fonts, self.touch_mode)

    def apply_ui(self, rebuild_rows=True):
        """设置保存后重新应用主题、字号与模块显隐。"""
        self.ui_conf = self.config.section("ui")
        self.control_conf = self.config.section("control")
        self.theme_palette = theme.palette(
            self.ui_conf.get("theme"), self.ui_conf.get("accent") or ""
        )
        self.scale = max(0.7, min(2.0, as_float(self.ui_conf.get("font_scale"), 1.0)))
        self.touch_mode = as_bool(self.ui_conf.get("touch_mode"), True)
        self._compute_display_scale()
        self.fonts = build_fonts(self.family, self.scale, self.display_scale)
        apply_theme(
            QApplication.instance(), self.theme_palette, self.scale, self.family, touch=self.touch_mode
        )
        self.list_page.apply_style(self.theme_palette, self.fonts)
        self.list_page.apply_touch(self.touch_mode)
        self.display_page.apply_style(self.theme_palette, self.fonts, self.touch_mode)
        self._apply_visibility()
        self._apply_banner()
        self._apply_notice()
        self._update_chrome()
        if self._in_display and rebuild_rows:
            self._display_filter_key = None
            self._refilter_subjects()
            self._update_subject_rows()
            self._update_progress()
        self._update_sync_chip()
        self.refresh_exam_list()
        for w in (self, self.stack, self.list_page, self.display_page):
            w.update()
            w.repaint()

    def _apply_visibility(self):
        self.display_page.apply_visibility(self.ui_conf, self._in_display)

    def _apply_banner(self):
        self.display_page.set_banner(self.ui_conf.get("banner") or "")

    def _apply_notice(self):
        self.display_page.set_notice(self.ui_conf.get("notice") or "")

    def _update_chrome(self):
        fullscreen = self.isFullScreen()
        self.list_page.set_fullscreen_label(fullscreen)
        self.display_page.set_fullscreen_label(fullscreen)

    # ------------------------------------------------------------------ 页面切换
    def go_back(self):
        if self._in_display:
            self.show_main()
            return
        if self.isFullScreen():
            self.toggle_fullscreen()

    def show_main(self):
        self.cancel_clock()
        self.cancel_weather()
        self._in_display = False
        self.stack.setCurrentWidget(self.list_page)
        self._update_chrome()
        fade_in(self.list_page, duration=220)
        self.refresh_exam_list()

    def show_display(self, exam_id):
        exam = self.db.get_exam(exam_id)
        if not exam:
            return
        self._in_display = True
        self.current_exam_id = exam_id
        self.current_uid = exam.get("uid") or ""
        self.all_subjects = self.db.get_subjects(exam_id)
        self._refresh_display_style()
        self.display_page.set_title(exam["name"])
        self._apply_visibility()
        self._apply_banner()
        self._apply_notice()
        self._display_filter_key = None
        self._refilter_subjects()
        if self.isFullScreen():
            self._apply_target_screen()
        self.stack.setCurrentWidget(self.display_page)
        fade_in(self.display_page, duration=300)
        QTimer.singleShot(0, self.display_page.adjust_clock_font)
        QTimer.singleShot(0, self.display_page.elide_labels)
        self.display_page.reset_text_cache()
        self._update_clock()
        self._update_subject_rows()
        self._update_progress()
        self._refresh_weather()
        self._start_clock()
        self._update_chrome()
        self._notify("已进入考试大屏：%s（Esc 返回列表，F11 全屏）" % exam["name"], 4000)

    def toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
            self.resize(*self._normal_size)
        else:
            self._apply_target_screen()
            self.showFullScreen()
        self._update_chrome()
        QTimer.singleShot(0, self.display_page.adjust_clock_font)
        QTimer.singleShot(0, self.display_page.elide_labels)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self.isFullScreen() and not self.isMaximized() and not self.isMinimized():
            self._normal_size = (self.width(), self.height())
        QTimer.singleShot(0, self.display_page.adjust_clock_font)
        QTimer.singleShot(0, self.display_page.elide_labels)
        self._update_chrome()

    # ------------------------------------------------------------------ 时钟 / 摘要
    def _start_clock(self):
        self._schedule_tick()

    def _schedule_tick(self):
        """对齐到下一个整秒（或整分）触发一次，刷新时刻固定落在边界上。"""
        show_seconds = as_bool(self.ui_conf.get("show_seconds"), True)
        delay = next_tick_delay(datetime.now(), show_seconds)
        self.clock_timer.start(max(1, int(delay)))

    def _tick(self):
        if self._closing:
            return
        try:
            self._update_clock()
            self._refresh_display_filter()
            self._update_subject_rows()
            self._update_progress()
        except Exception:
            logging.exception("时钟/状态刷新异常")
        if self._in_display:
            self._schedule_tick()

    def cancel_clock(self):
        t = getattr(self, "clock_timer", None)
        if t:
            t.stop()

    def _update_clock(self):
        if not self._in_display:
            return
        now = datetime.now()
        if as_bool(self.ui_conf.get("show_clock"), True):
            self.display_page.set_clock(
                format_clock(
                    now,
                    as_bool(self.ui_conf.get("clock_24h"), True),
                    as_bool(self.ui_conf.get("show_seconds"), True),
                )
            )
        if as_bool(self.ui_conf.get("show_date"), True):
            self.display_page.set_date(format_date(now))
        self.display_page.set_summary(schedule.summary_text(self.all_subjects, now))

    def _display_summary(self, now=None):
        """兼容旧调用；逻辑在 app.schedule.summary_text。"""
        return schedule.summary_text(self.all_subjects, now)

    # ------------------------------------------------------------------ 科目列表 / 进度
    def _refilter_subjects(self):
        now = datetime.now()
        mode = self.ui_conf.get("display_mode", "all")
        key = (now.date(), mode)
        if key == self._display_filter_key:
            return
        self._display_filter_key = key
        self.subjects = schedule.display_subjects(self.all_subjects, now, mode)
        self.display_page.set_subjects(self.subjects, now)

    def _refresh_display_filter(self):
        if self._in_display:
            self._refilter_subjects()

    def _update_subject_rows(self):
        if self._in_display:
            self.display_page.update_statuses(datetime.now())

    def _update_progress(self):
        if not self._in_display or not as_bool(self.ui_conf.get("progress_bar"), True):
            self.display_page.set_progress(None)
            return
        self.display_page.set_progress(schedule.progress_view(self.all_subjects, datetime.now()))

    # ------------------------------------------------------------------ 天气
    def _refresh_weather(self):
        if self._closing or self._weather_busy or not self._in_display:
            return
        if not as_bool(self.ui_conf.get("show_weather"), True):
            return
        self._weather_busy = True
        self._weather_fetch_loc = self.config.get("weather_location")
        if not self._weather_ok:
            self.display_page.show_weather_loading()
        threading.Thread(target=self._weather_worker, daemon=True).start()

    def _weather_worker(self):
        try:
            data = self.weather.fetch()
        except Exception as e:
            data = {"error": "天气请求异常：%s" % e}
        self._weather_queue.put(data)

    def _poll_weather(self):
        try:
            while True:
                data = self._weather_queue.get_nowait()
                self._apply_weather(data)
        except queue.Empty:
            pass
        except Exception:
            logging.exception("天气展示刷新异常")
            self._weather_busy = False

    def _apply_weather(self, data):
        self._weather_busy = False
        if self._closing:
            return
        errored = bool(data.get("error"))
        if self.config.get("weather_location") != self._weather_fetch_loc:
            self.weather.reset_location()
            self._refresh_weather()
            return
        if not self._in_display:
            return
        self._schedule_weather(errored)
        if errored:
            logging.info("天气获取失败：%s", data.get("error"))
            cached = data.get("cached") or {}
            if cached:
                self.display_page.render_weather(cached, cached=True)
            else:
                self.display_page.show_weather_unavailable()
            return
        self._weather_ok = True
        self.display_page.render_weather(data, cached=False)

    def _schedule_weather(self, errored=False):
        self.weather_job_timer.setInterval((WEATHER_RETRY_SEC if errored else WEATHER_REFRESH_SEC) * 1000)
        self.weather_job_timer.start()

    def cancel_weather(self):
        t = getattr(self, "weather_job_timer", None)
        if t:
            t.stop()

    # ------------------------------------------------------------------ 启动自动进入
    def _auto_enter_display(self):
        now = datetime.now()
        exams = self.db.get_exams()
        grouped = self.db.get_all_subjects()
        best, _state = schedule.pick_exam(exams, grouped, now)
        if best is None:
            best = exams[0] if exams else None
        if best:
            self.show_display(best["id"])

    # ------------------------------------------------------------------ 提示
    def _notify(self, text, ms=5000):
        try:
            self.statusBar().showMessage(text, ms)
        except Exception:
            pass

    # ------------------------------------------------------------------ 考试列表
    def refresh_exam_list(self, select_id=None):
        if select_id is None:
            select_id = self.list_page.selected_exam_id()
        keyword = self.list_page.keyword().strip().lower()
        now = datetime.now()
        all_exams = self.db.get_exams()
        all_subjects = self.db.get_all_subjects()
        rows = []
        for ex in all_exams:
            subs = all_subjects.get(ex["id"], [])
            if keyword:
                haystack = ex["name"].lower() + " " + " ".join(
                    ("%s %s" % (s["name"], s.get("room") or "")).lower() for s in subs
                )
                if keyword not in haystack:
                    continue
            status = exam_today_status(subs, now) if subs else "未安排"
            rows.append(
                {
                    "id": ex["id"],
                    "name": ex["name"],
                    "date_range": exam_date_range(subs),
                    "count": ex["subj_count"],
                    "status": status,
                }
            )
        self.list_page.populate(rows, len(all_exams), select_id)

    def _enter_row(self, row):
        exam_id = self.list_page.exam_id_at(row)
        if exam_id is not None:
            self.show_display(exam_id)

    def _selected_exam_id(self):
        return self.list_page.selected_exam_id()

    def new_exam(self):
        from .dialogs import ExamDialog

        dlg = ExamDialog(self, self.config, self.db)
        if dlg.exec() == ExamDialog.Accepted:
            self.refresh_exam_list(select_id=getattr(dlg, "saved_exam_id", None))
            self._notify("已新建考试：%s" % dlg.name_edit.text().strip())

    def edit_exam(self):
        from .dialogs import ExamDialog

        exam_id = self._selected_exam_id()
        if exam_id is None:
            QMessageBox.information(self, "提示", "请先选择要修改的考试")
            return
        dlg = ExamDialog(self, self.config, self.db, exam=self.db.get_exam(exam_id))
        if dlg.exec() == ExamDialog.Accepted:
            self.refresh_exam_list(select_id=getattr(dlg, "saved_exam_id", None) or exam_id)
            self._notify("已保存修改：%s" % dlg.name_edit.text().strip())

    def duplicate_exam(self):
        exam_id = self._selected_exam_id()
        if exam_id is None:
            QMessageBox.information(self, "提示", "请先选择要复制的考试")
            return
        exam = self.db.get_exam(exam_id)
        if not exam:
            return
        subjects = self.db.get_subjects(exam_id)
        base = exam["name"] + " 副本"
        name, i = base, 2
        existing = {e["name"] for e in self.db.get_exams()}
        while name in existing:
            name = "%s %d" % (base, i)
            i += 1
        new_id = self.db.add_exam(
            name,
            [
                {
                    "name": s["name"],
                    "room": s.get("room") or "",
                    "start": s["start_time"],
                    "end": s["end_time"],
                    "date": s["subject_date"] or "",
                    "note": s.get("note") or "",
                }
                for s in subjects
            ],
        )
        self.refresh_exam_list(select_id=new_id)
        self._notify("已复制为「%s」，可直接修改" % name)

    def delete_exam(self):
        exam_id = self._selected_exam_id()
        if exam_id is None:
            QMessageBox.information(self, "提示", "请先选择要删除的考试")
            return
        exam = self.db.get_exam(exam_id)
        if not exam:
            return
        subjects = self.db.get_subjects(exam_id)
        if (
            QMessageBox.question(
                self,
                "确认删除",
                "确定删除考试“%s”吗？\n\n删除后可以在主界面按 Ctrl+Z 撤销。"
                % exam["name"],
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return
        old_row = self.list_page.exam_table.currentRow()
        self._last_deleted = {"exam": dict(exam), "subjects": [dict(s) for s in subjects], "row": old_row}
        self.db.delete_exam(exam_id)
        self.refresh_exam_list()
        self.list_page.select_after_delete(old_row)
        self._notify("已删除「%s」 · 按 Ctrl+Z 可撤销" % exam["name"], 8000)

    def undo_delete_exam(self):
        if not self._last_deleted:
            self._notify("没有可撤销的删除操作", 2500)
            return
        record = self._last_deleted
        exam = record["exam"]
        subjects = [
            {
                "name": s["name"],
                "room": s.get("room") or "",
                "start": s["start_time"],
                "end": s["end_time"],
                "date": s["subject_date"] or "",
                "note": s.get("note") or "",
            }
            for s in record["subjects"]
        ]
        try:
            new_id = self.db.add_exam(exam["name"], subjects, uid=exam.get("uid") or None)
        except sqlite3.IntegrityError:
            QMessageBox.warning(self, "无法撤销", "已经存在同名考试「%s」，请先重命名后再试。" % exam["name"])
            return
        except Exception as e:
            QMessageBox.critical(self, "撤销失败", "恢复考试失败：%s" % e)
            return
        self._last_deleted = None
        self.refresh_exam_list(select_id=new_id)
        self._notify("已恢复「%s」" % exam["name"])

    def enter_display(self):
        exam_id = self._selected_exam_id()
        if exam_id is None:
            QMessageBox.information(self, "提示", "请先选择一场考试")
            return
        self.show_display(exam_id)

    def open_settings(self):
        from .dialogs import SettingsDialog

        dlg = SettingsDialog(self, self.config, self)
        if dlg.exec() == SettingsDialog.Accepted:
            self.apply_ui()
            self.reconfigure_control()
            self._notify("设置已保存并生效")

    def open_clients(self):
        from .clients import ClientsDialog

        ClientsDialog(self, self.control_server, self.db).exec()

    # ------------------------------------------------------------------ 集控
    def _control_provider(self):
        return control.build_snapshot(self.config, self.db.path)

    def start_control_server(self):
        mode = self.control_conf.get("mode", "standalone")
        if mode != "server":
            return False, "当前不是控制端模式"
        ok, err = self.control_server.start(
            self.control_conf.get("server_port", 8765),
            self.control_conf.get("token", ""),
            self._control_provider,
            allow_ips=self.control_conf.get("allow_ips", ""),
            signature=as_bool(self.control_conf.get("signature"), True),
        )
        self._update_sync_chip()
        return ok, err

    def stop_control_server(self):
        self.control_server.stop()
        self._update_sync_chip()

    def reconfigure_control(self):
        mode = self.control_conf.get("mode", "standalone")
        if mode == "server":
            ok, err = self.start_control_server()
            if not ok:
                logging.warning("集控服务启动失败：%s", err)
        else:
            self.stop_control_server()
        self.sync_job_timer.stop()
        if mode == "client":
            self._sync_failures = 0
            self.sync_job_timer.start(max(10, as_int(self.control_conf.get("interval"), 60)) * 1000)
            QTimer.singleShot(800, self.sync_now)
        self._update_sync_chip()

    def _client_info(self):
        name = (self.control_conf.get("client_name") or "").strip() or socket.gethostname()
        current = ""
        if self.current_exam_id:
            exam = self.db.get_exam(self.current_exam_id)
            if exam:
                current = exam["name"]
        return {
            "client_id": self.control_conf.get("device_id") or "",
            "name": name,
            "version": __version__,
            "current_exam": current,
            "last_error": self._last_sync_error,
            "command_seq": self._command_seq,
        }

    def sync_now(self, manual=False):
        if self._closing:
            return
        if self.control_conf.get("mode") != "client":
            if manual:
                QMessageBox.information(self, "提示", "请先在设置中把本机设为“显示端（从控制端同步）”")
            return
        if self._sync_busy:
            if manual:
                self._notify("正在同步中，请稍候…", 2000)
            return
        url = (self.control_conf.get("client_url") or "").strip()
        if not url:
            if manual:
                QMessageBox.information(self, "提示", "请先填写控制端地址，如 192.168.1.10:8765")
            return
        self._sync_busy = True
        if manual:
            self._notify("正在同步…", 2000)
        info = self._client_info()
        threading.Thread(
            target=self._sync_worker,
            args=(url, self.control_conf.get("token") or "", info),
            daemon=True,
        ).start()

    def _sync_worker(self, url, token, info):
        try:
            snap = control.fetch_snapshot(url, token, client_info=info)
            self._sync_queue.put((True, snap))
        except Exception as e:
            self._sync_queue.put((False, str(e)))

    def _poll_sync(self):
        try:
            while True:
                ok, payload = self._sync_queue.get_nowait()
                self._apply_sync(ok, payload)
        except queue.Empty:
            pass
        except Exception:
            logging.exception("集控同步结果处理异常")
            self._sync_busy = False
            self._schedule_next_sync(failed=True)

    def _schedule_next_sync(self, failed=False):
        if self._closing or self.control_conf.get("mode") != "client":
            return
        base = max(10, as_int(self.control_conf.get("interval"), 60))
        if failed:
            self._sync_failures = min(self._sync_failures + 1, 4)
            delay = min(300, base * (2 ** self._sync_failures))
        else:
            self._sync_failures = 0
            delay = base
        self.sync_job_timer.start(int(delay * 1000))

    def _apply_sync(self, ok, payload):
        self._sync_busy = False
        if self._closing:
            return
        if not ok:
            self._last_sync_error = str(payload)
            self._set_chip("同步失败", self._last_sync_error)
            logging.warning("集控同步失败：%s", payload)
            self._schedule_next_sync(failed=True)
            return
        snap = payload if isinstance(payload, dict) else {}
        command = snap.get("command")
        snap_hash = snap.get("hash") or ""
        if snap_hash and snap_hash == (self.control_conf.get("last_hash") or ""):
            self._set_chip("已是最新", "")
            self._handle_command(command)
            self._last_sync_error = ""
            if not self._closing:
                self._schedule_next_sync()
            return
        try:
            ok2, msg = control.apply_snapshot(snap, self.config, self.db)
        except Exception as e:
            logging.exception("应用集控下发失败")
            ok2, msg = False, str(e)
        if not ok2:
            self._last_sync_error = msg
            self._set_chip("同步失败", msg)
            self._schedule_next_sync(failed=True)
            return
        self._last_sync_error = ""
        self.ui_conf = self.config.section("ui")
        self.control_conf = self.config.section("control")
        self.apply_ui()
        self._set_chip("已同步", self.control_conf.get("last_sync", ""))
        handled = self._handle_command(command)
        if self._closing:
            return
        if self._in_display and not handled:
            exam = self.db.get_exam_by_uid(self.current_uid)
            if exam:
                self.show_display(exam["id"])
            else:
                self.show_main()
        self._schedule_next_sync()

    def _handle_command(self, command):
        """执行远程命令；返回 True 表示已经主动改变了大屏内容。"""
        if not isinstance(command, dict):
            return False
        try:
            seq = int(command.get("seq") or 0)
        except (TypeError, ValueError):
            seq = 0
        if seq <= self._command_seq:
            return False
        action = command.get("action") or ""
        self._command_seq = seq
        self.control_conf["last_command_seq"] = seq
        self.config.save()
        if action == "reload":
            self._restart_self()
            return True
        if action == "refresh":
            if self._in_display and self.current_exam_id:
                self.show_display(self.current_exam_id)
            else:
                self.refresh_exam_list()
            return True
        if action == "show":
            exam = self.db.get_exam_by_uid(command.get("uid") or "")
            if exam:
                self.show_display(exam["id"])
                return True
        return False

    def _restart_self(self):
        logging.info("收到远程重载命令，准备重启")
        self.config.save()
        if getattr(sys, "frozen", False):
            inner = 'timeout /t 2 >nul & start "" "%s"' % sys.executable
        else:
            script = os.path.abspath(sys.argv[0])
            inner = 'timeout /t 2 >nul & start "" "%s" "%s"' % (sys.executable, script)
        try:
            QProcess.startDetached("cmd", ["/c", inner])
        except Exception:
            logging.exception("重启自身失败")
        self.close()

    def _chips(self):
        return (self.list_page.sync_chip, self.display_page.display_sync_chip)

    def _set_chip(self, title, detail=""):
        text = "集控 · %s" % title
        if detail:
            text += " " + str(detail)[:24]
        for chip in self._chips():
            chip.setText(text)
            chip.setToolTip(str(detail))
            chip.setVisible(True)

    def _update_sync_chip(self):
        mode = self.control_conf.get("mode", "standalone")
        for chip in self._chips():
            if mode == "client":
                last = self.control_conf.get("last_sync") or ""
                if self._last_sync_error:
                    chip.setText("集控 · 同步失败")
                    chip.setToolTip(self._last_sync_error)
                else:
                    chip.setText("集控 · " + ("已同步 " + last[11:16] if last else "等待同步"))
                    chip.setToolTip(last)
                chip.setVisible(True)
            elif mode == "server":
                if self.control_server.running:
                    chip.setText(
                        "集控 · 控制端 %s"
                        % (self.control_server.port or self.control_conf.get("server_port"))
                    )
                    chip.setToolTip("在线大屏：%d" % len(self.control_server.clients_snapshot()))
                else:
                    chip.setText("集控 · 控制端启动失败")
                    chip.setToolTip(self.control_server.last_error or "端口被占用？")
                chip.setVisible(True)
            else:
                chip.setVisible(False)
        self.list_page.set_mode_controls(mode == "client", mode == "server")

    # ------------------------------------------------------------------ 关闭
    def closeEvent(self, event):
        self._closing = True
        self.cancel_clock()
        self.cancel_weather()
        self.weather_poll_timer.stop()
        self.sync_poll_timer.stop()
        self.sync_job_timer.stop()
        self.control_server.stop()
        try:
            w, h = self._normal_size
            if w > 0 and h > 0:
                self.config.update({"window_width": int(w), "window_height": int(h)})
        except Exception:
            logging.exception("保存窗口尺寸失败")
        self.db.close()
        super().closeEvent(event)
