// Gọi API /api/forecast/* và /api/meta cho trang /du-bao (Nhóm 3). Không chứa JSX.
import { useEffect, useState } from 'react';
import axios from 'axios';
import { API_BASE } from '../auth/config';
import { apiMessage } from '../urban/urbanUtils';

// Hai kho nhớ: kết quả nhỏ (runs, summary...) giữ cả phiên; kết quả LỚN (lưới ô, sai số theo ô — vài trăm KB/lần)
// giữ tối đa BIG_MAX bản gần nhất để kéo slider qua lại không tải lại mà không phình bộ nhớ.
const small = new Map();
const big = new Map();
const BIG_MAX = 10;
const isBig = (path) => path === '/points' || path === '/verification/cells';

export function fetchForecast(path, params = {}) {
  const key = `${path}?${JSON.stringify(params)}`;
  const store = isBig(path) ? big : small;
  if (store.has(key)) {
    const hit = store.get(key);
    if (store === big) { store.delete(key); store.set(key, hit); } // làm mới thứ tự LRU
    return hit;
  }
  const p = axios.get(`${API_BASE}/api/forecast${path}`, { params })
    .then((r) => r.data)
    .catch((e) => { store.delete(key); throw e; });
  store.set(key, p);
  if (store === big && big.size > BIG_MAX) big.delete(big.keys().next().value);
  return p;
}

// Tải trước (không báo lỗi) — dùng khi đang phát slider để khung kế tiếp đã sẵn sàng
export function prefetchForecast(path, params = {}) {
  return fetchForecast(path, params).catch(() => null);
}

// useForecast(path, params, enabled, { keepPrevious }) -> { data, error, loading }
// keepPrevious: trong lúc tải bản mới vẫn giữ dữ liệu cũ để bản đồ không nháy trắng khi kéo slider.
export function useForecast(path, params, enabled = true, { keepPrevious = false } = {}) {
  const key = enabled ? `${path}?${JSON.stringify(params ?? {})}` : null;
  const [state, setState] = useState({ key: null, data: null, error: null });
  useEffect(() => {
    if (!key) return undefined;
    let alive = true;
    fetchForecast(path, params ?? {})
      .then((data) => { if (alive) setState({ key, data, error: null }); })
      .catch((err) => { if (alive) setState({ key, data: null, error: apiMessage(err), failed: true }); });
    return () => { alive = false; };
    // key đã gồm path + params
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  const ready = key !== null && state.key === key;
  return {
    data: ready ? state.data : (keepPrevious ? state.data : null),
    error: ready ? state.error : null,
    loading: enabled && !ready,
  };
}

// /api/meta (huy hiệu "dữ liệu cập nhật tới …"): nhớ 5 phút
let metaCache = null;
let metaAt = 0;

export function fetchMeta() {
  if (!metaCache || Date.now() - metaAt > 5 * 60 * 1000) {
    metaAt = Date.now();
    metaCache = axios.get(`${API_BASE}/api/meta`)
      .then((r) => (r.data && r.data.status === 'success' ? r.data.data : null))
      .catch(() => { metaCache = null; return null; });
  }
  return metaCache;
}

export function useMeta() {
  const [state, setState] = useState({ done: false, data: null });
  useEffect(() => {
    let alive = true;
    fetchMeta().then((data) => { if (alive) setState({ done: true, data }); });
    return () => { alive = false; };
  }, []);
  return state;
}
