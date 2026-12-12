// Lớp Leaflet vẽ LƯỚI Ô VUÔNG trên MỘT canvas (thay cho hàng chục nghìn L.circleMarker).
//
// Vì sao: lưới 1 km vẽ bằng chấm tròn trông thô (khe hở giữa các chấm, kích thước không bám tỷ lệ bản đồ) và mỗi chấm là một
// đối tượng Leaflet riêng (chậm khi > ~10k). Ở đây mỗi ô là một fillRect có cạnh đúng `sizeM` mét trên mặt đất, nên khi phóng to
// các ô khít nhau thành bề mặt liên tục; chi phí ~ O(số ô nhìn thấy) cho mỗi lần vẽ và không tạo đối tượng DOM nào.
//
// Kỹ thuật:
//   * Toạ độ Mercator đơn vị (0..1) của từng ô tính MỘT lần khi setCells; mỗi lần vẽ chỉ cần nhân với 256·2^zoom.
//   * Cạnh ô theo pixel = sizeM · scale / (chu vi Trái Đất · cos(vĩ độ)) (Mercator giãn 1/cos(vĩ độ)).
//   * Gom ô theo màu: đặt fillStyle một lần cho cả nhóm thay vì mỗi ô (đặt fillStyle là phần tốn nhất khi có 10^5 ô).
//   * Canvas đục (độ trong suốt đặt bằng CSS opacity) nên chỗ hai ô chồng 1 px không lộ vạch tối.
//   * Chỉ số không gian (băm lưới) cho click/hover O(1).
// Lưới thật (10_build_inference_grid.py) là lưới UTM 1 km nên hơi nghiêng ~0,3° so với kinh-vĩ tuyến: bỏ qua độ nghiêng này
// (lệch ~5 m trên một cạnh 1 km) và vẽ ô vuông theo trục màn hình.
import L from 'leaflet';
import { makeCellIndex } from './forecastLogic';

const EARTH_M = 40075016.686;
export const HATCH = '__hatch';

function makeHatch(bg, line) {
  const c = document.createElement('canvas');
  c.width = 8; c.height = 8;
  const g = c.getContext('2d');
  g.fillStyle = bg; g.fillRect(0, 0, 8, 8);
  g.strokeStyle = line; g.lineWidth = 1.2;
  g.beginPath(); g.moveTo(-1, 9); g.lineTo(9, -1); g.moveTo(-1, 1); g.lineTo(1, -1); g.moveTo(7, 9); g.lineTo(9, 7); g.stroke();
  return c;
}

