"""
考试信息大屏展示系统（PySide6 版）
功能：
  - 考试管理（新建 / 修改 / 删除）
  - 考试大屏展示（数字时钟、天气信息、考试科目列表，正在考试科目高亮）
  - 数据持久化（SQLite）
  - 天气信息（和风天气 QWeather API，可自定义地区）
  - 开机自启动（Windows 注册表）
  - 圆角卡片式界面（QSS 样式）
  - 敏感配置加密存储（Windows DPAPI，仅解密到内存）
快捷键：F11 全屏切换，Esc 返回考试列表，F12 退出程序
"""

import os
import sys
import json
import queue
import re
import zlib
import sqlite3
import threading
import urllib.error
import urllib.parse
import urllib.request
import base64
import ctypes
import logging
import logging.handlers
import tempfile
import unicodedata
from ctypes import wintypes
from datetime import datetime, timedelta

from PySide6.QtCore import Qt, QTimer, QPropertyAnimation, QEasingCurve, QAbstractAnimation
from PySide6.QtGui import (
    QFont,
    QFontDatabase,
    QFontMetrics,
    QColor,
    QShortcut,
    QKeySequence,
    QGuiApplication,
)
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QFrame,
    QLabel,
    QPushButton,
    QLineEdit,
    QVBoxLayout,
    QHBoxLayout,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
    QScrollArea,
    QCheckBox,
    QMessageBox,
    QDialog,
    QPlainTextEdit,
    QAbstractItemView,
    QStackedWidget,
    QGraphicsOpacityEffect,
)

try:
    from shiboken6 import isValid as _qt_is_valid
except Exception:  # 极端情况下拿不到 shiboken，退化为不做校验

    def _qt_is_valid(_obj):
        return True


try:
    import winreg
except ImportError:
    winreg = None

try:
    import ctypes
except ImportError:
    ctypes = None


def enable_dpi_awareness():
    """尽量开启每显示器DPI感知（v2优先），避免Windows对窗口位图缩放导致模糊与遮挡"""
    if ctypes is None:
        return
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


enable_dpi_awareness()

APP_NAME = "考试信息大屏展示系统"
if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(sys.executable)
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))


def _dir_writable(path):
    """真正写一个临时文件判断目录可写（Windows 上 os.access 对只读目录并不可靠）"""
    try:
        probe = os.path.join(path, ".write_probe_%d" % os.getpid())
        with open(probe, "w", encoding="utf-8") as f:
            f.write("")
        os.remove(probe)
        return True
    except OSError:
        return False


def _storage_dir():
    """程序目录优先；不可写时（如装在 Program Files）退到用户数据目录，避免启动即崩。"""
    if _dir_writable(APP_DIR):
        return APP_DIR
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or tempfile.gettempdir()
    alt = os.path.join(base, "ExamDisplayScreen")
    try:
        os.makedirs(alt, exist_ok=True)
    except OSError:
        return APP_DIR
    return alt if _dir_writable(alt) else APP_DIR


STORAGE_DIR = _storage_dir()
DB_PATH = os.path.join(STORAGE_DIR, "exam_data.db")
CONFIG_PATH = os.path.join(STORAGE_DIR, "config.json")
STARTUP_RUN_NAME = "ExamDisplayScreen"

LOG_PATH = os.path.join(STORAGE_DIR, "app.log")


_SINGLE_INSTANCE_MUTEX = None


def _set_logging():
    """日志落盘（轮转，最多 2×512KB）+ 未捕获异常钩子；日志目录不可写时降级为丢弃。"""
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


def _excepthook(etype, value, tb):
    logging.error("未捕获异常", exc_info=(etype, value, tb))
    try:
        if QApplication.instance() is not None:
            QMessageBox.critical(None, APP_NAME, "程序发生未处理的错误，信息已写入日志：\n" + str(value))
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
                ctypes.windll.user32.MessageBoxW(None, APP_NAME + " 已在运行中。", APP_NAME, 0x10)
            except Exception:
                pass
            return False
    except Exception:
        pass
    return True

BG = "#0a1628"
BG_SOFT = "#14263f"
BG_CARD = "#10203a"
FG = "#eef4ff"
FG_DIM = "#9db1cc"
ACCENT = "#22c8ff"
HOT = "#ffb648"
HOT_BG = "#3a2c10"
OK_G = "#5fe0a8"
ERR = "#ff5f6d"

WEATHER_REFRESH_SEC = 1200
WEATHER_RETRY_SEC = 60

STYLE_SHEET = "".join(
    [
        '\n* { font-family: "Microsoft YaHei UI"; }\nQMainWindow, QDialog { background-color: ',
        f"{BG!s}",
        "; }\nQWidget { color: ",
        f"{FG!s}",
        "; background: transparent; }\nQFrame#card { background-color: ",
        f"{BG_CARD!s}",
        "; border: none; border-radius: 16px; }\nQFrame#subjectRow { background-color: ",
        f"{BG_CARD!s}",
        '; border: 1px solid transparent; border-radius: 12px; }\nQFrame#subjectRow[running="true"] { background-color: ',
        f"{HOT_BG!s}",
        "; border: 1px solid ",
        f"{HOT!s}",
        "; }\nQLabel { background: transparent; }\nQLabel#subjectName { color: ",
        f"{FG!s}",
        '; }\nQLabel#subjectName[running="true"] { color: #ffffff; }\nQLabel#subjectName[finished="true"] { color: ',
        f"{FG_DIM!s}",
        "; }\nQLabel#subjectTime { color: ",
        f"{FG_DIM!s}",
        '; }\nQLabel#subjectTime[running="true"] { color: #ffd9a1; }\nQLabel#subjectStatus { color: ',
        f"{FG_DIM!s}",
        '; }\nQLabel#subjectStatus[running="true"] { color: ',
        f"{HOT!s}",
        '; }\nQLabel#subjectStatus[finished="true"] { color: ',
        f"{OK_G!s}",
        "; }\nQPushButton {\n    background-color: ",
        f"{BG_SOFT!s}",
        "; color: ",
        f"{FG!s}",
        "; border: none; border-radius: 10px;\n    padding: 8px 20px; font-size: 12pt;\n}\nQPushButton:hover { background-color: #1c3658; }\nQPushButton:pressed { background-color: #162c48; }\nQPushButton:disabled { color: #5a6f8c; }\nQPushButton#accent { background-color: ",
        f"{ACCENT!s}",
        "; color: #00131f; font-weight: bold; }\nQPushButton#accent:hover { background-color: #52d6ff; }\nQPushButton#danger { background-color: #3a1c1c; color: ",
        f"{ERR!s}",
        "; }\nQPushButton#danger:hover { background-color: #4a2424; }\nQLineEdit {\n    background-color: ",
        f"{BG_SOFT!s}",
        "; color: ",
        f"{FG!s}",
        "; border: 1px solid #1e3a5f; border-radius: 8px;\n    padding: 7px 10px; selection-background-color: ",
        f"{ACCENT!s}",
        "; selection-color: #00131f;\n}\nQLineEdit:focus { border: 1px solid ",
        f"{ACCENT!s}",
        "; }\nQPlainTextEdit {\n    background-color: ",
        f"{BG_SOFT!s}",
        "; color: ",
        f"{FG!s}",
        "; border: 1px solid #1e3a5f; border-radius: 8px;\n    padding: 6px; selection-background-color: ",
        f"{ACCENT!s}",
        ";\n}\nQPlainTextEdit:focus { border: 1px solid ",
        f"{ACCENT!s}",
        "; }\nQTableWidget {\n    background-color: ",
        f"{BG_SOFT!s}",
        "; border: none; border-radius: 10px;\n    gridline-color: transparent; outline: none;\n}\nQTableWidget::item { padding: 6px; border: none; }\nQTableWidget::item:selected { background-color: ",
        f"{ACCENT!s}",
        "; color: #00131f; }\nQHeaderView::section {\n    background-color: ",
        f"{BG_CARD!s}",
        "; color: ",
        f"{ACCENT!s}",
        "; border: none; padding: 8px; font-weight: bold;\n}\nQScrollBar:vertical { background: transparent; width: 10px; margin: 0; }\nQScrollBar::handle:vertical { background: #1e3a5f; border-radius: 5px; min-height: 30px; }\nQScrollBar::handle:vertical:hover { background: #2a4a73; }\nQScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }\nQScrollBar:horizontal { background: transparent; height: 10px; margin: 0; }\nQScrollBar::handle:horizontal { background: #1e3a5f; border-radius: 5px; min-width: 30px; }\nQScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }\nQCheckBox { color: ",
        f"{FG!s}",
        "; spacing: 8px; font-size: 12pt; }\nQCheckBox::indicator { width: 18px; height: 18px; border-radius: 4px;\n    border: 1px solid #1e3a5f; background-color: ",
        f"{BG_SOFT!s}",
        "; }\nQCheckBox::indicator:checked { background-color: ",
        f"{ACCENT!s}",
        "; border-color: ",
        f"{ACCENT!s}",
        "; }\nQMessageBox { background-color: ",
        f"{BG!s}",
        "; }\nQMessageBox QLabel { color: ",
        f"{FG!s}",
        "; font-size: 12pt; }\nQToolTip { background-color: ",
        f"{BG_SOFT!s}",
        "; color: ",
        f"{FG!s}",
        "; border: 1px solid ",
        f"{ACCENT!s}",
        "; padding: 6px; }\n",
    ]
)


