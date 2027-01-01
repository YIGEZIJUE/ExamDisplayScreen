"""大屏展示页：只负责大屏上的控件构建与状态渲染。

数据读取、时钟调度、天气线程与集控都在 ExamApp 中；本页不访问数据库，
所有输入都是纯数据（subjects、summary、progress、weather）。
"""

import logging
from datetime import datetime

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QScrollArea,
    QScroller,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app import schedule
from app.timeutil import subject_status
from app.util import as_bool

from .common import MarqueeLabel, fade_in, make_button, polish, pulse


class DisplayPage(QWidget):
    back_requested = Signal()
    fullscreen_requested = Signal()
    exit_requested = Signal()

    def __init__(self, palette, fonts, touch_mode=False, parent=None):
        super().__init__(parent)
        self._palette = palette
        self._fonts = fonts
        self._touch_mode = touch_mode
        self._subjects = []
        self._subject_rows = []
        self._display_title_full = ""
        self._last_clock_text = ""
        self._last_date_text = ""
        self._last_summary_text = ""
        self._build()
        self.apply_style(palette, fonts, touch_mode)

    @property
    def subject_rows(self):
        return self._subject_rows

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 16)
        root.setSpacing(8)

        self.display_header = QWidget()
        header = QHBoxLayout(self.display_header)
        header.setContentsMargins(0, 0, 0, 0)
        self.back_btn = make_button("← 返回考试列表", self.back_requested.emit)
        header.addWidget(self.back_btn)
        header.addStretch(1)
        self.display_sync_chip = QLabel("")
        self.display_sync_chip.setObjectName("chip")
        self.display_sync_chip.setVisible(False)
        header.addWidget(self.display_sync_chip)
        self.display_fullscreen_btn = make_button("全屏", self.fullscreen_requested.emit)
        header.addWidget(self.display_fullscreen_btn)
        self.exit_btn = make_button("退出", self.exit_requested.emit, danger=True)
        header.addWidget(self.exit_btn)
        root.addWidget(self.display_header)

        # 标题单独占一行、铺满整页宽度居中，避免被左右按钮挤偏
        self.banner_label = QLabel("")
        self.banner_label.setAlignment(Qt.AlignCenter)
        self.banner_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.banner_label.setVisible(False)
        root.addWidget(self.banner_label)

        self.display_title = QLabel("")
        self.display_title.setTextFormat(Qt.PlainText)
        self.display_title.setAlignment(Qt.AlignCenter)
        self.display_title.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        root.addWidget(self.display_title)

        self.summary_label = QLabel("")
        self.summary_label.setTextFormat(Qt.PlainText)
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
        cl.addWidget(self.clock_label)
        self.clock_date_label = QLabel("")
        self.clock_date_label.setAlignment(Qt.AlignCenter)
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
        wl.addWidget(self.weather_title)
        self.weather_label = QLabel("")
        self.weather_label.setTextFormat(Qt.PlainText)
        self.weather_label.setWordWrap(True)
        self.weather_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        wl.addWidget(self.weather_label)
        rl.addWidget(self.weather_card)

        self.subject_card = QFrame()
        self.subject_card.setObjectName("card")
        sl = QVBoxLayout(self.subject_card)
        sl.setContentsMargins(18, 16, 18, 16)
        self.subject_title = QLabel("考试科目")
        sl.addWidget(self.subject_title)
        self.subject_scroll = QScrollArea()
        self.subject_scroll.setWidgetResizable(True)
        self.subject_scroll.setFrameShape(QFrame.NoFrame)
        self.subject_scroll.setStyleSheet("QScrollArea { background: transparent; }")
        inner = QWidget()
        self.subject_list_layout = QVBoxLayout(inner)
        self.subject_list_layout.setContentsMargins(0, 4, 6, 4)
        self.subject_list_layout.setSpacing(8)
        self.subject_list_layout.addStretch(1)
        self.subject_scroll.setWidget(inner)
        sl.addWidget(self.subject_scroll, 1)
        rl.addWidget(self.subject_card, 1)
        content.addWidget(self.right_col, 4)

        root.addLayout(content, 1)

    # ------------------------------------------------------------------ 样式
    def apply_style(self, palette, fonts, touch_mode=False):
        self._palette = palette
        self._fonts = fonts
        self._touch_mode = touch_mode
        p = palette
        self.display_title.setStyleSheet("color: %s;" % p["accent"])
        self.banner_label.setStyleSheet("color: %s;" % p["accent"])
        self.summary_label.setStyleSheet("color: %s;" % p["hot"])
        self.clock_label.setStyleSheet("color: %s;" % p["fg"])
        self.clock_date_label.setStyleSheet("color: %s;" % p["fg_dim"])
        self.weather_title.setStyleSheet("color: %s;" % p["accent"])
        self.subject_title.setStyleSheet("color: %s;" % p["accent"])
        self.notice_label.set_color(p["accent"])

        self.banner_label.setFont(fonts.banner)
        self.display_title.setFont(fonts.display_title)
        self.summary_label.setFont(fonts.summary)
        self.clock_date_label.setFont(fonts.clock_date)
        self.weather_label.setFont(fonts.weather)
        self.weather_title.setFont(fonts.weather_title)
        self.subject_title.setFont(fonts.subject_title)
        self.notice_label.setFont(fonts.notice)
        self.notice_label.refresh()
        for row in self._subject_rows:
            row["name"].setFont(fonts.subject_name)
            row["time"].setFont(fonts.subject_time)
            row["status"].setFont(fonts.status)
            if row.get("note") is not None:
                row["note"].setFont(fonts.subject_note)
        self._apply_touch(touch_mode)
        self.adjust_clock_font()
        self.elide_labels()

    def _apply_touch(self, touch):
        self.subject_list_layout.setSpacing(12 if touch else 8)
        try:
            viewport = self.subject_scroll.viewport()
            QScroller.ungrabGesture(viewport)
            if touch:
                QScroller.grabGesture(viewport, QScroller.LeftMouseButtonGesture)
        except Exception:
            logging.debug("设置大屏科目列表触屏滚动失败", exc_info=True)

    def apply_visibility(self, ui_conf, in_display):
        show_clock = as_bool(ui_conf.get("show_clock"), True)
        show_date = as_bool(ui_conf.get("show_date"), True)
        show_weather = as_bool(ui_conf.get("show_weather"), True)
        show_subjects = as_bool(ui_conf.get("show_subjects"), True)
        self.clock_label.setVisible(show_clock)
        self.clock_date_label.setVisible(show_date)
        self.clock_box.setVisible(show_clock or show_date)
        self.weather_card.setVisible(show_weather)
        self.subject_card.setVisible(show_subjects)
        self.right_col.setVisible(show_weather or show_subjects)
        self.summary_label.setVisible(True)
        if not in_display or not as_bool(ui_conf.get("progress_bar"), True):
            self.progress_bar.setVisible(False)

    def set_banner(self, text):
        text = (text or "").strip()
        self.banner_label.setText(text)
        self.banner_label.setVisible(bool(text))

    def set_notice(self, text):
        text = (text or "").strip()
        self.notice_label.set_text(text)
        self.notice_frame.setVisible(bool(text))

    def set_title(self, text):
        self._display_title_full = text or ""
        self.display_title.setText(self._display_title_full)
        self.elide_labels()

    def set_fullscreen_label(self, fullscreen):
        self.display_fullscreen_btn.setText("退出全屏" if fullscreen else "全屏")

    def reset_text_cache(self):
        self._last_clock_text = ""
        self._last_date_text = ""
        self._last_summary_text = ""

    # ------------------------------------------------------------------ 时钟与摘要
    def set_clock(self, text):
        if text != self._last_clock_text:
            self._last_clock_text = text
            self.clock_label.setText(text)

    def set_date(self, text):
        if text != self._last_date_text:
            self._last_date_text = text
            self.clock_date_label.setText(text)

    def set_summary(self, text):
        if text != self._last_summary_text:
            self._last_summary_text = text
            self.summary_label.setText(text)

    def set_progress(self, view):
        if not view:
            self.progress_bar.setVisible(False)
            return
        self.progress_bar.setValue(int(view.get("percent", 0)))
        self.progress_bar.setFormat(view.get("label", ""))
        self.progress_bar.setVisible(True)

    def adjust_clock_font(self):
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

    def elide_labels(self):
        for row in self._subject_rows:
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
    def set_subjects(self, subjects, now=None):
        """重建科目卡片。subjects 已经是按展示范围裁剪后的列表。"""
        self._subjects = list(subjects or [])
        lay = self.subject_list_layout
        while lay.count():
            item = lay.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()
            else:
                del item
        self._subject_rows = []
        if not self._subjects:
            lbl = QLabel("暂无考试科目安排")
            lbl.setStyleSheet("color: %s; padding: 10px;" % self._palette["fg_dim"])
            lbl.setAlignment(Qt.AlignCenter)
            lay.addWidget(lbl)
            lay.addStretch(1)
            return
        f = self._fonts
        for s in self._subjects:
            texts = schedule.subject_texts(s)
            row = QFrame()
            row.setObjectName("subjectRow")
            box = QVBoxLayout(row)
            box.setContentsMargins(18, 9, 18, 9)
            box.setSpacing(2)
            name = QLabel(texts["name"])
            name.setObjectName("subjectName")
            name.setFont(f.subject_name)
            name.setTextFormat(Qt.PlainText)
            tm = QLabel(texts["time"])
            tm.setObjectName("subjectTime")
            tm.setFont(f.subject_time)
            tm.setTextFormat(Qt.PlainText)
            st = QLabel("")
            st.setObjectName("subjectStatus")
            st.setFont(f.status)
            st.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            bottom = QHBoxLayout()
            bottom.setContentsMargins(0, 0, 0, 0)
            bottom.addWidget(tm, 1)
            bottom.addWidget(st, 0)
            box.addWidget(name)
            box.addLayout(bottom)
            note = None
            if texts["note"]:
                note = QLabel(texts["note"])
                note.setObjectName("subjectTime")
                note.setFont(f.subject_note)
                note.setTextFormat(Qt.PlainText)
                box.addWidget(note)
            lay.addWidget(row)
            self._subject_rows.append(
                {
                    "frame": row,
                    "name": name,
                    "time": tm,
                    "status": st,
                    "note": note,
                    "name_text": texts["name"],
                    "time_text": texts["time"],
                    "note_text": texts["note"],
                }
            )
        for i, row in enumerate(self._subject_rows):
            fade_in(row["frame"], duration=200, delay=20 * i, start=0.0)
        lay.addStretch(1)  # 卡片贴顶排列，多余空间留在底部
        QTimer.singleShot(0, self.elide_labels)

    def update_statuses(self, now=None):
        now = now or datetime.now()
        for s, w in zip(self._subjects, self._subject_rows):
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

    # ------------------------------------------------------------------ 天气
    def show_weather_loading(self):
        self.weather_label.setStyleSheet("")
        self.weather_label.setText("正在获取天气信息...")

    def show_weather_unavailable(self):
        self.weather_label.setStyleSheet("color: %s;" % self._palette["fg_dim"])
        self.weather_label.setText("天气暂不可用")

    def render_weather(self, data, cached=False):
        self.weather_label.setStyleSheet("")
        lines = [
            "%s  %s" % (data.get("location", ""), data.get("text", "")),
            "%s ℃" % data.get("temp", "-"),
            "风：%s %s级    湿度：%s%%" % (
                data.get("wind_dir", "-"),
                data.get("wind_scale", "-"),
                data.get("humidity", "-"),
            ),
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