const SquareGridLayer = L.Layer.extend({
  options: {
    pane: 'cellsPane',
    pad: 0.15, // lề canvas ngoài khung nhìn (tỉ lệ) để kéo bản đồ không lộ mép trống
    opacity: 0.9,
    hatchBg: '#eef2f7',
    hatchLine: '#94a3b8',
    onClick: null, // (index, leafletEvent) => void   — chỉ gọi khi bấm vào ô đang được vẽ
    onHover: null, // (index | -1) => void
  },

  initialize(options) {
    L.setOptions(this, options);
    this._n = 0;
    this._groups = [];
    this._colors = null;
    this._outline = null;
    this._selected = -1;
    this._hover = -1;
    this._sizeM = 1000;
    this.lastDrawMs = 0;
    this.drawCount = 0;
    this.lastDrawn = 0;
    this.lastOverlayMs = 0;
  },

  // lon/lat: mảng số (Float64Array khuyến nghị), sizeM: cạnh ô (m)
  setCells(lon, lat, sizeM) {
    const n = lon.length;
    this._n = n;
    this._sizeM = sizeM > 0 ? sizeM : 1000;
    this._lon = lon;
    this._lat = lat;
    this._mx = new Float64Array(n);
    this._my = new Float64Array(n);
    this._k = new Float64Array(n);
    const rad = Math.PI / 180;
    for (let i = 0; i < n; i += 1) {
      const phi = lat[i] * rad;
      const s = Math.sin(phi);
      this._mx[i] = (lon[i] + 180) / 360;
      this._my[i] = 0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI);
      this._k[i] = 1 / (EARTH_M * Math.cos(phi));
    }
    this._index = makeCellIndex(lon, lat, this._sizeM);
    this._colors = null;
    this._groups = [];
    this._selected = -1;
    this._outline = null;
    return this;
  },

  // colors[i]: chuỗi màu CSS | HATCH (ô không có dữ liệu, gạch chéo) | null (không vẽ)
  setColors(colors) {
    this._colors = colors;
    const map = new Map();
    for (let i = 0; i < colors.length; i += 1) {
      const c = colors[i];
      if (!c) continue;
      const g = map.get(c);
      if (g) g.push(i); else map.set(c, [i]);
    }
    this._groups = [...map.entries()];
    this.redraw();
    return this;
  },

  // viền mảnh quanh một tập ô (ví dụ ô có δt ngoài miền đã học)
  setOutline(indices, color = '#0f172a') {
    this._outline = indices && indices.length ? { indices, color } : null;
    this.redrawOverlay();
    return this;
  },

  setSelected(i) {
    this._selected = i;
    this.redrawOverlay();
    return this;
  },

  setOpacity(o) {
    this.options.opacity = o;
    if (this._canvas) L.DomUtil.setOpacity(this._canvas, o);
    return this;
  },

  cellAt(latlng) {
    return this._index ? this._index.at(latlng.lng, latlng.lat) : -1;
  },

  // ô (đang được vẽ) chứa điểm latlng, hoặc -1
  drawnCellAt(latlng) {
    const i = this.cellAt(latlng);
    return i >= 0 && this._colors && this._colors[i] ? i : -1;
  },

  getBoundsLatLng() {
    if (!this._n) return null;
    let a = Infinity; let b = Infinity; let c = -Infinity; let d = -Infinity;
    for (let i = 0; i < this._n; i += 1) {
      if (this._lat[i] < a) a = this._lat[i];
      if (this._lon[i] < b) b = this._lon[i];
      if (this._lat[i] > c) c = this._lat[i];
      if (this._lon[i] > d) d = this._lon[i];
    }
    return L.latLngBounds([a, b], [c, d]);
  },

  // ----------------------------------------------------------- vòng đời Leaflet
  onAdd(map) {
    if (!map.getPane(this.options.pane)) {
      const pane = map.createPane(this.options.pane);
      pane.style.zIndex = 380; // dưới overlayPane (400) để viền quận vẽ đè lên ô
      pane.style.pointerEvents = 'none';
    }
    const canvas = L.DomUtil.create('canvas', 'leaflet-zoom-animated');
    canvas.style.pointerEvents = 'none';
    this._canvas = canvas;
    this._ctx = canvas.getContext('2d');
    this._hatch = null;
    L.DomUtil.setOpacity(canvas, this.options.opacity);
    map.getPane(this.options.pane).appendChild(canvas);
    // canvas phủ: viền ô đặc biệt + ô đang chọn + ô đang trỏ chuột. Tách riêng để rê chuột (đổi ô mỗi vài ms) chỉ vẽ lại vài ô,
    // không phải vẽ lại cả lưới (10^5 ô ~ 60 ms). Không áp opacity của lưới để viền luôn rõ.
    const ov = L.DomUtil.create('canvas', 'leaflet-zoom-animated');
    ov.style.pointerEvents = 'none';
    this._ov = ov;
    this._ovCtx = ov.getContext('2d');
    map.getPane(this.options.pane).appendChild(ov);
    map.on('click', this._onClick, this);
    map.on('mousemove', this._onMove, this);
    map.on('mouseout', this._onOut, this);
    this._update();
  },

  onRemove(map) {
    map.off('click', this._onClick, this);
    map.off('mousemove', this._onMove, this);
    map.off('mouseout', this._onOut, this);
    if (this._raf) cancelAnimationFrame(this._raf);
    map.getContainer().style.cursor = '';
    L.DomUtil.remove(this._canvas);
    L.DomUtil.remove(this._ov);
    this._canvas = null;
    this._ctx = null;
    this._ov = null;
    this._ovCtx = null;
  },

  getEvents() {
    return { moveend: this._update, zoomanim: this._animateZoom };
  },

  _animateZoom(e) {
    const scale = this._map.getZoomScale(e.zoom);
    const offset = this._map._latLngToNewLayerPoint(this._topLeftLatLng, e.zoom, e.center);
    L.DomUtil.setTransform(this._canvas, offset, scale);
    L.DomUtil.setTransform(this._ov, offset, scale);
  },

  _update() {
    const map = this._map;
    if (!map || !this._canvas) return;
    const size = map.getSize();
    const padPx = size.multiplyBy(this.options.pad).round();
    const topLeft = map.containerPointToLayerPoint(padPx.multiplyBy(-1));
    const big = size.add(padPx.multiplyBy(2));
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    this._dpr = dpr;
    this._topLeft = topLeft;
    this._topLeftLatLng = map.layerPointToLatLng(topLeft);
    this._size = big;
    const c = this._canvas;
    c.width = Math.round(big.x * dpr);
    c.height = Math.round(big.y * dpr);
    c.style.width = `${big.x}px`;
    c.style.height = `${big.y}px`;
    L.DomUtil.setPosition(c, topLeft);
    const o = this._ov;
    o.width = c.width;
    o.height = c.height;
    o.style.width = c.style.width;
    o.style.height = c.style.height;
    L.DomUtil.setPosition(o, topLeft);
    this._draw();
    this._drawOverlay();
  },

  redraw() {
    if (this._map && this._canvas) { this._draw(); this._drawOverlay(); }
    return this;
  },

  // chỉ vẽ lại lớp phủ (viền, ô chọn, ô trỏ) — rẻ, dùng khi rê chuột
  redrawOverlay() {
    if (this._map && this._ov) this._drawOverlay();
    return this;
  },

  _draw() {
    const ctx = this._ctx;
    if (!ctx) return;
    const t0 = performance.now();
    const map = this._map;
    const dpr = this._dpr;
    const W = this._size.x;
    const H = this._size.y;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);
    let drawn = 0;
    if (this._n && this._groups.length) {
      const scale = 256 * 2 ** map.getZoom();
      const ox = map.getPixelOrigin().x + this._topLeft.x;
      const oy = map.getPixelOrigin().y + this._topLeft.y;
      const mx = this._mx; const my = this._my; const k = this._k;
      const sizeM = this._sizeM;
      for (const [color, idx] of this._groups) {
        if (color === HATCH) {
          if (!this._hatch) this._hatch = ctx.createPattern(makeHatch(this.options.hatchBg, this.options.hatchLine), 'repeat');
          ctx.fillStyle = this._hatch;
        } else {
          ctx.fillStyle = color;
        }
        for (let t = 0; t < idx.length; t += 1) {
          const i = idx[t];
          const half = (sizeM * k[i] * scale) / 2;
          const cx = mx[i] * scale - ox;
          const cy = my[i] * scale - oy;
          if (cx + half < 0 || cx - half > W || cy + half < 0 || cy - half > H) continue;
          const x0 = Math.floor(cx - half);
          const y0 = Math.floor(cy - half);
          ctx.fillRect(x0, y0, Math.ceil(cx + half) - x0, Math.ceil(cy + half) - y0);
          drawn += 1;
        }
      }
    }
    this.lastDrawn = drawn;
    this.lastDrawMs = performance.now() - t0;
    this.drawCount += 1;
  },

  _drawOverlay() {
    const ctx = this._ovCtx;
    if (!ctx) return;
    const t0 = performance.now();
    const map = this._map;
    const dpr = this._dpr;
    const W = this._size.x;
    const H = this._size.y;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);
    if (this._n && this._groups.length) {
      const scale = 256 * 2 ** map.getZoom();
      const ox = map.getPixelOrigin().x + this._topLeft.x;
      const oy = map.getPixelOrigin().y + this._topLeft.y;
      const mx = this._mx; const my = this._my; const k = this._k;
      const sizeM = this._sizeM;
      // viền các ô đặc biệt (chỉ khi ô đủ lớn để viền đọc được)
      const px = (sizeM * k[0] * scale);
      if (this._outline && px >= 5) {
        ctx.strokeStyle = this._outline.color;
        ctx.lineWidth = 1;
        for (const i of this._outline.indices) {
          if (!this._colors || !this._colors[i]) continue;
          const half = (sizeM * k[i] * scale) / 2;
          const cx = mx[i] * scale - ox;
          const cy = my[i] * scale - oy;
          if (cx + half < 0 || cx - half > W || cy + half < 0 || cy - half > H) continue;
          ctx.strokeRect(Math.round(cx - half) + 1.5, Math.round(cy - half) + 1.5, Math.max(1, half * 2 - 3), Math.max(1, half * 2 - 3));
        }
      }
      for (const [i, w, col] of [[this._selected, 3.5, '#ffffff'], [this._selected, 1.8, '#0f172a'], [this._hover, 1.6, '#334155']]) {
        if (i >= 0 && i < this._n && this._colors && this._colors[i]) {
          const half = Math.max(2, (sizeM * k[i] * scale) / 2);
          const cx = mx[i] * scale - ox;
          const cy = my[i] * scale - oy;
          ctx.lineWidth = w;
          ctx.strokeStyle = col;
          ctx.strokeRect(cx - half, cy - half, half * 2, half * 2);
        }
      }
    }
    this.lastOverlayMs = performance.now() - t0;
  },

  // ----------------------------------------------------------- tương tác
  _onClick(e) {
    const i = this.drawnCellAt(e.latlng);
    if (i >= 0 && this.options.onClick) this.options.onClick(i, e);
  },

  _onMove(e) {
    if (this._raf) return; // gộp mọi mousemove trong một khung hình
    this._raf = requestAnimationFrame(() => {
      this._raf = 0;
      if (!this._map) return;
      const i = this.drawnCellAt(e.latlng);
      this._map.getContainer().style.cursor = i >= 0 ? 'pointer' : '';
      if (i !== this._hover) {
        this._hover = i;
        if (this.options.onHover) this.options.onHover(i);
        this.redrawOverlay();
      }
    });
  },

  _onOut() {
    if (this._hover !== -1) {
      this._hover = -1;
      if (this.options.onHover) this.options.onHover(-1);
      this.redrawOverlay();
    }
  },
});

export default SquareGridLayer;
