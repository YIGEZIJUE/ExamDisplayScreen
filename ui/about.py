"""关于对话框：版本、数据目录、日志、许可与数据来源。"""

import os
import webbrowser

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QVBoxLayout

from app.elevation import is_admin
from app.paths import LOG_PATH, STORAGE_DIR
from app.version import APP_NAME, PROJECT_URL, __release_date__, __version__

from .common import make_button


class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("关于 %s" % APP_NAME)
        self.setModal(True)
        self.setMinimumWidth(560)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 18)
        root.setSpacing(10)

        title = QLabel(APP_NAME)
        f = title.font()
        f.setPointSize(f.pointSize() + 6)
        f.setBold(True)
        title.setFont(f)
        root.addWidget(title)

        version = QLabel(
            "版本 %s · %s · 当前权限：%s"
            % (__version__, __release_date__, "管理员" if is_admin() else "标准用户")
        )
        root.addWidget(version)

        desc = QLabel(
            "面向考场 / 教务场景的 Windows 大屏展示程序：时钟、天气、考试科目，\n"
            "支持局域网集控与在线大屏看板。"
        )
        desc.setWordWrap(True)
        root.addWidget(desc)

        data = QLabel("数据目录：%s\n日志文件：%s" % (STORAGE_DIR, LOG_PATH))
        data.setTextInteractionFlags(Qt.TextSelectableByMouse)
        data.setStyleSheet("color: #9db1cc;")
        data.setWordWrap(True)
        root.addWidget(data)

        legal = QLabel(
            "许可证：MIT（本项目代码）。\n"
            "界面基于 PySide6 / Qt（LGPLv3），分发时请附 Qt 许可证文本。\n"
            "天气数据：和风天气 QWeather（https://www.qweather.com）。"
        )
        legal.setWordWrap(True)
        legal.setStyleSheet("color: #9db1cc;")
        root.addWidget(legal)

        btns = QHBoxLayout()
        if PROJECT_URL:
            btns.addWidget(make_button("打开 GitHub 仓库", self._open_repo))
        btns.addWidget(make_button("打开数据目录", self._open_data))
        btns.addWidget(make_button("打开日志", self._open_log))
        btns.addStretch(1)
        btns.addWidget(make_button("关闭", self.accept, accent=True))
        root.addLayout(btns)

    def _open_repo(self):
        try:
            webbrowser.open(PROJECT_URL)
        except Exception:
            pass

    def _open_data(self):
        try:
            os.startfile(STORAGE_DIR)  # noqa: S606
        except Exception:
            pass

    def _open_log(self):
        try:
            os.startfile(LOG_PATH)  # noqa: S606
        except Exception:
            pass
