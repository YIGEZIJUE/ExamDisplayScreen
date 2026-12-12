"""运行目录与数据文件路径。

程序目录优先（exe 同目录或源码根目录）；不可写时退到 %LOCALAPPDATA%，
避免装在 Program Files 之类只读目录时启动即崩。
"""

import os
import shutil
import sys
import tempfile

from .version import APP_ID

STARTUP_RUN_NAME = APP_ID

if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(sys.executable)
else:
    # app/paths.py -> app/ -> 项目根目录
    APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _dir_writable(path):
    """真正写一个临时文件判断目录可写（Windows 上 os.access 对只读目录并不可靠）。"""
    try:
        probe = os.path.join(path, ".write_probe_%d" % os.getpid())
        with open(probe, "w", encoding="utf-8") as f:
            f.write("")
        os.remove(probe)
        return True
    except OSError:
        return False


def _storage_dir():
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
RUNTIME_DIR_NAME = "runtime"
# 放在 _MEIPASS 里的标记：清理时只删除带标记的 _MEI*，避免误删其它 PyInstaller 程序的解包目录
RUNTIME_MARKER = ".exam_display_runtime"


def runtime_base_dir():
    """单文件版解包目录的父目录（与 --runtime-tmpdir 构建参数保持一致）。

    注意：PyInstaller 的 bootloader 只会创建 _MEIxxxx 这一层，不会递归创建父目录。
    因此这里用一定存在的 %LOCALAPPDATA% 作为父目录，而不是
    %LOCALAPPDATA%\\ExamDisplayScreen\\runtime（父目录在全新机器上并不存在，
    会导致 “LOADER: failed to create runtime-tmpdir path”）。
    """
    base = os.environ.get("LOCALAPPDATA") or ""
    return base


def legacy_runtime_dir():
    """v4 使用的解包父目录，升级后清一次残留。"""
    base = os.environ.get("LOCALAPPDATA") or ""
    if not base:
        return ""
    return os.path.join(base, "ExamDisplayScreen", RUNTIME_DIR_NAME)


def mark_runtime():
    """在当前解包目录写标记，供下次启动识别“这是我们自己残留的”。"""
    if not getattr(sys, "frozen", False):
        return
    mei = getattr(sys, "_MEIPASS", "") or ""
    if not mei:
        return
    try:
        with open(os.path.join(mei, RUNTIME_MARKER), "w", encoding="utf-8") as f:
            f.write("ExamDisplayScreen runtime\n")
    except OSError:
        pass


def _mei_dirs(base):
    if not base or not os.path.isdir(base):
        return []
    try:
        names = os.listdir(base)
    except OSError:
        return []
    return [
        os.path.join(base, name)
        for name in names
        if name.upper().startswith("_MEI") and os.path.isdir(os.path.join(base, name))
    ]


def cleanup_stale_runtime():
    """删除上次异常退出残留的解包目录。

    只在确认没有其它实例运行时调用：此时除当前实例自己的 _MEIPASS 外，
    其余带本程序标记的 _MEI* 目录都是上次崩溃/强杀留下的（每个约 90MB）。
    %LOCALAPPDATA% 下其它 PyInstaller 程序的 _MEI* 没有标记，不会被删。
    返回清理的目录数。
    """
    current = os.path.abspath(getattr(sys, "_MEIPASS", "") or "")
    removed = 0
    for path in _mei_dirs(runtime_base_dir()):
        if current and os.path.abspath(path) == current:
            continue
        if not os.path.exists(os.path.join(path, RUNTIME_MARKER)):
            continue
        shutil.rmtree(path, ignore_errors=True)
        if not os.path.exists(path):
            removed += 1
    # v4 的残留目录（旧路径整目录都是本程序的，直接清）
    for path in _mei_dirs(legacy_runtime_dir()):
        if current and os.path.abspath(path) == current:
            continue
        shutil.rmtree(path, ignore_errors=True)
        if not os.path.exists(path):
            removed += 1
    return removed


DB_PATH = os.path.join(STORAGE_DIR, "exam_data.db")
CONFIG_PATH = os.path.join(STORAGE_DIR, "config.json")
LOG_PATH = os.path.join(STORAGE_DIR, "app.log")
WEATHER_CACHE_PATH = os.path.join(STORAGE_DIR, "weather_cache.json")
BACKUP_DIR = os.path.join(STORAGE_DIR, "backups")


def resource_path(*parts):
    """打包后的只读资源（图标等）：onefile 时从解包目录取。"""
    base = getattr(sys, "_MEIPASS", APP_DIR)
    return os.path.join(base, *parts)


def ensure_backup_dir():
    try:
        os.makedirs(BACKUP_DIR, exist_ok=True)
    except OSError:
        return ""
    return BACKUP_DIR

