"""开机自启动（HKCU Run）。"""

import os
import sys

try:
    import winreg
except ImportError:  # 非 Windows
    winreg = None

from .paths import STARTUP_RUN_NAME

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def startup_command():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    exe = pyw if os.path.exists(pyw) else sys.executable
    script = os.path.abspath(sys.argv[0])
    return f'"{exe}" "{script}"'


def is_enabled():
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as k:
            winreg.QueryValueEx(k, STARTUP_RUN_NAME)
        return True
    except OSError:
        return False


def set_enabled(enabled):
    """设置开机自启，返回 (是否成功, 错误信息)。"""
    if winreg is None:
        return False, "开机自启动仅支持 Windows 系统"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if enabled:
                winreg.SetValueEx(k, STARTUP_RUN_NAME, 0, winreg.REG_SZ, startup_command())
            else:
                try:
                    winreg.DeleteValue(k, STARTUP_RUN_NAME)
                except FileNotFoundError:
                    pass
        return True, ""
    except OSError as e:
        return False, str(e)
