"""界面通用工具：字体选择、按钮工厂、淡入/闪烁动画、滚动公告、主题应用。"""

import os
from types import SimpleNamespace

from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QPropertyAnimation, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetrics, QIcon, QPainter
from PySide6.QtWidgets import QGraphicsOpacityEffect, QPushButton, QSizePolicy, QWidget

from .theme import build_stylesheet

try:
    from shiboken6 import isValid as qt_is_valid
except Exception:  # 极端情况下拿不到 shiboken，退化为不做校验

    def qt_is_valid(_obj):
        return True


def pick_family():
    fams = set(QFontDatabase.families())
    for fam in ("Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "SimHei",
                "Microsoft JhengHei", "Segoe UI", "Arial"):
        if fam in fams:
            return fam
    return "Arial"


def apply_theme(app, palette, scale=1.0, family=None, touch=False):
    family = family or pick_family()
    app.setStyleSheet(build_stylesheet(palette, scale=scale, family=family, touch=touch))
    app.setFont(QFont(family, max(8, int(round(10 * scale)))))
    return family


def build_fonts(family, scale=1.0, display_scale=1.0):
    """按基础缩放与大屏屏幕倍率生成一套字体，列表页与大屏页共用。"""

    def f(pt, bold=False):
        fnt = QFont(family)
        fnt.setPointSize(max(6, int(round(pt * scale))))
        fnt.setBold(bold)
        return fnt

    ds = max(0.6, display_scale)
    return SimpleNamespace(
        title=f(20, True),
        body=f(12),
        body_bold=f(13, True),
        small=f(10),
        display_title=f(20 * ds, True),
        banner=f(13 * ds, True),
        summary=f(14 * ds, True),
        weather=f(14 * ds),
        weather_title=f(11 * ds, True),
        subject_title=f(11 * ds, True),
        subject_name=f(15 * ds, True),
        subject_time=f(11 * ds),
        subject_note=f(10 * ds),
        status=f(11 * ds),
        clock_date=f(14 * ds),
        notice=f(12 * ds),
    )


def polish(widget):
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def clear_effect(widget):
    try:
        if qt_is_valid(widget):
            widget.setGraphicsEffect(None)
    except RuntimeError:
        pass


def fade_in(widget, duration=260, delay=0, start=0.0, on_finish=None):
    """淡入动画：结束后自动移除透明度特效，便于组件被再次使用。"""
    if delay:

        def _later():
            if qt_is_valid(widget):
                fade_in(widget, duration, 0, start, on_finish)

        QTimer.singleShot(delay, _later)
        return
    if not qt_is_valid(widget):
        return
    effect = QGraphicsOpacityEffect(widget)
    widget.setGraphicsEffect(effect)
    effect.setOpacity(start)
    anim = QPropertyAnimation(effect, b"opacity", widget)
    anim.setDuration(duration)
    anim.setStartValue(start)
    anim.setEndValue(1.0)
    anim.setEasingCurve(QEasingCurve.OutCubic)
    if on_finish is not None:
        anim.finished.connect(on_finish)
    anim.finished.connect(lambda: clear_effect(widget))
    anim.start(QAbstractAnimation.DeleteWhenStopped)


def pulse(widget, times=2, duration=200):
    """轻微闪烁：用于状态变化（如考试开始）的瞬时提醒，不会常驻。"""
    if not qt_is_valid(widget):
        return
    effect = QGraphicsOpacityEffect(widget)
    widget.setGraphicsEffect(effect)
    anim = QPropertyAnimation(effect, b"opacity", widget)
    anim.setDuration(duration)
    anim.setStartValue(0.45)
    anim.setEndValue(1.0)
    anim.setLoopCount(times)
    anim.setEasingCurve(QEasingCurve.OutSine)
    anim.finished.connect(lambda: clear_effect(widget))
    anim.start(QAbstractAnimation.DeleteWhenStopped)


def make_button(text, command=None, accent=False, danger=False, ghost=False, parent=None):
    b = QPushButton(text, parent)
    if accent:
        b.setObjectName("accent")
    elif danger:
        b.setObjectName("danger")
    elif ghost:
        b.setObjectName("ghost")
    b.setCursor(Qt.PointingHandCursor)
    b.setAutoDefault(False)
    b.setDefault(False)
    if command:
        b.clicked.connect(command)
    return b


def load_icon(path=""):
    """加载程序图标；文件缺失时返回空 QIcon（不影响启动）。"""
    if path and os.path.exists(path):
        return QIcon(path)
    return QIcon()


def display_scale_for(screen, mode="auto"):
    """按输出屏幕计算大屏字号倍率；1080p 为 1.0，4K 约 2.0。"""
    if screen is None:
        return 1.0
    if mode not in ("", "auto", None):
        try:
            return max(0.6, min(3.0, float(mode)))
        except (TypeError, ValueError):
            pass
    geo = screen.geometry()
    factor = min(geo.width() / 1920.0, geo.height() / 1080.0)
    return max(0.6, min(3.0, factor))


class MarqueeLabel(QWidget):
    """滚动公告：文字比控件宽时从右向左滚动，否则居中静态显示。"""

    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._text = text or ""
        self._offset = 0
        self._color = QColor("#22c8ff")
        self._timer = QTimer(self)
        self._timer.setInterval(35)
        self._timer.timeout.connect(self._step)
        self.setMinimumHeight(38)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)

    def set_text(self, text):
        self._text = text or ""
        self._offset = 0
        self._sync_timer()
        self.update()

    def text(self):
        return self._text

    def set_color(self, color):
        self._color = QColor(color)
        self.update()

    def refresh(self):
        """字体 / 尺寸变化后重新判断是否需要滚动。"""
        self._sync_timer()
        self.update()

    def set_font_size(self, pixel_size):
        f = self.font()
        f.setPixelSize(max(12, int(pixel_size)))
        self.setFont(f)
        self._sync_timer()
        self.updateGeometry()

    def _text_width(self):
        return QFontMetrics(self.font()).horizontalAdvance(self._text)

    def _needs_scroll(self):
        return bool(self._text) and self._text_width() > max(self.width() - 24, 0)

    def _sync_timer(self):
        if self.isVisible() and self._needs_scroll():
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._offset = 0
        self._sync_timer()

    def _step(self):
        if not self._text:
            self._timer.stop()
            return
        self._offset += 2
        if self._offset > self.width() + self._text_width() + 60:
            self._offset = 0
        self.update()

    def paintEvent(self, event):
        if not self._text:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setFont(self.font())
        painter.setPen(self._color)
        metrics = QFontMetrics(self.font())
        y = (self.height() + metrics.ascent() - metrics.descent()) // 2
        if self._needs_scroll():
            x = self.width() - self._offset
        else:
            x = (self.width() - self._text_width()) // 2
        painter.drawText(x, y, self._text)
