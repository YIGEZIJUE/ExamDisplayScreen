"""和风天气客户端：兼容新版（自定义 Host + 请求头）与旧版（key= 参数）两种鉴权。

v5 起按地区文本缓存 LocationID（改地区会重新解析），并把最近一次成功结果落盘，
断网时大屏可以继续显示“上次更新”的天气，而不是一片报错。
"""

import json
import logging
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import zlib
from datetime import datetime

from .paths import WEATHER_CACHE_PATH

_RESP_MAX = 1024 * 1024
_RESP_MAX_DECOMPRESSED = 4 * 1024 * 1024
_HOST_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.\-]*[A-Za-z0-9])?(:\d{1,5})?$")


class WeatherFetcher:
    def __init__(self, config, cache_path=None):
        self.config = config
        # 传 "" 表示不落盘（设置页“测试天气”用）
        self.cache_path = WEATHER_CACHE_PATH if cache_path is None else cache_path
        self._location = None  # (地区文本, LocationID)

    # ---------- 地区缓存 ----------
    def reset_location(self):
        self._location = None

    def _resolve_location(self, location):
        """解析地区名称为 LocationID；输入纯数字时直接当作 LocationID/Adcode。"""
        loc = (location or "").strip()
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

    def _check_host(self):
        """校验 API Host 仅允许 域名/IP[:端口]，阻断 URL 注入。"""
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
        headers = {"User-Agent": "ExamDisplay/5.0", "Accept-Encoding": "gzip"}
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

    def _now(self, kind, loc_id):
        key = (self.config.get("weather_key") or "").strip()
        host = (self.config.get("weather_host") or "").strip()
        if host:
            url = f"https://{host!s}/v7/{kind!s}/now"
            params = {"location": loc_id}
        else:
            url = "https://devapi.qweather.com/v7/%s/now" % kind
            params = {"location": loc_id, "key": key}
        return self._request(url + "?" + urllib.parse.urlencode(params))

    # ---------- 本地缓存 ----------
    def _load_cache(self, location_text):
        if not self.cache_path or not os.path.exists(self.cache_path):
            return None
        try:
            with open(self.cache_path, "r", encoding="utf-8") as f:
                cached = json.load(f)
            if (cached.get("location") or "") != location_text:
                return None
            data = cached.get("data") or {}
            if not isinstance(data, dict):
                return None
            data = dict(data)
            data["cached_at"] = cached.get("saved_at") or ""
            return data
        except Exception:
            logging.debug("读取天气缓存失败", exc_info=True)
            return None

    def _save_cache(self, location_text, data):
        if not self.cache_path:
            return
        try:
            payload = {
                "location": location_text,
                "saved_at": datetime.now().isoformat(timespec="minutes"),
                "data": {k: v for k, v in data.items() if k != "cached_at"},
            }
            tmp = self.cache_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.cache_path)
        except Exception:
            logging.debug("写入天气缓存失败", exc_info=True)

    # ---------- 主流程 ----------
    def fetch(self):
        key = (self.config.get("weather_key") or "").strip()
        location = (self.config.get("weather_location") or "北京").strip() or "北京"
        if not key:
            return self._failure(location, "未配置和风天气 API Key（请在“设置”中填写）")
        host_err = self._check_host()
        if host_err:
            return self._failure(location, host_err)
        if self._location is None or self._location[0] != location:
            loc_id = self._resolve_location(location)
            if not loc_id:
                return self._failure(
                    location,
                    "无法解析地区：%s\n请确认 API Host 与 API Key 正确，或直接填写 LocationID（如 101010100）"
                    % location,
                )
            self._location = (location, loc_id)
        loc_id = self._location[1]

        now_data = self._now("weather", loc_id)
        if not now_data:
            return self._failure(location, "天气数据获取失败：网络异常或 API Host 配置错误")
        if now_data.get("error"):
            return self._failure(location, "天气请求失败：%s" % now_data["error"])
        if now_data.get("code") != "200":
            return self._failure(
                location,
                "天气请求被拒绝（错误码 %s）：请检查 API Key 是否有效或已过期"
                % now_data.get("code"),
            )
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
        air_data = self._now("air", loc_id)
        if air_data and air_data.get("code") == "200":
            air = air_data["now"]
            result["aqi"] = air.get("aqi", "-")
            result["aqi_category"] = air.get("category", "")
        else:
            result["aqi"] = "-"
            result["aqi_category"] = ""
        self._save_cache(location, result)
        result["cached_at"] = ""
        return result

    def _failure(self, location, message):
        data = self._load_cache(location)
        return {"error": message, "cached": data, "cached_at": (data or {}).get("cached_at", "")}
