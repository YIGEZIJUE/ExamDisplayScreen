"""集控：控制端在程序内起一个局域网 HTTP 服务，显示端定时拉取并应用。

v2 协议要点
- 快照带 ``version`` / ``exams_hash`` / ``ui_hash`` / ``hash``；
- 显示端上报 ``client_id``、名称、版本、当前考试、最后错误，控制端据此做在线看板；
- 支持远程命令（刷新 / 重载 / 切到指定考试），通过序号广播，客户端只执行一次；
- 可选 HMAC 签名，令牌比较使用常量时间；
- 可配置允许网段，默认仍监听全部网卡（局域网使用）。
"""

import hashlib
import hmac
import ipaddress
import json
import logging
import re
import socket
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .config import DEFAULT_UI
from .db import read_exams_standalone
from .version import APP_ID, SNAPSHOT_VERSION, USER_AGENT, __version__

APP_TAG = APP_ID
MAX_RESPONSE = 4 * 1024 * 1024
CLIENT_ONLINE_SECONDS = 180


def _hash(obj):
    return hashlib.sha1(
        json.dumps(obj, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()[:16]


def build_snapshot(cfg, db_path):
    """按当前配置与数据库生成下发内容（含内容哈希）。"""
    control = cfg.section("control")
    exams = read_exams_standalone(db_path)
    ui = dict(cfg.section("ui"))
    weather = {"location": cfg.get("weather_location") or ""}
    if control.get("share_weather"):
        weather["key"] = cfg.get("weather_key") or ""
        weather["host"] = cfg.get("weather_host") or ""
    exams_hash = _hash(exams)
    ui_hash = _hash({"ui": ui, "weather": weather})
    snap = {
        "app": APP_TAG,
        "app_version": __version__,
        "version": SNAPSHOT_VERSION,
        "hash": _hash({"exams": exams_hash, "ui": ui_hash}),
        "exams_hash": exams_hash,
        "ui_hash": ui_hash,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "ui": ui,
        "weather": weather,
        "exams": exams,
    }
    return snap


def apply_snapshot(snap, cfg, db):
    """把下发内容写入本地配置与数据库，返回 (是否成功, 说明)。

    只有数据库写入成功后才记录 last_hash / last_sync：
    否则一次偶发写库失败会让显示端永远认为“已是最新”。
    """
    if not isinstance(snap, dict):
        return False, "控制端返回的不是有效配置包"
    if snap.get("app") and snap.get("app") != APP_TAG:
        return False, "控制端不是本程序（app 标识不符）"
    version = snap.get("version")
    if isinstance(version, int) and version > SNAPSHOT_VERSION:
        return False, "控制端协议 v%d 高于本机 v%d，请升级显示端" % (version, SNAPSHOT_VERSION)
    if "exams" not in snap and "ui" not in snap:
        return False, "配置包内容为空"

    ui = snap.get("ui") or {}
    cfg.section("ui").update({k: ui[k] for k in DEFAULT_UI if k in ui})

    weather = snap.get("weather") or {}
    for cfg_key, snap_key in (
        ("weather_key", "key"),
        ("weather_host", "host"),
        ("weather_location", "location"),
    ):
        value = weather.get(snap_key)
        if value:
            if cfg_key in ("weather_key", "weather_host"):
                cfg._raw_secrets.pop(cfg_key, None)
            cfg.data[cfg_key] = value

    exams_present = "exams" in snap
    exams = snap.get("exams") or []
    exams_hash = snap.get("exams_hash")
    if not exams_hash:
        exams_hash = _hash(exams)
    control = cfg.section("control")
    applied = 0
    if exams_present and exams_hash != (control.get("last_exams_hash") or ""):
        try:
            applied = db.replace_all(exams)
        except Exception as e:
            logging.exception("集控下发写库失败")
            return False, "写入考试数据失败：%s" % e
        control["last_exams_hash"] = exams_hash

    control["last_hash"] = snap.get("hash") or ""
    control["last_sync"] = datetime.now().isoformat(timespec="seconds")
    cfg.save()
    if applied:
        return True, "已同步 %d 场考试 · 外观配置已更新" % applied
    return True, "外观配置已更新（考试数据无变化）"


def _quote(value):
    return urllib.parse.quote(str(value or "")[:200], safe="")


def _unquote(value):
    try:
        return urllib.parse.unquote(value or "")
    except Exception:
        return value or ""


def _client_headers(info):
    if not info:
        return {}
    mapping = (
        ("client_id", "X-Client-Id"),
        ("name", "X-Client-Name"),
        ("version", "X-Client-Version"),
        ("current_exam", "X-Current-Exam"),
        ("last_error", "X-Last-Error"),
        ("command_seq", "X-Command-Seq"),
    )
    return {header: _quote(info.get(key, "")) for key, header in mapping if info.get(key) not in (None, "")}


def fetch_snapshot(url, token="", timeout=8, client_info=None):
    """从控制端拉取配置包；失败抛异常，由调用方转成提示文案。"""
    base = (url or "").strip().rstrip("/")
    if not base:
        raise ValueError("请先填写控制端地址")
    if not (base.startswith("http://") or base.startswith("https://")):
        base = "http://" + base
    if not base.endswith("/api/snapshot"):
        base = base + "/api/snapshot"
    headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
    if token:
        headers["X-Token"] = token
    headers.update(_client_headers(client_info))
    req = urllib.request.Request(base, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(MAX_RESPONSE + 1)
        signature = resp.headers.get("X-Signature", "")
        if token and signature:
            expected = hmac.new(token.encode("utf-8"), raw, hashlib.sha256).hexdigest()
            if not hmac.compare_digest(signature, expected):
                raise ValueError("下发内容签名校验失败（令牌不一致或内容被篡改）")
    if len(raw) > MAX_RESPONSE:
        raise ValueError("控制端返回内容过大")
    return json.loads(raw.decode("utf-8"))


def local_ips():
    """本机可用于访问的 IPv4 地址列表。"""
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    ips.discard("127.0.0.1")
    return sorted(ips)


def ip_allowed(ip, allow_ips):
    """allow_ips 为空表示不限制；支持 CIDR 与单个 IP，非法项忽略。"""
    if not (allow_ips or "").strip():
        return True
    try:
        addr = ipaddress.ip_address((ip or "").strip())
    except ValueError:
        return False
    for part in re.split(r"[,;\s]+", allow_ips.strip()):
        if not part:
            continue
        try:
            if addr in ipaddress.ip_network(part, strict=False):
                return True
        except ValueError:
            continue
    return False


class ControlServer:
    """控制端 HTTP 服务（后台线程）+ 在线显示端登记 + 远程命令。"""

    def __init__(self):
        self._httpd = None
        self._thread = None
        self.port = 0
        self.requests = 0
        self.last_client = ""
        self.last_at = ""
        self.last_error = ""
        self.token = ""
        self.allow_ips = ""
        self._signature = None
        self._lock = threading.Lock()
        self._clients = {}
        self._command = {"seq": 0, "action": "", "uid": "", "created_at": ""}

    @property
    def running(self):
        return self._httpd is not None

    def start(self, port, token, provider, allow_ips="", signature=True):
        try:
            port = int(port)
        except (TypeError, ValueError):
            self.last_error = "端口不是有效数字"
            return False, self.last_error
        wanted = (port, token or "", allow_ips or "", bool(signature))
        if self.running:
            if self._signature == wanted:
                return True, ""
            # 端口 / 令牌 / 网段变化时重启，避免界面显示新配置但实际还在用旧配置
            self.stop()
        handler = make_handler(provider, token or "", self, allow_ips or "", bool(signature))
        try:
            httpd = ThreadingHTTPServer(("0.0.0.0", port), handler)
        except OSError as e:
            self.last_error = "端口 %s 无法监听：%s" % (port, e)
            return False, self.last_error
        httpd.daemon_threads = True
        self._httpd = httpd
        self.port = httpd.server_address[1]
        self.token = token or ""
        self.allow_ips = allow_ips or ""
        self._signature = (self.port, self.token, self.allow_ips, bool(signature))
        self.last_error = ""
        self._thread = threading.Thread(target=httpd.serve_forever, daemon=True, name="control-server")
        self._thread.start()
        return True, ""

    def stop(self):
        httpd = self._httpd
        self._httpd = None
        if httpd is None:
            return
        try:
            httpd.shutdown()
            httpd.server_close()
        except Exception:
            pass

    def note_request(self, client):
        with self._lock:
            self.requests += 1
            self.last_client = client
            self.last_at = datetime.now().strftime("%H:%M:%S")

    def note_client(self, client_id, ip, info):
        if not client_id:
            client_id = ip
        with self._lock:
            record = self._clients.get(client_id) or {}
            record.update(
                {
                    "client_id": client_id,
                    "ip": ip,
                    "name": info.get("name") or record.get("name") or ip,
                    "version": info.get("version") or record.get("version") or "",
                    "current_exam": info.get("current_exam") or "",
                    "last_error": info.get("last_error") or "",
                    "seen": datetime.now(),
                }
            )
            self._clients[client_id] = record

    def clients_snapshot(self):
        now = datetime.now()
        out = []
        with self._lock:
            for record in self._clients.values():
                item = {k: v for k, v in record.items() if k != "seen"}
                age = int((now - record.get("seen", now)).total_seconds())
                item["age"] = age
                item["online"] = age <= CLIENT_ONLINE_SECONDS
                out.append(item)
        out.sort(key=lambda item: (not item.get("online"), item.get("name") or ""))
        return out

    def queue_command(self, action, uid=""):
        with self._lock:
            self._command = {
                "seq": int(self._command.get("seq", 0)) + 1,
                "action": action,
                "uid": uid or "",
                "created_at": datetime.now().isoformat(timespec="seconds"),
            }

    def command_for(self, last_seq):
        with self._lock:
            if int(self._command.get("seq", 0)) <= int(last_seq or 0):
                return None
            return dict(self._command)


def make_handler(provider, token, server_obj, allow_ips="", sign=True):
    class Handler(BaseHTTPRequestHandler):
        server_version = "ExamDisplayControl/%s" % __version__

        def do_GET(self):  # noqa: N802 (HTTP 方法名)
            path = self.path.split("?")[0].rstrip("/") or "/"
            if path == "/api/health":
                return self._send(
                    200,
                    {
                        "ok": True,
                        "app": APP_TAG,
                        "version": SNAPSHOT_VERSION,
                        "app_version": __version__,
                    },
                )
            if not ip_allowed(self.client_address[0], allow_ips):
                return self._send(403, {"error": "本机不在允许的网段内"})
            if token and not hmac.compare_digest(self.headers.get("X-Token", ""), token):
                return self._send(401, {"error": "令牌不正确"})
            if path == "/api/clients":
                return self._send(200, {"clients": server_obj.clients_snapshot()})
            if path in ("/api/snapshot", "/api/config"):
                try:
                    snap = dict(provider())
                except Exception as e:  # 数据库被占用等异常也要返回可读信息
                    return self._send(500, {"error": "生成下发内容失败：%s" % e})
                client_id = _unquote(self.headers.get("X-Client-Id", ""))
                try:
                    last_seq = int(self.headers.get("X-Command-Seq", "0") or 0)
                except ValueError:
                    last_seq = 0
                server_obj.note_client(
                    client_id,
                    self.client_address[0],
                    {
                        "name": _unquote(self.headers.get("X-Client-Name", "")),
                        "version": _unquote(self.headers.get("X-Client-Version", "")),
                        "current_exam": _unquote(self.headers.get("X-Current-Exam", "")),
                        "last_error": _unquote(self.headers.get("X-Last-Error", "")),
                    },
                )
                server_obj.note_request(self.client_address[0])
                command = server_obj.command_for(last_seq)
                if command:
                    snap["command"] = command
                body = json.dumps(snap, ensure_ascii=False).encode("utf-8")
                headers = {}
                if token and sign:
                    headers["X-Signature"] = hmac.new(
                        token.encode("utf-8"), body, hashlib.sha256
                    ).hexdigest()
                return self._send(200, body=body, headers=headers)
            return self._send(404, {"error": "not found"})

        def do_POST(self):  # noqa: N802
            return self._send(405, {"error": "method not allowed"})

        def _send(self, code, obj=None, body=None, headers=None):
            if body is None:
                body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            if body:
                self.wfile.write(body)

        def log_message(self, *_args):
            pass

    return Handler
