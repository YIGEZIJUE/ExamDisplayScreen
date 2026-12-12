"""配置读写：默认值、嵌套合并、DPAPI 加密敏感字段、原子写入。

v5 起 ``control.token`` 也走 DPAPI（和天气密钥同一套机制），
并且“无法在本机解密”的密文只会在用户显式清空时才被删除。
"""

import base64
import copy
import ctypes
import json
import logging
import os
import uuid
from ctypes import wintypes

from .paths import CONFIG_PATH

SECRET_PREFIX = "enc$v1$"
SECRET_KEYS = ("weather_key", "weather_host")
SECRET_PATHS = ("control.token",)

DEFAULT_UI = {
    "theme": "dark",          # dark / light / green
    "accent": "",             # 空 = 使用主题默认主色
    "font_scale": 1.0,        # 0.7 ~ 1.7
    "show_clock": True,
    "show_date": True,
    "show_weather": True,
    "show_subjects": True,
    "clock_24h": True,
    "show_seconds": True,
    "banner": "",             # 大屏顶部标题，如学校名；空则只显示考试名称
    "kiosk": False,           # 锁屏模式：隐藏按钮、拦截退出键、需要 PIN
    "pin_hash": "",           # 锁屏退出 PIN 的 PBKDF2 哈希
    "auto_follow": True,      # 自动跟随进行中的场次
    "notice": "",             # 大屏公告（滚动显示）
    "screen": "",             # 指定输出屏幕名称；空 = 主屏
    "display_scale": "auto",  # auto / 0.8 / 1.0 / 1.25 / 1.5 / 2.0
    "display_mode": "all",    # all / today / next
    "progress_bar": True,     # 当前场次剩余时间进度条
}

DEFAULT_CONTROL = {
    "mode": "standalone",     # standalone / server / client
    "server_port": 8765,
    "token": "",
    "share_weather": False,   # 下发时是否包含天气 Key/Host
    "client_url": "",
    "interval": 60,           # 显示端轮询间隔（秒）
    "last_hash": "",
    "last_exams_hash": "",
    "last_sync": "",
    "last_command_seq": 0,   # 已执行的远程命令序号，防止重启后重复执行
    "device_id": "",          # 本机唯一标识（首次启动生成）
    "client_name": "",        # 显示端名称，空 = 计算机名
    "allow_ips": "",          # 控制端允许的网段，逗号/换行分隔；空 = 不限
    "signature": True,        # 控制端对下发内容做 HMAC 签名
}

DEFAULT_CONFIG = {
    "weather_key": "",
    "weather_host": "",
    "weather_location": "北京",
    "fullscreen": True,
    "auto_enter_display": False,
    "window_width": 1280,
    "window_height": 800,
    "ui": copy.deepcopy(DEFAULT_UI),
    "control": copy.deepcopy(DEFAULT_CONTROL),
}


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]


def _blob_from_bytes(data):
    buf = (ctypes.c_byte * max(len(data), 1))()
    for i, b in enumerate(data):
        buf[i] = b
    return _DataBlob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte)))


def _dpapi(data, decrypt=False):
    """Windows DPAPI 加/解密（当前用户），不弹 UI，返回原始字节。"""
    blob_in = _blob_from_bytes(data)
    blob_out = _DataBlob()
    fn = ctypes.windll.crypt32.CryptUnprotectData if decrypt else ctypes.windll.crypt32.CryptProtectData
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


def encrypt_secret(text):
    return SECRET_PREFIX + base64.b64encode(_dpapi(text.encode("utf-8"))).decode("ascii")


def decrypt_secret(text):
    return _dpapi(base64.b64decode(text[len(SECRET_PREFIX):]), True).decode("utf-8")


def _merge_known(dst, src):
    """只合并默认值里存在的键，嵌套 dict 递归合并。"""
    for k, v in (src or {}).items():
        if k not in dst:
            continue
        if isinstance(dst[k], dict) and isinstance(v, dict):
            _merge_known(dst[k], v)
        else:
            dst[k] = v


def _split_path(path):
    return path.split(".")


def _get_path(data, path):
    node = data
    for part in _split_path(path):
        if not isinstance(node, dict):
            return None
        node = node.get(part)
    return node


def _set_path(data, path, value):
    parts = _split_path(path)
    node = data
    for part in parts[:-1]:
        nxt = node.get(part)
        if not isinstance(nxt, dict):
            nxt = {}
            node[part] = nxt
        node = nxt
    node[parts[-1]] = value


