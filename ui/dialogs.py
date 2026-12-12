"""对话框：考试编辑、设置（五页签）、锁屏 PIN、在线大屏、关于。"""

import os
import queue
import re
import sqlite3
import threading

from PySide6.QtCore import QRegularExpression, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QGuiApplication, QRegularExpressionValidator
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QSlider,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app import control
from app.autostart import is_enabled as autostart_enabled
from app.autostart import set_enabled as set_autostart
from app.lock import hash_pin, is_valid_pin
from app.timeutil import (
    normalize_date,
    normalize_hhmm,
    parse_minutes,
    subject_minutes,
    validate_date,
    validate_hhmm,
)
from app.util import as_bool, as_float, as_int
from app.weather import WeatherFetcher

from . import theme
from .common import make_button


class _ScopedConfig:
    """基于现有配置的内存覆盖视图：供“测试天气”使用，不写盘。"""

    def __init__(self, base, **overrides):
        self._base = base
        self._overrides = overrides

    def get(self, key, default=None):
        if key in self._overrides:
            return self._overrides[key]
        return self._base.get(key, default)


# ---------------------------------------------------------------------------
# 锁屏 PIN
# ---------------------------------------------------------------------------
class PinDialog(QDialog):
    def __init__(self, parent, title="需要 PIN", hint=""):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(360)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(10)
        if hint:
            label = QLabel(hint)
            label.setWordWrap(True)
            label.setStyleSheet("color: %s;" % theme.palette("dark")["fg_dim"])
            root.addWidget(label)
        self.edit = QLineEdit()
        self.edit.setEchoMode(QLineEdit.Password)
        self.edit.setMaxLength(8)
        self.edit.setPlaceholderText("4–8 位数字")
        self.edit.setValidator(QRegularExpressionValidator(QRegularExpression(r"^\d{0,8}$"), self))
        self.edit.returnPressed.connect(self._check)
        root.addWidget(self.edit)
        self.error = QLabel("")
        self.error.setStyleSheet("color: #ff5f6d;")
        root.addWidget(self.error)
        btns = QHBoxLayout()
        btns.addStretch(1)
        btns.addWidget(make_button("取消", self.reject))
        btns.addWidget(make_button("确定", self._check, accent=True))
        root.addLayout(btns)
        self._pin = ""

    def _check(self):
        pin = self.edit.text().strip()
        if not is_valid_pin(pin):
            self.error.setText("PIN 需为 4–8 位数字")
            return
        self._pin = pin
        self.accept()

    def pin(self):
        return self._pin

    def showEvent(self, event):
        super().showEvent(event)
        self.edit.setFocus()


