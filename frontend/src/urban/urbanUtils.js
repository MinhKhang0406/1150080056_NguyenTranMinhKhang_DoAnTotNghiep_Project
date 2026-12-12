// Hằng số, hàm tiện ích và hook gọi API cho trang phân tích đô thị (Nhóm 2). Không chứa JSX.
import { useEffect, useMemo, useState } from 'react';
import axios from 'axios';
import chroma from 'chroma-js';
import { API_BASE } from '../auth/config';

// ---------------------------------------------------------------- màu / nhãn lớp Gi*
// Khớp với HOT_COLORS/HOT_LABELS trong scripts/urban_utils.py để bản đồ web và hình báo cáo cùng một bảng màu.
export const HOT_CLASSES = [3, 2, 1, 0, -1, -2, -3];
export const HOT_COLORS = { 3: '#b2182b', 2: '#ef8a62', 1: '#fddbc7', 0: '#e1e0d9', '-1': '#d1e5f0', '-2': '#67a9cf', '-3': '#2166ac' };
export const HOT_LABELS = {
  3: 'Nóng 99%', 2: 'Nóng 95%', 1: 'Nóng 90%', 0: 'Không ý nghĩa', '-1': 'Lạnh 90%', '-2': 'Lạnh 95%', '-3': 'Lạnh 99%',
};

export const INK = '#1e293b';
export const MUTED = '#64748b';
export const ACCENT = '#f46d43';
export const BLUE = '#2166ac';

export const SEASON_LABEL = { all: 'Cả năm', dry: 'Mùa khô', rainy: 'Mùa mưa' };

// ---------------------------------------------------------------- định dạng
const MINUS = '−';

export function fmt(v, d = 2, { sign = false, unit = '' } = {}) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return '—';
  const n = Number(v);
  const s = Math.abs(n).toFixed(d);
  const zero = Number(s) === 0;
  const prefix = n < 0 && !zero ? MINUS : sign && !zero ? '+' : '';
  return `${prefix}${s}${unit}`;
}

export function pct(v, d = 0) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return '—';
  return `${(Number(v) * 100).toFixed(d)}%`;
}

export function pstr(p) {
  if (p === null || p === undefined || Number.isNaN(Number(p))) return '—';
  const n = Number(p);
  return n < 0.001 ? '< 0.001' : n.toFixed(3);
}

// Chuỗi đưa vào HTML của popup Leaflet (setContent nhận HTML) -> luôn thoát ký tự đặc biệt
export function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

export function median(a) {
  const v = a.filter((x) => Number.isFinite(x)).sort((x, y) => x - y);
  if (!v.length) return NaN;
  const m = Math.floor(v.length / 2);
  return v.length % 2 ? v[m] : (v[m - 1] + v[m]) / 2;
}

// Đường Theil-Sen: y = intercept + slope * t, intercept = median(y_i - slope * t_i)
export function senIntercept(ts, ys, slope) {
  return median(ys.map((y, i) => y - slope * ts[i]));
}

// Thang màu phân kỳ đối xứng quanh 0 (xanh = mát/giảm, đỏ = nóng/tăng)
export function divergingScale(lim) {
  const l = lim > 0 ? lim : 1;
  return chroma.scale(['#2166ac', '#67a9cf', '#f7f7f7', '#ef8a62', '#b2182b']).domain([-l, -l / 2, 0, l / 2, l]);
}

export function sequentialScale(lo, hi) {
  return chroma.scale(['#ffffcc', '#fd8d3c', '#800026']).domain([lo, hi > lo ? hi : lo + 1]);
}

export function toObjects(compact) {
  if (!compact) return [];
  const { columns, rows } = compact;
  return rows.map((r) => {
    const o = {};
    for (let i = 0; i < columns.length; i += 1) o[columns[i]] = r[i];
    return o;
  });
}

// ---------------------------------------------------------------- gọi API
const cache = new Map();

export function apiMessage(err) {
  const d = err && err.response && err.response.data;
  if (d && d.hint) return d.hint;
  if (d && d.error) return d.error;
  if (err && err.response) return `Lỗi máy chủ (${err.response.status})`;
  return 'Không kết nối được backend (kiểm tra backend đã chạy và VITE_API_URL).';
}

export function fetchUrban(path, params = {}) {
  const key = `${path}?${JSON.stringify(params)}`;
  if (!cache.has(key)) {
    const p = axios.get(`${API_BASE}/api/urban${path}`, { params })
      .then((r) => r.data)
      .catch((e) => { cache.delete(key); throw e; });
    cache.set(key, p);
  }
  return cache.get(key);
}

// useUrban(path, params, enabled) -> { data, error, loading }. Kết quả được nhớ theo (path, params) trong phiên.
export function useUrban(path, params, enabled = true) {
  const key = enabled ? `${path}?${JSON.stringify(params ?? {})}` : null;
  const [state, setState] = useState({ key: null, data: null, error: null });
  useEffect(() => {
    if (!key) return undefined;
    let alive = true;
    fetchUrban(path, params ?? {})
      .then((data) => { if (alive) setState({ key, data, error: null }); })
      .catch((err) => { if (alive) setState({ key, data: null, error: apiMessage(err) }); });
    return () => { alive = false; };
    // key đã gồm path + params
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  const ready = key !== null && state.key === key;
  return {
    data: ready ? state.data : null,
    error: ready ? state.error : null,
    loading: enabled && !ready,
  };
}

// Ranh giới hành chính từ endpoint sẵn có /api/boundary (cần PostGIS + bảng admin_boundaries). Thiếu thì trang vẫn chạy.
let boundaryPromise = null;

export function useBoundary() {
  const [state, setState] = useState({ boundary: null, done: false });
  useEffect(() => {
    let alive = true;
    if (!boundaryPromise) {
      boundaryPromise = axios.get(`${API_BASE}/api/boundary`).then((r) => (r.data.status === 'success' ? r.data.data : null));
    }
    boundaryPromise
      .then((b) => { if (alive) setState({ boundary: b, done: true }); })
      .catch(() => { boundaryPromise = null; if (alive) setState({ boundary: null, done: true }); });
    return () => { alive = false; };
  }, []);
  return state;
}

// Tâm các quận từ danh sách điểm (dùng khi chưa có lớp ranh giới để vẫn vẽ được chấm theo quận)
export function useDistrictCentroids(rows) {
  return useMemo(() => {
    const acc = {};
    for (const r of rows) {
      const a = acc[r.ADM2_NAME] || (acc[r.ADM2_NAME] = { lon: 0, lat: 0, n: 0 });
      a.lon += r.lon; a.lat += r.lat; a.n += 1;
    }
    return Object.fromEntries(Object.entries(acc).map(([k, a]) => [k, { lon: a.lon / a.n, lat: a.lat / a.n, n: a.n }]));
  }, [rows]);
}
