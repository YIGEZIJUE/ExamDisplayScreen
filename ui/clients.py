"""在线大屏看板：控制端查看哪些显示端在线、显示什么，并下发远程命令。"""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from .common import make_button


class ClientsDialog(QDialog):
    def __init__(self, parent, server, db=None):
        super().__init__(parent)
        self.server = server
        self.db = db
        self.setWindowTitle("在线大屏")
        self.setModal(False)
        self.resize(880, 460)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(10)
        self.tip = QLabel("显示端每同步一次即更新这里；超过 3 分钟没心跳会标灰。")
        root.addWidget(self.tip)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["状态", "名称", "IP", "版本", "当前考试", "最后同步"])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        for col, width in ((0, 70), (2, 130), (3, 90), (4, 180), (5, 110)):
            self.table.horizontalHeader().setSectionResizeMode(col, QHeaderView.Fixed)
            self.table.setColumnWidth(col, width)
        root.addWidget(self.table, 1)

        show_row = QHBoxLayout()
        show_row.addWidget(QLabel("让所有大屏显示："))
        self.exam_combo = QComboBox()
        self.exam_combo.setMinimumWidth(260)
        if db is not None:
            for exam in db.get_exams():
                self.exam_combo.addItem(exam["name"], exam.get("uid") or "")
        self.exam_combo.setEnabled(self.exam_combo.count() > 0)
        show_row.addWidget(self.exam_combo, 1)
        self.show_btn = make_button("下发切换", self.show_selected)
        self.show_btn.setEnabled(self.exam_combo.count() > 0)
        show_row.addWidget(self.show_btn)
        root.addLayout(show_row)

        btns = QHBoxLayout()
        btns.addWidget(make_button("刷新列表", self.refresh))
        btns.addWidget(make_button("让所有大屏立即刷新", self.refresh_all))
        btns.addWidget(make_button("重载所有大屏", self.reload_all, danger=True))
        btns.addStretch(1)
        btns.addWidget(make_button("关闭", self.close))
        root.addLayout(btns)

        self.timer = QTimer(self)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        self.refresh()

    def refresh(self):
        clients = self.server.clients_snapshot()
        self.table.setRowCount(0)
        for client in clients:
            row = self.table.rowCount()
            self.table.insertRow(row)
            online = bool(client.get("online"))
            age = int(client.get("age") or 0)
            last = "刚刚" if age < 10 else ("%d 秒前" % age if age < 60 else "%d 分钟前" % (age // 60))
            items = [
                QTableWidgetItem("在线" if online else "离线"),
                QTableWidgetItem(client.get("name") or "-"),
                QTableWidgetItem(client.get("ip") or "-"),
                QTableWidgetItem(client.get("version") or "-"),
                QTableWidgetItem(client.get("current_exam") or "-"),
                QTableWidgetItem(last),
            ]
            for col, item in enumerate(items):
                item.setTextAlignment(Qt.AlignCenter if col in (0, 2, 3, 5) else (Qt.AlignLeft | Qt.AlignVCenter))
                if col == 0:
                    item.setForeground(QColor("#5fe0a8" if online else "#9db1cc"))
                self.table.setItem(row, col, item)

    def refresh_all(self):
        self.server.queue_command("refresh")
        QMessageBox.information(self, "已下发", "所有显示端会在下一次同步时立即刷新显示内容。")

    def show_selected(self):
        uid = self.exam_combo.currentData() or ""
        if not uid:
            return
        self.server.queue_command("show", uid)
        QMessageBox.information(
            self, "已下发", "所有显示端会在下一次同步时切换到「%s」。" % self.exam_combo.currentText()
        )

    def reload_all(self):
        if QMessageBox.question(
            self,
            "确认重载",
            "会让所有显示端重启程序，确认继续？",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        ) != QMessageBox.Yes:
            return
        self.server.queue_command("reload")
        QMessageBox.information(self, "已下发", "所有显示端会在下一次同步时自动重启。")

    def closeEvent(self, event):
        self.timer.stop()
        super().closeEvent(event)