_FULLWIDTH_MAP = str.maketrans(
    {
        "：": ":", "；": ";", "，": ",", "、": ",", "。": ".",
        "／": "/", "－": "-", "—": "-", "–": "-", "～": "-", "　": " ",
        "（": "(", "）": ")", "【": "[", "】": "]",
    }
)
_HOUR_MARKERS = ("点", "點", "时", "時")
_AM_MARKERS = ("上午", "早上", "早晨", "凌晨")
_PM_MARKERS = ("下午", "晚上", "傍晚", "夜里", "夜间")


def _to_halfwidth(text):
    """全角 / 中文标点转半角：NFKC 处理全角数字、字母、冒号，再补 NFKC 不管的标点"""
    if text is None:
        return ""
    return unicodedata.normalize("NFKC", str(text)).strip().translate(_FULLWIDTH_MAP)


def _time_parts(value):
    """宽松解析时间 → (时, 分, 秒)，无法识别返回 None。
    支持：08:30 / 8:30 / 08:30:00 / 08：30 / ０８：３０ / 8点30分 / 8点半 / 下午2:30 / 8:30 PM"""
    t = _to_halfwidth(value)
    if not t:
        return None
    pm = any(k in t for k in _PM_MARKERS) or re.search(r"(?i)p\.?m", t) is not None
    am = any(k in t for k in _AM_MARKERS) or re.search(r"(?i)a\.?m", t) is not None
    for k in _PM_MARKERS + _AM_MARKERS + ("中午",):
        t = t.replace(k, "")
    t = re.sub(r"(?i)[ap]\.?m\.?", "", t)
    has_marker = False
    for ch in _HOUR_MARKERS:
        if ch in t:
            has_marker = True
            t = t.replace(ch, ":")
    t = t.replace("半", "30").replace("分", "").replace("整", "").replace(" ", "")
    if not t or t.startswith(":"):
        return None
    if t.endswith(":"):
        t += "0"
    bits = t.split(":")
    if len(bits) > 3:
        return None
    try:
        nums = [int(b) if b else 0 for b in bits]
    except ValueError:
        return None
    if len(nums) == 1:
        if not has_marker:  # 纯数字不当时间，避免把“2026”误判成 20:26
            return None
        nums.append(0)
    if len(nums) == 2:
        nums.append(0)
    h, m, s = nums
    if not (0 <= h < 24 and 0 <= m < 60 and 0 <= s < 60):
        return None
    if pm and h < 12:
        h += 12
    elif am and h == 12:
        h = 0
    return h, m, s


def parse_minutes(hhmm):
    """'HH:MM'（含中文 / 全角写法）-> 当天分钟数，无效返回 None"""
    parts = _time_parts(hhmm)
    if parts is None:
        return None
    return parts[0] * 60 + parts[1]


def normalize_hhmm(value):
    """把时间统一成 'HH:MM' 规范写法；无法识别返回 None"""
    parts = _time_parts(value)
    if parts is None:
        return None
    return "%02d:%02d" % (parts[0], parts[1])


def validate_hhmm(hhmm):
    return parse_minutes(hhmm) is not None


def normalize_date(d):
    """把各种常见日期写法归一化为 YYYY-MM-DD；空返回空串"""
    d = _to_halfwidth(d)
    if not d:
        return ""
    d = d.replace("年", "-").replace("月", "-").replace("日", "").replace("号", "")
    for sep in ("/", "\\", ".", "；", "，", "。", "、", ":", "_", " "):
        d = d.replace(sep, "-")
    d = re.sub(r"-{2,}", "-", d).strip("-")
    parts = [p for p in d.split("-") if p]
    if len(parts) == 3:
        y, mo, dd = parts
        if mo.isdigit() and len(mo) == 1:
            mo = "0" + mo
        if dd.isdigit() and len(dd) == 1:
            dd = "0" + dd
        d = f"{y!s}-{mo!s}-{dd!s}"
    elif len(d) == 8 and d.isdigit():
        d = f"{d[0:4]!s}-{d[4:6]!s}-{d[6:8]!s}"
    return d



def validate_date(d):
    """校验日期 YYYY-MM-DD；空字符串（每日重复）返回 True"""
    d = normalize_date(d)
    if not d:
        return True
    try:
        datetime.strptime(d, "%Y-%m-%d")
        return True
    except Exception:
        return False


def subject_status(subj, now=None):
    """返回科目当前状态：未开始 / 进行中 / 已结束 / 未知

    支持指定日期（YYYY-MM-DD，空则每日重复）与跨天时段。指定日期时按
    “日期 + 起止时间”换算出绝对时间窗，结束时间早于开始时间即视为跨到次日，
    因此 22:00-02:00 这类科目在次日 01:00 仍判为“进行中”。
    """
    now = now or datetime.now()
    start = parse_minutes(subj.get("start_time"))
    end = parse_minutes(subj.get("end_time"))
    if start is None or end is None or start == end:
        return "未知"
    d = normalize_date(subj.get("subject_date") or "")
    if d:
        day = None
        try:
            day = datetime.strptime(d, "%Y-%m-%d")
        except ValueError:
            day = None
        if day is not None:
            start_dt = day.replace(hour=start // 60, minute=start % 60, second=0, microsecond=0)
            end_dt = day.replace(hour=end // 60, minute=end % 60, second=0, microsecond=0)
            if end < start:  # 跨天：结束时间落在次日
                end_dt += timedelta(days=1)
            if now < start_dt:
                return "未开始"
            if now < end_dt:
                return "进行中"
            return "已结束"
    now_min = now.hour * 60 + now.minute
    if start < end:
        if now_min < start:
            return "未开始"
        if now_min < end:
            return "进行中"
        return "已结束"
    if now_min >= start or now_min < end:
        return "进行中"
    return "未开始"


def next_occurrence(subj, now):
    """计算科目下一次开始的 datetime；每日重复或已指定日期"""
    start = parse_minutes(subj.get("start_time"))
    if start is None:
        return None
    d = (subj.get("subject_date") or "").strip()
    if d:
        try:
            return datetime.strptime(d, "%Y-%m-%d").replace(
                hour=start // 60, minute=start % 60, second=0, microsecond=0
            )
        except Exception:
            return None
    occ = now.replace(hour=start // 60, minute=start % 60, second=0, microsecond=0)
    if occ > now:
        return occ
    return occ + timedelta(days=1)


def exam_date_range(subjects):
    """返回考试日期范围描述：'每日' / 'MM-DD' / 'MM-DD ~ MM-DD'"""
    dates = sorted(
        {
            d
            for d in (normalize_date(s.get("subject_date") or "") for s in subjects)
            if d and validate_date(d)
        }
    )
    if not dates:
        return "每日"
    short = [d[5:] for d in dates]
    return short[0] + (" ~ " + short[-1] if len(short) > 1 else "")


def subject_sort_key(subj):
    """排序键：每日重复（无日期）科目在前，其次按日期、开始时间、id 排序"""
    d = normalize_date(subj.get("subject_date") or "")
    start = parse_minutes(subj.get("start_time"))
    return (
        0 if not d else 1,
        d,
        24 * 60 if start is None else start,
        _as_int(subj.get("id"), 0),
    )


def sort_subjects(subjects):
    """按“日期 → 开始时间”排序

    时间统一换算成分钟再比较，'8:30' / '08:30' / '8点30分' 都能得到正确次序，
    不再依赖 SQL 的文本 ORDER BY（10:00 不会被排到 8:30 前面）。
    """
    return sorted(subjects, key=subject_sort_key)



def exam_today_status(subjects, now=None):
    """主界面“今日状态”：考试进行中 / 非考试时段 / 未开考 / 已结束 / 未安排"""
    now = now or datetime.now()
    today = now.strftime("%Y-%m-%d")
    any_today = has_future = has_past = False
    for s in subjects:
        if subject_status(s, now) == "进行中":
            return "考试进行中"
        d = (s.get("subject_date") or "").strip()
        if d == today or not d:
            any_today = True
        elif d > today:
            has_future = True
        else:
            has_past = True
    if any_today:
        return "非考试时段"
    if has_future:
        return "未开考"
    if has_past:
        return "已结束"
    return "未安排"


def _as_int(value, default=1280):
    """配置值容错转 int（防止手动改坏导致启动崩溃）"""
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_bool(value, default=False):
    """配置值容错转 bool（"false"/0/None 均视为关闭）"""
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    if isinstance(value, (int, float)):
        return value != 0
    return bool(value) if value is not None else default


DEFAULT_CONFIG = {
    "weather_key": "",
    "weather_host": "",
    "weather_location": "北京",
    "fullscreen": True,
    "auto_enter_display": False,
    "window_width": 1280,
    "window_height": 800,
}


SECRET_PREFIX = "enc$v1$"
SECRET_KEYS = ("weather_key", "weather_host")


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]


def _blob_from_bytes(data):
    buf = (ctypes.c_byte * max(len(data), 1))()
    for i, b in enumerate(data):
        buf[i] = b
    return _DataBlob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte)))


