// Logic THUẦN của trang /du-bao (Nhóm 3): không import React/Leaflet/axios/import.meta.env nên chạy được trong Node để test
// (frontend/test/forecastLogic.test.js). Mọi thứ liên quan hiển thị nằm ở các file .jsx khác.

export const MINUS = '−';

// ---------------------------------------------------------------- định dạng
export function num(v, d = 1, { sign = false } = {}) {
  if (v === null || v === undefined || v === '' || Number.isNaN(Number(v))) return '—';
  const n = Number(v);
  const s = Math.abs(n).toFixed(d);
  const zero = Number(s) === 0;
  return `${n < 0 && !zero ? MINUS : sign && !zero ? '+' : ''}${s}`;
}

export function fmtDate(s) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(s ?? ''));
  return m ? `${m[3]}/${m[2]}/${m[1]}` : '—';
}

export function fmtDateShort(s) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(s ?? ''));
  return m ? `${m[3]}/${m[2]}` : '—';
}

export function addDays(s, n) {
  const t = Date.parse(`${s}T00:00:00Z`);
  if (Number.isNaN(t)) return null;
  return new Date(t + n * 86400000).toISOString().slice(0, 10);
}

// Số chữ số thập phân theo độ lớn: 289.7 W/m² -> 0 chữ số, 25.66 -> 1, 0.292 -> 2
export function smartNum(v) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return '—';
  const a = Math.abs(Number(v));
  return num(v, a >= 100 ? 0 : a >= 10 ? 1 : 2);
}

// ---------------------------------------------------------------- thống kê
export function finite(values) {
  return values.filter((x) => typeof x === 'number' && Number.isFinite(x));
}

export function mean(values) {
  const v = finite(values);
  return v.length ? v.reduce((a, b) => a + b, 0) / v.length : NaN;
}

// Phân vị q (0..1) có nội suy tuyến tính
export function quantile(values, q) {
  const v = finite(values).sort((a, b) => a - b);
  if (!v.length) return NaN;
  const pos = (v.length - 1) * Math.min(1, Math.max(0, q));
  const lo = Math.floor(pos);
  const hi = Math.ceil(pos);
  return v[lo] + (v[hi] - v[lo]) * (pos - lo);
}

// Miền màu "đẹp" [lo, hi] từ phân vị, làm tròn theo `step`; luôn rộng ≥ minSpan
export function niceDomain(values, { lowQ = 0.02, highQ = 0.98, step = 0.5, minSpan = 1 } = {}) {
  let lo = quantile(values, lowQ);
  let hi = quantile(values, highQ);
  if (!Number.isFinite(lo) || !Number.isFinite(hi)) return [0, 1];
  lo = Math.floor(lo / step) * step;
  hi = Math.ceil(hi / step) * step;
  if (hi - lo < minSpan) { const c = (hi + lo) / 2; lo = c - minSpan / 2; hi = c + minSpan / 2; }
  return [lo, hi];
}

// ---------------------------------------------------------------- slider thời gian + δt
// δt gần nhất trong danh sách có sẵn của một lần chạy (hoà -> chọn giá trị nhỏ hơn)
export function nearestDelta(deltas, want) {
  const list = (deltas || []).filter((d) => Number.isFinite(d));
  if (!list.length) return null;
  if (!Number.isFinite(want)) return Math.min(...list);
  return list.reduce((best, d) => {
    const a = Math.abs(d - want);
    const b = Math.abs(best - want);
    return a < b || (a === b && d < best) ? d : best;
  }, list[0]);
}

// Chỉ số của lần chạy theo date_t; không có -> lần cuối
export function runIndex(runs, dateT) {
  const i = (runs || []).findIndex((r) => r.date_t === dateT);
  return i >= 0 ? i : (runs || []).length - 1;
}

