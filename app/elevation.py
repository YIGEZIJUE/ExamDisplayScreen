"""Windows 自动提权：非管理员启动时自动通过 UAC 以管理员身份重新启动。"""

import ctypes
import logging
import os
import subprocess
import sys
from ctypes import wintypes


def is_admin():
    """当前进程是否拥有管理员令牌。"""
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_command(argv=None):
    """返回用于重新启动自己的 (可执行文件, 命令行参数)。"""
    argv = list(sys.argv if argv is None else argv)
    if getattr(sys, "frozen", False):
        return sys.executable, subprocess.list2cmdline(argv[1:])
    script = os.path.abspath(argv[0])
    return sys.executable, subprocess.list2cmdline([script] + argv[1:])


def _runas(exe, params):
    """调用 ShellExecuteW("runas")，返回 > 32 表示成功启动新进程。"""
    try:
        fn = ctypes.windll.shell32.ShellExecuteW
        fn.argtypes = [
            wintypes.HWND,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            ctypes.c_int,
        ]
        fn.restype = wintypes.HINSTANCE
        rc = fn(None, "runas", exe, params, None, 1)
        return int(rc or 0)
    except Exception:
        logging.exception("ShellExecuteW runas 调用失败")
        return 0


def try_elevate(argv=None):
    """尝试以管理员身份重启；返回 True 表示管理员副本已成功启动。"""
    if is_admin():
        return False
    exe, params = relaunch_command(argv)
    rc = _runas(exe, params)
    if rc > 32:
        return True
    logging.info("未获得管理员权限（UAC 被取消？返回码 %s），继续以当前权限运行", rc)
    return False


def ensure_admin(argv=None):
    """返回 True 表示当前进程继续启动；False 表示管理员副本已启动、当前进程应退出。"""
    if os.environ.get("EXAM_DISPLAY_NO_ELEVATE") == "1":
        return True
    if is_admin():
        return True
    if try_elevate(argv):
        logging.info("已通过 UAC 启动管理员副本，当前进程退出")
        return False
    return True