def _dpapi(data, decrypt=False):
    """Windows DPAPI 加/解密（当前用户），不弹出任何 UI，返回原始字节。"""
    blob_in = _blob_from_bytes(data)
    blob_out = _DataBlob()
    fn = (
        ctypes.windll.crypt32.CryptUnprotectData
        if decrypt
        else ctypes.windll.crypt32.CryptProtectData
    )
    fn.argtypes = [
        ctypes.POINTER(_DataBlob),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    fn.restype = wintypes.BOOL
    if not fn(ctypes.byref(blob_in), None, None, None, None, 0x01, ctypes.byref(blob_out)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


def _encrypt_secret(text):
    """将敏感字段加密为带标识的字符串，用于落盘存储。"""
    return SECRET_PREFIX + base64.b64encode(_dpapi(text.encode("utf-8"))).decode("ascii")


def _decrypt_secret(text):
    """从带标识的字符串还原敏感字段明文。"""
    return _dpapi(base64.b64decode(text[len(SECRET_PREFIX):]), True).decode("utf-8")


class Config:
    def __init__(self, path=CONFIG_PATH):
        self.path = path
        self.data = dict(DEFAULT_CONFIG)
        # 解密失败的原始密文：运行期用空值，写盘时原样写回，避免把别人的凭据清空
        self._raw_secrets = {}
        self.load()

    def load(self):
        try:
            # utf-8-sig：兼容带 BOM 的配置文件（记事本 / PowerShell 另存时常见）
            with open(self.path, "r", encoding="utf-8-sig") as f:
                loaded = json.load(f)
        except FileNotFoundError:
            return
        except Exception:
            logging.exception("读取配置文件失败，本次使用默认配置：%s", self.path)
            return
        for k in DEFAULT_CONFIG:
            if k in loaded:
                self.data[k] = loaded[k]
        legacy = False
        for k in SECRET_KEYS:
            v = self.data.get(k)
            if isinstance(v, str) and v.startswith(SECRET_PREFIX):
                try:
                    self.data[k] = _decrypt_secret(v)
                except Exception:
                    # 常见于配置文件来自其它电脑/账户：不在本机保存时清空原密文
                    logging.warning("配置项 %s 无法在本机解密（可能来自其它账户/机器），需重新填写", k)
                    self._raw_secrets[k] = v
                    self.data[k] = ""
            elif isinstance(v, str) and v:
                legacy = True
        if legacy:
            self.save()

    def save(self):
        data = dict(self.data)
        for k in SECRET_KEYS:
            raw = self._raw_secrets.get(k)
            if raw is not None and not data.get(k):
                data[k] = raw  # 未重新填写时保留原密文
                continue
            v = data.get(k)
            if isinstance(v, str) and v and not v.startswith(SECRET_PREFIX):
                try:
                    data[k] = _encrypt_secret(v)
                except Exception:
                    # 加密不可用时退回明文保存（旧版本本来就是明文），避免整份配置写不进去
                    logging.warning("敏感配置 %s 加密失败，本次以明文保存", k)
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        except Exception:
            logging.exception("保存配置失败：%s", self.path)

    def get(self, key, default=None):
        if default is None:
            default = DEFAULT_CONFIG.get(key)
        return self.data.get(key, default)

    def set(self, key, value):
        self._raw_secrets.pop(key, None)
        self.data[key] = value
        self.save()

    def update(self, values):
        """批量更新并只写盘一次（避免窗口尺寸等多项配置触发多次加密落盘）"""
        for k in values:
            self._raw_secrets.pop(k, None)
        self.data.update(values)
        self.save()


class Database:
    def __init__(self, path=None):
        self.path = path or DB_PATH
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self._init_db()
        self._migrate_data()

    def _init_db(self):
        c = self.conn.cursor()
        try:
            c.execute("""CREATE TABLE IF NOT EXISTS exams (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE
            )""")
            c.execute("""CREATE TABLE IF NOT EXISTS subjects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                exam_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                subject_date TEXT DEFAULT '',
                FOREIGN KEY(exam_id) REFERENCES exams(id) ON DELETE CASCADE
            )""")
            cols = [r[1] for r in c.execute("PRAGMA table_info(subjects)").fetchall()]
            if "subject_date" not in cols:
                c.execute("ALTER TABLE subjects ADD COLUMN subject_date TEXT DEFAULT ''")
            c.execute("CREATE INDEX IF NOT EXISTS idx_subjects_exam ON subjects(exam_id)")
            c.execute("PRAGMA foreign_keys=ON")
            # 这条 PRAGMA 会返回一行，必须取走，否则语句一直处于“进行中”，后续 commit 会报
            # “cannot commit transaction - SQL statements in progress”
            c.execute("PRAGMA journal_mode=WAL").fetchall()
            self.conn.commit()
        finally:
            c.close()

    def _migrate_data(self):
        """把历史数据里的时间 / 日期统一成规范写法（仅在能正确解析时改写）。"""
        cur = self.conn.cursor()
        try:
            rows = cur.execute(
                "SELECT id, start_time, end_time, subject_date FROM subjects"
            ).fetchall()
        finally:
            cur.close()
        updates = []
        for r in rows:
            start = normalize_hhmm(r["start_time"])
            end = normalize_hhmm(r["end_time"])
            if start is None or end is None:
                continue
            date = normalize_date(r["subject_date"] or "")
            if not validate_date(date):
                date = r["subject_date"] or ""
            if (start, end, date) != (r["start_time"], r["end_time"], r["subject_date"] or ""):
                updates.append((start, end, date, r["id"]))
        if not updates:
            return
        c = self.conn.cursor()
        try:
            c.executemany(
                "UPDATE subjects SET start_time=?, end_time=?, subject_date=? WHERE id=?",
                updates,
            )
            self.conn.commit()
        finally:
            c.close()
        logging.info("已把 %d 条历史科目的时间/日期统一为规范写法", len(updates))

    def get_exams(self):
        c = self.conn.cursor()
        rows = c.execute(
            "SELECT e.id, e.name, COUNT(s.id) AS subj_count FROM exams e "
            "LEFT JOIN subjects s ON s.exam_id = e.id GROUP BY e.id ORDER BY e.id"
        ).fetchall()
        return [dict(r) for r in rows]

    def get_exam(self, exam_id):
        c = self.conn.cursor()
        r = c.execute("SELECT * FROM exams WHERE id=?", (exam_id,)).fetchone()
        return dict(r) if r else None

    def get_subjects(self, exam_id):
        c = self.conn.cursor()
        rows = c.execute("SELECT * FROM subjects WHERE exam_id=?", (exam_id,)).fetchall()
        return sort_subjects([dict(r) for r in rows])

    def get_all_subjects(self):
        """一次性取回所有科目并按考试分组，避免列表页 N+1 查询"""
        c = self.conn.cursor()
        rows = c.execute("SELECT * FROM subjects").fetchall()
        grouped = {}
        for r in rows:
            grouped.setdefault(r["exam_id"], []).append(dict(r))
        return {k: sort_subjects(v) for k, v in grouped.items()}

    @staticmethod
    def _subject_values(s):
        """把科目统一成规范写法后入库：时间 HH:MM、日期 YYYY-MM-DD"""
        start = normalize_hhmm(s.get("start")) or (s.get("start") or "")
        end = normalize_hhmm(s.get("end")) or (s.get("end") or "")
        return (s["name"], start, end, normalize_date(s.get("date", "")))

    def add_exam(self, name, subjects):
        c = self.conn.cursor()
        with self.conn:
            c.execute("INSERT INTO exams(name) VALUES(?)", (name,))
            exam_id = c.lastrowid
            for s in subjects:
                c.execute(
                    "INSERT INTO subjects(exam_id, name, start_time, end_time, subject_date) VALUES(?,?,?,?,?)",
                    (exam_id,) + self._subject_values(s),
                )
        return exam_id

    def update_exam(self, exam_id, name, subjects):
        c = self.conn.cursor()
        with self.conn:
            c.execute("UPDATE exams SET name=? WHERE id=?", (name, exam_id))
            c.execute("DELETE FROM subjects WHERE exam_id=?", (exam_id,))
            for s in subjects:
                c.execute(
                    "INSERT INTO subjects(exam_id, name, start_time, end_time, subject_date) VALUES(?,?,?,?,?)",
                    (exam_id,) + self._subject_values(s),
                )

    def delete_exam(self, exam_id):
        c = self.conn.cursor()
        with self.conn:
            c.execute("DELETE FROM subjects WHERE exam_id=?", (exam_id,))
            c.execute("DELETE FROM exams WHERE id=?", (exam_id,))

    def close(self):
        try:
            self.conn.close()
        except Exception:
            pass


_RESP_MAX = 1024 * 1024
_RESP_MAX_DECOMPRESSED = 4 * 1024 * 1024
_HOST_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.\-]*[A-Za-z0-9])?(:\d{1,5})?$")