# ---------------------------------------------------------------------------
# 考试编辑
# ---------------------------------------------------------------------------
class ExamDialog(QDialog):
    def __init__(self, parent, config, db, exam=None):
        super().__init__(parent)
        self.config = config
        self.db = db
        self.exam = exam
        self._loading = False
        self._row_seq = 0

        self.setWindowTitle("修改考试" if exam else "新建考试")
        self.setModal(True)
        self.setMinimumSize(900, 680)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(10)

        name_row = QHBoxLayout()
        name_row.addWidget(QLabel("考试名称："))
        self.name_edit = QLineEdit(exam["name"] if exam else "")
        self.name_edit.setPlaceholderText("如：2026-2027学年第一学期期中考试")
        name_row.addWidget(self.name_edit, 1)
        root.addLayout(name_row)

        root.addWidget(QLabel("考试科目（双击单元格可直接编辑，支持多选删除）"))

        self.subj_table = QTableWidget(0, 6)
        self.subj_table.setObjectName("editTable")
        self.subj_table.setHorizontalHeaderLabels(
            ["日期(可选)", "科目名称", "开始时间", "结束时间", "考场(可选)", "备注(可选)"]
        )
        self.subj_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.subj_table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.subj_table.setEditTriggers(
            QAbstractItemView.DoubleClicked
            | QAbstractItemView.EditKeyPressed
            | QAbstractItemView.AnyKeyPressed
        )
        self.subj_table.setShowGrid(False)
        self.subj_table.verticalHeader().setVisible(False)
        self.subj_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        for col, wd in ((0, 120), (2, 100), (3, 100), (4, 110), (5, 140)):
            self.subj_table.horizontalHeader().setSectionResizeMode(col, QHeaderView.Fixed)
            self.subj_table.setColumnWidth(col, wd)
        self.subj_table.setMinimumHeight(240)
        self.subj_table.verticalHeader().setDefaultSectionSize(34)
        self.subj_table.setWordWrap(False)
        self.subj_table.itemChanged.connect(self._on_item_changed)
        root.addWidget(self.subj_table, 1)

        tool = QHBoxLayout()
        tool.setSpacing(8)
        self.add_row_btn = make_button("＋ 添加空行", self.add_empty_row)
        tool.addWidget(self.add_row_btn)
        tool.addWidget(make_button("复制选中行", self.duplicate_rows))
        tool.addWidget(make_button("删除选中行", self.delete_rows, danger=True))
        tool.addWidget(make_button("从剪贴板导入", self.import_clipboard))
        tool.addStretch(1)
        self.stats_label = QLabel("")
        tool.addWidget(self.stats_label)
        root.addLayout(tool)

        form = QHBoxLayout()
        form.setSpacing(8)
        self.s_name = QLineEdit()
        self.s_name.setPlaceholderText("科目名称")
        self.s_date = QLineEdit()
        self.s_date.setPlaceholderText("日期 留空=每日")
        self.s_start = QLineEdit()
        self.s_start.setPlaceholderText("开始 08:30")
        self.s_end = QLineEdit()
        self.s_end.setPlaceholderText("结束 10:30")
        self.s_room = QLineEdit()
        self.s_room.setPlaceholderText("考场 可选")
        for w, stretch in (
            (self.s_name, 3),
            (self.s_date, 2),
            (self.s_start, 1),
            (self.s_end, 1),
            (self.s_room, 2),
        ):
            w.returnPressed.connect(self.add_subject)
            form.addWidget(w, stretch)
        form.addWidget(make_button("添加到列表", self.add_subject, accent=True))
        root.addLayout(form)

        self.batch_widget = QWidget()
        bm = QHBoxLayout(self.batch_widget)
        bm.setContentsMargins(0, 0, 0, 0)
        self.batch_text = QPlainTextEdit()
        self.batch_text.setPlaceholderText(
            "每行一个科目：科目 [日期] [开始 结束 | 开始-结束] [考场]\n"
            "如：语文 2026-06-07 09:00 11:30 第3考场\n"
            "或同时间段多科目：语文、数学、英语 2026-06-07 09:00-11:30\n"
            "日期/时间省略时自动沿用上一行"
        )
        self.batch_text.setMaximumHeight(96)
        bm.addWidget(self.batch_text, 1)
        bm.addWidget(make_button("导入全部", self.import_batch, accent=True))
        self.batch_widget.hide()
        root.addWidget(self.batch_widget)
        root.addWidget(make_button("批量粘贴…", self.toggle_batch))

        tip = QLabel(
            "快捷键：回车=添加到列表；双击单元格直接改；Del=删除选中行；Ctrl+D=复制选中行。\n"
            "时间支持 08:30 / 8:30 / 8点30分 / 下午2:30 / ０８：３０；日期支持 2026-06-07 / 2026年6月7日。\n"
            "结束时间早于开始时间会自动按“跨天”处理（如 22:00–02:00）。"
        )
        tip.setStyleSheet("color: %s;" % theme.palette(self.config.section("ui").get("theme"))["fg_dim"])
        tip.setWordWrap(True)
        root.addWidget(tip)

        btns = QHBoxLayout()
        btns.addStretch(1)
        btns.addWidget(make_button("取消", self.reject))
        btns.addWidget(make_button("确定", self.on_ok, accent=True))
        root.addLayout(btns)

        self._load_subjects()
        self._update_stats()

    def showEvent(self, event):
        super().showEvent(event)
        self._fit_row_height()

    def _fit_row_height(self):
        """按当前字号（可能被用户放大）留出行高，保证单元格编辑框不被裁切。"""
        fm = self.subj_table.fontMetrics()
        height = max(32, fm.height() + 12)
        vh = self.subj_table.verticalHeader()
        if vh.defaultSectionSize() != height:
            vh.setDefaultSectionSize(height)

    # ---------- 表格 ----------
    def _load_subjects(self):
        if not self.exam:
            return
        for s in self.db.get_subjects(self.exam["id"]):
            self._add_row(
                s.get("subject_date") or "",
                s["name"],
                s["start_time"],
                s["end_time"],
                s.get("room") or "",
                s.get("note") or "",
            )

    def _add_row(self, d, name, start, end, room="", note=""):
        self._loading = True
        try:
            r = self.subj_table.rowCount()
            self.subj_table.insertRow(r)
            self._row_seq += 1
            items = [
                QTableWidgetItem(d),
                QTableWidgetItem(name),
                QTableWidgetItem(start),
                QTableWidgetItem(end),
                QTableWidgetItem(room),
                QTableWidgetItem(note),
            ]
            items[0].setData(Qt.UserRole, self._row_seq)
            for c, it in enumerate(items):
                it.setTextAlignment(Qt.AlignCenter if c != 5 else (Qt.AlignLeft | Qt.AlignVCenter))
                self.subj_table.setItem(r, c, it)
        finally:
            self._loading = False
        self._update_stats()
        return r

    def _on_item_changed(self, item):
        if self._loading:
            return
        col = item.column()
        text = item.text()
        new = text
        invalid = False
        if col == 0:
            nd = normalize_date(text)
            if text.strip() and not validate_date(nd):
                invalid = True
            else:
                new = nd
        elif col in (2, 3):
            if text.strip():
                nh = normalize_hhmm(text)
                if nh is None:
                    invalid = True
                else:
                    new = nh
        self._loading = True
        try:
            if new != text:
                item.setText(new)
            item.setBackground(QBrush(QColor(220, 60, 60, 70)) if invalid else QBrush())
        finally:
            self._loading = False
        self._update_stats()

    def _table_rows(self):
        out = []
        for r in range(self.subj_table.rowCount()):
            def get(c):
                it = self.subj_table.item(r, c)
                return it.text().strip() if it is not None else ""

            out.append(
                {
                    "date": get(0),
                    "name": get(1),
                    "start": get(2),
                    "end": get(3),
                    "room": get(4)[:40],
                    "note": get(5)[:80],
                }
            )
        return out

    def _update_stats(self):
        rows = self._table_rows()
        total = sum(
            subject_minutes({"start_time": r["start"], "end_time": r["end"]}) for r in rows
        )
        overnight = 0
        for r in rows:
            s = parse_minutes(r["start"])
            e = parse_minutes(r["end"])
            if s is not None and e is not None and e < s:
                overnight += 1
        text = "共 %d 科 · 合计 %d 小时 %02d 分" % (len(rows), total // 60, total % 60)
        if overnight:
            text += " · %d 科跨天" % overnight
        self.stats_label.setText(text)

    def _selected_rows(self):
        return sorted({i.row() for i in self.subj_table.selectedIndexes()})

    def add_empty_row(self):
        r = self._add_row("", "", "", "")
        self.subj_table.selectRow(r)
        self.subj_table.editItem(self.subj_table.item(r, 1))
        self._update_stats()

    def duplicate_rows(self):
        rows = self._selected_rows()
        if not rows:
            rows = [self.subj_table.rowCount() - 1] if self.subj_table.rowCount() else []
        for r in rows:
            vals = [
                self.subj_table.item(r, c).text() if self.subj_table.item(r, c) else ""
                for c in range(6)
            ]
            self._add_row(*vals)
        self._update_stats()

    def delete_rows(self):
        rows = self._selected_rows()
        if not rows and self.subj_table.rowCount():
            rows = [self.subj_table.rowCount() - 1]
        for r in reversed(rows):
            self.subj_table.removeRow(r)
        self._update_stats()

    def keyPressEvent(self, event):
        if self.subj_table.hasFocus() and event.key() == Qt.Key_Delete:
            self.delete_rows()
            return
        if (
            self.subj_table.hasFocus()
            and event.key() == Qt.Key_D
            and event.modifiers() & Qt.ControlModifier
        ):
            self.duplicate_rows()
            return
        super().keyPressEvent(event)

    # ---------- 录入 ----------
    def _read_form(self):
        try:
            QGuiApplication.inputMethod().commit()
        except Exception:
            pass
        name = self.s_name.text().strip()
        d = normalize_date(self.s_date.text())
        start = normalize_hhmm(self.s_start.text())
        end = normalize_hhmm(self.s_end.text())
        if not name:
            QMessageBox.warning(self, "提示", "请输入科目名称")
            return None
        if not validate_date(d):
            QMessageBox.warning(self, "提示", "日期格式错误，请使用 YYYY-MM-DD（如 2026-06-07）")
            return None
        if start is None or end is None:
            QMessageBox.warning(
                self, "提示",
                "时间无法识别，请填写如 08:30、8:30、8点30分、下午2:30、０８：３０",
            )
            return None
        if start == end:
            QMessageBox.warning(self, "提示", "开始时间不能等于结束时间")
            return None
        return d, name, start, end, self.s_room.text().strip()[:40]

    def add_subject(self):
        values = self._read_form()
        if values is None:
            return
        d, name, start, end, room = values
        self._add_row(d, name, start, end, room)
        self.s_name.clear()
        self.s_name.setFocus()
        self._update_stats()

    def toggle_batch(self):
        self.batch_widget.setVisible(not self.batch_widget.isVisible())
        if self.batch_widget.isVisible():
            self.batch_text.setFocus()

    def import_batch(self):
        subjects, errors = self._parse_batch(self.batch_text.toPlainText())
        if errors:
            QMessageBox.warning(self, "提示", "以下行未导入：\n" + "\n".join(errors))
        for s in subjects:
            self._add_row(s["date"], s["name"], s["start"], s["end"], s.get("room", ""))
        if subjects:
            self.batch_text.clear()
        self._update_stats()

    def import_clipboard(self):
        text = QApplication.clipboard().text() or ""
        if not text.strip():
            QMessageBox.information(self, "提示", "剪贴板是空的")
            return
        subjects, errors = self._parse_batch(text)
        for s in subjects:
            self._add_row(s["date"], s["name"], s["start"], s["end"], s.get("room", ""))
        self._update_stats()
        msg = "已导入 %d 个科目" % len(subjects)
        if errors:
            msg += "\n未导入：\n" + "\n".join(errors)
        QMessageBox.information(self, "导入完成", msg)

    def _classify_token(self, tok):
        tok = (tok or "").strip()
        if not tok:
            return None
        # 时间范围：“09:00-11:30”“9点~11点”
        for sep in ("-", "~", "至", "到"):
            if sep in tok:
                left, _, right = tok.partition(sep)
                s = normalize_hhmm(left)
                e = normalize_hhmm(right)
                if s is not None and e is not None:
                    return "range", (s, e)
        t = normalize_hhmm(tok)
        if t is not None:
            return "time", t
        d = normalize_date(tok)
        if d and validate_date(d):
            return "date", d
        return "name", tok

    def _parse_batch(self, text):
        """解析批量文本：每行一个科目，字段用空格/、/，分隔；省略时沿用上一行。"""
        subjects, errors = [], []
        prev_date, prev_start, prev_end, prev_room = None, None, None, ""
        for i, raw in enumerate(text.splitlines(), 1):
            line = raw.strip()
            if not line:
                continue
            date = start = end = None
            names = []
            room = ""
            for tok in re.split(r"[\s,，、;；]+", line):
                kind = self._classify_token(tok)
                if kind is None:
                    continue
                k, v = kind
                if k == "date":
                    date = v
                elif k == "time":
                    if start is None:
                        start = v
                    elif end is None:
                        end = v
                elif k == "range":
                    start, end = v
                else:
                    # 形如“第3考场/3考场”的 token 当作考场，其余作为科目名
                    if re.search(r"(考场|考室|教室)$", v) or re.fullmatch(r"\d{1,2}考场", v):
                        room = v
                    else:
                        names.append(v)
            d = date if date is not None else prev_date
            s = start if start is not None else prev_start
            e = end if end is not None else prev_end
            r = room or prev_room
            if not names:
                errors.append("第%d行：缺少科目名称" % i)
                continue
            if (s is None) != (e is None):
                errors.append("第%d行：开始与结束时间需成对填写" % i)
                continue
            if s is None or e is None:
                errors.append("第%d行：缺少时间（首行请写全 开始 结束）" % i)
                continue
            if s == e:
                errors.append("第%d行：开始时间不能等于结束时间" % i)
                continue
            for n in names:
                subjects.append({"date": d or "", "name": n, "start": s, "end": e, "room": r})
            prev_date, prev_start, prev_end, prev_room = d, s, e, r
        return subjects, errors

    # ---------- 保存 ----------
    def _validate_rows(self):
        rows = self._table_rows()
        for i, r in enumerate(rows, 1):
            if not r["name"]:
                QMessageBox.warning(self, "提示", "第 %d 行缺少科目名称" % i)
                self.subj_table.selectRow(i - 1)
                return None
            if r["date"] and not validate_date(r["date"]):
                QMessageBox.warning(self, "提示", "第 %d 行日期格式错误：%s" % (i, r["date"]))
                self.subj_table.selectRow(i - 1)
                return None
            if not validate_hhmm(r["start"]) or not validate_hhmm(r["end"]):
                QMessageBox.warning(self, "提示", "第 %d 行时间格式错误：%s - %s" % (i, r["start"], r["end"]))
                self.subj_table.selectRow(i - 1)
                return None
            if parse_minutes(r["start"]) == parse_minutes(r["end"]):
                QMessageBox.warning(self, "提示", "第 %d 行开始时间不能等于结束时间" % i)
                self.subj_table.selectRow(i - 1)
                return None
        return rows

    def on_ok(self):
        name = self.name_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "提示", "请输入考试名称")
            self.name_edit.setFocus()
            return
        exclude_id = self.exam["id"] if self.exam else None
        if self.db.exam_name_exists(name, exclude_id=exclude_id):
            QMessageBox.warning(self, "提示", "考试名称「%s」已存在，请换一个名称。" % name)
            self.name_edit.setFocus()
            self.name_edit.selectAll()
            return
        rows = self._validate_rows()
        if rows is None:
            return
        if not rows:
            QMessageBox.warning(self, "提示", "请至少添加一个考试科目")
            return
        subjects = [
            {
                "date": normalize_date(r["date"]),
                "name": r["name"],
                "start": normalize_hhmm(r["start"]),
                "end": normalize_hhmm(r["end"]),
                "room": r["room"],
                "note": r["note"],
            }
            for r in rows
        ]
        try:
            if self.exam:
                self.db.update_exam(self.exam["id"], name, subjects)
            else:
                self.db.add_exam(name, subjects)
        except sqlite3.IntegrityError:
            QMessageBox.warning(self, "提示", "考试名称「%s」已存在，请换一个名称。" % name)
            self.name_edit.setFocus()
            return
        except Exception as e:
            QMessageBox.critical(self, "错误", "保存失败：%s" % e)
            return
        self.accept()


