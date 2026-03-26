from __future__ import annotations

import os
from datetime import datetime
from typing import Any

import requests
from dotenv import load_dotenv
from flask import Flask, jsonify, render_template_string

# 載入 .env，讓 API 金鑰可安全地透過環境變數管理。
# Load .env so the API key can be managed safely via environment variables.
load_dotenv()

app = Flask(__name__)

# ==============================
# 基礎常數設定 / Base Constants
# ==============================

# CWA 開放資料統一 REST 入口。
# Unified REST entry for CWA Open Data.
CWA_BASE_URL = "https://opendata.cwa.gov.tw/api/v1/rest/datastore"

# 使用自動氣象站資料集查詢即時氣溫。
# Use automatic weather station dataset for realtime temperature.
DATASET_ID = "O-A0001-001"


# =========================================
# 工具函式：資料轉換與 API 呼叫 / Helpers
# =========================================


# 將可能是空值或字串的欄位安全轉成浮點數，避免型別錯誤。
# Safely convert empty/string values to float to avoid type errors.
def _safe_float(value: Any) -> float | None:
    try:
        if value in (None, "", "-99", "-99.0"):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


# 統一封裝對 CWA 的 GET 請求，集中處理金鑰與錯誤。
# Wrap CWA GET requests in one function for key handling and errors.
def _request_cwa(dataset_id: str) -> dict[str, Any]:
    api_key = os.getenv("CWA_API_KEY")
    if not api_key:
        raise ValueError("缺少 CWA_API_KEY，請先設定 .env 或系統環境變數。")

    params = {
        "Authorization": api_key,
        "format": "JSON",
    }
    url = f"{CWA_BASE_URL}/{dataset_id}"
    response = requests.get(url, params=params, timeout=20)
    response.raise_for_status()
    return response.json()


  # =========================================
  # 資料解析：CWA 回傳轉成前端可用格式 / Parsing
  # =========================================


# 解析即時測站資料，提取站名、縣市、溫度、時間與座標供前端顯示。
# Parse realtime station data and extract station/county/temperature/time/coords.
def _parse_realtime_temperature(payload: dict[str, Any]) -> list[dict[str, Any]]:
    records = payload.get("records", {})
    stations = records.get("Station") or records.get("station") or []

    items: list[dict[str, Any]] = []
    for station in stations:
        station_name = station.get("StationName", "未知測站")
        county_name = station.get("GeoInfo", {}).get("CountyName") or "未知縣市"

        obs_time = (
            station.get("ObsTime", {}).get("DateTime")
            or station.get("ObsTime", {}).get("dateTime")
            or ""
        )

        temp_raw = station.get("WeatherElement", {}).get("AirTemperature")
        temperature_c = _safe_float(temp_raw)

        coords = station.get("GeoInfo", {}).get("Coordinates", [])
        first = coords[0] if isinstance(coords, list) and coords else {}
        lat = _safe_float(first.get("StationLatitude") or first.get("latitude"))
        lon = _safe_float(first.get("StationLongitude") or first.get("longitude"))

        items.append(
            {
                "station": station_name,
                "county": county_name,
                "temperature_c": temperature_c,
                "obs_time": obs_time,
                "lat": lat,
                "lon": lon,
            }
        )

    # 依縣市再依站名排序，讓畫面閱讀更穩定。
    # Sort by county then station for stable and readable display.
    return sorted(items, key=lambda x: (str(x["county"]), str(x["station"])))


# 回傳一致格式的錯誤 JSON，方便前端顯示訊息。
# Return a consistent JSON error format for frontend messaging.
def _api_error(message: str, status_code: int) -> tuple[Any, int]:
    return jsonify({"ok": False, "message": message}), status_code


# =============================
# API 路由層 / API Routes
# =============================


# 提供即時氣溫 API 給網頁以非同步方式載入。
# Provide realtime temperature API for async frontend loading.
@app.route("/api/temp/realtime")
def temp_realtime() -> tuple[Any, int]:
    try:
        payload = _request_cwa(DATASET_ID)
        items = _parse_realtime_temperature(payload)
        return (
            jsonify(
                {
                    "ok": True,
                    "dataset": DATASET_ID,
                    "count": len(items),
                    "generated_at": datetime.now().isoformat(timespec="seconds"),
                    "items": items,
                }
            ),
            200,
        )
    except ValueError as exc:
        return _api_error(str(exc), 400)
    except requests.RequestException:
        return _api_error("CWA 請求失敗，請確認網路連線或稍後再試。", 502)
    except Exception as exc:  # pragma: no cover
        return _api_error(f"伺服器錯誤: {exc}", 500)


