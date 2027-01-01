"""考试列表页：筛选、表格、空状态与主操作按钮。

本页不访问数据库；ExamApp 把查询结果整理成 rows 交给 populate()。
"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QScroller,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.version import APP_NAME

from .common import make_button


class ExamTable(QTableWidget):
    """考试列表：回车进入大屏（双击由 ExamListPage 的 exam_enter 信号处理）。"""

    enterPressed = Signal(int)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            row = self.currentRow()
            if row >= 0:
                self.enterPressed.emit(row)
                return
        super().keyPressEvent(event)


class ExamListPage(QWidget):
    new_requested = Signal()
    edit_requested = Signal()
    duplicate_requested = Signal()
    delete_requested = Signal()
    enter_requested = Signal()
    settings_requested = Signal()
    fullscreen_requested = Signal()
    exit_requested = Signal()
    sync_requested = Signal()
    clients_requested = Signal()
    filter_changed = Signal()
    exam_enter = Signal(int)

    def __init__(self, palette, fonts, touch_mode=True, parent=None):
        super().__init__(parent)
        self._palette = palette
        self._fonts = fonts
        self._touch_mode = touch_mode
        self._rows = []
        self._total_count = 0
        self._keyword = ""
        self._build()
        self.apply_style(palette, fonts)
        self.apply_touch(touch_mode)

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 18, 28, 18)
        root.setSpacing(12)

        header = QHBoxLayout()
        self.title_label = QLabel(APP_NAME)
        header.addWidget(self.title_label, 1)
        self.sync_chip = QLabel("")
        self.sync_chip.setObjectName("chip")
        self.sync_chip.setVisible(False)
        header.addWidget(self.sync_chip)
        self.clients_btn = make_button("在线大屏", self.clients_requested.emit)
        self.clients_btn.setVisible(False)
        header.addWidget(self.clients_btn)
        self.sync_btn = make_button("同步", self.sync_requested.emit)
        self.sync_btn.setVisible(False)
        header.addWidget(self.sync_btn)
        self.settings_btn = make_button("设置", self.settings_requested.emit)
        header.addWidget(self.settings_btn)
        self.main_fullscreen_btn = make_button("全屏", self.fullscreen_requested.emit)
        header.addWidget(self.main_fullscreen_btn)
        self.exit_btn = make_button("退出", self.exit_requested.emit, danger=True)
        header.addWidget(self.exit_btn)
        root.addLayout(header)

        self.tip_label = QLabel(
            "双击考试进入大屏 · 右键可修改 / 复制 / 删除 · Enter 进入 · F11 全屏 · F12 退出"
        )
        root.addWidget(self.tip_label)

        filter_row = QHBoxLayout()
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("筛选考试 / 科目 / 考场…（Ctrl+F）")
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.textChanged.connect(self._on_filter_changed)
        filter_row.addWidget(self.filter_edit, 1)
        self.count_label = QLabel("")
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
        for col, width in ((1, 130), (2, 90), (3, 130)):
            self.exam_table.horizontalHeader().setSectionResizeMode(col, QHeaderView.Fixed)
            self.exam_table.setColumnWidth(col, width)
        self.exam_table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.exam_table.cellDoubleClicked.connect(lambda row, _col: self.exam_enter.emit(row))
        self.exam_table.enterPressed.connect(self.exam_enter.emit)
        self.exam_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.exam_table.customContextMenuRequested.connect(self._show_context_menu)

        self.table_stack = QStackedWidget()
        self.table_stack.addWidget(self.exam_table)

        self.empty_page = QWidget()
        empty_layout = QVBoxLayout(self.empty_page)
        empty_layout.addStretch(1)
        self.empty_title = QLabel("还没有考试安排")
        self.empty_title.setAlignment(Qt.AlignCenter)
        self.empty_hint = QLabel("")
        self.empty_hint.setAlignment(Qt.AlignCenter)
        self.empty_hint.setWordWrap(True)
        self.empty_new_btn = make_button("＋ 新建第一场考试", self.new_requested.emit, accent=True)
        empty_layout.addWidget(self.empty_title)
        empty_layout.addWidget(self.empty_hint)
        empty_layout.addSpacing(8)
        empty_layout.addWidget(self.empty_new_btn, 0, Qt.AlignHCenter)
        empty_layout.addStretch(1)
        self.table_stack.addWidget(self.empty_page)
        root.addWidget(self.table_stack, 1)

        btns = QHBoxLayout()
        self.new_btn = make_button("新建考试", self.new_requested.emit, accent=True)
        self.edit_btn = make_button("修改考试", self.edit_requested.emit)
        self.duplicate_btn = make_button("复制考试", self.duplicate_requested.emit)
        self.delete_btn = make_button("删除考试", self.delete_requested.emit, danger=True)
        self.enter_btn = make_button("进入考试大屏", self.enter_requested.emit, accent=True)
        btns.addWidget(self.new_btn)
        btns.addWidget(self.edit_btn)
        btns.addWidget(self.duplicate_btn)
        btns.addWidget(self.delete_btn)
        btns.addStretch(1)
        btns.addWidget(self.enter_btn)
        root.addLayout(btns)

    # ------------------------------------------------------------------ 样式
    def apply_style(self, palette, fonts):
        self._palette = palette
        self._fonts = fonts
        p = palette
        self.title_label.setFont(fonts.title)
        self.title_label.setStyleSheet("color: %s;" % p["accent"])
        self.tip_label.setFont(fonts.small)
        self.tip_label.setStyleSheet("color: %s;" % p["fg_dim"])
        self.filter_edit.setFont(fonts.body)
        self.count_label.setFont(fonts.small)
        self.count_label.setStyleSheet("color: %s;" % p["fg_dim"])
        self.empty_title.setFont(fonts.title)
        self.empty_title.setStyleSheet("color: %s;" % p["fg_dim"])
        self.empty_hint.setFont(fonts.body)
        self.empty_hint.setStyleSheet("color: %s;" % p["fg_dim"])

    def apply_touch(self, touch):
        self._touch_mode = touch
        try:
            vh = self.exam_table.verticalHeader()
            vh.setMinimumSectionSize(56 if touch else 28)
            vh.setDefaultSectionSize(56 if touch else 34)
            viewport = self.exam_table.viewport()
            QScroller.ungrabGesture(viewport)
            if touch:
                QScroller.grabGesture(viewport, QScroller.LeftMouseButtonGesture)
        except Exception:
            pass
        self._apply_row_heights()

    def _apply_row_heights(self):
        if not self._touch_mode:
            return
        for row in range(self.exam_table.rowCount()):
            if self.exam_table.rowHeight(row) < 56:
                self.exam_table.setRowHeight(row, 56)

    def set_fullscreen_label(self, fullscreen):
        self.main_fullscreen_btn.setText("退出全屏" if fullscreen else "全屏")

    # ------------------------------------------------------------------ 数据
    def _on_filter_changed(self, _text):
        self.filter_changed.emit()

    def set_filter_text(self, text):
        self.filter_edit.setText(text)

    def focus_filter(self):
        self.filter_edit.setFocus()
        self.filter_edit.selectAll()

    def keyword(self):
        return self.filter_edit.text().strip()

    def populate(self, rows, total_count, selected_id=None):
        """rows: [{id, name, date_range, count, status}]；total_count 为未筛选前的考试总数。"""
        keyword = self.keyword()
        self._rows = list(rows)
        self._total_count = int(total_count)
        self._keyword = keyword
        table = self.exam_table
        table.setRowCount(0)
        hot = QColor(self._palette["hot"])
        for row_data in self._rows:
            r = table.rowCount()
            table.insertRow(r)
            items = [
                QTableWidgetItem(row_data["name"]),
                QTableWidgetItem(row_data["date_range"]),
                QTableWidgetItem(str(row_data["count"])),
                QTableWidgetItem(row_data["status"]),
            ]
            items[0].setData(Qt.UserRole, row_data["id"])
            for c, it in enumerate(items):
                it.setTextAlignment(Qt.AlignCenter if c else (Qt.AlignLeft | Qt.AlignVCenter))
                if row_data["status"] == "考试进行中":
                    it.setForeground(hot)
                table.setItem(r, c, it)
        table.resizeRowsToContents()
        self._apply_row_heights()

        if self._rows:
            self.table_stack.setCurrentWidget(table)
            target = None
            if selected_id is not None:
                target = self._row_for_exam(selected_id)
            if target is None:
                # 保持当前选中行；都没有就默认选第一行，按钮不会“看起来能点却没反应”
                current = table.currentRow()
                target = current if 0 <= current < table.rowCount() else 0
            table.selectRow(target)
        else:
            self.table_stack.setCurrentWidget(self.empty_page)
            if self._total_count == 0:
                self.empty_title.setText("还没有考试安排")
                self.empty_hint.setText(
                    "点击下面的按钮新建第一场考试；\n也可以把 Excel / 微信里的多行安排粘到「新建考试 → 批量粘贴」。"
                )
                self.empty_new_btn.setVisible(True)
            else:
                self.empty_title.setText("没有找到匹配的考试")
                self.empty_hint.setText("换个关键词试试，或点筛选框右侧的 × 清空筛选。")
                self.empty_new_btn.setVisible(False)

        if keyword and self._total_count != len(self._rows):
            self.count_label.setText("筛选出 %d / 共 %d 场" % (len(self._rows), self._total_count))
        else:
            self.count_label.setText("共 %d 场考试" % self._total_count)

    def _row_for_exam(self, exam_id):
        for r, row_data in enumerate(self._rows):
            if row_data["id"] == exam_id:
                return r
        return None

    def exam_id_at(self, row):
        if 0 <= row < len(self._rows):
            return self._rows[row]["id"]
        return None

    def selected_exam_id(self):
        row = self.exam_table.currentRow()
        return self.exam_id_at(row)

    def select_exam(self, exam_id):
        row = self._row_for_exam(exam_id)
        if row is None:
            return False
        self.exam_table.selectRow(row)
        self.exam_table.scrollToItem(self.exam_table.item(row, 0))
        return True

    def select_after_delete(self, old_row):
        if not self._rows:
            return
        row = min(max(old_row, 0), len(self._rows) - 1)
        self.exam_table.selectRow(row)

    # ------------------------------------------------------------------ 集控角标
    def set_sync_chip(self, text, tooltip=""):
        self.sync_chip.setText(text)
        self.sync_chip.setToolTip(tooltip)
        self.sync_chip.setVisible(True)

    def set_mode_controls(self, sync_visible, clients_visible):
        self.sync_btn.setVisible(bool(sync_visible))
        self.clients_btn.setVisible(bool(clients_visible))

    # ------------------------------------------------------------------ 右键菜单
    def _show_context_menu(self, pos):
        index = self.exam_table.indexAt(pos)
        if not index.isValid():
            return
        self.exam_table.selectRow(index.row())
        menu = QMenu(self)
        menu.addAction("进入考试大屏", lambda: self.exam_enter.emit(index.row()))
        menu.addSeparator()
        menu.addAction("修改考试", self.edit_requested.emit)
        menu.addAction("复制考试", self.duplicate_requested.emit)
        menu.addAction("删除考试", self.delete_requested.emit)
        menu.exec(self.exam_table.viewport().mapToGlobal(pos))