class WeatherFetcher:
    """支持新版（自定义 API Host + API Key/JWT 请求头）与旧版（key= 参数）两种鉴权方式"""

    def __init__(self, config):
        self.config = config
        self._location_id = None

    def _check_host(self):
        """校验 API Host 仅允许 域名/IP[:端口]，阻断 URL 注入（如 userinfo/path/查询串）"""
        host = (self.config.get("weather_host") or "").strip()
        if host and not _HOST_RE.match(host):
            return "API Host 格式不合法，仅允许域名或 IP[:端口]，如 abc.qweatherapi.com"
        return None

    def _auth_headers(self):
        host = (self.config.get("weather_host") or "").strip()
        key = (self.config.get("weather_key") or "").strip()
        if not host or not key:
            return {}

        if key.count(".") >= 2:
            return {"Authorization": "Bearer " + key}
        return {"X-QW-Api-Key": key}

    def _read(self, resp):
        raw = resp.read(_RESP_MAX + 1)
        if len(raw) > _RESP_MAX:
            raise ValueError("天气接口响应过大")
        if resp.headers.get("Content-Encoding", "").lower() == "gzip":
            d = zlib.decompressobj(16 + zlib.MAX_WBITS)
            raw = d.decompress(raw, _RESP_MAX_DECOMPRESSED)
            if not d.eof or d.unused_data:
                raise ValueError("天气接口响应过大或格式异常")
        return json.loads(raw.decode("utf-8"))

    def _request(self, url, timeout=8):
        headers = {"User-Agent": "ExamDisplay/1.0", "Accept-Encoding": "gzip"}
        headers.update(self._auth_headers())

        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return self._read(resp)
        except urllib.error.HTTPError as e:
            try:
                return self._read(e)
            except Exception:
                return {"error": "HTTP %s" % e.code}
        except Exception as e:
            return {"error": "%s" % e}

    def _resolve_location(self, location):
        """解析地区名称为 LocationID；若输入本身是数字则直接当作 LocationID/Adcode"""
        loc = location.strip()
        if loc.isdigit():
            return loc
        key = (self.config.get("weather_key") or "").strip()
        host = (self.config.get("weather_host") or "").strip()
        if host:
            url = "https://%s/geo/v2/city/lookup" % host
            params = {"location": loc, "number": 1, "range": "cn"}
        else:
            url = "https://geoapi.qweather.com/v2/city/lookup"
            params = {"location": loc, "key": key}
        data = self._request(url + "?" + urllib.parse.urlencode(params))
        if data and data.get("code") == "200" and data.get("location"):
            return data["location"][0]["id"]
        return None

    def _now(self, kind, loc_id):
        """kind: weather / air"""
        key = (self.config.get("weather_key") or "").strip()
        host = (self.config.get("weather_host") or "").strip()
        if host:
            url = f"https://{host!s}/v7/{kind!s}/now"
            params = {"location": loc_id}
        else:
            url = "https://devapi.qweather.com/v7/%s/now" % kind
            params = {"location": loc_id, "key": key}
        return self._request(url + "?" + urllib.parse.urlencode(params))

    def fetch(self):
        key = (self.config.get("weather_key") or "").strip()
        host = (self.config.get("weather_host") or "").strip()
        if not key:
            return {"error": "未配置和风天气 API Key（请在“设置”中填写）"}
        host_err = self._check_host()
        if host_err:
            return {"error": host_err}
        location = self.config.get("weather_location", "北京")
        if self._location_id is None:
            self._location_id = self._resolve_location(location)
        if not self._location_id:
            return {
                "error": "无法解析地区：%s\n请确认 API Host 与 API Key 正确，或直接填写 LocationID（如 101010100）"
                % location
            }
        now_data = self._now("weather", self._location_id)
        if not now_data:
            return {"error": "天气数据获取失败：网络异常或 API Host 配置错误"}
        if now_data.get("error"):
            return {"error": "天气请求失败：%s" % now_data["error"]}
        if now_data.get("code") != "200":
            return {
                "error": "天气请求被拒绝（错误码 %s）：请检查 API Key 是否有效或已过期"
                % now_data.get("code")
            }
        now = now_data["now"]

        result = {
            "location": location,
            "temp": now.get("temp", "-"),
            "text": now.get("text", "-"),
            "wind_dir": now.get("windDir", "-"),
            "wind_scale": now.get("windScale", "-"),
            "humidity": now.get("humidity", "-"),
            "update": now.get("obsTime", ""),
        }
        air_data = self._now("air", self._location_id)
        if air_data and air_data.get("code") == "200":
            air = air_data["now"]
            result["aqi"] = air.get("aqi", "-")
            result["aqi_category"] = air.get("category", "")
        else:
            result["aqi"] = "-"
            result["aqi_category"] = ""
        return result


def _startup_command():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    exe = pyw if os.path.exists(pyw) else sys.executable
    script = os.path.abspath(sys.argv[0])
    return f'"{exe}" "{script}"'


def auto_start_is_on():
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
            0,
            winreg.KEY_READ,
        ) as k:
            winreg.QueryValueEx(k, STARTUP_RUN_NAME)
        return True
    except Exception:
        return False


def auto_start_set(enabled, parent=None):
    if winreg is None:
        QMessageBox.warning(parent, "提示", "开机自启动仅支持 Windows 系统")
        return False
    run_key = r"Software\Microsoft\Windows\CurrentVersion\Run"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key, 0, winreg.KEY_SET_VALUE) as k:
            if enabled:
                winreg.SetValueEx(k, STARTUP_RUN_NAME, 0, winreg.REG_SZ, _startup_command())
            else:
                try:
                    winreg.DeleteValue(k, STARTUP_RUN_NAME)
                except FileNotFoundError:
                    pass
        return True
    except Exception as e:
        QMessageBox.critical(parent, "错误", "设置开机自启动失败：%s" % e)
        return False


def _pick_family():
    fams = set(QFontDatabase.families())
    for fam in ("Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "SimHei",
                "Microsoft JhengHei", "Segoe UI", "Arial"):
        if fam in fams:
            return fam
    return "Arial"


def _polish(w):
    w.style().unpolish(w)
    w.style().polish(w)


def _clear_effect(widget):
    """动画结束后移除透明度特效；控件已被销毁时静默跳过。"""
    try:
        if _qt_is_valid(widget):
            widget.setGraphicsEffect(None)
    except RuntimeError:
        pass


def _fade_in(widget, duration=260, delay=0, start=0.0, on_finish=None):
    """淡入动画：结束后自动移除透明度特效，便于组件被再次使用。"""
    if delay:

        def _later():
            if _qt_is_valid(widget):
                _fade_in(widget, duration, 0, start, on_finish)

        QTimer.singleShot(delay, _later)
        return
    if not _qt_is_valid(widget):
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
    anim.finished.connect(lambda: _clear_effect(widget))
    anim.start(QAbstractAnimation.DeleteWhenStopped)


def _pulse(widget, times=2, duration=200):
    """轻微闪烁：用于状态变化（如考试开始）的瞬时提醒，不会常驻。"""
    if not _qt_is_valid(widget):
        return
    effect = QGraphicsOpacityEffect(widget)
    widget.setGraphicsEffect(effect)
    anim = QPropertyAnimation(effect, b"opacity", widget)
    anim.setDuration(duration)
    anim.setStartValue(0.45)
    anim.setEndValue(1.0)
    anim.setLoopCount(times)
    anim.setEasingCurve(QEasingCurve.OutSine)
    anim.finished.connect(lambda: _clear_effect(widget))
    anim.start(QAbstractAnimation.DeleteWhenStopped)



def make_button(text, command=None, accent=False, danger=False, parent=None):
    b = QPushButton(text, parent)
    if accent:
        b.setObjectName("accent")
    elif danger:
        b.setObjectName("danger")
    b.setCursor(Qt.PointingHandCursor)

    b.setAutoDefault(False)
    b.setDefault(False)
    if command:
        b.clicked.connect(command)
    return b