// Kết quả đối chiếu "đầu bảng" của một lần chạy: ưu tiên obs_rank = 1, rồi nguồn 'stored'
export function headlineVerification(run) {
  const v = (run && run.verified) || [];
  if (!v.length) return null;
  const rank = (x) => (x.obs_rank === 1 ? 0 : 1);
  const src = (x) => (x.source === 'stored' ? 0 : 1);
  return [...v].sort((a, b) => rank(a) - rank(b) || src(a) - src(b) || String(a.date_obs).localeCompare(String(b.date_obs)))[0];
}

// ---------------------------------------------------------------- ô lưới: lý do không có dữ liệu, chỉ mục không gian
export const REASON_TEXT = {
  no_lst_t: 'Không có ảnh Landsat hợp lệ tại ngày t (mây/thiếu) nên không có LST_t làm đầu vào',
  no_s2: 'Thiếu chỉ số Sentinel-2 (NDVI/NDBI/NDWI) quanh ngày t',
  no_era5: 'Thiếu dữ liệu khí tượng ERA5 tại ngày t',
  unknown: 'Không đủ dữ liệu đầu vào',
};

export const reasonText = (r) => REASON_TEXT[r] || REASON_TEXT.unknown;

export function reasonList(reasons) {
  return Object.entries(reasons || {})
    .map(([reason, n]) => ({ reason, n, text: reasonText(reason) }))
    .sort((a, b) => b.n - a.n);
}

// Khoảng cách xấp xỉ theo mét giữa độ (đủ cho phạm vi một thành phố)
const M_PER_DEG = 111320;

// Tìm ô chứa một điểm bấm: ô là hình vuông cạnh sizeM (theo trục màn hình) tâm tại (lon, lat). Trả chỉ số hoặc -1.
// Băm lưới theo cạnh ô => O(1) mỗi lần bấm/di chuột dù có hàng chục nghìn ô.
export function makeCellIndex(lons, lats, sizeM) {
  const n = lons.length;
  const size = sizeM > 0 ? sizeM : 1000;
  let lat0 = 0;
  for (let i = 0; i < n; i += 1) lat0 += lats[i];
  lat0 = n ? lat0 / n : 10.8;
  const kLon = M_PER_DEG * Math.cos((lat0 * Math.PI) / 180);
  const kLat = M_PER_DEG;
  const bx = size / kLon;
  const by = size / kLat;
  const buckets = new Map();
  const key = (ix, iy) => ix * 4194304 + iy;
  for (let i = 0; i < n; i += 1) {
    const k = key(Math.floor(lons[i] / bx), Math.floor(lats[i] / by));
    const b = buckets.get(k);
    if (b) b.push(i); else buckets.set(k, [i]);
  }
  const half = (size / 2) * 1.02;
  return {
    sizeM: size,
    at(lon, lat) {
      const ix = Math.floor(lon / bx);
      const iy = Math.floor(lat / by);
      let best = -1;
      let bestD = Infinity;
      for (let dx = -1; dx <= 1; dx += 1) {
        for (let dy = -1; dy <= 1; dy += 1) {
          const b = buckets.get(key(ix + dx, iy + dy));
          if (!b) continue;
          for (const i of b) {
            const ex = (lon - lons[i]) * kLon;
            const ey = (lat - lats[i]) * kLat;
            if (Math.abs(ex) <= half && Math.abs(ey) <= half) {
              const d = ex * ex + ey * ey;
              if (d < bestD) { bestD = d; best = i; }
            }
          }
        }
      }
      return best;
    },
  };
}