class Config:
    def __init__(self, path=None):
        self.path = path or CONFIG_PATH
        self.data = copy.deepcopy(DEFAULT_CONFIG)
        # 解密失败的原始密文：运行期用空值，写盘时原样写回，避免把别人的凭据清空
        self._raw_secrets = {}
        self.load()
        self._ensure_device_id()

    # ---------- 读写 ----------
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
        if not isinstance(loaded, dict):
            logging.warning("配置文件内容不是 JSON 对象，已忽略：%s", self.path)
            return
        _merge_known(self.data, {k: v for k, v in loaded.items() if k in DEFAULT_CONFIG})

        legacy = False
        for k in SECRET_KEYS:
            v = self.data.get(k)
            if isinstance(v, str) and v.startswith(SECRET_PREFIX):
                try:
                    self.data[k] = decrypt_secret(v)
                except Exception:
                    logging.warning("配置项 %s 无法在本机解密（可能来自其它账户/机器），需重新填写", k)
                    self._raw_secrets[k] = v
                    self.data[k] = ""
            elif isinstance(v, str) and v:
                legacy = True
        for path in SECRET_PATHS:
            v = _get_path(self.data, path)
            if isinstance(v, str) and v.startswith(SECRET_PREFIX):
                try:
                    _set_path(self.data, path, decrypt_secret(v))
                except Exception:
                    logging.warning("配置项 %s 无法在本机解密（可能来自其它账户/机器），需重新填写", path)
                    self._raw_secrets[path] = v
                    _set_path(self.data, path, "")
            elif isinstance(v, str) and v:
                legacy = True
        if legacy:
            self.save()

    @staticmethod
    def _known_only(src):
        """只保留默认结构里存在的字段，避免运行时临时键被写进配置文件。"""
        out = {}
        for key, default in DEFAULT_CONFIG.items():
            if key not in src:
                continue
            value = src[key]
            if isinstance(default, dict):
                if isinstance(value, dict):
                    out[key] = {k: value[k] for k in default if k in value}
            else:
                out[key] = value
        return out

    def _ensure_device_id(self):
        control = self.section("control")
        if not (control.get("device_id") or "").strip():
            control["device_id"] = uuid.uuid4().hex[:16]
            self.save()

    def _encrypt_for_save(self, data):
        for k in SECRET_KEYS:
            raw = self._raw_secrets.get(k)
            if raw is not None and not data.get(k):
                data[k] = raw  # 未重新填写时保留原密文
                continue
            v = data.get(k)
            if isinstance(v, str) and v and not v.startswith(SECRET_PREFIX):
                try:
                    data[k] = encrypt_secret(v)
                    self._raw_secrets.pop(k, None)
                except Exception:
                    # 加密不可用时退回明文保存（旧版本本来就是明文），避免整份配置写不进去
                    logging.warning("敏感配置 %s 加密失败，本次以明文保存", k)
        for path in SECRET_PATHS:
            raw = self._raw_secrets.get(path)
            v = _get_path(data, path)
            if raw is not None and not v:
                _set_path(data, path, raw)
                continue
            if isinstance(v, str) and v and not v.startswith(SECRET_PREFIX):
                try:
                    _set_path(data, path, encrypt_secret(v))
                    self._raw_secrets.pop(path, None)
                except Exception:
                    logging.warning("敏感配置 %s 加密失败，本次以明文保存", path)

    def save(self):
        data = self._known_only(copy.deepcopy(self.data))
        self._encrypt_for_save(data)
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        except Exception:
            logging.exception("保存配置失败：%s", self.path)

    # ---------- 访问 ----------
    def get(self, key, default=None):
        if default is None:
            default = DEFAULT_CONFIG.get(key)
        return self.data.get(key, default)

    def set(self, key, value):
        if key in SECRET_KEYS and value:
            self._raw_secrets.pop(key, None)
        self.data[key] = value
        self.save()

    def update(self, values):
        """批量更新并只写盘一次。

        注意：只有拿到非空新值时才丢弃“无法解密的旧密文”，
        避免用户只是改个主题就把别处带来的凭据清掉。
        """
        for k, v in values.items():
            if k in SECRET_KEYS and v:
                self._raw_secrets.pop(k, None)
        self.data.update(values)
        self.save()

    def clear_secret(self, key):
        """用户显式清空某个敏感项（天气密钥 / 集控令牌）。"""
        self._raw_secrets.pop(key, None)
        if "." in key:
            _set_path(self.data, key, "")
        else:
            self.data[key] = ""
        self.save()

    def section(self, name):
        """返回 ui / control 分组的可变引用（加载时已与默认值合并）。"""
        sec = self.data.get(name)
        if not isinstance(sec, dict):
            sec = copy.deepcopy(DEFAULT_CONFIG.get(name, {}))
            self.data[name] = sec
        return sec

    def set_section(self, name, values):
        sec = self.section(name)
        sec.update(values or {})
        self.save()