# 提供簡易網頁：可手動刷新並查看測站即時氣溫。
# Provide a simple webpage to refresh and inspect realtime station temperatures.
@app.route("/")
def index() -> str:
    return render_template_string(
        """
<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <!--
    前端資源區塊：載入字型與地圖樣式。
    Frontend assets section: load typography and map styles.
  -->
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>即時氣溫查詢</title>
  <link
    rel="stylesheet"
    href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"
    integrity="sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY="
    crossorigin=""
  />
  <style>
    :root {
      --bg1: #ecf7ff;
      --bg2: #f5fff2;
      --panel: #ffffffee;
      --line: #d7e6dc;
      --text: #1f2d2b;
      --accent: #1f7a57;
      --accent-hover: #176044;
    }

    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: "Noto Sans TC", "Microsoft JhengHei", sans-serif;
      color: var(--text);
      background: linear-gradient(160deg, var(--bg1) 0%, var(--bg2) 100%);
    }

    .shell {
      max-width: 1300px;
      margin: 20px auto;
      padding: 16px;
    }

    .card {
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 14px;
      padding: 16px;
      box-shadow: 0 10px 24px rgba(20, 40, 35, 0.08);
    }

    h1 {
      margin: 0 0 8px;
      font-size: 1.5rem;
    }

    .toolbar {
      display: flex;
      gap: 10px;
      align-items: center;
      flex-wrap: wrap;
      margin: 12px 0;
    }

    button {
      border: none;
      border-radius: 10px;
      background: var(--accent);
      color: #fff;
      padding: 10px 14px;
      font-size: 0.95rem;
      cursor: pointer;
    }

    button:hover { background: var(--accent-hover); }

    .meta {
      font-size: 0.92rem;
      color: #315248;
      margin: 0;
    }

    .layout {
      display: grid;
      grid-template-columns: minmax(360px, 420px) 1fr;
      gap: 12px;
      margin-top: 12px;
    }

    .map-wrap {
      border: 1px solid var(--line);
      border-radius: 10px;
      overflow: hidden;
      min-height: 600px;
      background: #fff;
    }

    #map {
      width: 100%;
      height: 100%;
      min-height: 600px;
    }

    .table-wrap {
      overflow: auto;
      max-height: 600px;
      border: 1px solid var(--line);
      border-radius: 10px;
      background: #fff;
    }

    table {
      width: 100%;
      border-collapse: collapse;
      min-width: 760px;
    }

    thead th {
      position: sticky;
      top: 0;
      background: #eff9f1;
      text-align: left;
      font-size: 0.92rem;
      border-bottom: 1px solid var(--line);
      padding: 10px;
    }

    tbody td {
      border-bottom: 1px solid #edf2ef;
      padding: 9px 10px;
      font-size: 0.92rem;
    }

    .num {
      text-align: right;
      font-variant-numeric: tabular-nums;
    }

    @media (max-width: 980px) {
      .layout {
        grid-template-columns: 1fr;
      }

      .map-wrap,
      #map,
      .table-wrap {
        min-height: 56vh;
        max-height: none;
      }
    }
  </style>
</head>
<body>
  <!--
    主要內容區塊：工具列、資料表格、地圖容器。
    Main content section: toolbar, data table, and map container.
  -->
  <main class="shell">
    <section class="card">
      <h1>即時氣溫查詢網頁（地圖版）</h1>
      <p class="meta">資料來源：CWA O-A0001-001</p>

      <div class="toolbar">
        <button id="refreshBtn" type="button">重新整理資料</button>
        <p id="status" class="meta">準備載入資料...</p>
      </div>

      <div class="layout">
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>縣市</th>
                <th>測站</th>
                <th class="num">氣溫 (°C)</th>
                <th>觀測時間</th>
                <th class="num">緯度</th>
                <th class="num">經度</th>
              </tr>
            </thead>
            <tbody id="tableBody"></tbody>
          </table>
        </div>

        <div class="map-wrap">
          <div id="map" role="img" aria-label="台灣即時氣溫地圖"></div>
        </div>
      </div>
    </section>
  </main>

  <script
    src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"
    integrity="sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo="
    crossorigin=""
  ></script>
  <script src="https://unpkg.com/leaflet.heat/dist/leaflet-heat.js"></script>
  <script>
    // ==============================
    // DOM 與地圖初始化 / Init
    // ==============================

    const tableBody = document.getElementById("tableBody");
    const statusEl = document.getElementById("status");
    const refreshBtn = document.getElementById("refreshBtn");

    // 初始化地圖與底圖，預設聚焦台灣。
    // Initialize map and base layer with Taiwan as default focus.
    const map = L.map("map", {
      center: [23.8, 120.95],
      zoom: 7,
      minZoom: 6,
    });

    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: "&copy; OpenStreetMap contributors",
    }).addTo(map);

    const markerLayer = L.layerGroup().addTo(map);
    let heatLayer = L.heatLayer([], {
      radius: 22,
      blur: 16,
      maxZoom: 9,
      gradient: {
        0.2: "#34a853",
        0.4: "#fbbc04",
        0.6: "#fb8c00",
        0.8: "#d93025",
        1.0: "#9c27b0",
      },
    }).addTo(map);

    let userMarker = null;

    // ==============================
    // 顯示格式工具 / Format Helpers
    // ==============================

    function formatNum(value, digits = 2) {
      return Number.isFinite(value) ? value.toFixed(digits) : "--";
    }

    // 依氣溫回傳顏色，從低溫到高溫對應綠黃橘紅紫。
    // Map temperature to color using green-yellow-orange-red-purple scale.
    function getTempColor(tempC) {
      if (tempC >= 40) return "#9c27b0";
      if (tempC >= 35) return "#d93025";
      if (tempC >= 30) return "#fb8c00";
      if (tempC >= 25) return "#fbbc04";
      return "#34a853";
    }

    function getMarkerRadius(tempC) {
      if (tempC >= 40) return 13;
      if (tempC >= 35) return 11;
      if (tempC >= 30) return 9;
      if (tempC >= 25) return 7;
      return 6;
    }

    // ==============================
    // 表格渲染 / Table Rendering
    // ==============================

    function renderRows(items) {
      tableBody.innerHTML = "";
      for (const item of items) {
        const tr = document.createElement("tr");
        tr.innerHTML = `
          <td>${item.county || "--"}</td>
          <td>${item.station || "--"}</td>
          <td class="num">${formatNum(Number(item.temperature_c), 1)}</td>
          <td>${item.obs_time || "--"}</td>
          <td class="num">${formatNum(Number(item.lat), 4)}</td>
          <td class="num">${formatNum(Number(item.lon), 4)}</td>
        `;
        tableBody.appendChild(tr);
      }
    }

    // ==============================
    // 地圖渲染 / Map Rendering
    // ==============================

    // 同步渲染地圖點位與熱力圖。
    // Render station markers and heat layer in sync.
    function renderMap(items) {
      markerLayer.clearLayers();
      map.removeLayer(heatLayer);

      const heatPoints = [];
      for (const item of items) {
        const lat = Number(item.lat);
        const lon = Number(item.lon);
        const temp = Number(item.temperature_c);
        if (!Number.isFinite(lat) || !Number.isFinite(lon) || !Number.isFinite(temp)) {
          continue;
        }

        const color = getTempColor(temp);
        L.circleMarker([lat, lon], {
          radius: getMarkerRadius(temp),
          color,
          fillColor: color,
          fillOpacity: 0.78,
          weight: 1,
        })
          .bindPopup(
            `<strong>${item.station || "未知測站"}</strong><br/>` +
            `縣市: ${item.county || "--"}<br/>` +
            `氣溫: ${temp.toFixed(1)} °C<br/>` +
            `觀測時間: ${item.obs_time || "--"}`
          )
          .addTo(markerLayer);

        // 20~42°C 映射到 0.1~1.0 強度，保持熱力圖可辨識。
        // Map 20~42°C to 0.1~1.0 intensity for visible heatmap effect.
        const intensity = Math.min(Math.max((temp - 20) / 22, 0.1), 1);
        heatPoints.push([lat, lon, intensity]);
      }

      heatLayer = L.heatLayer(heatPoints, {
        radius: 22,
        blur: 16,
        maxZoom: 9,
        gradient: {
          0.2: "#34a853",
          0.4: "#fbbc04",
          0.6: "#fb8c00",
          0.8: "#d93025",
          1.0: "#9c27b0",
        },
      }).addTo(map);
    }

    // ==============================
    // 使用者定位 / Geolocation
    // ==============================

    // 標記使用者位置，不影響主要查詢流程。
    // Mark user location without blocking the main query flow.
    function locateUser() {
      if (!navigator.geolocation) {
        return;
      }
      navigator.geolocation.getCurrentPosition(
        (position) => {
          const lat = position.coords.latitude;
          const lon = position.coords.longitude;
          if (userMarker) {
            map.removeLayer(userMarker);
          }
          userMarker = L.marker([lat, lon]).addTo(map).bindPopup("你的位置 / Your Location");
        },
        () => {
          // 使用者拒絕定位時，維持地圖功能正常。
          // Keep map functionality working when geolocation is denied.
        },
        { enableHighAccuracy: true, timeout: 8000 }
      );
    }

    // ==============================
    // API 呼叫流程 / Data Loading
    // ==============================

    async function loadRealtimeTemp() {
      statusEl.textContent = "載入中...";
      try {
        const response = await fetch("/api/temp/realtime");
        const payload = await response.json();
        if (!response.ok || !payload.ok) {
          throw new Error(payload.message || "資料載入失敗");
        }

        const items = payload.items || [];
        renderRows(items);
        renderMap(items);
        statusEl.textContent = `更新完成：${payload.generated_at}｜筆數：${payload.count}`;
      } catch (error) {
        statusEl.textContent = `錯誤：${error.message}`;
      }
    }

    refreshBtn.addEventListener("click", loadRealtimeTemp);
    locateUser();
    loadRealtimeTemp();
  </script>
</body>
</html>
        """
    )


if __name__ == "__main__":
    # 可直接單檔啟動，避免與既有 app.py 衝突，預設使用 5001。
    # Run as a standalone file and avoid app.py conflict by using port 5001.
    app.run(host="127.0.0.1", port=5001, debug=True)