// ---------------------------------------------------------------- SHAP: thác nước + câu giải thích "vì sao nóng"
// Hai chế độ cùng chính xác về cộng tính:
//   absolute : dự báo = base_value + Σ φ                       (so với "điểm xuất phát" của mô hình)
//   relative : dự báo = (base_value + Σ mean_φ) + Σ (φ − mean_φ)  (so với ô TRUNG BÌNH của lần chạy: vì sao ô này nóng/mát hơn ô điển hình)
export function shapBars(shap, { relative = true, maxBars = 8 } = {}) {
  const feats = (shap && shap.features) || [];
  const canRelative = feats.length > 0 && feats.every((f) => Number.isFinite(f.mean_phi));
  const rel = relative && canRelative;
  const adj = (f) => (Number.isFinite(f.phi) ? f.phi : 0) - (rel ? f.mean_phi : 0);
  const base = (shap.base_value ?? 0) + (rel ? feats.reduce((a, f) => a + f.mean_phi, 0) : 0);
  const sorted = feats.map((f) => ({ f, phi: adj(f) })).sort((a, b) => Math.abs(b.phi) - Math.abs(a.phi));
  const top = sorted.slice(0, maxBars);
  const rest = sorted.slice(maxBars);
  const bars = top.map(({ f, phi }) => ({
    key: f.name, label: f.label, phi, value: f.value, mean: f.mean_value, unit: f.unit, group: f.group, other: false,
  }));
  const restSum = rest.reduce((a, r) => a + r.phi, 0);
  if (rest.length && Math.abs(restSum) >= 0.0005) {
    bars.push({ key: '__other', label: `Các đặc trưng còn lại (${rest.length})`, phi: restSum, value: null, mean: null, unit: null, group: null, other: true });
  }
  let cur = base;
  for (const b of bars) { b.start = cur; cur += b.phi; b.end = cur; }
  const pred = base + sorted.reduce((a, r) => a + r.phi, 0);
  const levels = [base, pred, ...bars.flatMap((b) => [b.start, b.end])];
  return { mode: rel ? 'relative' : 'absolute', canRelative, base, pred, bars, min: Math.min(...levels), max: Math.max(...levels) };
}

export function shapGroups(shap, { relative = true } = {}) {
  const feats = (shap && shap.features) || [];
  const rel = relative && feats.length > 0 && feats.every((f) => Number.isFinite(f.mean_phi));
  const acc = {};
  for (const f of feats) {
    const g = f.group || 'Khác';
    acc[g] = (acc[g] || 0) + (Number.isFinite(f.phi) ? f.phi : 0) - (rel ? f.mean_phi : 0);
  }
  return Object.entries(acc).map(([name, phi]) => ({ name, phi })).sort((a, b) => Math.abs(b.phi) - Math.abs(a.phi));
}

const withUnit = (v, unit) => `${smartNum(v)}${unit ? ` ${unit}` : ''}`;

export const SHAP_CAVEAT = 'SHAP mô tả cách MÔ HÌNH dùng từng đặc trưng để ra con số này — không phải nguyên nhân vật lý ngoài đời thực.';