class ExamApp(QMainWindow):

    def __init__(self):
        super().__init__()
        self.config = Config()
        self.db = Database()
        self.weather = WeatherFetcher(self.config)
        self.current_exam_id = None
        self.subjects = []
        self.subject_rows = []
        self._in_display = False
        self._weather_queue = queue.Queue()
        self._weather_busy = False
        self._weather_fetch_loc = None
        self._fullscreen = _as_bool(self.config.get('fullscreen'), True)
        self._display_title_full = ''
        self.family = _pick_family()
        self.setWindowTitle(APP_NAME)
        self._normal_size = (
            _as_int(self.config.get('window_width'), 1280),
            _as_int(self.config.get('window_height'), 800),
        )
        self.resize(*self._normal_size)
        self.setMinimumSize(800, 560)
        self._setup_fonts()
        self._setup_shortcuts()
        self._build_stack()
        # 定时器只创建一次，反复进出大屏时复用，避免长期运行堆积 QTimer。
        # 时钟用「单次 + 精确定时」并对齐整秒，而不是 500ms 轮询：
        # 轮询的相位漂移会让秒数看起来忽快忽慢（偶尔还跳秒）。
        self.clock_timer = QTimer(self)
        self.clock_timer.setSingleShot(True)
        self.clock_timer.setTimerType(Qt.PreciseTimer)
        self.clock_timer.timeout.connect(self._tick)
        self._last_clock_text = ''
        self._last_date_text = ''
        self._last_summary_text = ''
        self.weather_job_timer = QTimer(self)
        self.weather_job_timer.setSingleShot(True)
        self.weather_job_timer.timeout.connect(self._refresh_weather)
        self.weather_poll_timer = QTimer(self)
        self.weather_poll_timer.setInterval(300)
        self.weather_poll_timer.timeout.connect(self._poll_weather)
        self.weather_poll_timer.start()
        if self._fullscreen:
            self.showFullScreen()
        if _as_bool(self.config.get('auto_enter_display'), False):
            QTimer.singleShot(150, self._auto_enter_display)

    def _setup_fonts(self):
        s = max(1.0, QGuiApplication.primaryScreen().devicePixelRatio())
        self.scale = s

        def f(pt, bold=False):
            fnt = QFont(self.family)
            fnt.setPointSize(int(round(pt)))
            fnt.setBold(bold)
            return fnt

        self.title_font = f(20, True)
        self.body_font = f(12)
        self.body_bold_font = f(13, True)
        self.small_font = f(10)
        self.weather_font = f(15)
        self.subject_name_font = f(15, True)
        self.subject_time_font = f(11)
        self.status_font = f(14, True)
        self.clock_date_font = f(14)

    def _setup_shortcuts(self):
        QShortcut(QKeySequence('F11'), self, self.toggle_fullscreen)
        QShortcut(QKeySequence('Escape'), self, self.go_back)
        QShortcut(QKeySequence('F12'), self, self.close)

    def _build_stack(self):
        self.stack = QStackedWidget(self)
        self.setCentralWidget(self.stack)
        self.main_page = self._build_main_page()
        self.display_page = self._build_display_page()
        self.stack.addWidget(self.main_page)
        self.stack.addWidget(self.display_page)
        self.show_main()

    def go_back(self):
        if self._in_display:
            self.show_main()
            return
        if self._fullscreen:
            self.toggle_fullscreen()

    def show_main(self):
        self.cancel_clock()
        self.cancel_weather()
        self._in_display = False
        self.stack.setCurrentWidget(self.main_page)
        _fade_in(self.main_page, duration=220)
        self.refresh_exam_list()

    def show_display(self, exam_id):
        exam = self.db.get_exam(exam_id)
        if not exam:
            return
        self._in_display = True
        self.current_exam_id = exam_id
        self.subjects = self.db.get_subjects(exam_id)
        title = exam['name']
        if len(title) > 22:
            title = title[:22] + '…'
        self._display_title_full = '考试名称：' + title
        self.display_title.setText(self._display_title_full)
        self._build_subject_rows()
        self.stack.setCurrentWidget(self.display_page)
        _fade_in(self.display_page, duration=300)
        QTimer.singleShot(0, self._adjust_clock_font)
        QTimer.singleShot(0, self._elide_labels)
        self._update_clock()
        self._update_subject_rows()
        self._refresh_weather()
        self._start_clock()

    def _start_clock(self):
        self._schedule_tick()

    def _schedule_tick(self):
        """对齐到下一个整秒再触发一次，刷新时刻固定落在秒边界上。

        每次都用当前时间的毫秒余数计算间隔，所以即使某次被系统延迟，
        下一次也会立即校正回来，不会累积漂移。
        """
        delay = 1000 - datetime.now().microsecond // 1000
        self.clock_timer.start(max(1, int(delay)))

    def _tick(self):
        try:
            self._update_clock()
            self._update_subject_rows()
        except Exception:
            logging.exception("时钟/状态刷新异常")
        if self._in_display:
            self._schedule_tick()

    def cancel_clock(self):
        t = getattr(self, 'clock_timer', None)
        if t:
            t.stop()

    def _update_clock(self):
        if not self._in_display:
            return
        now = datetime.now()
        text = '%02d:%02d:%02d' % (now.hour, now.minute, now.second)
        if text != self._last_clock_text:
            self._last_clock_text = text
            self.clock_label.setText(text)
        weekdays = ['星期一', '星期二', '星期三', '星期四', '星期五', '星期六', '星期日']
        date_text = '%d年%02d月%02d日  %s' % (
            now.year, now.month, now.day, weekdays[now.weekday()]
        )
        if date_text != self._last_date_text:
            self._last_date_text = date_text
            self.clock_date_label.setText(date_text)
        _, summary = self._display_summary()
        if summary != self._last_summary_text:
            self._last_summary_text = summary
            self.summary_label.setText(summary)

    def _adjust_clock_font(self):
        try:
            w = self.clock_box.width()
            h = self.clock_box.height()
            if w <= 0 or h <= 0:
                return
            size = int(min(w / 5.2, h * 0.32))
            size = max(20, min(int(150 * self.scale), size))
            f = self.clock_label.font()
            f.setPixelSize(size)
            self.clock_label.setFont(f)
        except Exception:
            pass

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self.isFullScreen() and not self.isMaximized() and not self.isMinimized():
            self._normal_size = (self.width(), self.height())
        QTimer.singleShot(0, self._adjust_clock_font)
        QTimer.singleShot(0, self._elide_labels)

    def _elide_labels(self):
        '长文本按实际宽度加省略号截断，杜绝与相邻元素遮挡'
        for row in self.subject_rows:
            for key in ('name', 'time'):
                lbl = row[key]
                fm = QFontMetrics(lbl.font())
                lbl.setText(fm.elidedText(row[key + '_text'], Qt.ElideRight, max(lbl.width(), 1)))
        fm = QFontMetrics(self.display_title.font())
        self.display_title.setText(fm.elidedText(self._display_title_full, Qt.ElideRight, max(self.display_title.width(), 1)))

    def _display_summary(self):
        now = datetime.now()
        current = next((s for s in self.subjects if subject_status(s, now) == '进行中'), None)
        if current:
            start = parse_minutes(current['start_time'])
            end = parse_minutes(current['end_time'])
            if start > end:
                end += 1440
            remain = max(end - (now.hour * 60 + now.minute), 0)
            return (current, '考试进行中 · 当前科目：%s   ·   剩余 %d小时%02d分' % (current['name'], remain // 60, remain % 60))
        best = None
        for s in self.subjects:
            occ = next_occurrence(s, now)
            if occ and occ > now:
                if best is None or occ < best[1]:
                    best = (s, occ)
        if best:
            s, occ = best
            wait = int((occ - now).total_seconds() // 60)
            label = ''
            if occ.date() > now.date():
                label = '明日 ' if (occ.date() - now.date()).days == 1 else occ.strftime('%m月%d日 ')
            return (None, '休息时段 · 下一场：%s  %s%s 开始   ·   还有 %d小时%02d分' % (s['name'], label, s['start_time'], wait // 60, wait % 60))
        return (None, '本场考试已全部结束')

    def _refresh_weather(self):
        if self._weather_busy:
            return
        self._weather_busy = True
        self._weather_fetch_loc = self.config.get('weather_location')
        self.weather_label.setText('正在获取天气信息...')
        threading.Thread(target=self._weather_worker, daemon=True).start()

    def _weather_worker(self):
        try:
            data = self.weather.fetch()
        except Exception as e:
            data = {'error': '天气请求异常：%s' % e}
        self._weather_queue.put(data)

    def _poll_weather(self):
        try:
            while True:
                data = self._weather_queue.get_nowait()
                self._apply_weather(data)
        except queue.Empty:
            pass
        except Exception:
            logging.exception("天气展示刷新异常")
            self._weather_busy = False

    def _apply_weather(self, data):
        self._weather_busy = False
        errored = bool(data.get('error'))
        if self.config.get('weather_location') != self._weather_fetch_loc:
            self._refresh_weather()
            return
        if not self._in_display:
            return
        self._schedule_weather(errored)
        if errored:
            self.weather_label.setText('天气获取失败：' + data['error'] + '（稍后自动重试）')
            _fade_in(self.weather_label, duration=240, start=0.3)
            return
        lines = [f"{data['location']!s}   {data['text']!s}", '温度：%s ℃' % data['temp']]
        if data.get('aqi_category'):
            lines.append(f"AQI：{data['aqi']!s}（{data['aqi_category']!s}）")
        else:
            lines.append('AQI：%s' % data.get('aqi', '-'))
        lines.append(f"风：{data['wind_dir']!s} {data['wind_scale']!s}级")
        lines.append('湿度：%s %%' % data['humidity'])
        lines.append('更新时间：%s' % str(data.get('update', ''))[:16].replace('T', ' '))
        self.weather_label.setText('\n'.join(lines))
        _fade_in(self.weather_label, duration=240, start=0.3)

    def _schedule_weather(self, errored=False):
        self.weather_job_timer.setInterval(
            (WEATHER_RETRY_SEC if errored else WEATHER_REFRESH_SEC) * 1000
        )
        self.weather_job_timer.start()

    def cancel_weather(self):
        t = getattr(self, 'weather_job_timer', None)
        if t:
            t.stop()

    def _build_subject_rows(self):
        lay = self.subject_list_layout
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
            else:
                del item
        self.subject_rows = []
        if not self.subjects:
            lbl = QLabel('暂无考试科目安排')
            lbl.setStyleSheet('color: %s; padding: 10px;' % FG_DIM)
            lbl.setAlignment(Qt.AlignCenter)
            lay.addWidget(lbl)
            lay.addStretch(1)
            return
        for s in self.subjects:
            row = QFrame()
            row.setObjectName('subjectRow')
            box = QVBoxLayout(row)
            box.setContentsMargins(18, 9, 18, 9)
            box.setSpacing(2)
            d = (s.get('subject_date') or '').strip()
            d_text = '%s  ' % d[5:] if d else ''
            name_text = s['name']
            time_text = f"{d_text!s}{s['start_time']!s} - {s['end_time']!s}"
            name = QLabel(name_text)
            name.setObjectName('subjectName')
            name.setFont(self.subject_name_font)
            name.setTextFormat(Qt.PlainText)
            tm = QLabel(time_text)
            tm.setObjectName('subjectTime')
            tm.setFont(self.subject_time_font)
            tm.setTextFormat(Qt.PlainText)
            st = QLabel('')
            st.setObjectName('subjectStatus')
            st.setFont(self.subject_time_font)
            st.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            bottom = QHBoxLayout()
            bottom.setContentsMargins(0, 0, 0, 0)
            bottom.addWidget(tm, 1)
            bottom.addWidget(st, 0)
            box.addWidget(name)
            box.addLayout(bottom)
            lay.addWidget(row)
            self.subject_rows.append({'frame': row, 'name': name, 'time': tm, 'status': st, 'name_text': name_text, 'time_text': time_text})
        for i, w in enumerate(self.subject_rows):
            _fade_in(w['frame'], duration=200, delay=30 * i, start=0.0)
        lay.addStretch(1)  # 卡片贴顶排列，多余空间留在底部而不是把每张卡片拉高

    def _update_subject_rows(self):
        if not self._in_display:
            return
        now = datetime.now()
        for s, w in zip(self.subjects, self.subject_rows):
            st = subject_status(s, now)
            if st == w.get('last_state'):
                continue
            prev = w.get('last_state')
            w['last_state'] = st
            if st == '进行中':
                running, finished = True, False
                status_text = '● 考试中'
            else:
                running, finished = False, st == '已结束'
                status_text = '已结束' if finished else ('未开始' if st == '未开始' else '未知')
            for key, prop in (('frame', 'running'), ('name', 'running'), ('time', 'running'), ('status', 'running')):
                w[key].setProperty(prop, running)
            for key, prop in (('name', 'finished'), ('status', 'finished')):
                w[key].setProperty(prop, finished)
            w['status'].setText(status_text)
            for wgt in (w['frame'], w['name'], w['time'], w['status']):
                _polish(wgt)
            if st == '进行中' and prev is not None and prev != '进行中':
                _pulse(w['frame'], times=2)

    def _build_main_page(self):
        page = QWidget()
        root = QVBoxLayout(page)
        root.setContentsMargins(28, 18, 28, 18)
        root.setSpacing(12)
        header = QHBoxLayout()
        title = QLabel(APP_NAME)
        title.setFont(self.title_font)
        title.setStyleSheet('color: %s;' % ACCENT)
        header.addWidget(title, 1)
        header.addWidget(make_button('设置', self.open_settings))
        header.addWidget(make_button('全屏', self.toggle_fullscreen))
        header.addWidget(make_button('退出', self.close, danger=True))
        root.addLayout(header)
        tip = QLabel('双击考试名称可直接进入大屏展示 · F11 全屏 · Esc 返回 · F12 退出')
        tip.setFont(self.small_font)
        tip.setStyleSheet('color: %s;' % FG_DIM)
        root.addWidget(tip)
        self.exam_table = QTableWidget(0, 4)
        self.exam_table.setHorizontalHeaderLabels(['考试名称', '考试日期', '科目数', '今日状态'])
        self.exam_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.exam_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.exam_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.exam_table.setShowGrid(False)
        self.exam_table.verticalHeader().setVisible(False)
        self.exam_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for col, wd in ((1, 130), (2, 90), (3, 130)):
            self.exam_table.horizontalHeader().setSectionResizeMode(col, QHeaderView.Fixed)
            self.exam_table.setColumnWidth(col, wd)
        self.exam_table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.exam_table.itemDoubleClicked.connect(lambda _i, _c: self.enter_display())
        root.addWidget(self.exam_table, 1)
        btns = QHBoxLayout()
        btns.addWidget(make_button('新建考试', self.new_exam, accent=True))
        btns.addWidget(make_button('修改考试', self.edit_exam))
        btns.addWidget(make_button('删除考试', self.delete_exam, danger=True))
        btns.addWidget(make_button('进入考试大屏', self.enter_display, accent=True))
        btns.addStretch(1)
        root.addLayout(btns)
        return page

    def refresh_exam_list(self):
        self.exam_table.setRowCount(0)
        now = datetime.now()
        all_subjects = self.db.get_all_subjects()
        for ex in self.db.get_exams():
            subjects = all_subjects.get(ex['id'], [])
            status = exam_today_status(subjects, now) if subjects else '未安排'
            r = self.exam_table.rowCount()
            self.exam_table.insertRow(r)
            items = [
                QTableWidgetItem(ex['name']),
                QTableWidgetItem(exam_date_range(subjects)),
                QTableWidgetItem(str(ex['subj_count'])),
                QTableWidgetItem(status),
            ]
            items[0].setData(Qt.UserRole, ex['id'])
            for c, it in enumerate(items):
                it.setTextAlignment(Qt.AlignCenter if c else (Qt.AlignLeft | Qt.AlignVCenter))
                if status == '考试进行中':
                    it.setForeground(QColor(HOT))
                self.exam_table.setItem(r, c, it)
        self.exam_table.resizeRowsToContents()

    def _selected_exam_id(self):
        r = self.exam_table.currentRow()
        if r < 0:
            return
        it = self.exam_table.item(r, 0)
        return int(it.data(Qt.UserRole)) if it else None

    def new_exam(self):
        dlg = ExamDialog(self, self)
        if dlg.exec() == QDialog.Accepted:
            self.refresh_exam_list()

    def edit_exam(self):
        exam_id = self._selected_exam_id()
        if exam_id is None:
            QMessageBox.information(self, '提示', '请先选择要修改的考试')
            return
        dlg = ExamDialog(self, self, exam=self.db.get_exam(exam_id))
        if dlg.exec() == QDialog.Accepted:
            self.refresh_exam_list()

    def delete_exam(self):
        exam_id = self._selected_exam_id()
        if exam_id is None:
            QMessageBox.information(self, '提示', '请先选择要删除的考试')
            return
        exam = self.db.get_exam(exam_id)
        if QMessageBox.question(self, '确认删除', '确定删除考试“%s”吗？' % exam['name'], QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.db.delete_exam(exam_id)
        self.refresh_exam_list()

    def enter_display(self):
        exam_id = self._selected_exam_id()
        if exam_id is None:
            QMessageBox.information(self, '提示', '请先选择一场考试')
            return
        self.show_display(exam_id)

    def _build_display_page(self):
        page = QWidget()
        root = QVBoxLayout(page)
        root.setContentsMargins(20, 14, 20, 16)
        root.setSpacing(10)
        header = QHBoxLayout()
        header.addWidget(make_button('← 返回考试列表', self.show_main))
        self.display_title = QLabel('')
        self.display_title.setTextFormat(Qt.PlainText)
        self.display_title.setFont(self.title_font)
        self.display_title.setStyleSheet('color: %s;' % ACCENT)
        self.display_title.setAlignment(Qt.AlignCenter)
        header.addWidget(self.display_title, 1)
        header.addWidget(make_button('全屏', self.toggle_fullscreen))
        header.addWidget(make_button('退出', self.close, danger=True))
        root.addLayout(header)
        self.summary_label = QLabel('')
        self.summary_label.setTextFormat(Qt.PlainText)
        self.summary_label.setFont(self.status_font)
        self.summary_label.setStyleSheet('color: %s;' % HOT)
        self.summary_label.setAlignment(Qt.AlignCenter)
        self.summary_label.setWordWrap(True)
        root.addWidget(self.summary_label)
        content = QHBoxLayout()
        content.setSpacing(20)
        self.clock_box = QWidget()
        cl = QVBoxLayout(self.clock_box)
        cl.setSpacing(8)
        cl.addStretch(1)
        self.clock_label = QLabel('00:00:00')
        self.clock_label.setAlignment(Qt.AlignCenter)
        self.clock_label.setStyleSheet('color: %s;' % FG)
        cl.addWidget(self.clock_label)
        self.clock_date_label = QLabel('')
        self.clock_date_label.setFont(self.clock_date_font)
        self.clock_date_label.setAlignment(Qt.AlignCenter)
        self.clock_date_label.setStyleSheet('color: %s;' % FG_DIM)
        cl.addWidget(self.clock_date_label)
        cl.addStretch(1)
        content.addWidget(self.clock_box, 5)
        right = QVBoxLayout()
        right.setSpacing(16)
        weather_card = QFrame()
        weather_card.setObjectName('card')
        wl = QVBoxLayout(weather_card)
        wl.setContentsMargins(22, 16, 22, 16)
        wh = QLabel('实时天气')
        wh.setFont(self.body_bold_font)
        wh.setStyleSheet('color: %s;' % ACCENT)
        wl.addWidget(wh)
        self.weather_label = QLabel('')
        self.weather_label.setTextFormat(Qt.PlainText)
        self.weather_label.setFont(self.weather_font)
        self.weather_label.setWordWrap(True)
        self.weather_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        wl.addWidget(self.weather_label)
        right.addWidget(weather_card)
        subject_card = QFrame()
        subject_card.setObjectName('card')
        sl = QVBoxLayout(subject_card)
        sl.setContentsMargins(18, 16, 18, 16)
        sh = QLabel('考试科目')
        sh.setFont(self.body_bold_font)
        sh.setStyleSheet('color: %s;' % ACCENT)
        sl.addWidget(sh)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet('QScrollArea { background: transparent; }')
        inner = QWidget()
        self.subject_list_layout = QVBoxLayout(inner)
        self.subject_list_layout.setContentsMargins(0, 4, 6, 4)
        self.subject_list_layout.setSpacing(8)
        self.subject_list_layout.addStretch(1)
        scroll.setWidget(inner)
        sl.addWidget(scroll, 1)
        right.addWidget(subject_card, 1)
        content.addLayout(right, 4)
        root.addLayout(content, 1)
        return page

    def open_settings(self):
        SettingsDialog(self, self).exec()

    def toggle_fullscreen(self):
        self._fullscreen = not self._fullscreen
        if self._fullscreen:
            self.showFullScreen()
        else:
            self.showNormal()
            self.resize(*self._normal_size)

    def _auto_enter_display(self):
        now = datetime.now()
        best = None
        for ex in self.db.get_exams():
            subjects = self.db.get_subjects(ex['id'])
            for s in subjects:
                if subject_status(s, now) == '进行中':
                    best = ex
                    break
            if best:
                break
        if best is None and self.db.get_exams():
            best = self.db.get_exams()[0]
        if best:
            self.show_display(best['id'])

    def closeEvent(self, event):
        self.cancel_clock()
        self.cancel_weather()
        self.weather_poll_timer.stop()
        try:
            w, h = self._normal_size
            if w > 0 and h > 0:
                self.config.update({'window_width': int(w), 'window_height': int(h)})
        except Exception:
            logging.exception("保存窗口尺寸失败")
        self.db.close()
        super().closeEvent(event)


class ExamDialog(QDialog):
    def __init__(self, parent, app, exam=None):
        super().__init__(parent)
        self.app = app
        self.exam = exam
        self._edit_key = None   # 正在修改的科目行标识（None 表示新增）
        self._row_seq = 0
        self.setWindowTitle("修改考试" if exam else "新建考试")
        self.setModal(True)
        self.setMinimumWidth(660)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)

        # 考试名称
        name_row = QHBoxLayout()
        name_lbl = QLabel("考试名称：")
        name_lbl.setFont(app.body_font)
        self.name_edit = QLineEdit(exam["name"] if exam else "")
        self.name_edit.setFont(app.body_font)
        self.name_edit.setPlaceholderText("如：2026-2027学年第一学期期中考试")
        name_row.addWidget(name_lbl)
        name_row.addWidget(self.name_edit, 1)
        root.addLayout(name_row)

        # 科目表格
        subj_lbl = QLabel("考试科目与时间段：")
        subj_lbl.setFont(app.body_font)
        root.addWidget(subj_lbl)

        # 表格：日期(可选) / 科目名称 / 开始时间 / 结束时间
        self.subj_table = QTableWidget(0, 4)
        self.subj_table.setHorizontalHeaderLabels(["日期(可选)", "科目名称", "开始时间", "结束时间"])
        self.subj_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.subj_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.subj_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.subj_table.setShowGrid(False)
        self.subj_table.verticalHeader().setVisible(False)
        self.subj_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        for col, wd in ((0, 130), (2, 110), (3, 110)):
            self.subj_table.horizontalHeader().setSectionResizeMode(col, QHeaderView.Fixed)
            self.subj_table.setColumnWidth(col, wd)
        self.subj_table.setMinimumHeight(220)
        self.subj_table.itemDoubleClicked.connect(self._edit_from_table)
        root.addWidget(self.subj_table)

        # 快速录入表单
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
        for w, stretch in ((self.s_name, 3), (self.s_date, 2), (self.s_start, 1), (self.s_end, 1)):
            w.setFont(app.body_font)
            w.returnPressed.connect(self.add_subject)
            form.addWidget(w, stretch)
        self.add_btn = make_button("添加", self.add_subject)
        form.addWidget(self.add_btn)
        form.addWidget(make_button("删除选中", self.del_subject))
        form.addWidget(make_button("批量粘贴", self.toggle_batch))
        root.addLayout(form)

        # 批量粘贴区（默认隐藏）
        self.batch_widget = QWidget()
        bm = QHBoxLayout(self.batch_widget)
        bm.setContentsMargins(0, 0, 0, 0)
        self.batch_text = QPlainTextEdit()
        self.batch_text.setFont(app.small_font)
        self.batch_text.setPlaceholderText(
            "每行一个科目：科目 [日期] [开始 结束]\n"
            "如：语文 2026-06-07 09:00 11:30\n"
            "或同时间段多科目：语文、数学、英语 2026-06-07 09:00 11:30\n"
            "日期/时间省略时自动沿用上一行"
        )
        self.batch_text.setMaximumHeight(110)
        bm.addWidget(self.batch_text, 1)
        bm.addWidget(make_button("导入全部", self.import_batch, accent=True))
        self.batch_widget.hide()
        root.addWidget(self.batch_widget)

        tip = QLabel(
            "快捷键：回车=添加科目，日期/时间自动沿用上一条；双击科目行可载入修改，"
            "点【保存修改】或直接确定即生效。\n"
            "日期：YYYY-MM-DD（如 2026-06-07 或 2026年6月7日，留空=每日重复）；\n"
            "时间：08:30、8:30、8点30分、下午2:30、０８：３０ 都能识别，结束早于开始视为跨天。"
        )
        tip.setFont(app.small_font)
        tip.setStyleSheet("color: %s;" % FG_DIM)
        tip.setWordWrap(True)
        root.addWidget(tip)

        btns = QHBoxLayout()
        btns.addStretch(1)
        btns.addWidget(make_button("取消", self.reject))
        btns.addWidget(make_button("确定", self.on_ok, accent=True))
        root.addLayout(btns)

        self._load_subjects()

    def _load_subjects(self):
        if self.exam:
            for s in self.app.db.get_subjects(self.exam["id"]):
                self._add_row(s.get("subject_date") or "", s["name"], s["start_time"], s["end_time"])

    def _add_row(self, d, name, start, end):
        r = self.subj_table.rowCount()
        self.subj_table.insertRow(r)
        self._row_seq += 1
        items = [QTableWidgetItem(d), QTableWidgetItem(name),
                 QTableWidgetItem(start), QTableWidgetItem(end)]
        items[0].setData(Qt.UserRole, self._row_seq)  # 行标识，供“保存修改”定位
        for c, it in enumerate(items):
            it.setTextAlignment(Qt.AlignCenter)
            self.subj_table.setItem(r, c, it)
        return r

    def _row_key(self, r):
        it = self.subj_table.item(r, 0)
        return it.data(Qt.UserRole) if it is not None else None

    def _find_row(self, key):
        if key is None:
            return None
        for r in range(self.subj_table.rowCount()):
            if self._row_key(r) == key:
                return r
        return None

    def _set_row(self, r, d, name, start, end):
        for c, val in enumerate((d, name, start, end)):
            it = self.subj_table.item(r, c)
            if it is None:
                it = QTableWidgetItem()
                it.setTextAlignment(Qt.AlignCenter)
                self.subj_table.setItem(r, c, it)
            it.setText(val)

    def _reset_edit(self):
        self._edit_key = None
        self.add_btn.setText("添加")

    def _table_rows(self):
        out = []
        for r in range(self.subj_table.rowCount()):
            get = lambda c: (self.subj_table.item(r, c).text()
                             if self.subj_table.item(r, c) else "")
            out.append({"date": get(0).strip(), "name": get(1),
                        "start": get(2), "end": get(3)})
        return out

    def _read_form(self):
        """读取并校验快捷录入表单；不合法时提示并返回 None"""
        # 先提交输入法，避免拼音未上屏取到错误文本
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
                self,
                "提示",
                "时间无法识别，请填写如 08:30、8:30、8点30分、下午2:30、０８：３０",
            )
            return None
        if start == end:
            QMessageBox.warning(self, "提示", "开始时间不能等于结束时间")
            return None
        return d, name, start, end

    def add_subject(self):
        values = self._read_form()
        if values is None:
            return
        d, name, start, end = values
        if self._edit_key is not None:
            r = self._find_row(self._edit_key)
            if r is None:
                self._add_row(d, name, start, end)
            else:
                self._set_row(r, d, name, start, end)
            self._reset_edit()
        else:
            self._add_row(d, name, start, end)
        self.s_name.clear()
        self.s_name.setFocus()

    def _commit_edit(self):
        """把表单内容写回正在修改的那一行；表单不合法时返回 False"""
        values = self._read_form()
        if values is None:
            return False
        d, name, start, end = values
        r = self._find_row(self._edit_key)
        if r is None:
            self._add_row(d, name, start, end)
        else:
            self._set_row(r, d, name, start, end)
        self._reset_edit()
        return True

    def _edit_from_table(self, item):
        """双击表格行：把该行载入表单修改（不删行，点【保存修改】或确定才生效）"""
        r = item.row()
        get = lambda c: (self.subj_table.item(r, c).text()
                         if self.subj_table.item(r, c) else "")

        self._edit_key = self._row_key(r)
        self.s_date.setText(get(0))
        self.s_name.setText(get(1))
        self.s_start.setText(get(2))
        self.s_end.setText(get(3))
        self.add_btn.setText("保存修改")
        self.subj_table.selectRow(r)
        self.s_name.setFocus()

    def toggle_batch(self):
        self.batch_widget.setVisible(not self.batch_widget.isVisible())
        if self.batch_widget.isVisible():
            self.batch_text.setFocus()

    def import_batch(self):
        subjects, errors = self._parse_batch(self.batch_text.toPlainText())
        if errors:
            QMessageBox.warning(self, "提示", "以下行未导入：\n" + "\n".join(errors))
        for s in subjects:
            self._add_row(s["date"], s["name"], s["start"], s["end"])
        if subjects:
            self.batch_text.clear()
            self.s_name.setFocus()

    def _classify_token(self, tok):
        tok = (tok or "").strip()
        if not tok:
            return None
        t = normalize_hhmm(tok)
        if t is not None:
            return "time", t
        d = normalize_date(tok)
        if d and validate_date(d):
            return "date", d
        return "name", tok

    def _parse_batch(self, text):
        """解析批量粘贴文本：每行一个科目，字段用空格/、/，分隔。
        日期或时间省略时自动沿用上一条（首行必须写全开始与结束时间）。"""
        subjects = []
        errors = []
        prev_date, prev_start, prev_end = None, None, None
        for i, raw in enumerate(text.splitlines(), 1):
            line = raw.strip()
            if not line:
                continue
            date, start, end = None, None, None
            names = []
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
                else:
                    names.append(v)
            d = date if date is not None else prev_date
            s = start if start is not None else prev_start
            e = end if end is not None else prev_end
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
                subjects.append({"date": d or "", "name": n, "start": s, "end": e})
            prev_date, prev_start, prev_end = d, s, e
        return subjects, errors

    def del_subject(self):
        r = self.subj_table.currentRow()
        if r < 0:
            QMessageBox.information(self, "提示", "请先选择要删除的科目")
            return
        if self._edit_key is not None and self._row_key(r) == self._edit_key:
            self._reset_edit()
        self.subj_table.removeRow(r)

    def on_ok(self):
        name = self.name_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "提示", "请输入考试名称")
            return
        if self._edit_key is not None and not self._commit_edit():
            return
        subjects = self._table_rows()
        if not subjects:
            QMessageBox.warning(self, "提示", "请至少添加一个考试科目")
            return
        try:
            if self.exam:
                self.app.db.update_exam(self.exam["id"], name, subjects)
            else:
                self.app.db.add_exam(name, subjects)
        except sqlite3.IntegrityError:
            QMessageBox.critical(self, "错误", "考试名称已存在，请更换")
            return
        self.accept()

class _ScopedConfig:
    """基于现有配置的内存覆盖视图：供“测试天气”使用，不写入磁盘。"""

    def __init__(self, base, **overrides):
        self._base = base
        self._overrides = overrides

    def get(self, key, default=None):
        if key in self._overrides:
            return self._overrides[key]
        return self._base.get(key, default)


class SettingsDialog(QDialog):

    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.setWindowTitle('设置')
        self.setModal(True)
        self.setMinimumWidth(520)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        def field(text, edit):
            row = QHBoxLayout()
            lbl = QLabel(text)
            lbl.setFont(app.body_font)
            row.addWidget(lbl)
            row.addWidget(edit, 1)
            return row

        self.key_edit = QLineEdit(app.config.get('weather_key'))
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.host_edit = QLineEdit(app.config.get('weather_host'))
        self.loc_edit = QLineEdit(app.config.get('weather_location'))
        for e in (self.key_edit, self.host_edit, self.loc_edit):
            e.setFont(app.body_font)
        root.addLayout(field('和风天气 API Key：', self.key_edit))
        root.addLayout(field('和风天气 API Host：', self.host_edit))
        root.addLayout(field('天气地区（城市名）：', self.loc_edit))

        hint = QLabel('API Host 在控制台「设置」页查看（如 abcxyz.qweatherapi.com）；\n新版账号必填，地区也可直接填 LocationID（如 101010100）')

        hint.setFont(app.small_font)
        hint.setStyleSheet('color: %s;' % FG_DIM)
        hint.setWordWrap(True)
        root.addWidget(hint)

        if getattr(app.config, '_raw_secrets', None):
            warn = QLabel(
                '检测到配置里的密钥来自其它电脑 / Windows 账户，无法在本机解密，\n'
                '请在此重新填写 API Key 与 API Host 后再保存（原密文不会被清空）。'
            )
            warn.setFont(app.small_font)
            warn.setStyleSheet('color: %s;' % HOT)
            warn.setWordWrap(True)
            root.addWidget(warn)

        self.start_chk = QCheckBox('开机自启动（推荐勾选）')
        self.start_chk.setChecked(auto_start_is_on())
        self.full_chk = QCheckBox('启动后全屏显示')
        self.full_chk.setChecked(_as_bool(app.config.get('fullscreen'), True))
        self.auto_chk = QCheckBox('启动后自动进入有考试进行的考试大屏')
        self.auto_chk.setChecked(_as_bool(app.config.get('auto_enter_display'), False))
        for chk in (self.start_chk, self.full_chk, self.auto_chk):
            chk.setFont(app.body_font)
            root.addWidget(chk)

        btns = QHBoxLayout()
        btns.addStretch(1)
        self.test_btn = make_button('测试天气', self._test_weather)
        btns.addWidget(self.test_btn)
        btns.addWidget(make_button('取消', self.reject))
        btns.addWidget(make_button('保存', self.on_save, accent=True))
        root.addLayout(btns)

        self._test_queue = queue.Queue()
        self.test_poll_timer = QTimer(self)
        self.test_poll_timer.setInterval(100)
        self.test_poll_timer.timeout.connect(self._poll_test_result)

    def _test_weather(self):
        scoped = _ScopedConfig(
            self.app.config,
            weather_key=self.key_edit.text().strip(),
            weather_host=self.host_edit.text().strip(),
            weather_location=self.loc_edit.text().strip(),
        )
        self.test_btn.setEnabled(False)
        self.test_btn.setText('测试中...')

        fetcher = WeatherFetcher(scoped)

        def worker():
            try:
                data = fetcher.fetch()
            except Exception as e:
                data = {'error': '天气请求异常：%s' % e}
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
            logging.exception("天气测试结果处理异常")
            self.test_btn.setEnabled(True)
            self.test_btn.setText('测试天气')

    def _show_test_result(self, data):
        self.test_btn.setEnabled(True)
        self.test_btn.setText('测试天气')
        if data.get('error'):
            QMessageBox.critical(self, '测试失败', data['error'])
            return

        QMessageBox.information(self, '测试成功',
                                f"连接成功！\n地区：{data['location']!s}  天气：{data['text']!s}"
                                f"\n温度：{data['temp']!s}℃  湿度：{data['humidity']!s}"
                                f"%  AQI：{data.get('aqi', '-')!s}")

    def on_save(self):
        self.app.config.set('weather_key', self.key_edit.text().strip())
        self.app.config.set('weather_host', self.host_edit.text().strip())
        self.app.config.set('weather_location', self.loc_edit.text().strip())
        self.app.config.set('fullscreen', self.full_chk.isChecked())
        self.app.config.set('auto_enter_display', self.auto_chk.isChecked())
        auto_start_set(self.start_chk.isChecked(), parent=self)
        self.app.weather._location_id = None
        QMessageBox.information(self, '已保存', '设置已保存')
        self.accept()

def main():
    _set_logging()
    if not _acquire_single_instance():
        return
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setStyleSheet(STYLE_SHEET)
    app.setFont(QFont(_pick_family(), 10))
    win = ExamApp()
    win.show()
    _fade_in(win, duration=380)
    sys.exit(app.exec())


def _run():
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        logging.exception("程序启动或运行失败")
        try:
            app = QApplication.instance() or QApplication(sys.argv)
            QMessageBox.critical(None, APP_NAME, "程序初始化失败，详细信息已写入日志文件。")
        except Exception:
            pass
        sys.exit(1)


if __name__ == "__main__":
    _run()
