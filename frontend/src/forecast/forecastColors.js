// Thang màu + tô màu lưới dự báo / sai số cho trang /du-bao. Dùng chroma-js nhưng tra bảng 64 mức
// (chroma tính ~vài µs/lần: 10^5 ô mà gọi trực tiếp sẽ tốn cả giây; bảng màu còn gom ô thành <= 64 nhóm cho canvas).
import chroma from 'chroma-js';
import { HATCH } from './squareGrid';
import { niceDomain } from './forecastLogic';

// Cùng bảng màu LST với bản đồ chính (App.jsx) để hai trang đọc giống nhau
export const LST_COLORS = ['#313695', '#74add1', '#ffffbf', '#f46d43', '#a50026'];
export const FIXED_DOMAIN = [25, 45];
export const WIDTH_COLORS = ['#f7fcf0', '#a8ddb5', '#43a2ca', '#0868ac', '#08306b'];
export const ERR_COLORS = ['#2166ac', '#67a9cf', '#f7f7f7', '#ef8a62', '#b2182b'];
export const MASKED = '#cbd5e1'; // ô có dữ liệu nhưng khoảng tin cậy rộng hơn ngưỡng người dùng đặt
const LEVELS = 64;

function lut(colors, lo, hi) {
  const sc = chroma.scale(colors).domain([lo, hi]);
  return Array.from({ length: LEVELS }, (_, i) => sc(lo + ((hi - lo) * i) / (LEVELS - 1)).hex());
}

const pick = (table, v, lo, hi) => {
  const t = (v - lo) / (hi - lo);
  return table[Math.max(0, Math.min(LEVELS - 1, Math.round(t * (LEVELS - 1))))];
};

export const gradientCss = (colors) => colors.join(', ');

export const LAYERS = [
  { value: 'pred', label: 'Dự báo', title: 'LST dự báo của mô hình v2 (°C)' },
  { value: 'lo', label: 'Cận dưới', title: 'Cận dưới của khoảng tin cậy' },
  { value: 'hi', label: 'Cận trên', title: 'Cận trên của khoảng tin cậy' },
  { value: 'width', label: 'Độ rộng khoảng', title: 'Cận trên − cận dưới: nơi nào mô hình kém chắc chắn' },
];

// cells: kết quả forecastLogic.columnar() của /api/forecast/points
// opts: { layer, scaleMode: 'fixed'|'auto', maxWidth: số|null (ngưỡng ẩn), showNoData, domainHint }
export function forecastColors(cells, { layer = 'pred', scaleMode = 'fixed', maxWidth = null, showNoData = true } = {}) {
  const n = cells.n;
  const colors = new Array(n).fill(null);
  const vals = layer === 'width' ? null : cells[layer === 'lo' ? 'lo' : layer === 'hi' ? 'hi' : 'pred'];
  const widthOf = (i) => cells.hi[i] - cells.lo[i];
  const sample = [];
  for (let i = 0; i < n; i += 1) {
    if (!cells.has_data[i]) continue;
    const v = layer === 'width' ? widthOf(i) : vals[i];
    if (Number.isFinite(v)) sample.push(v);
  }
  let domain;
  let table;
  let stops;
  if (layer === 'width') {
    const hi = niceDomain(sample, { lowQ: 0, highQ: 0.98, step: 0.5, minSpan: 2 })[1];
    domain = [0, hi];
    stops = WIDTH_COLORS;
  } else {
    domain = scaleMode === 'fixed' ? FIXED_DOMAIN : niceDomain(sample, { lowQ: 0.02, highQ: 0.98, step: 0.5, minSpan: 2 });
    stops = LST_COLORS;
  }
  table = lut(stops, domain[0], domain[1]);
  let masked = 0;
  for (let i = 0; i < n; i += 1) {
    if (!cells.has_data[i]) { colors[i] = showNoData ? HATCH : null; continue; }
    const v = layer === 'width' ? widthOf(i) : vals[i];
    if (!Number.isFinite(v)) { colors[i] = showNoData ? HATCH : null; continue; }
    if (maxWidth !== null && widthOf(i) > maxWidth) { colors[i] = MASKED; masked += 1; continue; }
    colors[i] = pick(table, v, domain[0], domain[1]);
  }
  return {
    colors,
    masked,
    legend: {
      title: layer === 'width' ? 'Độ rộng khoảng tin cậy (°C)' : `LST ${layer === 'pred' ? 'dự báo' : layer === 'lo' ? 'cận dưới' : 'cận trên'} (°C)`,
      stops, lo: domain[0], hi: domain[1], fixed: layer !== 'width' && scaleMode === 'fixed',
    },
  };
}

// Sai số thật (dự báo − quan sát): thang phân kỳ đối xứng quanh 0
export function errorColors(cells, { lim = null } = {}) {
  const n = cells.n;
  const abs = [];
  for (let i = 0; i < n; i += 1) if (Number.isFinite(cells.error[i])) abs.push(Math.abs(cells.error[i]));
  const L = lim ?? Math.max(2, niceDomain(abs, { lowQ: 0, highQ: 0.95, step: 0.5, minSpan: 2 })[1]);
  const table = lut(ERR_COLORS, -L, L);
  const colors = new Array(n).fill(null);
  for (let i = 0; i < n; i += 1) if (Number.isFinite(cells.error[i])) colors[i] = pick(table, cells.error[i], -L, L);
  return { colors, legend: { title: 'Sai số = dự báo − quan sát (°C)', stops: ERR_COLORS, lo: -L, hi: L, diverging: true } };
}