// Câu giải thích bằng tiếng Việt, nhất quán với biểu đồ thác nước (cùng chế độ, cùng số liệu)
export function reasonSentences(shap, { relative = true, top = 4, minPhi = 0.05 } = {}) {
  const wf = shapBars(shap, { relative, maxBars: 99 });
  const p = shap.point || {};
  const pred = Number.isFinite(p.pred) ? p.pred : wf.pred;
  const diff = wf.pred - wf.base;
  const out = { mode: wf.mode, headline: '', lines: [], groupLine: null, caveat: SHAP_CAVEAT };
  const range = Number.isFinite(p.lo) && Number.isFinite(p.hi) ? ` (khoảng tin cậy ${num(p.lo)}–${num(p.hi)} °C)` : '';
  if (wf.mode === 'relative') {
    out.headline = Math.abs(diff) < minPhi
      ? `Ô này được dự báo ${num(pred)} °C${range} — gần như bằng ô trung bình của vùng (${num(wf.base)} °C).`
      : `Ô này được dự báo ${num(pred)} °C${range}, ${diff > 0 ? 'nóng hơn' : 'mát hơn'} ô trung bình của vùng (${num(wf.base)} °C) ${num(Math.abs(diff))} °C.`;
  } else {
    out.headline = `Dự báo ${num(pred)} °C${range} = điểm xuất phát của mô hình ${num(wf.base)} °C ${diff >= 0 ? '+' : MINUS} ${num(Math.abs(diff))} °C từ các đặc trưng của ô này.`;
  }
  const strong = wf.bars.filter((b) => !b.other && Math.abs(b.phi) >= minPhi).slice(0, top);
  out.lines = strong.map((b) => {
    const meanTxt = Number.isFinite(b.mean) && b.key !== 'delta_t' ? ` (TB vùng ${withUnit(b.mean, b.unit)})` : '';
    const verb = b.phi > 0 ? 'làm nóng thêm' : 'làm mát bớt';
    return {
      name: b.key, phi: b.phi, dir: b.phi > 0 ? 'hot' : 'cool',
      text: `${b.label} = ${withUnit(b.value, b.unit)}${meanTxt} → ${verb} ${num(Math.abs(b.phi), 2)} °C`,
    };
  });
  if (!out.lines.length) {
    out.lines.push({ name: '-', phi: 0, dir: 'none', text: `Không đặc trưng nào đóng góp đáng kể (mỗi cái dưới ${num(minPhi, 2)} °C).` });
  }
  const g = shapGroups(shap, { relative })[0];
  if (g && Math.abs(g.phi) >= minPhi) out.groupLine = `Nhóm đóng góp nhiều nhất: ${g.name} (${num(g.phi, 2, { sign: true })} °C).`;
  return out;
}

// ---------------------------------------------------------------- tự kiểm chứng
// Banner trạng thái từ meta.drift của /verification/summary
export function driftBanner(meta) {
  const d = (meta && meta.drift) || { status: 'insufficient' };
  const nPending = ((meta && meta.pending) || []).filter((x) => x.status === 'waiting').length;
  const pend = nPending ? ` ${nPending} lần chạy đang chờ ảnh Landsat mới để đối chiếu.` : '';
  const ratio = Number.isFinite(d.ratio_vs_reference) ? `${num((d.ratio_vs_reference - 1) * 100, 0, { sign: true })}% so với lúc kiểm thử` : null;
  if (d.status === 'ok') {
    return { tone: 'ok', title: 'Mô hình đang ổn định', text: `RMSE cuộn ${num(d.rolling_rmse, 2)} °C (${ratio}).${d.beats_persistence ? ' Vẫn tốt hơn mốc "giữ nguyên LST_t".' : ''}${pend}` };
  }
  if (d.status === 'watch') {
    return { tone: 'warn', title: 'Cần theo dõi', text: `RMSE cuộn ${num(d.rolling_rmse, 2)} °C, ${ratio}. Chưa đến ngưỡng huấn luyện lại.${pend}` };
  }
  if (d.status === 'retrain') {
    return { tone: 'bad', title: 'Nên huấn luyện lại mô hình', text: `RMSE cuộn ${num(d.rolling_rmse, 2)} °C, ${ratio}${d.beats_persistence === false ? ', không còn tốt hơn mốc "giữ nguyên LST_t"' : ''}.${pend}` };
  }
  return { tone: 'info', title: 'Chưa đủ dữ liệu để kết luận', text: `Cần thêm các lần chạy đã đối chiếu với ảnh Landsat thật (hiện ${d.n_runs ?? 0}).${pend}` };
}

// Dữ liệu cho biểu đồ RMSE chạy theo thời gian (headline: obs_rank = 1)
export function rollingChart(rolling, referenceRmse) {
  const rows = rolling || [];
  const labels = rows.map((r) => fmtDateShort(r.date_obs));
  const ref = Number.isFinite(referenceRmse) ? rows.map(() => referenceRmse) : null;
  return {
    labels,
    rmse: rows.map((r) => r.rmse ?? null),
    rolling: rows.map((r) => r.rolling_rmse ?? null),
    persistence: rows.map((r) => r.rolling_rmse_persistence ?? null),
    climatology: rows.map((r) => r.rolling_rmse_climatology ?? null),
    reference: ref,
    coverage: rows.map((r) => (Number.isFinite(r.rolling_coverage) ? r.rolling_coverage * 100 : null)),
    nominal: rows.map((r) => (Number.isFinite(r.nominal_coverage) ? r.nominal_coverage * 100 : null)),
  };
}

