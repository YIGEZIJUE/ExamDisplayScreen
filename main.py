"""考试信息大屏展示系统 —— 程序入口。

    python main.py            正常启动

界面层见 ui/，配置/数据/天气/集控见 app/。
"""

import ctypes
import logging
import logging.handlers
import sys
import threading
from ctypes import wintypes

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from app.config import Config
from app.db import Database
from app.elevation import ensure_admin
from app.paths import (
    LOG_PATH,
    STARTUP_RUN_NAME,
    cleanup_stale_runtime,
    mark_runtime,
    resource_path,
)
from app.version import APP_NAME, __release_date__, __version__
from ui.common import fade_in, load_icon, pick_family
from ui.mainwindow import ExamApp

_SINGLE_INSTANCE_MUTEX = None


def enable_dpi_awareness():
    """尽量开启每显示器 DPI 感知（v2 优先），避免窗口被缩放模糊。"""
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
            return
        except Exception:
            pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def _set_logging():
    """日志落盘（轮转，最多 2×512KB）+ 未捕获异常钩子。"""
    try:
        handler = logging.handlers.RotatingFileHandler(
            LOG_PATH, maxBytes=512 * 1024, backupCount=2, encoding="utf-8"
        )
    except Exception:
        handler = logging.NullHandler()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[handler],
        force=True,
    )
    sys.excepthook = _excepthook
    threading.excepthook = lambda args: logging.error(
        "后台线程异常", exc_info=(args.exc_type, args.exc_value, args.exc_traceback)
    )


def _is_showing_display():
    app = QApplication.instance()
    if app is None:
        return False
    for widget in app.topLevelWidgets():
        if getattr(widget, "_in_display", False):
            return True
    return False


def _excepthook(etype, value, tb):
    logging.error("未捕获异常", exc_info=(etype, value, tb))
    # 大屏展示时不要弹模态框：没人会点，画面会一直停在错误对话框上
    if _is_showing_display():
        return
    try:
        if QApplication.instance() is not None:
            QMessageBox.critical(
                None,
                APP_NAME,
                "程序发生未处理的错误，信息已写入日志：\n" + str(value),
            )
    except Exception:
        pass


def _acquire_single_instance():
    """单实例保护：重复启动时提示并退出，避免双开互相覆盖配置/数据库。"""
    global _SINGLE_INSTANCE_MUTEX
    try:
        k32 = ctypes.windll.kernel32
        k32.CreateMutexW.restype = wintypes.HANDLE
        k32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        name = STARTUP_RUN_NAME + ".SingleInstance"
        h = k32.CreateMutexW(None, False, name)
        if not h:
            return True
        _SINGLE_INSTANCE_MUTEX = h
        if k32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            try:
                # MB_ICONERROR | MB_SETFOREGROUND | MB_TOPMOST
                ctypes.windll.user32.MessageBoxW(
                    None, APP_NAME + " 已在运行中。", APP_NAME, 0x10 | 0x10000 | 0x40000
                )
            except Exception:
                pass
            return False
    except Exception:
        pass
    return True


def _notify_if_running():
    """提权之前先看一眼是否已有实例，避免仅为提示“已在运行”而弹一次 UAC。"""
    try:
        k32 = ctypes.windll.kernel32
        k32.OpenMutexW.restype = wintypes.HANDLE
        k32.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        handle = k32.OpenMutexW(0x00100000, False, STARTUP_RUN_NAME + ".SingleInstance")
        if handle:
            try:
                k32.CloseHandle.argtypes = [wintypes.HANDLE]
                k32.CloseHandle(handle)
            except Exception:
                pass
            try:
                ctypes.windll.user32.MessageBoxW(
                    None, APP_NAME + " 已在运行中。", APP_NAME, 0x10 | 0x10000 | 0x40000
                )
            except Exception:
                pass
            return True
    except Exception:
        pass
    return False


def main():
    _set_logging()
    if _notify_if_running():
        return
    # 非管理员时自动通过 UAC 以管理员身份重启；用户在 UAC 里取消则继续以当前权限运行
    if not ensure_admin():
        return
    if not _acquire_single_instance():
        return
    # 先给当前解包目录打标记，再清理上次异常退出留下的同名标记目录
    try:
        mark_runtime()
        removed = cleanup_stale_runtime()
        if removed:
            logging.info("已清理 %d 个残留的解包目录", removed)
    except Exception:
        logging.exception("清理残留解包目录失败")
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setOrganizationName("ExamDisplayScreen")
    app.setFont(pick_family())
    icon = load_icon(resource_path("assets", "app.ico"))
    if not icon.isNull():
        app.setWindowIcon(icon)
    cfg = Config()
    db = Database()
    win = ExamApp(cfg, db)
    win.show()
    fade_in(win, duration=380)
    logging.info("启动完成：版本 %s（%s）", __version__, __release_date__)
    sys.exit(app.exec())


def _run():
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        logging.exception("程序启动或运行失败")
        try:
            QApplication.instance() or QApplication(sys.argv)
            QMessageBox.critical(None, APP_NAME, "程序初始化失败，详细信息已写入日志文件。")
        except Exception:
            pass
        sys.exit(1)


enable_dpi_awareness()

if __name__ == "__main__":
    _run()
