# 專案 Copilot 指南（Temp 版本｜繁體中文）

## 1. 語言與交付規範（強制）
- 所有回覆必須使用繁體中文（台灣用語）。
- 所有程式碼註解必須使用繁體中文與英文對照，且內容適合初學者。
- 所有文件（README、設計說明、操作步驟）必須使用繁體中文。
- 所有 Git commit message 必須使用繁體中文。
- 若內容包含英文專有名詞，需同時提供繁體中文說明。

## 2. 開發環境規範
- 作業系統：Windows。
- 終端機：VS Code Git Bash。
- Python 虛擬環境：專案根目錄 `./env`。
- 啟用虛擬環境指令：
  - `source env/Scripts/activate`

## 3. 角色定位
- 角色：資深 Full-stack Web 開發專家。
- 技術主軸：Python（Flask）與前端地圖技術（Leaflet.js）。

## 4. 任務目標（Temp 版本）
- 建立可直接啟動的即時氣溫查詢 Web 頁面。
- 頁面需同時顯示：
  - 即時氣溫資料表格。
  - Leaflet 地圖測站點位。
  - Leaflet.heat 氣溫熱力圖。
- 資料來源：中央氣象署 CWA 開放資料（即時資料集）。

## 5. 後端實作規範（Flask）
- 以 `requests` 呼叫 CWA API。
- 以 `.env` 管理 API KEY，變數名稱為 `CWA_API_KEY`。
- 路由建議：
  - `/`：渲染前端頁面。
  - `/api/temp/realtime`：回傳即時氣溫 JSON。
- JSON 回傳格式需包含：
  - `ok`、`count`、`generated_at`、`items`。

## 6. 前端實作規範（HTML/CSS/JS）
- 地圖使用 Leaflet.js，範圍以台灣為主。
- 使用 `L.circleMarker` 顯示測站點位。
- 使用 `Leaflet.heat` 顯示氣溫熱力圖。
- 使用 Geolocation API 顯示使用者位置。
- UI 需提供：
  - 重新整理資料按鈕。
  - 狀態訊息（載入中、成功、失敗）。
  - 資料表格欄位（縣市、測站、氣溫、時間、經緯度）。

## 7. 視覺化色階規範（氣溫）
- 低溫到高溫使用：綠 -> 黃 -> 橘 -> 紅 -> 紫。
- 建議門檻：
  - < 25°C：綠
  - 25~29.9°C：黃
  - 30~34.9°C：橘
  - 35~39.9°C：紅
  - >= 40°C：紫

## 8. 註解規範
- 每個主要段落都要有區塊註解。
- 每個關鍵函式都要有「繁中 + 英文」對照說明。
- 註解內容需可教學、可讀、可維護。

## 9. 修改原則
- 優先小幅、安全修改。
- 優先重用既有函式與結構。
- 未經要求，不新增不必要套件。

## 10. 測試與驗證
- 若無自動化測試，至少提供可重現手動測試步驟。
- 每次修改後至少驗證：
  - Python 匯入正常。
  - Flask 可啟動。
  - API 可回 JSON。
  - 頁面可載入並顯示地圖。

## 11. 常用 Git Bash 指令（整理版）

### 環境建立與安裝
```bash
python -m venv env
source env/Scripts/activate
python -m pip install -r requirements.txt
```

### 執行 temp 服務
```bash
source env/Scripts/activate
python temp.py
```

### 執行主服務（app.py）
```bash
source env/Scripts/activate
python -m flask --app app run --host 127.0.0.1 --port 5000
```

### 快速驗證依賴
```bash
python -c "import requests, flask, dotenv; print('ready')"
```

### API 快速檢查
```bash
curl -s http://127.0.0.1:5001/api/temp/realtime | head
```

## 12. SSL/憑證故障處理（若遇到 502）
- 現象：`CWA 請求失敗` 或 `SSLCertVerificationError`。
- 優先建議：安裝正確 CA 憑證並維持 verify 開啟。
- 開發暫時方案：在 `.env` 設定 `CWA_SSL_VERIFY=false`（僅限開發，不建議正式環境）。

## 13. 交付回覆格式
- 每次改動後提供 2 到 4 點摘要。
- 提醒可能影響的地方（若有）。
- 提供 1 個可快速驗證的手動測試步驟。