export const pairKey = (p) => `${p.date_t}|${p.date_obs}|${p.source}`;

export function parsePairKey(k) {
  const [date_t, date_obs, source] = String(k || '').split('|');
  return date_t && date_obs && source ? { date_t, date_obs, source } : null;
}

// Chọn cặp mặc định để vẽ bản đồ sai số: cặp mới nhất, ưu tiên 'stored' rồi rank 1
export function defaultPair(pairs) {
  if (!pairs || !pairs.length) return null;
  const sorted = [...pairs].sort((a, b) => String(b.date_obs).localeCompare(String(a.date_obs))
    || ((a.obs_rank ?? 9) - (b.obs_rank ?? 9)) || (a.source === 'stored' ? -1 : 1));
  return sorted[0];
}

// ---------------------------------------------------------------- bảng điểm gọn {columns, rows} -> mảng cột (nhanh và nhẹ bộ nhớ cho 10^5 ô)
// Cột số: Float64Array (null -> NaN); cột cờ: Uint8Array; cột chữ: mảng thường.
const NUM_COLS = ['lon', 'lat', 'LST_t', 'pred', 'lo', 'hi', 'LST_pred', 'LST_lo', 'LST_hi', 'LST_obs', 'error'];
const FLAG_COLS = ['has_data', 'oor', 'in_interval'];

export function columnar(payload) {
  const columns = (payload && payload.columns) || [];
  const rows = (payload && payload.rows) || [];
  const n = rows.length;
  const out = { n };
  columns.forEach((name, j) => {
    if (NUM_COLS.includes(name)) {
      const a = new Float64Array(n);
      for (let i = 0; i < n; i += 1) { const v = rows[i][j]; a[i] = v === null || v === undefined ? NaN : v; }
      out[name] = a;
    } else if (FLAG_COLS.includes(name)) {
      const a = new Uint8Array(n);
      for (let i = 0; i < n; i += 1) a[i] = rows[i][j] ? 1 : 0;
      out[name] = a;
    } else {
      const a = new Array(n);
      for (let i = 0; i < n; i += 1) a[i] = rows[i][j];
      out[name] = a;
    }
  });
  return out;
}

// Độ rộng khoảng tin cậy từng ô (NaN nếu thiếu)
export function widths(cells) {
  const w = new Float64Array(cells.n);
  for (let i = 0; i < cells.n; i += 1) w[i] = cells.hi[i] - cells.lo[i];
  return w;
}

// Thống kê tóm tắt một lưới dự báo (chỉ tính ô có dữ liệu)
export function gridStats(cells) {
  const pred = []; const wid = [];
  let nWith = 0; let nOor = 0;
  for (let i = 0; i < cells.n; i += 1) {
    if (cells.has_data[i]) {
      nWith += 1;
      if (Number.isFinite(cells.pred[i])) pred.push(cells.pred[i]);
      const w = cells.hi[i] - cells.lo[i];
      if (Number.isFinite(w)) wid.push(w);
      if (cells.oor && cells.oor[i]) nOor += 1;
    }
  }
  return {
    n: cells.n, nWith, nNoData: cells.n - nWith, nOor,
    meanPred: mean(pred), minPred: quantile(pred, 0), maxPred: quantile(pred, 1), p05: quantile(pred, 0.05), p95: quantile(pred, 0.95),
    meanWidth: mean(wid), medianWidth: quantile(wid, 0.5), p95Width: quantile(wid, 0.95),
  };
}
