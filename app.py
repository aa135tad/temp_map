from __future__ import annotations

import os
from datetime import datetime
from typing import Any

import requests
from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request

# 載入 .env 環境變數，讓開發者可在本機安全管理金鑰。
# Load environment variables from .env so developers can manage API keys safely.
load_dotenv()

app = Flask(__name__)

# CWA 統一基底網址，所有資料集都走同一個 REST 入口。
# Unified CWA base URL; all datasets use the same REST entry point.
CWA_BASE_URL = "https://opendata.cwa.gov.tw/api/v1/rest/datastore"

# 先以可運作的資料集映射完成 Batch 1 API 骨架。
# Use a practical dataset mapping first to complete the Batch 1 API scaffold.
DATASET_MAP = {
    "rainfall": "O-A0002-001",  # 雨量觀測資料 / Rainfall observation dataset
    "realtime": "O-A0001-001",  # 自動氣象站觀測資料 / Automatic weather station observations
    "3day": "F-C0032-001",      # 36 小時天氣預報（縣市）/ 36-hour city forecast
    "7day": "F-D0047-093",      # 一週天氣預報（地區）/ 7-day regional forecast
}


# 共用標準輸出欄位，前端可依此固定格式渲染。
# Shared standard output schema for consistent frontend rendering.
def _build_weather_item(
    city: str,
    lat: float | None,
    lon: float | None,
    data_time: str,
    temperature_c: float | None,
    rain_probability: float | None,
    source: str,
) -> dict[str, Any]:
    return {
        "city": city,
        "lat": lat,
        "lon": lon,
        "data_time": data_time,
        "temperature_c": temperature_c,
        "rain_probability": rain_probability,
        "source": source,
    }


# 將可能是數字字串或缺值的欄位安全轉成浮點數。
# Safely convert possible numeric strings or missing values into float.
def _safe_float(value: Any) -> float | None:
    try:
        if value in (None, "", "-99", "-99.0"):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


# 解析 SSL 驗證策略：可用 CA 憑證檔路徑或布林值控制 verify 行為。
# Resolve SSL verification policy: support CA bundle path or boolean verify flag.
def _resolve_ssl_verify() -> bool | str:
    ca_bundle = os.getenv("CWA_CA_BUNDLE", "").strip()
    if ca_bundle:
        return ca_bundle

    verify_raw = os.getenv("CWA_SSL_VERIFY", "true").strip().lower()
    if verify_raw in {"0", "false", "no", "off"}:
        return False
    return True


# 將日期字串正規化為 CWA 需要的 ISO-8601 +08:00 格式。
# Normalize datetime strings into CWA-required ISO-8601 +08:00 format.
def _normalize_cwa_time(value: str) -> str:
    raw = value.strip()
    if not raw:
        raise ValueError("時間不可為空。")

    if raw.endswith("+08:00"):
        return raw

    # 允許前端傳入 YYYY-MM-DD，後端自動補成當日 00:00:00 +08:00。
    # Allow frontend YYYY-MM-DD and complete to day-start with +08:00.
    if len(raw) == 10:
        return f"{raw}T00:00:00+08:00"

    # 允許 datetime-local 的 YYYY-MM-DDTHH:MM。
    # Allow datetime-local format YYYY-MM-DDTHH:MM.
    if len(raw) == 16:
        return f"{raw}:00+08:00"

    # 允許已含秒數但未帶時區。
    # Allow second-level timestamps without timezone.
    if len(raw) == 19 and "+" not in raw:
        return f"{raw}+08:00"

    # 若格式不符合，讓 datetime 觸發可理解的錯誤。
    # Use datetime parsing to raise a clear format error.
    try:
        datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("時間格式錯誤，請使用 YYYY-MM-DD 或 YYYY-MM-DDTHH:MM。") from exc

    if "+" in raw:
        return raw
    return f"{raw}+08:00"


# 從 CWA 回傳的氣象元素清單抓取指定欄位值。
# Extract a target weather element value from CWA weather element arrays.
def _find_element_value(elements: list[dict[str, Any]], names: set[str]) -> Any:
    for element in elements:
        element_name = str(element.get("elementName", "")).strip()
        if element_name in names:
            value = element.get("elementValue")
            if isinstance(value, list) and value:
                return value[0].get("value")
            return value
    return None


