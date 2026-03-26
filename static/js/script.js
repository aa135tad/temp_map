// 初始化地圖與圖層，維持全域參考以便每次查詢重繪。
// Initialize map and layers with global references for redraw on each query.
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
	radius: 24,
	blur: 18,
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

const statusText = document.getElementById("statusText");
const summaryText = document.getElementById("summaryText");
const btnRealtime = document.getElementById("btnRealtime");
const btnRange = document.getElementById("btnRange");
const timeFromInput = document.getElementById("timeFrom");
const timeToInput = document.getElementById("timeTo");

// 依氣溫回傳視覺顏色，符合綠黃橘紅紫需求。
// Return visual color by temperature with green-yellow-orange-red-purple scheme.
function getTemperatureColor(tempC) {
	if (tempC >= 40) return "#9c27b0";
	if (tempC >= 35) return "#d93025";
	if (tempC >= 30) return "#fb8c00";
	if (tempC >= 25) return "#fbbc04";
	return "#34a853";
}

// 以簡單比例讓高溫站點在地圖上更容易被辨識。
// Scale marker radius so hotter stations are easier to spot.
function getMarkerRadius(tempC) {
	if (tempC >= 40) return 13;
	if (tempC >= 35) return 11;
	if (tempC >= 30) return 9;
	if (tempC >= 25) return 7;
	return 6;
}

function toQueryTime(value) {
	if (!value) return "";
	return `${value}:00+08:00`;
}

function setStatus(message) {
	statusText.textContent = message;
}

async function fetchRainfall(url) {
	const response = await fetch(url);
	const payload = await response.json();
	if (!response.ok || !payload.ok) {
		throw new Error(payload.message || "資料載入失敗");
	}
	return payload;
}

// 將 API 站點資料畫成 circleMarker 與氣溫熱力圖。
// Render API station data as circle markers and temperature heatmap.
function renderTemperatureMap(items, modeLabel) {
	markerLayer.clearLayers();
	map.removeLayer(heatLayer);

	const heatPoints = [];
	let validCount = 0;
	let totalTemp = 0;

	items.forEach((item) => {
		const lat = Number(item.lat);
		const lon = Number(item.lon);
		const temp = Number(item.temperature_c);
		const rainLike = Number(item.rain_probability);
		if (!Number.isFinite(lat) || !Number.isFinite(lon)) return;
		if (!Number.isFinite(temp)) return;

		validCount += 1;
		totalTemp += temp;
		const color = getTemperatureColor(temp);

		L.circleMarker([lat, lon], {
			radius: getMarkerRadius(temp),
			color,
			fillColor: color,
			fillOpacity: 0.75,
			weight: 1,
		})
			.bindPopup(
				`<strong>${item.station || item.city || "未知測站"}</strong><br/>` +
					`氣溫: ${temp.toFixed(1)} °C<br/>` +
					`降雨欄位: ${Number.isFinite(rainLike) ? rainLike.toFixed(1) : "--"}<br/>` +
					`觀測時間: ${item.data_time || item.obs_time || "--"}`
			)
			.addTo(markerLayer);

		// 將 20~42°C 映射到 0.1~1.0 強度，避免熱力圖過淡。
		// Map 20~42°C into 0.1~1.0 intensity to keep heatmap visible.
		const intensity = Math.min(Math.max((temp - 20) / 22, 0.1), 1);
		heatPoints.push([lat, lon, intensity]);
	});

	heatLayer = L.heatLayer(heatPoints, {
		radius: 24,
		blur: 18,
		maxZoom: 9,
		gradient: {
			0.2: "#34a853",
			0.4: "#fbbc04",
			0.6: "#fb8c00",
			0.8: "#d93025",
			1.0: "#9c27b0",
		},
	}).addTo(map);

	const avgTemp = validCount ? (totalTemp / validCount).toFixed(1) : "--";
	summaryText.textContent = `模式：${modeLabel}｜測站數：${validCount}｜平均氣溫：${avgTemp} °C`;
}

// 區間模式保留 O-A0002-001 降雨聚合結果，作為查詢骨架展示。
// Keep O-A0002-001 range aggregation as a query scaffold for rainfall results.
function renderRangeRainfallSummary(items, timeFrom, timeTo) {
	let totalRain = 0;
	let stationCount = 0;
	for (const item of items) {
		const rain = Number(item.rain_mm);
		if (!Number.isFinite(rain)) continue;
		totalRain += rain;
		stationCount += 1;
	}
	summaryText.textContent = `模式：區間降雨查詢｜測站數：${stationCount}｜累計雨量：${totalRain.toFixed(1)} mm｜區間：${timeFrom} ~ ${timeTo}`;
}

function locateUser() {
	if (!navigator.geolocation) return;
	navigator.geolocation.getCurrentPosition(
		(position) => {
			const lat = position.coords.latitude;
			const lon = position.coords.longitude;
			if (userMarker) map.removeLayer(userMarker);
			userMarker = L.marker([lat, lon]).addTo(map).bindPopup("你的位置 / Your Location");
		},
		() => {
			// 使用者拒絕定位不影響主功能。
			// Geolocation denial does not block the main functionality.
		},
		{ enableHighAccuracy: true, timeout: 8000 }
	);
}

async function loadRealtime() {
	try {
		setStatus("載入即時氣溫資料中...");
		const payload = await fetchRainfall("/api/map/realtime");
		renderTemperatureMap(payload.items || [], "即時氣溫");
		setStatus("即時資料已更新。");
	} catch (error) {
		setStatus(`即時資料載入失敗：${error.message}`);
	}
}

async function loadRange() {
	const timeFrom = toQueryTime(timeFromInput.value);
	const timeTo = toQueryTime(timeToInput.value);
	if (!timeFrom || !timeTo) {
		setStatus("請先選擇開始與結束時間。");
		return;
	}

	try {
		setStatus("載入區間累計資料中...");
		const query = new URLSearchParams({ timeFrom, timeTo });
		const payload = await fetchRainfall(`/api/rainfall/range?${query.toString()}`);
		renderRangeRainfallSummary(payload.items || [], payload.timeFrom || timeFrom, payload.timeTo || timeTo);
		setStatus("區間資料已更新（地圖維持即時氣溫層）。");
	} catch (error) {
		setStatus(`區間查詢失敗：${error.message}`);
	}
}

btnRealtime.addEventListener("click", loadRealtime);
btnRange.addEventListener("click", loadRange);

// 頁面啟動先做定位，再抓即時資料。
// On startup, locate user first and then fetch realtime data.
locateUser();
loadRealtime();
