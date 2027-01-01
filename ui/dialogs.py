"""考试编辑对话框；设置对话框在 ui/settings_dialog.py（此处保留导入兼容）。"""

import re
import sqlite3

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.timeutil import (
    normalize_date,
    normalize_hhmm,
    parse_minutes,
    subject_minutes,
    validate_date,
    validate_hhmm,
)

from . import theme
from .common import make_button
from .settings_dialog import SettingsDialog, _ScopedConfig  # noqa: F401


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
            ["日期（留空=每天）", "科目名称", "开始时间", "结束时间", "考场(可选)", "备注(可选)"]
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
        for col, wd in ((0, 140), (2, 100), (3, 100), (4, 110), (5, 140)):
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
            "快捷键：回车=添加到列表；双击单元格直接改；Del=删除选中行；Ctrl+D=复制选中行；Ctrl+Enter=保存。\n"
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
        self.saved_exam_id = None
        self._initial_state = self._state_snapshot()
        QShortcut(QKeySequence("Ctrl+Return"), self, self.on_ok)

    def _state_snapshot(self):
        return (
            self.name_edit.text().strip(),
            tuple(
                (r["date"], r["name"], r["start"], r["end"], r["room"], r["note"])
                for r in self._table_rows()
            ),
        )

    def _is_dirty(self):
        return self._state_snapshot() != self._initial_state

    def reject(self):
        """取消 / Esc / 关闭窗口时，有未保存修改先确认，避免误丢录入内容。"""
        if self._is_dirty():
            if (
                QMessageBox.question(
                    self,
                    "放弃修改",
                    "当前考试有未保存的修改，确定放弃吗？",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                != QMessageBox.Yes
            ):
                return
        super().reject()

    def showEvent(self, event):
        super().showEvent(event)
        self._fit_row_height()
        self.name_edit.setFocus()
        self.name_edit.selectAll()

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
    def _highlight_row(self, row):
        self.subj_table.selectRow(row)
        item = self.subj_table.item(row, 0)
        if item is not None:
            self.subj_table.scrollToItem(item)
        self.subj_table.setFocus()

    def _validate_rows(self):
        rows = self._table_rows()
        for i, r in enumerate(rows, 1):
            if not r["name"]:
                QMessageBox.warning(self, "提示", "第 %d 行缺少科目名称" % i)
                self._highlight_row(i - 1)
                return None
            if r["date"] and not validate_date(r["date"]):
                QMessageBox.warning(self, "提示", "第 %d 行日期格式错误：%s" % (i, r["date"]))
                self._highlight_row(i - 1)
                return None
            if not validate_hhmm(r["start"]) or not validate_hhmm(r["end"]):
                QMessageBox.warning(self, "提示", "第 %d 行时间格式错误：%s - %s" % (i, r["start"], r["end"]))
                self._highlight_row(i - 1)
                return None
            if parse_minutes(r["start"]) == parse_minutes(r["end"]):
                QMessageBox.warning(self, "提示", "第 %d 行开始时间不能等于结束时间" % i)
                self._highlight_row(i - 1)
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
                saved_id = self.exam["id"]
            else:
                saved_id = self.db.add_exam(name, subjects)
        except sqlite3.IntegrityError:
            QMessageBox.warning(self, "提示", "考试名称「%s」已存在，请换一个名称。" % name)
            self.name_edit.setFocus()
            return
        except Exception as e:
            QMessageBox.critical(self, "错误", "保存失败：%s" % e)
            return
        self.saved_exam_id = saved_id
        self.accept()


# ---------------------------------------------------------------------------
# 设置
# ---------------------------------------------------------------------------