# ---------------------------------------------------------------------------
# 设置
# ---------------------------------------------------------------------------
class SettingsDialog(QDialog):
    def __init__(self, parent, config, app=None):
        super().__init__(parent)
        self.config = config
        self.app = app
        self.ui_conf = config.section("ui")
        self.control_conf = config.section("control")
        self._orig_key = (config.get("weather_key") or "").strip()
        self._orig_host = (config.get("weather_host") or "").strip()
        self._orig_token = (self.control_conf.get("token") or "").strip()

        self.setWindowTitle("设置")
        self.setModal(True)
        self.setMinimumSize(780, 660)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_weather_tab(), "天气")
        self.tabs.addTab(self._build_display_tab(), "大屏外观")
        self.tabs.addTab(self._build_behavior_tab(), "大屏行为")
        self.tabs.addTab(self._build_control_tab(), "集控")
        self.tabs.addTab(self._build_general_tab(), "通用")
        root.addWidget(self.tabs, 1)

        btns = QHBoxLayout()
        self.weather_btn = make_button("测试天气", self._test_weather)
        btns.addWidget(self.weather_btn)
        btns.addStretch(1)
        btns.addWidget(make_button("取消", self.reject))
        btns.addWidget(make_button("保存", self.on_save, accent=True))
        root.addLayout(btns)

        self._test_queue = queue.Queue()
        self.test_poll_timer = QTimer(self)
        self.test_poll_timer.setInterval(100)
        self.test_poll_timer.timeout.connect(self._poll_test_result)

        self._sync_queue = queue.Queue()
        self.sync_poll_timer = QTimer(self)
        self.sync_poll_timer.setInterval(100)
        self.sync_poll_timer.timeout.connect(self._poll_sync_result)
        self._sync_testing = False

    # ---------- 天气页 ----------
    def _build_weather_tab(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)

        form = QFormLayout()
        self.key_edit = QLineEdit(self.config.get("weather_key") or "")
        self.key_edit.setEchoMode(QLineEdit.Password)
        self.host_edit = QLineEdit(self.config.get("weather_host") or "")
        self.loc_edit = QLineEdit(self.config.get("weather_location") or "")
        form.addRow("和风天气 API Key：", self.key_edit)
        form.addRow("和风天气 API Host：", self.host_edit)
        form.addRow("天气地区（城市名）：", self.loc_edit)
        lay.addLayout(form)

        hint = QLabel(
            "API Host 在控制台「设置」页查看（如 abcxyz.qweatherapi.com）；新版账号必填。\n"
            "地区也可直接填 LocationID（如 101010100）。"
        )
        hint.setWordWrap(True)
        lay.addWidget(hint)

        if getattr(self.config, "_raw_secrets", None):
            warn = QLabel(
                "检测到配置里的密钥来自其它电脑 / Windows 账户，无法在本机解密。\n"
                "请在此重新填写 API Key 与 API Host 后再保存（原密文不会被清空）。"
            )
            warn.setStyleSheet("color: #ffb648;")
            warn.setWordWrap(True)
            lay.addWidget(warn)
        lay.addStretch(1)
        return page

    # ---------- 外观页 ----------
    def _build_display_tab(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)

        form = QFormLayout()
        self.theme_combo = QComboBox()
        for key in theme.THEME_ORDER:
            self.theme_combo.addItem(theme.THEMES[key]["label"], key)
        idx = self.theme_combo.findData(self.ui_conf.get("theme", "dark"))
        self.theme_combo.setCurrentIndex(max(0, idx))

        self.accent_combo = QComboBox()
        self.accent_combo.setEditable(True)
        self.accent_combo.addItem("跟随主题", "")
        for name, value in theme.ACCENTS.items():
            self.accent_combo.addItem(name, value)
        cur_accent = self.ui_conf.get("accent") or ""
        aidx = self.accent_combo.findData(cur_accent)
        if aidx >= 0:
            self.accent_combo.setCurrentIndex(aidx)
        else:
            self.accent_combo.setEditText(cur_accent)

        self.scale_slider = QSlider(Qt.Horizontal)
        self.scale_slider.setRange(70, 170)
        self.scale_slider.setValue(int(as_float(self.ui_conf.get("font_scale"), 1.0) * 100))
        self.scale_label = QLabel("%d%%" % self.scale_slider.value())
        self.scale_slider.valueChanged.connect(lambda v: self.scale_label.setText("%d%%" % v))
        scale_row = QHBoxLayout()
        scale_row.addWidget(self.scale_slider, 1)
        scale_row.addWidget(self.scale_label)

        self.banner_edit = QLineEdit(self.ui_conf.get("banner") or "")
        self.banner_edit.setPlaceholderText("如：示例中学（留空则只显示考试名称）")

        form.addRow("主题：", self.theme_combo)
        form.addRow("主色：", self.accent_combo)
        form.addRow("字号缩放：", self._wrap(scale_row))
        form.addRow("大屏顶部标题：", self.banner_edit)
        lay.addLayout(form)

        modules = QGroupBox("大屏模块")
        ml = QHBoxLayout(modules)
        self.chk_clock = QCheckBox("时钟")
        self.chk_clock.setChecked(as_bool(self.ui_conf.get("show_clock"), True))
        self.chk_date = QCheckBox("日期")
        self.chk_date.setChecked(as_bool(self.ui_conf.get("show_date"), True))
        self.chk_weather = QCheckBox("天气")
        self.chk_weather.setChecked(as_bool(self.ui_conf.get("show_weather"), True))
        self.chk_subjects = QCheckBox("科目列表")
        self.chk_subjects.setChecked(as_bool(self.ui_conf.get("show_subjects"), True))
        for c in (self.chk_clock, self.chk_date, self.chk_weather, self.chk_subjects):
            ml.addWidget(c)
        lay.addWidget(modules)

        clock_box = QGroupBox("时钟格式")
        cl = QHBoxLayout(clock_box)
        self.chk_24h = QCheckBox("24 小时制")
        self.chk_24h.setChecked(as_bool(self.ui_conf.get("clock_24h"), True))
        self.chk_seconds = QCheckBox("显示秒")
        self.chk_seconds.setChecked(as_bool(self.ui_conf.get("show_seconds"), True))
        cl.addWidget(self.chk_24h)
        cl.addWidget(self.chk_seconds)
        cl.addStretch(1)
        lay.addWidget(clock_box)
        lay.addStretch(1)
        return page

    @staticmethod
    def _wrap(layout):
        w = QWidget()
        layout.setContentsMargins(0, 0, 0, 0)
        w.setLayout(layout)
        return w

    # ---------- 行为页 ----------
    def _build_behavior_tab(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)

        kiosk_box = QGroupBox("锁屏（无人值守）")
        kl = QVBoxLayout(kiosk_box)
        self.kiosk_chk = QCheckBox("进入大屏后锁屏：隐藏按钮，拦截 Esc / F12 / Alt+F4")
        self.kiosk_chk.setChecked(as_bool(self.ui_conf.get("kiosk"), False))
        self.kiosk_chk.toggled.connect(self._update_pin_ui)
        kl.addWidget(self.kiosk_chk)

        pin_row = QHBoxLayout()
        pin_row.addWidget(QLabel("退出 PIN："))
        self.pin_edit = QLineEdit()
        self.pin_edit.setEchoMode(QLineEdit.Password)
        self.pin_edit.setMaxLength(8)
        self.pin_edit.setPlaceholderText("4–8 位数字；留空 = 不修改")
        pin_row.addWidget(self.pin_edit)
        self.pin_state = QLabel("")
        pin_row.addWidget(self.pin_state)
        kl.addLayout(pin_row)
        self.pin_hint = QLabel("忘记 PIN 时：删除 config.json 里的 ui.pin_hash，或运行 exam_display.py --unlock")
        self.pin_hint.setWordWrap(True)
        self.pin_hint.setStyleSheet("color: %s;" % theme.palette("dark")["fg_dim"])
        kl.addWidget(self.pin_hint)
        lay.addWidget(kiosk_box)

        auto_box = QGroupBox("场次与屏幕")
        ab = QVBoxLayout(auto_box)
        self.auto_follow_chk = QCheckBox("自动跟随：一场考完自动切到下一场")
        self.auto_follow_chk.setChecked(as_bool(self.ui_conf.get("auto_follow"), True))
        ab.addWidget(self.auto_follow_chk)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("展示范围："))
        self.display_mode_combo = QComboBox()
        self.display_mode_combo.addItem("全部科目", "all")
        self.display_mode_combo.addItem("今天 + 每日重复", "today")
        self.display_mode_combo.addItem("当前场次 + 下一场", "next")
        midx = self.display_mode_combo.findData(self.ui_conf.get("display_mode", "all"))
        self.display_mode_combo.setCurrentIndex(max(0, midx))
        mode_row.addWidget(self.display_mode_combo, 1)
        ab.addLayout(mode_row)

        scale_row = QHBoxLayout()
        scale_row.addWidget(QLabel("大屏字号："))
        self.display_scale_combo = QComboBox()
        self.display_scale_combo.addItem("按屏幕自动", "auto")
        for value, label in (("0.8", "80%"), ("1.0", "100%"), ("1.25", "125%"), ("1.5", "150%"), ("2.0", "200%")):
            self.display_scale_combo.addItem(label, value)
        sidx = self.display_scale_combo.findData(str(self.ui_conf.get("display_scale", "auto")))
        self.display_scale_combo.setCurrentIndex(max(0, sidx))
        scale_row.addWidget(self.display_scale_combo, 1)
        ab.addLayout(scale_row)

        screen_row = QHBoxLayout()
        screen_row.addWidget(QLabel("输出屏幕："))
        self.screen_combo = QComboBox()
        self.screen_combo.addItem("主屏", "")
        for screen in QApplication.screens():
            self.screen_combo.addItem(screen.name() or "屏幕", screen.name())
        cur_screen = (self.ui_conf.get("screen") or "").strip()
        s_idx = self.screen_combo.findData(cur_screen)
        if s_idx < 0 and cur_screen:
            # 已保存的屏幕暂时没插上：保留配置，避免用户点一次保存就把它清掉
            self.screen_combo.addItem("%s（未连接）" % cur_screen, cur_screen)
            s_idx = self.screen_combo.count() - 1
        self.screen_combo.setCurrentIndex(max(0, s_idx))
        screen_row.addWidget(self.screen_combo, 1)
        ab.addLayout(screen_row)

        self.progress_chk = QCheckBox("显示当前场次剩余时间进度条")
        self.progress_chk.setChecked(as_bool(self.ui_conf.get("progress_bar"), True))
        ab.addWidget(self.progress_chk)

        notice_row = QHBoxLayout()
        notice_row.addWidget(QLabel("滚动公告："))
        self.notice_edit = QLineEdit(self.ui_conf.get("notice") or "")
        self.notice_edit.setPlaceholderText("如：因暴雨，下午考试推迟 30 分钟（留空则不显示）")
        notice_row.addWidget(self.notice_edit, 1)
        ab.addLayout(notice_row)
        lay.addWidget(auto_box)
        lay.addStretch(1)
        self._update_pin_ui()
        return page

    def _update_pin_ui(self):
        on = self.kiosk_chk.isChecked()
        self.pin_edit.setEnabled(on)
        has = bool((self.ui_conf.get("pin_hash") or "").strip())
        self.pin_state.setText("已设置" if has else "未设置")
        self.pin_state.setStyleSheet("color: %s;" % ("#5fe0a8" if has else "#ffb648"))

    # ---------- 集控页 ----------
    def _build_control_tab(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("运行模式："))
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("独立运行（本机自己维护）", "standalone")
        self.mode_combo.addItem("控制端（本机统一下发）", "server")
        self.mode_combo.addItem("显示端（从控制端同步）", "client")
        idx = self.mode_combo.findData(self.control_conf.get("mode", "standalone"))
        self.mode_combo.setCurrentIndex(max(0, idx))
        self.mode_combo.currentIndexChanged.connect(self._update_mode_ui)
        mode_row.addWidget(self.mode_combo, 1)
        lay.addLayout(mode_row)

        self.token_edit = QLineEdit(self.control_conf.get("token") or "")
        self.token_edit.setEchoMode(QLineEdit.Password)
        self.token_edit.setPlaceholderText("可选：控制端与显示端约定同一个令牌")
        tok_row = QHBoxLayout()
        tok_row.addWidget(QLabel("令牌："))
        tok_row.addWidget(self.token_edit, 1)
        lay.addLayout(tok_row)

        self.server_box = QGroupBox("控制端")
        sl = QVBoxLayout(self.server_box)
        port_row = QHBoxLayout()
        port_row.addWidget(QLabel("监听端口："))
        self.port_spin = QSpinBox()
        self.port_spin.setRange(1024, 65535)
        self.port_spin.setValue(as_int(self.control_conf.get("server_port"), 8765))
        port_row.addWidget(self.port_spin)
        port_row.addStretch(1)
        sl.addLayout(port_row)

        self.share_weather_chk = QCheckBox("下发天气 Key / Host（仅局域网，建议配合令牌使用）")
        self.share_weather_chk.setChecked(as_bool(self.control_conf.get("share_weather"), False))
        sl.addWidget(self.share_weather_chk)
        self.signature_chk = QCheckBox("对下发内容做签名（令牌一致才接受）")
        self.signature_chk.setChecked(as_bool(self.control_conf.get("signature"), True))
        sl.addWidget(self.signature_chk)

        allow_row = QHBoxLayout()
        allow_row.addWidget(QLabel("允许网段："))
        self.allow_ips_edit = QLineEdit(self.control_conf.get("allow_ips") or "")
        self.allow_ips_edit.setPlaceholderText("留空 = 不限；如 192.168.1.0/24, 10.0.0.5")
        allow_row.addWidget(self.allow_ips_edit, 1)
        sl.addLayout(allow_row)

        ips = ", ".join(control.local_ips()) or "（未检测到局域网地址）"
        self.server_status = QLabel(
            "地址示例：http://%s:端口\n本机地址：%s" % ((control.local_ips() or ["127.0.0.1"])[0], ips)
        )
        self.server_status.setWordWrap(True)
        sl.addWidget(self.server_status)
        lay.addWidget(self.server_box)

        self.client_box = QGroupBox("显示端")
        cl = QVBoxLayout(self.client_box)
        url_row = QHBoxLayout()
        url_row.addWidget(QLabel("控制端地址："))
        self.url_edit = QLineEdit(self.control_conf.get("client_url") or "")
        self.url_edit.setPlaceholderText("192.168.1.10:8765")
        url_row.addWidget(self.url_edit, 1)
        cl.addLayout(url_row)
        itv_row = QHBoxLayout()
        itv_row.addWidget(QLabel("同步间隔（秒）："))
        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(10, 3600)
        self.interval_spin.setValue(as_int(self.control_conf.get("interval"), 60))
        itv_row.addWidget(self.interval_spin)
        itv_row.addStretch(1)
        cl.addLayout(itv_row)
        name_row = QHBoxLayout()
        name_row.addWidget(QLabel("本机名称："))
        self.client_name_edit = QLineEdit(self.control_conf.get("client_name") or "")
        self.client_name_edit.setPlaceholderText("留空 = 计算机名")
        name_row.addWidget(self.client_name_edit, 1)
        cl.addLayout(name_row)
        btn_row = QHBoxLayout()
        self.test_sync_btn = make_button("立即测试连接", self._test_sync)
        btn_row.addWidget(self.test_sync_btn)
        self.sync_status = QLabel(
            "上次同步：%s" % (self.control_conf.get("last_sync") or "从未同步")
        )
        btn_row.addWidget(self.sync_status, 1)
        cl.addLayout(btn_row)
        self.clients_btn = make_button("在线大屏…", self._open_clients)
        cl.addWidget(self.clients_btn, 0, Qt.AlignLeft)
        lay.addWidget(self.client_box)

        tip = QLabel(
            "控制端保存后立即开始监听；显示端保存后按间隔自动拉取，也可在主界面点同步按钮。\n"
            "下发内容：大屏外观 + 天气地区 + 全部考试数据（哈希不变时不会重复写库）。\n"
            "改端口/令牌/网段后控制端会自动重启服务。"
        )
        tip.setWordWrap(True)
        lay.addWidget(tip)
        lay.addStretch(1)
        self._update_mode_ui()
        return page

    def _update_mode_ui(self):
        mode = self.mode_combo.currentData()
        self.server_box.setVisible(mode == "server")
        self.client_box.setVisible(mode == "client")
        self.clients_btn.setVisible(mode == "server")

    # ---------- 通用页 ----------
    def _build_general_tab(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)
        self.start_chk = QCheckBox("开机自启动（推荐勾选）")
        self.start_chk.setChecked(autostart_enabled())
        self.full_chk = QCheckBox("启动后全屏显示")
        self.full_chk.setChecked(as_bool(self.config.get("fullscreen"), True))
        self.auto_chk = QCheckBox("启动后自动进入有考试进行的考试大屏")
        self.auto_chk.setChecked(as_bool(self.config.get("auto_enter_display"), False))
        for chk in (self.start_chk, self.full_chk, self.auto_chk):
            lay.addWidget(chk)

        about_row = QHBoxLayout()
        about_row.addWidget(make_button("关于 / 版本信息", self._open_about))
        about_row.addWidget(make_button("打开数据目录", self._open_data_dir))
        about_row.addWidget(make_button("打开日志", self._open_log))
        about_row.addStretch(1)
        lay.addLayout(about_row)
        lay.addStretch(1)
        return page

    def _open_about(self):
        from .about import AboutDialog

        AboutDialog(self).exec()

    def _open_data_dir(self):
        from app.paths import STORAGE_DIR

        try:
            os.startfile(STORAGE_DIR)  # noqa: S606 (Windows 打开资源管理器)
        except Exception as e:
            QMessageBox.warning(self, "提示", "无法打开目录：%s" % e)

    def _open_log(self):
        from app.paths import LOG_PATH

        try:
            os.startfile(LOG_PATH)  # noqa: S606
        except Exception as e:
            QMessageBox.warning(self, "提示", "无法打开日志：%s" % e)

    def _open_clients(self):
        if self.app is None or not self.app.control_server.running:
            QMessageBox.information(self, "提示", "控制端服务尚未启动")
            return
        from .clients import ClientsDialog

        ClientsDialog(self, self.app.control_server, self.app.db).exec()

    # ---------- 测试 ----------
    def _test_weather(self):
        scoped = _ScopedConfig(
            self.config,
            weather_key=self.key_edit.text().strip(),
            weather_host=self.host_edit.text().strip(),
            weather_location=self.loc_edit.text().strip(),
        )
        self.weather_btn.setEnabled(False)
        self.weather_btn.setText("测试中...")
        fetcher = WeatherFetcher(scoped, cache_path="")

        def worker():
            try:
                data = fetcher.fetch()
            except Exception as e:
                data = {"error": "天气请求异常：%s" % e}
            self._test_queue.put(data)

        threading.Thread(target=worker, daemon=True).start()
        self.test_poll_timer.start()

    def _poll_test_result(self):
        try:
            while True:
                data = self._test_queue.get_nowait()
                self.test_poll_timer.stop()
                self._show_test_result(data)
        except queue.Empty:
            pass
        except Exception:
            self.weather_btn.setEnabled(True)
            self.weather_btn.setText("测试天气")

    def _show_test_result(self, data):
        self.weather_btn.setEnabled(True)
        self.weather_btn.setText("测试天气")
        if data.get("error"):
            QMessageBox.critical(self, "测试失败", data["error"])
            return
        QMessageBox.information(
            self, "测试成功",
            f"连接成功！\n地区：{data['location']!s}  天气：{data['text']!s}"
            f"\n温度：{data['temp']!s}℃  湿度：{data['humidity']!s}"
            f"%  AQI：{data.get('aqi', '-')!s}",
        )

    def _test_sync(self):
        url = self.url_edit.text().strip()
        token = self.token_edit.text().strip()
        if not url:
            QMessageBox.information(self, "提示", "请先填写控制端地址")
            return
        if self._sync_testing:
            return
        self._sync_testing = True
        self.test_sync_btn.setEnabled(False)
        self.test_sync_btn.setText("测试中...")

        def worker():
            try:
                snap = control.fetch_snapshot(url, token, timeout=6)
                self._sync_queue.put((True, snap))
            except Exception as e:
                self._sync_queue.put((False, str(e)))

        threading.Thread(target=worker, daemon=True).start()
        self.sync_poll_timer.start()

    def _poll_sync_result(self):
        try:
            while True:
                ok, payload = self._sync_queue.get_nowait()
                self.sync_poll_timer.stop()
                self._sync_testing = False
                self.test_sync_btn.setEnabled(True)
                self.test_sync_btn.setText("立即测试连接")
                if not ok:
                    self.sync_status.setText("连接失败：%s" % payload)
                    QMessageBox.critical(self, "连接失败", payload)
                    return
                self.sync_status.setText(
                    "连接成功：%d 场考试 · 版本 %s"
                    % (len(payload.get("exams") or []), payload.get("app_version", "-"))
                )
                QMessageBox.information(
                    self, "连接成功",
                    "控制端可用。\n考试：%d 场\n外观主题：%s\n控制端版本：%s\n生成时间：%s" % (
                        len(payload.get("exams") or []),
                        (payload.get("ui") or {}).get("theme", "-"),
                        payload.get("app_version", "-"),
                        payload.get("generated_at", "-"),
                    ),
                )
        except queue.Empty:
            pass
        except Exception:
            self._sync_testing = False
            self.test_sync_btn.setEnabled(True)
            self.test_sync_btn.setText("立即测试连接")

    # ---------- 保存 ----------
    def _accent_value(self):
        accent = self.accent_combo.currentData() or ""
        if self.accent_combo.isEditable() and accent == "":
            typed = self.accent_combo.currentText().strip()
            if not typed or typed == "跟随主题":
                return ""
            candidate = typed if typed.startswith("#") else "#" + typed
            if QColor(candidate).isValid():
                return candidate
            QMessageBox.warning(self, "提示", "主色格式不正确，请填 #RRGGBB 或选择预设颜色")
            return None
        if accent and not QColor(accent).isValid():
            QMessageBox.warning(self, "提示", "主色格式不正确，请填 #RRGGBB 或选择预设颜色")
            return None
        return accent

    def on_save(self):
        accent = self._accent_value()
        if accent is None:
            return
        kiosk = self.kiosk_chk.isChecked()
        pin = self.pin_edit.text().strip()
        pin_hash = (self.ui_conf.get("pin_hash") or "").strip()
        if pin:
            if not is_valid_pin(pin):
                QMessageBox.warning(self, "提示", "PIN 需为 4–8 位数字")
                return
            pin_hash = hash_pin(pin)
        if kiosk and not pin_hash:
            QMessageBox.warning(self, "提示", "启用锁屏前请先设置 4–8 位数字 PIN")
            return

        values = {
            "weather_location": self.loc_edit.text().strip(),
            "fullscreen": self.full_chk.isChecked(),
            "auto_enter_display": self.auto_chk.isChecked(),
        }
        # 只有用户改过密钥/令牌才提交，避免把无法解密的原密文清空
        key_now = self.key_edit.text().strip()
        host_now = self.host_edit.text().strip()
        if key_now != self._orig_key or key_now:
            values["weather_key"] = key_now
        if host_now != self._orig_host or host_now:
            values["weather_host"] = host_now
        self.config.update(values)

        self.config.section("ui").update({
            "theme": self.theme_combo.currentData() or "dark",
            "accent": accent,
            "font_scale": round(self.scale_slider.value() / 100.0, 2),
            "show_clock": self.chk_clock.isChecked(),
            "show_date": self.chk_date.isChecked(),
            "show_weather": self.chk_weather.isChecked(),
            "show_subjects": self.chk_subjects.isChecked(),
            "clock_24h": self.chk_24h.isChecked(),
            "show_seconds": self.chk_seconds.isChecked(),
            "banner": self.banner_edit.text().strip(),
            "kiosk": kiosk,
            "pin_hash": pin_hash,
            "auto_follow": self.auto_follow_chk.isChecked(),
            "notice": self.notice_edit.text().strip(),
            "screen": self.screen_combo.currentData() or "",
            "display_scale": str(self.display_scale_combo.currentData() or "auto"),
            "display_mode": self.display_mode_combo.currentData() or "all",
            "progress_bar": self.progress_chk.isChecked(),
        })
        token_now = self.token_edit.text().strip()
        self.config.section("control").update({
            "mode": self.mode_combo.currentData() or "standalone",
            "server_port": self.port_spin.value(),
            "token": token_now,
            "share_weather": self.share_weather_chk.isChecked(),
            "signature": self.signature_chk.isChecked(),
            "allow_ips": self.allow_ips_edit.text().strip(),
            "client_url": self.url_edit.text().strip(),
            "interval": self.interval_spin.value(),
            "client_name": self.client_name_edit.text().strip(),
        })
        if not token_now and self._orig_token:
            self.config.clear_secret("control.token")
        self.config.save()
        if self.app is not None:
            self.app.weather.reset_location()
        ok, err = set_autostart(self.start_chk.isChecked())
        if not ok:
            QMessageBox.warning(self, "提示", "设置开机自启动失败：%s" % err)
        self.accept()

    def server_port(self):
        return self.port_spin.value()
