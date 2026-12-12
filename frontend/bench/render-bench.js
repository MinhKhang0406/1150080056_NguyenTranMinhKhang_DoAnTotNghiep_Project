// So sánh hai cách vẽ lưới ~1 km trên Leaflet: (a) L.circleMarker (preferCanvas) — cách cũ, (b) SquareGridLayer (1 canvas, fillRect).
// Chạy bằng bench/run-bench.mjs (Playwright). Tham số URL: ?mode=none|circle|square&n=<số ô>
import 'leaflet/dist/leaflet.css';
import L from 'leaflet';
import SquareGridLayer from '../src/forecast/squareGrid';

const q = new URLSearchParams(location.search);
const mode = q.get('mode') || 'square';
const N = Number(q.get('n') || 7000);
const LAT0 = 10.8; const LON0 = 106.7;
const M_LAT = 111320; const M_LON = 111320 * Math.cos((LAT0 * Math.PI) / 180);

// lưới vuông 1 km (mét) quanh TP.HCM, ~N ô
const side = Math.ceil(Math.sqrt(N));
const lon = new Float64Array(N); const lat = new Float64Array(N);
for (let i = 0; i < N; i += 1) {
  const r = Math.floor(i / side); const c = i % side;
  lon[i] = LON0 + ((c - side / 2) * 1000) / M_LON;
  lat[i] = LAT0 + ((r - side / 2) * 1000) / M_LAT;
}
const PALETTE = Array.from({ length: 64 }, (_, i) => `hsl(${240 - (i * 240) / 63}, 70%, 55%)`);
const colors = Array.from({ length: N }, (_, i) => PALETTE[Math.floor((Math.sin(i * 0.013) * 0.5 + 0.5) * 63)]);

const raf2 = () => new Promise((res) => requestAnimationFrame(() => requestAnimationFrame(res)));
const heap = () => (performance.memory ? performance.memory.usedJSHeapSize / 1048576 : null);

async function main() {
  const map = L.map('map', { preferCanvas: true, zoomAnimation: false, fadeAnimation: false, zoomSnap: 0.25 });
  map.setView([LAT0, LON0], 9, { animate: false });
  if (window.gc) window.gc();
  const h0 = heap();

  const t0 = performance.now();
  let layer;
  if (mode === 'circle') {
    layer = L.layerGroup();
    for (let i = 0; i < N; i += 1) {
      L.circleMarker([lat[i], lon[i]], { radius: 3, stroke: false, fillColor: colors[i], fillOpacity: 0.85 }).addTo(layer);
    }
    layer.addTo(map);
  } else if (mode === 'none') {
    layer = { lastDrawMs: null }; // đường cơ sở: bản đồ + ô nền OSM, không có lưới
  } else {
    layer = new SquareGridLayer({});
    layer.addTo(map);
    layer.setCells(lon, lat, 1000);
    layer.setColors(colors);
  }
  await raf2();
  const buildMs = performance.now() - t0;
  const nodes = document.querySelectorAll('#map *').length;
  if (window.gc) window.gc();
  const h1 = heap();

  // 3 mức zoom x 8 vị trí; đo thời gian ĐỒNG BỘ của setView (Leaflet vẽ lại lưới ngay trong lệnh này).
  // (Thời gian tới khung hình kế tiếp bị làm tròn theo nhịp 30/60 Hz của trình duyệt headless nên không dùng làm số đo.)
  const results = {};
  for (const [name, z] of [['toan_vung', 9], ['zoom_giua', 11.5], ['zoom_sat', 14]]) {
    const syncT = []; const ownT = [];
    for (let k = 0; k < 8; k += 1) {
      const c = [LAT0 + ((k % 4) - 1.5) * 0.02, LON0 + (Math.floor(k / 4) - 0.5) * 0.03];
      const a = performance.now();
      map.setView(c, z, { animate: false });
      const b = performance.now();
      await raf2();
      syncT.push(b - a); if (typeof layer.lastDrawMs === 'number') ownT.push(layer.lastDrawMs);
    }
    const med = (arr) => [...arr].sort((x, y) => x - y)[Math.floor(arr.length / 2)];
    results[name] = { sync_ms: +med(syncT).toFixed(1), own_ms: ownT.length ? +med(ownT).toFixed(2) : null };
  }
  // kéo bản đồ liên tục (panBy 20 lần x 30px), cộng dồn phần đồng bộ
  let panSum = 0;
  for (let k = 0; k < 20; k += 1) { const a = performance.now(); map.panBy([30, 10], { animate: false }); panSum += performance.now() - a; await raf2(); }
  const panMs = panSum / 20;

  // rê chuột sang ô khác: lớp ô vuông chỉ vẽ lại lớp phủ; cách chấm tròn cũ phải vẽ lại cả lưới (≈ số đo 'toàn vùng')
  let hoverMs = null;
  if (mode === 'square') {
    map.setView([LAT0, LON0], 9, { animate: false });
    const h = performance.now();
    for (let k = 0; k < 50; k += 1) layer.setSelected(k * 7);
    hoverMs = (performance.now() - h) / 50;
  }

  window.__result = {
    hover_ms: hoverMs !== null ? +hoverMs.toFixed(2) : null,
    mode, n: N, build_ms: +buildMs.toFixed(0), heap_mb: h0 !== null ? +(h1 - h0).toFixed(1) : null,
    dom_nodes: nodes, views: results, pan_sync_ms: +panMs.toFixed(1),
    own_draw_ms: typeof layer.lastDrawMs === 'number' ? +layer.lastDrawMs.toFixed(2) : null, // chỉ lớp ô vuông tự đo được
  };
  document.title = 'done';
}
main().catch((e) => { window.__result = { error: String(e && e.stack || e), mode, n: N }; document.title = 'done'; });
