"""主窗口：考试列表 + 大屏展示 + 无人值守 + 集控（服务端 / 客户端 / 看板）。"""

import logging
import os
import queue
import socket
import sys
import threading
from datetime import datetime

from PySide6.QtCore import QProcess, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app import control, schedule
from app.config import Config
from app.db import Database
from app.lock import verify_pin
from app.paths import resource_path
from app.power import allow_sleep, prevent_sleep
from app.timeutil import (
    exam_date_range,
    exam_today_status,
    format_clock,
    format_date,
    next_occurrence,
    next_tick_delay,
    parse_minutes,
    session_state,
    subject_status,
    subject_window,
)
from app.util import as_bool, as_float, as_int
from app.version import APP_NAME, __version__
from app.weather import WeatherFetcher

from . import theme
from .common import (
    MarqueeLabel,
    apply_theme,
    display_scale_for,
    fade_in,
    load_icon,
    make_button,
    pick_family,
    polish,
    pulse,
)

WEATHER_REFRESH_SEC = 1200
WEATHER_RETRY_SEC = 60


def format_minutes(minutes):
    """把分钟数写成“1 小时 10 分 / 25 分钟”。"""
    try:
        minutes = max(int(minutes), 0)
    except (TypeError, ValueError):
        return "-"
    if minutes <= 0:
        return "不到 1 分钟"
    if minutes < 60:
        return "%d 分钟" % minutes
    return "%d 小时 %02d 分" % (minutes // 60, minutes % 60)


class ExamTable(QTableWidget):
    """考试列表：回车进入大屏（双击由 cellDoubleClicked 处理）。"""

    enterPressed = Signal(int)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            row = self.currentRow()
            if row >= 0:
                self.enterPressed.emit(row)
                return
        super().keyPressEvent(event)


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
        self.weather = WeatherFetcher(self.config)
        self.control_server = control.ControlServer()

        self.current_exam_id = None
        self.current_uid = ""
        self.all_subjects = []
        self.subjects = []
        self.subject_rows = []
        self._in_display = False
        self._kiosk_active = False
        self._allow_close = False
        self._closing = False
        self._display_filter_key = None
        self._last_clock_text = ""
        self._last_date_text = ""
        self._last_summary_text = ""
        self._last_weather_at = None
        self._weather_ok = False
        self._last_sync_error = ""
        self._sync_failures = 0
        self._command_seq = as_int(self.control_conf.get("last_command_seq"), 0)
        self._weather_queue = queue.Queue()
        self._weather_busy = False
        self._weather_fetch_loc = None
        self._sync_queue = queue.Queue()
        self._sync_busy = False
        self._display_title_full = ""

        apply_theme(QApplication.instance(), self.theme_palette, self.scale, self.family)
        self.setWindowTitle("%s %s" % (APP_NAME, __version__))
        self.setWindowIcon(load_icon(resource_path("assets", "app.ico")))
        self._normal_size = (
            as_int(self.config.get("window_width"), 1280),
            as_int(self.config.get("window_height"), 800),
        )
        self.resize(*self._normal_size)
        self.setMinimumSize(880, 600)

        self._compute_display_scale()
        self._setup_fonts()
        self._setup_shortcuts()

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

        self.auto_timer = QTimer(self)
        self.auto_timer.setInterval(2000)
        self.auto_timer.timeout.connect(self._auto_follow_tick)
        self.auto_timer.start()

        self._build_stack()
        self._apply_visibility()
        self._apply_fonts()
        if as_bool(self.config.get("fullscreen"), True) or (self.ui_conf.get("screen") or "").strip():
            self._apply_target_screen()

        if as_bool(self.config.get("fullscreen"), True):
            self.showFullScreen()
        if as_bool(self.config.get("auto_enter_display"), False):
            QTimer.singleShot(150, self._auto_enter_display)
        QTimer.singleShot(0, self.reconfigure_control)
        self._update_chrome()

    # ------------------------------------------------------------------ 字体 / 快捷键
    @staticmethod
    def _font(family, pt, bold=False):
        fnt = QFont(family)
        fnt.setPointSize(max(6, int(round(pt))))
        fnt.setBold(bold)
        return fnt

    def _setup_fonts(self):
        def f(pt, bold=False):
            return self._font(self.family, pt * self.scale, bold)

        ds = max(0.6, self.display_scale)
        self.title_font = f(20, True)
        self.body_font = f(12)
        self.body_bold_font = f(13, True)
        self.small_font = f(10)

        self.display_title_font = f(20 * ds, True)
        self.banner_font = f(13 * ds, True)
        self.summary_font = f(14 * ds, True)
        self.weather_font = f(14 * ds)
        self.weather_title_font = f(11 * ds, True)
        self.subject_title_font = f(11 * ds, True)
        self.subject_name_font = f(15 * ds, True)
        self.subject_time_font = f(11 * ds)
        self.subject_note_font = f(10 * ds)
        self.status_font = f(11 * ds)
        self.clock_date_font = f(14 * ds)
        self.notice_font = f(12 * ds)

    def _apply_fonts(self):
        for widget, font in (
            (self.title_label, self.title_font),
            (self.tip_label, self.small_font),
            (self.filter_edit, self.body_font),
            (self.count_label, self.small_font),
            (self.display_title, self.display_title_font),
            (self.banner_label, self.banner_font),
            (self.summary_label, self.summary_font),
            (self.clock_date_label, self.clock_date_font),
            (self.weather_label, self.weather_font),
            (self.weather_title, self.weather_title_font),
            (self.subject_title, self.subject_title_font),
            (self.notice_label, self.notice_font),
        ):
            widget.setFont(font)
        self.notice_label.refresh()
        for row in self.subject_rows:
            row["name"].setFont(self.subject_name_font)
            row["time"].setFont(self.subject_time_font)
            row["status"].setFont(self.status_font)
            if row.get("note") is not None:
                row["note"].setFont(self.subject_note_font)
        self._adjust_clock_font()
        self._elide_labels()

    def _setup_shortcuts(self):
        QShortcut(QKeySequence("F11"), self, self.toggle_fullscreen)
        QShortcut(QKeySequence("Escape"), self, self.go_back)
        QShortcut(QKeySequence("F12"), self, self.request_close)
        QShortcut(QKeySequence("Ctrl+,"), self, self._shortcut_settings)
        QShortcut(QKeySequence("Ctrl+N"), self, self._shortcut_new_exam)

    def _shortcut_settings(self):
        if self._kiosk_active:
            self._request_unlock("settings")
            return
        self.open_settings()

    def _shortcut_new_exam(self):
        if self._kiosk_active:
            self._request_unlock("new")
            return
        self.new_exam()

    # ------------------------------------------------------------------ 构建界面
    def _build_stack(self):
        self.stack = QStackedWidget(self)
        self.stack.setObjectName("pageStack")
        self.setCentralWidget(self.stack)
        self.main_page = self._build_main_page()
        self.display_page = self._build_display_page()
        self.stack.addWidget(self.main_page)
        self.stack.addWidget(self.display_page)
        self.show_main()

    def _build_main_page(self):
        page = QWidget()
        root = QVBoxLayout(page)
        root.setContentsMargins(28, 18, 28, 18)
        root.setSpacing(12)

        header = QHBoxLayout()
        self.title_label = QLabel(APP_NAME)
        self.title_label.setFont(self.title_font)
        self.title_label.setStyleSheet("color: %s;" % self.theme_palette["accent"])
        header.addWidget(self.title_label, 1)
        self.sync_chip = QLabel("")
        self.sync_chip.setObjectName("chip")
        self.sync_chip.setVisible(False)
        header.addWidget(self.sync_chip)
        self.clients_btn = make_button("在线大屏", self.open_clients)
        self.clients_btn.setVisible(False)
        header.addWidget(self.clients_btn)
        self.sync_btn = make_button("同步", lambda: self.sync_now(True))
        self.sync_btn.setVisible(False)
        header.addWidget(self.sync_btn)
        header.addWidget(make_button("设置", self.open_settings))
        header.addWidget(make_button("全屏", self.toggle_fullscreen))
        header.addWidget(make_button("退出", self.request_close, danger=True))
        root.addLayout(header)

        self.tip_label = QLabel(
            "双击考试可直接进入大屏 · 可选行后按 Enter 进入 · F11 全屏 · Esc 返回 · F12 退出"
        )
        self.tip_label.setFont(self.small_font)
        self.tip_label.setStyleSheet("color: %s;" % self.theme_palette["fg_dim"])
        root.addWidget(self.tip_label)

        filter_row = QHBoxLayout()
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("筛选考试 / 科目 / 考场…")
        self.filter_edit.setFont(self.body_font)
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.textChanged.connect(self.refresh_exam_list)
        filter_row.addWidget(self.filter_edit, 1)
        self.count_label = QLabel("")
        self.count_label.setFont(self.small_font)
        self.count_label.setStyleSheet("color: %s;" % self.theme_palette["fg_dim"])
        filter_row.addWidget(self.count_label)
        root.addLayout(filter_row)

        self.exam_table = ExamTable(0, 4)
        self.exam_table.setHorizontalHeaderLabels(["考试名称", "考试日期", "科目数", "今日状态"])
        self.exam_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.exam_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.exam_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.exam_table.setShowGrid(False)
        self.exam_table.verticalHeader().setVisible(False)
        self.exam_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for col, wd in ((1, 130), (2, 90), (3, 130)):
            self.exam_table.horizontalHeader().setSectionResizeMode(col, QHeaderView.Fixed)
            self.exam_table.setColumnWidth(col, wd)
        self.exam_table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.exam_table.cellDoubleClicked.connect(self._on_exam_double_clicked)
        self.exam_table.enterPressed.connect(self._on_exam_enter)
        root.addWidget(self.exam_table, 1)

        btns = QHBoxLayout()
        btns.addWidget(make_button("新建考试", self.new_exam, accent=True))
        btns.addWidget(make_button("修改考试", self.edit_exam))
        btns.addWidget(make_button("复制考试", self.duplicate_exam))
        btns.addWidget(make_button("删除考试", self.delete_exam, danger=True))
        btns.addStretch(1)
        btns.addWidget(make_button("进入考试大屏", self.enter_display, accent=True))
        root.addLayout(btns)
        return page

    def _build_display_page(self):
        page = QWidget()
        root = QVBoxLayout(page)
        root.setContentsMargins(20, 14, 20, 16)
        root.setSpacing(8)

        self.display_header = QWidget()
        header = QHBoxLayout(self.display_header)
        header.setContentsMargins(0, 0, 0, 0)
        header.addWidget(make_button("← 返回考试列表", self.go_back))
        header.addStretch(1)
        self.display_sync_chip = QLabel("")
        self.display_sync_chip.setObjectName("chip")
        self.display_sync_chip.setVisible(False)
        header.addWidget(self.display_sync_chip)
        header.addWidget(make_button("全屏", self.toggle_fullscreen))
        header.addWidget(make_button("退出", self.request_close, danger=True))
        root.addWidget(self.display_header)

        # 标题单独占一行、铺满整页宽度居中，避免被左右按钮挤偏
        self.banner_label = QLabel("")
        self.banner_label.setFont(self.banner_font)
        self.banner_label.setStyleSheet("color: %s;" % self.theme_palette["accent"])
        self.banner_label.setAlignment(Qt.AlignCenter)
        self.banner_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.banner_label.setVisible(False)
        root.addWidget(self.banner_label)

        self.display_title = QLabel("")
        self.display_title.setTextFormat(Qt.PlainText)
        self.display_title.setFont(self.display_title_font)
        self.display_title.setStyleSheet("color: %s;" % self.theme_palette["accent"])
        self.display_title.setAlignment(Qt.AlignCenter)
        self.display_title.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        root.addWidget(self.display_title)

        self.summary_label = QLabel("")
        self.summary_label.setTextFormat(Qt.PlainText)
        self.summary_label.setFont(self.summary_font)
        self.summary_label.setStyleSheet("color: %s;" % self.theme_palette["hot"])
        self.summary_label.setAlignment(Qt.AlignCenter)
        self.summary_label.setWordWrap(True)
        root.addWidget(self.summary_label)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFixedHeight(18)
        self.progress_bar.setVisible(False)
        root.addWidget(self.progress_bar)

        self.notice_frame = QFrame()
        self.notice_frame.setObjectName("notice")
        nl = QHBoxLayout(self.notice_frame)
        nl.setContentsMargins(14, 0, 14, 0)
        self.notice_label = MarqueeLabel("")
        self.notice_label.set_color(self.theme_palette["accent"])
        nl.addWidget(self.notice_label)
        self.notice_frame.setVisible(False)
        root.addWidget(self.notice_frame)

        content = QHBoxLayout()
        content.setSpacing(20)

        self.clock_box = QWidget()
        cl = QVBoxLayout(self.clock_box)
        cl.setSpacing(8)
        cl.addStretch(1)
        self.clock_label = QLabel("00:00:00")
        self.clock_label.setAlignment(Qt.AlignCenter)
        self.clock_label.setStyleSheet("color: %s;" % self.theme_palette["fg"])
        cl.addWidget(self.clock_label)
        self.clock_date_label = QLabel("")
        self.clock_date_label.setFont(self.clock_date_font)
        self.clock_date_label.setAlignment(Qt.AlignCenter)
        self.clock_date_label.setStyleSheet("color: %s;" % self.theme_palette["fg_dim"])
        cl.addWidget(self.clock_date_label)
        cl.addStretch(1)
        content.addWidget(self.clock_box, 5)

        self.right_col = QWidget()
        rl = QVBoxLayout(self.right_col)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(16)

        self.weather_card = QFrame()
        self.weather_card.setObjectName("card")
        wl = QVBoxLayout(self.weather_card)
        wl.setContentsMargins(22, 16, 22, 16)
        self.weather_title = QLabel("实时天气")
        self.weather_title.setFont(self.weather_title_font)
        self.weather_title.setStyleSheet("color: %s;" % self.theme_palette["accent"])
        wl.addWidget(self.weather_title)
        self.weather_label = QLabel("")
        self.weather_label.setTextFormat(Qt.PlainText)
        self.weather_label.setFont(self.weather_font)
        self.weather_label.setWordWrap(True)
        self.weather_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        wl.addWidget(self.weather_label)
        rl.addWidget(self.weather_card)

        self.subject_card = QFrame()
        self.subject_card.setObjectName("card")
        sl = QVBoxLayout(self.subject_card)
        sl.setContentsMargins(18, 16, 18, 16)
        self.subject_title = QLabel("考试科目")
        self.subject_title.setFont(self.subject_title_font)
        self.subject_title.setStyleSheet("color: %s;" % self.theme_palette["accent"])
        sl.addWidget(self.subject_title)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; }")
        inner = QWidget()
        self.subject_list_layout = QVBoxLayout(inner)
        self.subject_list_layout.setContentsMargins(0, 4, 6, 4)
        self.subject_list_layout.setSpacing(8)
        self.subject_list_layout.addStretch(1)
        scroll.setWidget(inner)
        sl.addWidget(scroll, 1)
        rl.addWidget(self.subject_card, 1)
        content.addWidget(self.right_col, 4)

        root.addLayout(content, 1)
        return page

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

    def apply_ui(self, rebuild_rows=True):
        """设置保存后重新应用主题、字号与模块显隐。"""
        self.ui_conf = self.config.section("ui")
        self.control_conf = self.config.section("control")
        self.theme_palette = theme.palette(
            self.ui_conf.get("theme"), self.ui_conf.get("accent") or ""
        )
        self.scale = max(0.7, min(2.0, as_float(self.ui_conf.get("font_scale"), 1.0)))
        self._compute_display_scale()
        apply_theme(QApplication.instance(), self.theme_palette, self.scale, self.family)
        self._setup_fonts()
        self._apply_fonts()
        self._restyle_labels()
        self._apply_visibility()
        self._apply_banner()
        self._apply_notice()
        self._update_chrome()
        if self._in_display:
            if as_bool(self.ui_conf.get("kiosk"), False):
                self._activate_kiosk()
            else:
                self._deactivate_kiosk()
            if rebuild_rows:
                self._display_filter_key = None
                self._refilter_subjects()
                self._update_subject_rows()
                self._update_progress()
        self._update_sync_chip()
        self.refresh_exam_list()
        for w in (self, self.stack, self.main_page, self.display_page):
            w.update()
            w.repaint()

    def _restyle_labels(self):
        p = self.theme_palette
        self.title_label.setStyleSheet("color: %s;" % p["accent"])
        self.tip_label.setStyleSheet("color: %s;" % p["fg_dim"])
        self.count_label.setStyleSheet("color: %s;" % p["fg_dim"])
        self.display_title.setStyleSheet("color: %s;" % p["accent"])
        self.banner_label.setStyleSheet("color: %s;" % p["accent"])
        self.summary_label.setStyleSheet("color: %s;" % p["hot"])
        self.clock_label.setStyleSheet("color: %s;" % p["fg"])
        self.clock_date_label.setStyleSheet("color: %s;" % p["fg_dim"])
        self.weather_title.setStyleSheet("color: %s;" % p["accent"])
        self.subject_title.setStyleSheet("color: %s;" % p["accent"])
        self.notice_label.set_color(p["accent"])

    def _apply_visibility(self):
        show_clock = as_bool(self.ui_conf.get("show_clock"), True)
        show_date = as_bool(self.ui_conf.get("show_date"), True)
        show_weather = as_bool(self.ui_conf.get("show_weather"), True)
        show_subjects = as_bool(self.ui_conf.get("show_subjects"), True)
        self.clock_label.setVisible(show_clock)
        self.clock_date_label.setVisible(show_date)
        self.clock_box.setVisible(show_clock or show_date)
        self.weather_card.setVisible(show_weather)
        self.subject_card.setVisible(show_subjects)
        self.right_col.setVisible(show_weather or show_subjects)
        self.summary_label.setVisible(True)
        self.progress_bar.setVisible(
            as_bool(self.ui_conf.get("progress_bar"), True) and self._in_display
        )

    def _apply_banner(self):
        banner = (self.ui_conf.get("banner") or "").strip()
        self.banner_label.setText(banner)
        self.banner_label.setVisible(bool(banner))

    def _apply_notice(self):
        notice = (self.ui_conf.get("notice") or "").strip()
        self.notice_label.set_text(notice)
        self.notice_frame.setVisible(bool(notice))

    def _update_chrome(self):
        hide = self._in_display and (
            self._kiosk_active or self.isFullScreen() or self.isMaximized()
        )
        self.display_header.setVisible(not hide)

    # ------------------------------------------------------------------ 页面切换
    def go_back(self):
        if self._kiosk_active:
            self._request_unlock("main")
            return
        if self._in_display:
            self.show_main()
            return
        if self.isFullScreen():
            self.toggle_fullscreen()

    def show_main(self):
        self.cancel_clock()
        self.cancel_weather()
        self._deactivate_kiosk()
        self._in_display = False
        self.stack.setCurrentWidget(self.main_page)
        self._update_chrome()
        fade_in(self.main_page, duration=220)
        self.refresh_exam_list()

    def show_display(self, exam_id):
        exam = self.db.get_exam(exam_id)
        if not exam:
            return
        self._in_display = True
        self.current_exam_id = exam_id
        self.current_uid = exam.get("uid") or ""
        self.all_subjects = self.db.get_subjects(exam_id)
        title = exam["name"]
        self._display_title_full = title
        self.display_title.setText(title)
        self._apply_visibility()
        self._apply_banner()
        self._apply_notice()
        self._compute_display_scale()
        self._setup_fonts()
        self._apply_fonts()
        self._display_filter_key = None
        self._refilter_subjects()
        if self.isFullScreen():
            self._apply_target_screen()
        self.stack.setCurrentWidget(self.display_page)
        fade_in(self.display_page, duration=300)
        QTimer.singleShot(0, self._adjust_clock_font)
        QTimer.singleShot(0, self._elide_labels)
        self._last_clock_text = ""
        self._last_date_text = ""
        self._last_summary_text = ""
        self._update_clock()
        self._update_subject_rows()
        self._update_progress()
        self._refresh_weather()
        self._start_clock()
        if as_bool(self.ui_conf.get("kiosk"), False):
            self._activate_kiosk()
        else:
            self._deactivate_kiosk()
        self._update_chrome()

    def _activate_kiosk(self):
        if not self._in_display:
            return
        self._kiosk_active = True
        self.setCursor(Qt.BlankCursor)
        prevent_sleep()
        self._update_chrome()

    def _deactivate_kiosk(self):
        if self._kiosk_active:
            self._kiosk_active = False
            self.unsetCursor()
            allow_sleep()
        self._update_chrome()

    def _request_unlock(self, action):
        pin_hash = (self.ui_conf.get("pin_hash") or "").strip()
        if not pin_hash:
            QMessageBox.warning(
                self, "未设置 PIN", "当前没有设置锁屏 PIN，已临时解除锁屏。\n请在设置 → 大屏行为里设置 PIN。"
            )
            self._deactivate_kiosk()
            self._perform_unlock(action)
            return
        from .dialogs import PinDialog

        dlg = PinDialog(self, "解除锁屏", "请输入退出 PIN：")
        if dlg.exec() != PinDialog.Accepted:
            return
        if not verify_pin(dlg.pin(), pin_hash):
            QMessageBox.warning(self, "PIN 不正确", "PIN 不正确，请重试。")
            return
        self._deactivate_kiosk()
        self._perform_unlock(action)

    def _perform_unlock(self, action):
        if action == "close":
            self._allow_close = True
            self.close()
        elif action == "settings":
            self.open_settings()
        elif action == "new":
            self.new_exam()
        else:
            self.show_main()

    def request_close(self):
        if self._kiosk_active:
            self._request_unlock("close")
            return
        self.close()

    def toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
            self.resize(*self._normal_size)
        else:
            self._apply_target_screen()
            self.showFullScreen()
        self._update_chrome()
        QTimer.singleShot(0, self._adjust_clock_font)
        QTimer.singleShot(0, self._elide_labels)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self.isFullScreen() and not self.isMaximized() and not self.isMinimized():
            self._normal_size = (self.width(), self.height())
        QTimer.singleShot(0, self._adjust_clock_font)
        QTimer.singleShot(0, self._elide_labels)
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
            text = format_clock(
                now,
                as_bool(self.ui_conf.get("clock_24h"), True),
                as_bool(self.ui_conf.get("show_seconds"), True),
            )
            if text != self._last_clock_text:
                self._last_clock_text = text
                self.clock_label.setText(text)
        if as_bool(self.ui_conf.get("show_date"), True):
            date_text = format_date(now)
            if date_text != self._last_date_text:
                self._last_date_text = date_text
                self.clock_date_label.setText(date_text)
        summary = self._display_summary(now)
        if summary != self._last_summary_text:
            self._last_summary_text = summary
            self.summary_label.setText(summary)

    def _display_summary(self, now=None):
        now = now or datetime.now()
        state = session_state(self.all_subjects, now)
        current = state.get("current")
        if current:
            remain = state.get("remaining") or 0
            suffix = "即将结束" if remain <= 0 else "剩余 " + format_minutes(remain)
            return "考试进行中 · 当前科目：%s · %s" % (current["name"], suffix)
        nxt = state.get("next")
        if nxt:
            minutes = state.get("until_next") or 0
            when = ""
            occ = next_occurrence(nxt, now)
            if occ is not None:
                days = (occ.date() - now.date()).days
                if days == 0:
                    when = "今天 "
                elif days == 1:
                    when = "明日 "
                else:
                    when = occ.strftime("%m-%d ")
            return "休息时段 · 下一场：%s  %s%s 开始 · 还有 %s" % (
                nxt["name"],
                when,
                nxt["start_time"],
                format_minutes(minutes),
            )
        return "本场考试已全部结束"

    def _adjust_clock_font(self):
        try:
            w = self.clock_box.width()
            h = self.clock_box.height()
            if w <= 0 or h <= 0:
                return
            size = int(min(w / 5.0, h * 0.34))
            size = max(28, min(size, max(40, int(h * 0.55))))
            f = self.clock_label.font()
            f.setPixelSize(size)
            self.clock_label.setFont(f)
        except Exception:
            pass

    def _elide_labels(self):
        for row in self.subject_rows:
            for key in ("name", "time", "note"):
                lbl = row.get(key)
                if lbl is None:
                    continue
                fm = QFontMetrics(lbl.font())
                lbl.setText(fm.elidedText(row[key + "_text"], Qt.ElideRight, max(lbl.width(), 1)))
        fm = QFontMetrics(self.display_title.font())
        self.display_title.setText(
            fm.elidedText(self._display_title_full, Qt.ElideRight, max(self.display_title.width(), 1))
        )

    # ------------------------------------------------------------------ 科目列表
    def _refilter_subjects(self):
        now = datetime.now()
        mode = self.ui_conf.get("display_mode", "all")
        key = (now.date(), mode)
        if key == self._display_filter_key:
            return
        self._display_filter_key = key
        self.subjects = schedule.display_subjects(self.all_subjects, now, mode)
        self._build_subject_rows()

    def _refresh_display_filter(self):
        if self._in_display:
            self._refilter_subjects()

    def _build_subject_rows(self):
        lay = self.subject_list_layout
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
            else:
                del item
        self.subject_rows = []
        if not self.subjects:
            lbl = QLabel("暂无考试科目安排")
            lbl.setStyleSheet("color: %s; padding: 10px;" % self.theme_palette["fg_dim"])
            lbl.setAlignment(Qt.AlignCenter)
            lay.addWidget(lbl)
            lay.addStretch(1)
            return
        for s in self.subjects:
            row = QFrame()
            row.setObjectName("subjectRow")
            box = QVBoxLayout(row)
            box.setContentsMargins(18, 9, 18, 9)
            box.setSpacing(2)
            d = (s.get("subject_date") or "").strip()
            d_text = "%s  " % d[5:] if d else "每日  "
            start = s["start_time"]
            end = s["end_time"]
            sm = parse_minutes(start)
            em = parse_minutes(end)
            end_text = end
            if sm is not None and em is not None and em < sm:
                end_text = "次日 " + end
            room = (s.get("room") or "").strip()
            time_text = "%s%s - %s" % (d_text, start, end_text)
            if room:
                time_text += " · " + room
            name = QLabel(s["name"])
            name.setObjectName("subjectName")
            name.setFont(self.subject_name_font)
            name.setTextFormat(Qt.PlainText)
            tm = QLabel(time_text)
            tm.setObjectName("subjectTime")
            tm.setFont(self.subject_time_font)
            tm.setTextFormat(Qt.PlainText)
            st = QLabel("")
            st.setObjectName("subjectStatus")
            st.setFont(self.status_font)
            st.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            bottom = QHBoxLayout()
            bottom.setContentsMargins(0, 0, 0, 0)
            bottom.addWidget(tm, 1)
            bottom.addWidget(st, 0)
            box.addWidget(name)
            box.addLayout(bottom)
            note = None
            note_text = (s.get("note") or "").strip()
            if note_text:
                note = QLabel(note_text)
                note.setObjectName("subjectTime")
                note.setFont(self.subject_note_font)
                note.setTextFormat(Qt.PlainText)
                box.addWidget(note)
            lay.addWidget(row)
            self.subject_rows.append(
                {
                    "frame": row,
                    "name": name,
                    "time": tm,
                    "status": st,
                    "note": note,
                    "name_text": s["name"],
                    "time_text": time_text,
                    "note_text": note_text,
                }
            )
        for i, row in enumerate(self.subject_rows):
            fade_in(row["frame"], duration=200, delay=20 * i, start=0.0)
        lay.addStretch(1)  # 卡片贴顶排列，多余空间留在底部
        QTimer.singleShot(0, self._elide_labels)

    def _update_subject_rows(self):
        if not self._in_display:
            return
        now = datetime.now()
        for s, w in zip(self.subjects, self.subject_rows):
            st = subject_status(s, now)
            if st == w.get("last_state"):
                continue
            prev = w.get("last_state")
            w["last_state"] = st
            if st == "进行中":
                running, finished = True, False
                status_text = "● 考试中"
            else:
                running, finished = False, st == "已结束"
                status_text = "已结束" if finished else ("未开始" if st == "未开始" else "未知")
            for key, prop in (("frame", "running"), ("name", "running"), ("time", "running"), ("status", "running")):
                w[key].setProperty(prop, running)
            for key, prop in (("name", "finished"), ("status", "finished")):
                w[key].setProperty(prop, finished)
            w["status"].setText(status_text)
            for wgt in (w["frame"], w["name"], w["time"], w["status"]):
                polish(wgt)
            if st == "进行中" and prev is not None and prev != "进行中":
                pulse(w["frame"], times=2)

    def _update_progress(self):
        show = as_bool(self.ui_conf.get("progress_bar"), True) and self._in_display
        state = session_state(self.all_subjects, datetime.now()) if show else {}
        current = state.get("current")
        if not show or not current:
            self.progress_bar.setVisible(False)
            return
        start_dt, end_dt = subject_window(current)
        if start_dt is None or end_dt is None:
            self.progress_bar.setVisible(False)
            return
        now = datetime.now()
        total = max((end_dt - start_dt).total_seconds(), 1)
        elapsed = max((now - start_dt).total_seconds(), 0)
        percent = int(min(max(elapsed / total * 100, 0), 100))
        remain = state.get("remaining") or 0
        self.progress_bar.setValue(percent)
        self.progress_bar.setFormat("剩余 %s" % format_minutes(remain))
        self.progress_bar.setVisible(True)

    # ------------------------------------------------------------------ 天气
    def _refresh_weather(self):
        if self._closing or self._weather_busy or not self._in_display:
            return
        if not as_bool(self.ui_conf.get("show_weather"), True):
            return
        self._weather_busy = True
        self._weather_fetch_loc = self.config.get("weather_location")
        if not self._weather_ok:
            self.weather_label.setText("正在获取天气信息...")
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
                self._render_weather(cached, cached=True)
            else:
                self.weather_label.setText("天气暂不可用")
                self.weather_label.setStyleSheet("color: %s;" % self.theme_palette["fg_dim"])
            return
        self._weather_ok = True
        self._last_weather_at = datetime.now()
        self._render_weather(data, cached=False)

    def _render_weather(self, data, cached=False):
        self.weather_label.setStyleSheet("")
        lines = [
            "%s  %s" % (data.get("location", ""), data.get("text", "")),
            "%s ℃" % data.get("temp", "-"),
            "风：%s %s级    湿度：%s%%" % (data.get("wind_dir", "-"), data.get("wind_scale", "-"), data.get("humidity", "-")),
        ]
        if data.get("aqi_category"):
            lines.append("AQI：%s（%s）" % (data.get("aqi", "-"), data["aqi_category"]))
        elif data.get("aqi"):
            lines.append("AQI：%s" % data.get("aqi"))
        stamp = str(data.get("cached_at") or data.get("update") or "")[:16].replace("T", " ")
        if stamp:
            lines.append("更新：%s%s" % (stamp, "（缓存）" if cached else ""))
        self.weather_label.setText("\n".join(lines))
        fade_in(self.weather_label, duration=240, start=0.3)

    def _schedule_weather(self, errored=False):
        self.weather_job_timer.setInterval((WEATHER_RETRY_SEC if errored else WEATHER_REFRESH_SEC) * 1000)
        self.weather_job_timer.start()

    def cancel_weather(self):
        t = getattr(self, "weather_job_timer", None)
        if t:
            t.stop()

    # ------------------------------------------------------------------ 自动跟随
    def _auto_follow_tick(self):
        if self._closing:
            return
        try:
            if not self._in_display:
                return
            if not as_bool(self.ui_conf.get("auto_follow"), True):
                return
            now = datetime.now()
            exams = self.db.get_exams()
            grouped = self.db.get_all_subjects()
            target, target_state = schedule.pick_exam(exams, grouped, now)
            if target is None:
                return
            current_state = session_state(self.all_subjects, now)
            if schedule.exam_switch_needed(
                self.current_uid, target, current_state, target_state
            ):
                logging.info("自动跟随切到考试：%s", target["name"])
                self.show_display(target["id"])
        except Exception:
            logging.exception("自动跟随失败")

    def _auto_enter_display(self):
        now = datetime.now()
        exams = self.db.get_exams()
        grouped = self.db.get_all_subjects()
        best, _state = schedule.pick_exam(exams, grouped, now)
        if best is None:
            best = exams[0] if exams else None
        if best:
            self.show_display(best["id"])

    # ------------------------------------------------------------------ 考试列表
    def refresh_exam_list(self):
        keyword = self.filter_edit.text().strip().lower()
        now = datetime.now()
        all_subjects = self.db.get_all_subjects()
        rows = []
        for ex in self.db.get_exams():
            subs = all_subjects.get(ex["id"], [])
            if keyword:
                haystack = ex["name"].lower() + " " + " ".join(
                    ("%s %s" % (s["name"], s.get("room") or "")).lower() for s in subs
                )
                if keyword not in haystack:
                    continue
            status = exam_today_status(subs, now) if subs else "未安排"
            rows.append((ex, subs, status))

        selected_id = self._selected_exam_id()
        self.exam_table.setRowCount(0)
        for ex, subs, status in rows:
            r = self.exam_table.rowCount()
            self.exam_table.insertRow(r)
            items = [
                QTableWidgetItem(ex["name"]),
                QTableWidgetItem(exam_date_range(subs)),
                QTableWidgetItem(str(ex["subj_count"])),
                QTableWidgetItem(status),
            ]
            items[0].setData(Qt.UserRole, ex["id"])
            for c, it in enumerate(items):
                it.setTextAlignment(Qt.AlignCenter if c else (Qt.AlignLeft | Qt.AlignVCenter))
                if status == "考试进行中":
                    it.setForeground(QColor(self.theme_palette["hot"]))
                self.exam_table.setItem(r, c, it)
            if ex["id"] == selected_id:
                self.exam_table.selectRow(r)
        self.exam_table.resizeRowsToContents()
        self.count_label.setText("共 %d 场考试" % len(rows))

    def _on_exam_double_clicked(self, row, _column):
        self._enter_row(row)

    def _on_exam_enter(self, row):
        self._enter_row(row)

    def _enter_row(self, row):
        if row < 0 or row >= self.exam_table.rowCount():
            return
        self.exam_table.selectRow(row)
        self.enter_display()

    def _selected_exam_id(self):
        r = self.exam_table.currentRow()
        if r < 0:
            return None
        it = self.exam_table.item(r, 0)
        try:
            return int(it.data(Qt.UserRole)) if it else None
        except (TypeError, ValueError):
            return None

    def new_exam(self):
        from .dialogs import ExamDialog

        dlg = ExamDialog(self, self.config, self.db)
        if dlg.exec() == ExamDialog.Accepted:
            self.refresh_exam_list()

    def edit_exam(self):
        from .dialogs import ExamDialog

        exam_id = self._selected_exam_id()
        if exam_id is None:
            QMessageBox.information(self, "提示", "请先选择要修改的考试")
            return
        dlg = ExamDialog(self, self.config, self.db, exam=self.db.get_exam(exam_id))
        if dlg.exec() == ExamDialog.Accepted:
            self.refresh_exam_list()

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
        self.db.add_exam(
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
        self.refresh_exam_list()
        QMessageBox.information(self, "已复制", "已创建「%s」，可直接修改。" % name)

    def delete_exam(self):
        exam_id = self._selected_exam_id()
        if exam_id is None:
            QMessageBox.information(self, "提示", "请先选择要删除的考试")
            return
        exam = self.db.get_exam(exam_id)
        if not exam:
            return
        if QMessageBox.question(
            self, "确认删除", "确定删除考试“%s”吗？" % exam["name"],
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        self.db.delete_exam(exam_id)
        self.refresh_exam_list()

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
            QTimer.singleShot(800, self.sync_now)  # 切换为显示端后先同步一次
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
            return
        url = (self.control_conf.get("client_url") or "").strip()
        if not url:
            if manual:
                QMessageBox.information(self, "提示", "请先填写控制端地址，如 192.168.1.10:8765")
            return
        self._sync_busy = True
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
        self._allow_close = True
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

    def _set_chip(self, title, detail=""):
        text = "集控 · %s" % title
        if detail:
            text += " " + str(detail)[:24]
        for chip in (getattr(self, "sync_chip", None), getattr(self, "display_sync_chip", None)):
            if chip is None:
                continue
            chip.setText(text)
            chip.setToolTip(str(detail))
            chip.setVisible(True)

    def _update_sync_chip(self):
        mode = self.control_conf.get("mode", "standalone")
        for chip in (getattr(self, "sync_chip", None), getattr(self, "display_sync_chip", None)):
            if chip is None:
                continue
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
                    chip.setText("集控 · 控制端 %s" % (self.control_server.port or self.control_conf.get("server_port")))
                    chip.setToolTip("在线大屏：%d" % len(self.control_server.clients_snapshot()))
                else:
                    chip.setText("集控 · 控制端启动失败")
                    chip.setToolTip(self.control_server.last_error or "端口被占用？")
                chip.setVisible(True)
            else:
                chip.setVisible(False)
        if getattr(self, "sync_btn", None) is not None:
            self.sync_btn.setVisible(mode == "client")
        if getattr(self, "clients_btn", None) is not None:
            self.clients_btn.setVisible(mode == "server")

    # ------------------------------------------------------------------ 其他
    def closeEvent(self, event):
        if self._kiosk_active and not self._allow_close:
            event.ignore()
            self._request_unlock("close")
            return
        self._closing = True
        self.cancel_clock()
        self.cancel_weather()
        self.weather_poll_timer.stop()
        self.sync_poll_timer.stop()
        self.sync_job_timer.stop()
        self.auto_timer.stop()
        allow_sleep()
        self.control_server.stop()
        try:
            w, h = self._normal_size
            if w > 0 and h > 0:
                self.config.update({"window_width": int(w), "window_height": int(h)})
        except Exception:
            logging.exception("保存窗口尺寸失败")
        self.db.close()
        super().closeEvent(event)
