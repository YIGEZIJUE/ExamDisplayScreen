"""阻止 Windows 在大屏展示期间息屏 / 睡眠。"""

import ctypes
import logging

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002
_FLAGS = ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED

_active = False


def prevent_sleep():
    """大屏进入展示时调用；重复调用无副作用。"""
    global _active
    if _active:
        return True
    try:
        ctypes.windll.kernel32.SetThreadExecutionState(_FLAGS)
        _active = True
        return True
    except Exception:
        logging.debug("SetThreadExecutionState 不可用", exc_info=True)
        return False


def allow_sleep():
    """退出展示时恢复系统默认电源行为。"""
    global _active
    if not _active:
        return
    try:
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
    except Exception:
        logging.debug("恢复电源状态失败", exc_info=True)
    _active = False