# 從預報 time 區塊抓值，兼容 parameter 與 elementValue 兩種常見結構。
# Extract values from forecast time blocks, compatible with parameter and elementValue structures.
def _extract_time_value(time_item: dict[str, Any]) -> Any:
    parameter = time_item.get("parameter", {})
    if isinstance(parameter, dict):
        return (
            parameter.get("parameterName")
            or parameter.get("parameterValue")
            or parameter.get("value")
        )

    element_values = time_item.get("elementValue", [])
    if isinstance(element_values, list) and element_values:
        first_value = element_values[0]
        if isinstance(first_value, dict):
            return first_value.get("value") or first_value.get("measures")

    return None


# 依 elementName 尋找第一筆時間資料中的值，優先用於溫度與降雨機率。
# Find a value by elementName from the first time entry, primarily for temperature and PoP.
def _find_forecast_value_by_name(weather_elements: list[dict[str, Any]], names: set[str]) -> Any:
    for element in weather_elements:
        element_name = str(element.get("elementName", "")).strip()
        if element_name not in names:
            continue

        times = element.get("time", [])
        if isinstance(times, list) and times:
            return _extract_time_value(times[0])

        value = element.get("elementValue")
        if isinstance(value, list) and value:
            return value[0].get("value")
        if value is not None:
            return value

    return None


# 嘗試從多種欄位結構提取雨量值，兼容 O-A0002-001 常見回傳差異。
# Try extracting rainfall values from multiple structures for O-A0002-001 compatibility.
def _extract_rainfall_mm(location: dict[str, Any]) -> float | None:
    weather_element = location.get("weatherElement")
    if isinstance(weather_element, dict):
        direct_candidates = [
            weather_element.get("now", {}).get("precipitation"),
            weather_element.get("Now", {}).get("Precipitation"),
            weather_element.get("hourlyPrecipitation"),
        ]
        for candidate in direct_candidates:
            value = _safe_float(candidate)
            if value is not None:
                return value

        rainfall_element = weather_element.get("rainfallElement") or weather_element.get("RainfallElement")
        if isinstance(rainfall_element, dict):
            for key in ("now", "past1hr", "past3hr", "past24hr", "Past1hr", "Past3hr", "Past24hr"):
                value = _safe_float(rainfall_element.get(key))
                if value is not None:
                    return value

    if isinstance(weather_element, list):
        for element in weather_element:
            element_name = str(element.get("elementName", "")).strip().lower()
            if element_name in {"rain", "rainfall", "hourlyprecipitation", "precipitation", "now"}:
                time_items = element.get("time", [])
                if isinstance(time_items, list) and time_items:
                    value = _safe_float(_extract_time_value(time_items[0]))
                    if value is not None:
                        return value

                raw_value = element.get("elementValue")
                if isinstance(raw_value, list) and raw_value:
                    value = _safe_float(raw_value[0].get("value"))
                    if value is not None:
                        return value

    for field in ("rain", "rainfall", "Rainfall", "precipitation"):
        value = _safe_float(location.get(field))
        if value is not None:
            return value

    return None


# 解析 O-A0002-001 測站列表，回傳標準化站點資料。
# Parse O-A0002-001 locations and return normalized station entries.
def _parse_rainfall_locations(payload: dict[str, Any]) -> list[dict[str, Any]]:
    records = payload.get("records", {})
    locations_raw = records.get("location") or records.get("Location") or []
    locations = locations_raw if isinstance(locations_raw, list) else []

    stations: list[dict[str, Any]] = []
    for location in locations:
        station_name = location.get("locationName") or location.get("stationName") or location.get("StationName") or "未知測站"

        lat = _safe_float(location.get("lat") or location.get("latitude"))
        lon = _safe_float(location.get("lon") or location.get("longitude"))

        if lat is None or lon is None:
            geo_info = location.get("geoInfo", {}) or location.get("GeoInfo", {})
            coordinates = geo_info.get("coordinates", []) or geo_info.get("Coordinates", [])
            if isinstance(coordinates, list) and coordinates:
                first = coordinates[0]
                if isinstance(first, dict):
                    lat = _safe_float(first.get("stationLatitude") or first.get("StationLatitude") or first.get("latitude"))
                    lon = _safe_float(first.get("stationLongitude") or first.get("StationLongitude") or first.get("longitude"))

        time_info = location.get("time", {}) if isinstance(location.get("time"), dict) else {}
        obs_time = (
            time_info.get("obsTime")
            or time_info.get("dataTime")
            or location.get("obsTime")
            or location.get("ObsTime", {}).get("DateTime")
            or ""
        )

        rainfall_mm = _extract_rainfall_mm(location)
        stations.append(
            {
                "station": station_name,
                "lat": lat,
                "lon": lon,
                "obs_time": obs_time,
                "rain_mm": rainfall_mm,
            }
        )

    return stations


