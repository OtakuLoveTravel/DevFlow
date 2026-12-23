"""部署级的办公室环境。所有访问者共用缓存，外部服务只收到城市或城市中心坐标。"""
from dataclasses import dataclass
from http.client import HTTPSConnection, HTTPException
import json
import math
import os
from threading import Lock
import time
from urllib.parse import urlencode
from zoneinfo import ZoneInfo


def _read(service: str, path: str, **params) -> dict:
    # 固定主机和路径，不接受客户端 URL，不重定向或记录含服务密钥的查询串。
    key = os.getenv("TASK_CENTER_OPEN_METEO_API_KEY", "").strip()
    if key:
        params["apikey"] = key
    host = ("customer-" if key else "") + service + ".open-meteo.com"
    conn = HTTPSConnection(host, timeout=3)
    try:
        conn.request("GET", path + "?" + urlencode(params))
        res = conn.getresponse()
        if res.status != 200:
            raise ValueError("weather data unavailable")
        payload = json.loads(res.read(65536))
        if not isinstance(payload, dict):
            raise ValueError("invalid response")
        return payload
    finally:
        conn.close()


def _number(value, low, high):
    if isinstance(value, bool):
        raise ValueError("invalid number")
    n = float(value)
    if not math.isfinite(n) or not low <= n <= high:
        raise ValueError("out of range")
    return n


def _location(city: str, location: str, country: str) -> dict:
    if location:
        lat, lon, zone = (s.strip() for s in location.split(","))
    else:
        args = {"name": city, "count": 1, "language": "zh"}
        if country:
            args["countryCode"] = country
        match = _read("geocoding-api", "/v1/search", **args)["results"][0]
        lat, lon, zone = match["latitude"], match["longitude"], match["timezone"]
    return {"latitude": _number(lat, -90, 90), "longitude": _number(lon, -180, 180),
            "timezone": ZoneInfo(zone).key}


def _weather(site: dict) -> dict:
    current = _read("api", "/v1/forecast", latitude=site["latitude"], longitude=site["longitude"],
                    current="weather_code,cloud_cover,temperature_2m", timeformat="unixtime")["current"]
    stamp = _number(current["time"], time.time() - 3600, time.time() + 900)
    code = _number(current["weather_code"], 0, 99)
    if not code.is_integer():
        raise ValueError("invalid weather code")
    return {"code": int(code), "cloud": _number(current["cloud_cover"], 0, 100),
            "temperature": _number(current["temperature_2m"], -100, 80), "at": int(stamp)}


@dataclass(frozen=True)
class _Cache:
    config: tuple
    site: dict
    weather: dict | None
    expires: float


_cache: _Cache | None = None
_guard = Lock()
_unavailable = (OSError, HTTPException, ValueError, TypeError, LookupError, OverflowError)


def office_environment() -> dict:
    """不阻塞工位同步。未配置或天气源不可用时仍提供时间基准。"""
    global _cache
    city = os.getenv("TASK_CENTER_OFFICE_CITY", "").strip()
    location = os.getenv("TASK_CENTER_OFFICE_LOCATION", "").strip()
    country = os.getenv("TASK_CENTER_OFFICE_COUNTRY", "").strip().upper()
    online = os.getenv("TASK_CENTER_OFFICE_WEATHER", "on").strip().lower() != "off"
    config = (city, location, country, online)

    def result(site, weather, retry):
        return {"city": city or None, "now": int(time.time() * 1000), "weather": weather,
                "refresh_in": retry, **site}

    if not city or not online and not location:
        return result({}, None, 900)
    cached = _cache
    if cached and cached.config != config:
        cached = None
    if cached and (ttl := cached.expires - time.monotonic()) > 0:
        return result(cached.site, cached.weather, max(1, math.ceil(ttl)))
    site = cached.site if cached else {}
    if not _guard.acquire(blocking=False):
        return result(site, None, 10)
    try:
        weather = None
        retry = 900
        try:
            if not site:
                site = _location(city, location, country)
            if online:
                weather = _weather(site)
        except _unavailable:
            retry = 180
        _cache = _Cache(config, site, weather, time.monotonic() + retry)
        return result(site, weather, retry)
    finally:
        _guard.release()