# 即時模式以站名保留最新一筆，避免前端標記重複站點。
# Realtime mode keeps the latest record per station to avoid duplicated markers.
def _latest_rainfall_per_station(stations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    latest_map: dict[str, dict[str, Any]] = {}
    for item in stations:
        station_name = str(item.get("station", "未知測站"))
        current = latest_map.get(station_name)
        if current is None:
            latest_map[station_name] = item
            continue

        new_time = str(item.get("obs_time", ""))
        old_time = str(current.get("obs_time", ""))
        if new_time > old_time:
            latest_map[station_name] = item

    return sorted(latest_map.values(), key=lambda x: str(x.get("station", "")))


# 區間查詢依站名累加雨量，並以 ObsTime 去重避免重複累計。
# Range queries sum rainfall by station and de-duplicate by ObsTime.
def _aggregate_rainfall_by_station(stations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    station_map: dict[str, dict[str, Any]] = {}

    for item in stations:
        station_name = str(item.get("station", "未知測站"))
        if station_name not in station_map:
            station_map[station_name] = {
                "station": station_name,
                "lat": item.get("lat"),
                "lon": item.get("lon"),
                "rain_mm": 0.0,
                "obs_time": item.get("obs_time", ""),
                "seen_obs": set(),
            }

        agg = station_map[station_name]
        obs_time = str(item.get("obs_time", ""))
        if obs_time and obs_time in agg["seen_obs"]:
            continue
        if obs_time:
            agg["seen_obs"].add(obs_time)

        rain_value = _safe_float(item.get("rain_mm"))
        if rain_value is not None:
            agg["rain_mm"] += rain_value

        if item.get("lat") is not None and item.get("lon") is not None:
            agg["lat"] = item.get("lat")
            agg["lon"] = item.get("lon")

        if obs_time > str(agg.get("obs_time", "")):
            agg["obs_time"] = obs_time

    items: list[dict[str, Any]] = []
    for station_name, agg in sorted(station_map.items(), key=lambda x: x[0]):
        items.append(
            {
                "station": station_name,
                "lat": agg.get("lat"),
                "lon": agg.get("lon"),
                "obs_time": agg.get("obs_time", ""),
                "rain_mm": round(float(agg.get("rain_mm", 0.0)), 2),
            }
        )

    return items


# 統一向 CWA 發送 GET 請求，集中處理金鑰、timeout 與錯誤。
# Send GET requests to CWA through one gateway for key/timeout/error handling.
def _request_cwa(dataset_id: str, extra_params: dict[str, Any] | None = None) -> dict[str, Any]:
    api_key = os.getenv("CWA_API_KEY")
    if not api_key:
        raise ValueError("缺少 CWA_API_KEY，請先設定 .env 或系統環境變數。")

    params: dict[str, Any] = {
        "Authorization": api_key,
        "format": "JSON",
    }
    if extra_params:
        params.update(extra_params)

    url = f"{CWA_BASE_URL}/{dataset_id}"
    ssl_verify = _resolve_ssl_verify()
    response = requests.get(url, params=params, timeout=20, verify=ssl_verify)
    response.raise_for_status()
    return response.json()


# 解析即時觀測資料，盡量兼容不同欄位命名。
# Parse realtime observations with compatibility for field naming differences.
def _parse_realtime(payload: dict[str, Any], source: str) -> list[dict[str, Any]]:
    records = payload.get("records", {})
    locations = records.get("Station") or records.get("station") or []
    county_map: dict[str, dict[str, Any]] = {}

    for station in locations:
        city = (
            station.get("GeoInfo", {}).get("CountyName")
            or station.get("GeoInfo", {}).get("TownName")
            or station.get("StationName", "未知")
        )

        coordinates = station.get("GeoInfo", {}).get("Coordinates", [])
        first_coord = coordinates[0] if isinstance(coordinates, list) and coordinates else {}
        lat = _safe_float(first_coord.get("StationLatitude") or first_coord.get("latitude"))
        lon = _safe_float(first_coord.get("StationLongitude") or first_coord.get("longitude"))

        weather_elements = station.get("WeatherElement", {})
        temperature = _safe_float(weather_elements.get("AirTemperature"))
        rainfall = _safe_float(weather_elements.get("Now", {}).get("Precipitation"))
        data_time = (
            station.get("ObsTime", {}).get("DateTime")
            or station.get("ObsTime", {}).get("dateTime")
            or ""
        )

        if city not in county_map:
            county_map[city] = {
                "temp_sum": 0.0,
                "temp_count": 0,
                "rain_sum": 0.0,
                "rain_count": 0,
                "lat_sum": 0.0,
                "lon_sum": 0.0,
                "coord_count": 0,
                "data_time": data_time,
            }

        item = county_map[city]

        if temperature is not None:
            item["temp_sum"] += temperature
            item["temp_count"] += 1

        if rainfall is not None:
            item["rain_sum"] += rainfall
            item["rain_count"] += 1

        if lat is not None and lon is not None:
            item["lat_sum"] += lat
            item["lon_sum"] += lon
            item["coord_count"] += 1

        # 縣市時間取最新值，避免回傳過舊站點時間。
        # Keep the latest timestamp per county to avoid stale station time.
        if data_time and data_time > item["data_time"]:
            item["data_time"] = data_time

    items: list[dict[str, Any]] = []
    for city, agg in sorted(county_map.items(), key=lambda x: x[0]):
        avg_temp = (
            round(agg["temp_sum"] / agg["temp_count"], 2)
            if agg["temp_count"]
            else None
        )
        avg_rain = (
            round(agg["rain_sum"] / agg["rain_count"], 2)
            if agg["rain_count"]
            else None
        )
        avg_lat = (
            round(agg["lat_sum"] / agg["coord_count"], 6)
            if agg["coord_count"]
            else None
        )
        avg_lon = (
            round(agg["lon_sum"] / agg["coord_count"], 6)
            if agg["coord_count"]
            else None
        )

        items.append(
            _build_weather_item(
                city=city,
                lat=avg_lat,
                lon=avg_lon,
                data_time=agg["data_time"],
                temperature_c=avg_temp,
                rain_probability=avg_rain,
                source=source,
            )
        )

    return items


# 解析即時測站氣溫資料，提供地圖使用的站點層級輸出。
# Parse realtime station temperatures and output station-level items for map rendering.
def _parse_realtime_temperature_stations(payload: dict[str, Any]) -> list[dict[str, Any]]:
    records = payload.get("records", {})
    stations = records.get("Station") or records.get("station") or []

    items: list[dict[str, Any]] = []
    for station in stations:
        station_name = station.get("StationName", "未知測站")
        county_name = (
            station.get("GeoInfo", {}).get("CountyName")
            or station.get("GeoInfo", {}).get("TownName")
            or "未知區域"
        )

        coordinates = station.get("GeoInfo", {}).get("Coordinates", [])
        first_coord = coordinates[0] if isinstance(coordinates, list) and coordinates else {}
        lat = _safe_float(first_coord.get("StationLatitude") or first_coord.get("latitude"))
        lon = _safe_float(first_coord.get("StationLongitude") or first_coord.get("longitude"))

        weather_elements = station.get("WeatherElement", {})
        temperature_c = _safe_float(weather_elements.get("AirTemperature"))

        # O-A0001-001 無直接降雨機率，先以當下雨量做近似展示欄位。
        # O-A0001-001 has no direct rain probability; use current precipitation as an approximate display field.
        rain_probability = _safe_float(weather_elements.get("Now", {}).get("Precipitation"))

        obs_time = (
            station.get("ObsTime", {}).get("DateTime")
            or station.get("ObsTime", {}).get("dateTime")
            or ""
        )

        items.append(
            {
                "station": station_name,
                "city": county_name,
                "lat": lat,
                "lon": lon,
                "data_time": obs_time,
                "temperature_c": temperature_c,
                "rain_probability": rain_probability,
            }
        )

    return sorted(items, key=lambda x: (str(x.get("city", "")), str(x.get("station", ""))))


# 解析縣市預報資料（3日/7日），優先抓溫度與降雨機率。
# Parse city/regional forecast data (3-day/7-day), prioritizing temperature and PoP.
def _parse_forecast(payload: dict[str, Any], source: str) -> list[dict[str, Any]]:
    records = payload.get("records", {})
    locations_block = records.get("location") or records.get("locations") or []

    # 有些資料集是 records.location[]，有些是 records.locations[0].location[]。
    # Some datasets use records.location[], others use records.locations[0].location[].
    if isinstance(locations_block, list) and locations_block and "location" in locations_block[0]:
        locations = locations_block[0].get("location", [])
    else:
        locations = locations_block if isinstance(locations_block, list) else []

    items: list[dict[str, Any]] = []

    for location in locations:
        city = location.get("locationName", "未知")
        lat = _safe_float(location.get("lat") or location.get("latitude"))
        lon = _safe_float(location.get("lon") or location.get("longitude"))
        weather_elements = location.get("weatherElement", [])

        # 預報優先抓溫度與降雨機率，兼容多種 CWA element 名稱。
        # Prioritize temperature and rain probability from multiple CWA element names.
        temp_raw = _find_forecast_value_by_name(weather_elements, {"T", "AT", "TEMP", "平均溫度", "體感溫度"})
        pop_raw = _find_forecast_value_by_name(weather_elements, {"PoP", "PoP6h", "PoP12h", "RainProbability", "降雨機率"})
        temp = _safe_float(temp_raw)
        pop = _safe_float(pop_raw)

        # 取第一筆時間區間作為示範輸出時間。
        # Use the first time slot as the representative output time.
        data_time = ""
        for element in weather_elements:
            times = element.get("time", [])
            if times:
                data_time = (
                    times[0].get("startTime")
                    or times[0].get("dataTime")
                    or times[0].get("endTime")
                    or ""
                )
                if data_time:
                    break

        items.append(
            _build_weather_item(
                city=city,
                lat=lat,
                lon=lon,
                data_time=data_time,
                temperature_c=temp,
                rain_probability=pop,
                source=source,
            )
        )

    return items


# 統一 API 回應格式，避免前端對不同路由寫多套解析。
# Keep API responses in one consistent shape to simplify frontend parsing.
def _api_success(range_key: str, items: list[dict[str, Any]]) -> tuple[Any, int]:
    return (
        jsonify(
            {
                "ok": True,
                "range": range_key,
                "count": len(items),
                "items": items,
            }
        ),
        200,
    )


# 統一錯誤格式，讓前端可讀取 message 與狀態碼。
# Standardized error payload for frontend-readable message and status code.
def _api_error(message: str, status_code: int) -> tuple[Any, int]:
    return jsonify({"ok": False, "message": message}), status_code


# 外部請求錯誤統一使用安全訊息，避免回傳 URL 或金鑰等敏感資訊。
# Use a safe generic message for upstream request failures to avoid leaking URL or API key.
def _upstream_error_message() -> str:
    return "CWA 請求失敗，請確認網路連線、系統憑證或稍後再試。"


# 首頁提供 Batch 1 最小前端殼層。
# Home route serves the Batch 1 minimal frontend shell.
@app.route("/")
def index() -> str:
    return render_template("index.html")


# 即時資料 API。
# Realtime data API.
@app.route("/api/weather/realtime")
def weather_realtime() -> tuple[Any, int]:
    try:
        dataset_id = DATASET_MAP["realtime"]
        payload = _request_cwa(dataset_id)
        items = _parse_realtime(payload, source=dataset_id)
        return _api_success("realtime", items)
    except ValueError as exc:
        return _api_error(str(exc), 400)
    except requests.RequestException:
        return _api_error(_upstream_error_message(), 502)
    except Exception as exc:  # pragma: no cover
        return _api_error(f"伺服器錯誤: {exc}", 500)


# 3日預報 API（以固定資料集映射為主）。
# 3-day forecast API based on fixed dataset mapping.
@app.route("/api/weather/3day")
def weather_3day() -> tuple[Any, int]:
    try:
        dataset_id = DATASET_MAP["3day"]
        payload = _request_cwa(dataset_id)
        items = _parse_forecast(payload, source=dataset_id)
        return _api_success("3day", items)
    except ValueError as exc:
        return _api_error(str(exc), 400)
    except requests.RequestException:
        return _api_error(_upstream_error_message(), 502)
    except Exception as exc:  # pragma: no cover
        return _api_error(f"伺服器錯誤: {exc}", 500)


# 7日預報 API（先完成骨架，後續可擴充資料集轉接器）。
# 7-day forecast API scaffold; dataset adapter can be expanded later.
@app.route("/api/weather/7day")
def weather_7day() -> tuple[Any, int]:
    try:
        dataset_id = DATASET_MAP["7day"]
        payload = _request_cwa(dataset_id)
        items = _parse_forecast(payload, source=dataset_id)
        return _api_success("7day", items)
    except ValueError as exc:
        return _api_error(str(exc), 400)
    except requests.RequestException:
        return _api_error(_upstream_error_message(), 502)
    except Exception as exc:  # pragma: no cover
        return _api_error(f"伺服器錯誤: {exc}", 500)


# 即時降雨 API，對接 O-A0002-001。
# Realtime rainfall API backed by O-A0002-001.
@app.route("/api/rainfall/realtime")
def rainfall_realtime() -> tuple[Any, int]:
    try:
        dataset_id = DATASET_MAP["rainfall"]
        payload = _request_cwa(dataset_id)
        stations = _parse_rainfall_locations(payload)
        items = _latest_rainfall_per_station(stations)
        return (
            jsonify(
                {
                    "ok": True,
                    "mode": "realtime",
                    "dataset": dataset_id,
                    "count": len(items),
                    "items": items,
                }
            ),
            200,
        )
    except ValueError as exc:
        return _api_error(str(exc), 400)
    except requests.RequestException:
        return _api_error(_upstream_error_message(), 502)
    except Exception as exc:  # pragma: no cover
        return _api_error(f"伺服器錯誤: {exc}", 500)


# 區間降雨 API，提供日期查詢骨架與去重聚合邏輯。
# Range rainfall API with date-query scaffold and deduplicated aggregation logic.
@app.route("/api/rainfall/range")
def rainfall_range() -> tuple[Any, int]:
    try:
        time_from_raw = request.args.get("timeFrom", "")
        time_to_raw = request.args.get("timeTo", "")
        if not time_from_raw or not time_to_raw:
            return _api_error("請提供 timeFrom 與 timeTo 查詢參數。", 400)

        time_from = _normalize_cwa_time(time_from_raw)
        time_to = _normalize_cwa_time(time_to_raw)

        dataset_id = DATASET_MAP["rainfall"]
        payload = _request_cwa(dataset_id, {"timeFrom": time_from, "timeTo": time_to})
        stations = _parse_rainfall_locations(payload)
        items = _aggregate_rainfall_by_station(stations)

        return (
            jsonify(
                {
                    "ok": True,
                    "mode": "range",
                    "dataset": dataset_id,
                    "timeFrom": time_from,
                    "timeTo": time_to,
                    "count": len(items),
                    "items": items,
                }
            ),
            200,
        )
    except ValueError as exc:
        return _api_error(str(exc), 400)
    except requests.RequestException:
        return _api_error(_upstream_error_message(), 502)
    except Exception as exc:  # pragma: no cover
        return _api_error(f"伺服器錯誤: {exc}", 500)


# 即時氣溫地圖 API，供前端渲染氣溫熱力圖與測站點。
# Realtime temperature map API for frontend heatmap and station markers.
@app.route("/api/map/realtime")
def map_realtime() -> tuple[Any, int]:
    try:
        dataset_id = DATASET_MAP["realtime"]
        payload = _request_cwa(dataset_id)
        items = _parse_realtime_temperature_stations(payload)
        return (
            jsonify(
                {
                    "ok": True,
                    "mode": "realtime-temperature",
                    "dataset": dataset_id,
                    "count": len(items),
                    "items": items,
                }
            ),
            200,
        )
    except ValueError as exc:
        return _api_error(str(exc), 400)
    except requests.RequestException:
        return _api_error(_upstream_error_message(), 502)
    except Exception as exc:  # pragma: no cover
        return _api_error(f"伺服器錯誤: {exc}", 500)


if __name__ == "__main__":
    # 開發模式啟動入口，正式環境可改由 WSGI 伺服器啟動。
    # Development entry point; production should use a WSGI server.
    app.run(debug=True)
