// Test logic thuần của trang /du-bao (không cần trình duyệt): node --test test/forecastLogic.test.js
import test from 'node:test';
import assert from 'node:assert/strict';
import * as L from '../src/forecast/forecastLogic.js';

const approx = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) <= eps, `${a} != ${b}`);

test('num/fmtDate/addDays', () => {
  assert.equal(L.num(1.234, 1), '1.2');
  assert.equal(L.num(-0.004, 2), '0.00'); // không in "−0.00"
  assert.equal(L.num(-1.5, 1), '−1.5');
  assert.equal(L.num(2, 1, { sign: true }), '+2.0');
  assert.equal(L.num(null), '—');
  assert.equal(L.fmtDate('2026-11-04'), '04/11/2026');
  assert.equal(L.fmtDateShort('2026-11-04'), '04/11');
  assert.equal(L.fmtDate(undefined), '—');
  assert.equal(L.addDays('2026-10-30', 8), '2026-11-07');
  assert.equal(L.addDays('2026-12-30', 5), '2027-01-04');
  assert.equal(L.addDays('xyz', 1), null);
  assert.equal(L.smartNum(289.717), '290');
  assert.equal(L.smartNum(25.66), '25.7');
  assert.equal(L.smartNum(0.292), '0.29');
});

test('quantile / niceDomain', () => {
  const v = [1, 2, 3, 4, 5];
  approx(L.quantile(v, 0), 1);
  approx(L.quantile(v, 0.5), 3);
  approx(L.quantile(v, 0.25), 2);
  approx(L.quantile(v, 1), 5);
  assert.ok(Number.isNaN(L.quantile([], 0.5)));
  assert.ok(Number.isNaN(L.quantile([null, NaN], 0.5)));
  const [lo, hi] = L.niceDomain([30.1, 30.2, 36.7, 36.9, 33], { lowQ: 0, highQ: 1, step: 0.5 });
  assert.deepEqual([lo, hi], [30, 37]);
  const [a, b] = L.niceDomain([33, 33, 33], { minSpan: 2 });
  assert.ok(b - a >= 2);
  assert.deepEqual(L.niceDomain([]), [0, 1]);
});

test('nearestDelta: gần nhất, hoà -> nhỏ hơn, rỗng -> null', () => {
  assert.equal(L.nearestDelta([1, 4, 8, 16], 8), 8);
  assert.equal(L.nearestDelta([1, 4, 8, 16], 7), 8);
  assert.equal(L.nearestDelta([1, 4, 8, 16], 6), 4); // |4-6| = |8-6| -> nhỏ hơn
  assert.equal(L.nearestDelta([1, 4, 8, 16], 100), 16);
  assert.equal(L.nearestDelta([4, 8], null), 4);
  assert.equal(L.nearestDelta([], 3), null);
});

test('runIndex / headlineVerification', () => {
  const runs = [{ date_t: 'a' }, { date_t: 'b' }, { date_t: 'c' }];
  assert.equal(L.runIndex(runs, 'b'), 1);
  assert.equal(L.runIndex(runs, 'zzz'), 2);
  assert.equal(L.runIndex([], 'x'), -1);
  const run = { verified: [
    { date_obs: '2026-11-13', obs_rank: 2, source: 'stored', rmse: 4 },
    { date_obs: '2026-11-04', obs_rank: 1, source: 'rematched', rmse: 2 },
    { date_obs: '2026-11-04', obs_rank: 1, source: 'stored', rmse: 3 },
  ] };
  const h = L.headlineVerification(run);
  assert.equal(h.obs_rank, 1);
  assert.equal(h.source, 'stored');
  assert.equal(L.headlineVerification({ verified: [] }), null);
});

test('reasonList / reasonText', () => {
  const l = L.reasonList({ no_s2: 85, no_lst_t: 1116 });
  assert.equal(l[0].reason, 'no_lst_t');
  assert.match(l[0].text, /Landsat/);
  assert.equal(L.reasonText('lạ'), L.REASON_TEXT.unknown);
});

test('makeCellIndex: bấm trong ô -> đúng ô; ngoài ô -> -1; ô sát nhau', () => {
  // lưới 1 km: 5x5 ô quanh (106.7, 10.8)
  const kLon = 111320 * Math.cos((10.8 * Math.PI) / 180);
  const lons = []; const lats = [];
  for (let i = 0; i < 5; i += 1) for (let j = 0; j < 5; j += 1) { lons.push(106.7 + (i * 1000) / kLon); lats.push(10.8 + (j * 1000) / 111320); }
  const idx = L.makeCellIndex(lons, lats, 1000);
  // đúng tâm
  for (let k = 0; k < lons.length; k += 1) assert.equal(idx.at(lons[k], lats[k]), k);
  // lệch 400 m (trong ô) vẫn trúng
  assert.equal(idx.at(lons[12] + 400 / kLon, lats[12] - 400 / 111320), 12);
  // lệch 600 m theo một trục -> rơi sang ô kề
  assert.equal(idx.at(lons[12] + 600 / kLon, lats[12]), 17);
  // xa hẳn -> không có ô
  assert.equal(idx.at(106.9, 10.8), -1);
  assert.equal(idx.at(lons[0] - 800 / kLon, lats[0]), -1); // ngoài rìa lưới (ô trống bên ngoài)
});

test('makeCellIndex: 50k ô vẫn truy vấn nhanh', () => {
  const n = 50000; const lons = new Float64Array(n); const lats = new Float64Array(n);
  for (let i = 0; i < n; i += 1) { lons[i] = 106 + (i % 250) * 0.009; lats[i] = 10 + Math.floor(i / 250) * 0.009; }
  const idx = L.makeCellIndex(lons, lats, 1000);
  const t0 = performance.now();
  let hit = 0;
  for (let q = 0; q < 20000; q += 1) if (idx.at(lons[q * 2], lats[q * 2]) >= 0) hit += 1;
  assert.equal(hit, 20000);
  assert.ok(performance.now() - t0 < 500);
});

// ---- SHAP
const shap = {
  point: { pred: 36.54, lo: 33.17, hi: 39.0 },
  base_value: 34.471,
  features: [
    { name: 'Solar', label: 'Bức xạ mặt trời (ERA5)', unit: 'W/m²', group: 'Thời tiết (ERA5)', value: 289.717, mean_value: 289.717, phi: 0.854, mean_phi: 0.905 },
    { name: 'NDVI', label: 'Độ xanh (NDVI)', unit: null, group: 'Thảm phủ / đô thị', value: 0.292, mean_value: 0.465, phi: 0.445, mean_phi: 0.057 },
    { name: 'NDBI', label: 'Mức xây dựng (NDBI)', unit: null, group: 'Thảm phủ / đô thị', value: 0.256, mean_value: 0.077, phi: -0.146, mean_phi: -0.02 },
    { name: 'delta_t', label: 'Khoảng dự báo δt', unit: 'ngày', group: 'Khoảng dự báo', value: 8, mean_value: 8, phi: 0.171, mean_phi: 0.171 },
    { name: 'Wind', label: 'Gió', unit: 'm/s', group: 'Thời tiết (ERA5)', value: 1.7, mean_value: 1.7, phi: 0.054, mean_phi: 0.044 },
    { name: 'NDWI', label: 'NDWI', unit: null, group: 'Thảm phủ / đô thị', value: -0.1, mean_value: -0.16, phi: 0.0004, mean_phi: 0.0002 },
  ],
};
const sumPhi = shap.features.reduce((a, f) => a + f.phi, 0);

test('shapBars: cộng tính đúng ở cả hai chế độ, không mất đặc trưng nào khi gom', () => {
  for (const relative of [false, true]) {
    for (const maxBars of [2, 4, 99]) {
      const w = L.shapBars(shap, { relative, maxBars });
      approx(w.pred, 34.471 + sumPhi, 1e-9); // đích luôn là dự báo của mô hình
      const last = w.bars[w.bars.length - 1];
      if (maxBars >= shap.features.length) approx(last.end, w.pred, 1e-9);
      // chuỗi thác nước liền mạch
      let cur = w.base;
      for (const b of w.bars) { approx(b.start, cur, 1e-9); cur = b.end; }
      assert.ok(w.min <= Math.min(w.base, w.pred) + 1e-12 && w.max >= Math.max(w.base, w.pred) - 1e-12);
    }
  }
});

test('shapBars: gom phần còn lại để tổng vẫn khớp; bỏ qua phần còn lại gần 0', () => {
  const w = L.shapBars(shap, { relative: false, maxBars: 3 });
  assert.equal(w.bars.length, 4);
  assert.equal(w.bars[3].other, true);
  assert.match(w.bars[3].label, /còn lại \(3\)/);
  approx(w.bars[3].end, w.pred, 1e-9);
  const tiny = { ...shap, features: shap.features.slice(0, 2).concat([{ ...shap.features[5] }]) };
  const w2 = L.shapBars(tiny, { relative: false, maxBars: 2 });
  assert.ok(!w2.bars.some((b) => b.other)); // |tổng phần còn lại| < 0.0005
});

test('shapBars relative: base = base_value + Σ mean_phi; thiếu mean_phi -> tự về absolute', () => {
  const w = L.shapBars(shap, { relative: true });
  approx(w.base, 34.471 + shap.features.reduce((a, f) => a + f.mean_phi, 0), 1e-9);
  assert.equal(w.mode, 'relative');
  assert.equal(w.bars[0].key, 'NDVI'); // |0.445−0.057| lớn nhất sau khi trừ trung bình
  const noMean = { ...shap, features: shap.features.map((f) => ({ ...f, mean_phi: null })) };
  const a = L.shapBars(noMean, { relative: true });
  assert.equal(a.mode, 'absolute');
  assert.equal(a.canRelative, false);
  approx(a.base, 34.471);
});

test('shapGroups: tổng nhóm = tổng đặc trưng', () => {
  const g = L.shapGroups(shap, { relative: false });
  approx(g.reduce((a, x) => a + x.phi, 0), sumPhi, 1e-9);
  assert.equal(g[0].name, 'Thời tiết (ERA5)');
  const r = L.shapGroups(shap, { relative: true });
  assert.equal(r[0].name, 'Thảm phủ / đô thị'); // sau khi trừ trung bình, thảm phủ nổi lên
});

test('reasonSentences: tiếng Việt, đúng dấu, có cảnh báo không-nhân-quả', () => {
  const rel = L.reasonSentences(shap, { relative: true });
  assert.match(rel.headline, /nóng hơn ô trung bình/);
  assert.match(rel.lines[0].text, /NDVI/);
  assert.match(rel.lines[0].text, /TB vùng 0\.47/);
  assert.match(rel.lines[0].text, /làm nóng thêm/);
  assert.ok(rel.lines.some((l) => l.dir === 'cool'), 'NDBI thấp hơn ô trung bình phải xuất hiện là yếu tố làm mát');
  assert.match(rel.caveat, /không phải nguyên nhân/);
  const abs = L.reasonSentences(shap, { relative: false });
  assert.match(abs.headline, /điểm xuất phát/);
  assert.match(abs.lines[0].text, /Bức xạ mặt trời/);
  assert.match(abs.lines[0].text, /290 W\/m²/);
  assert.ok(abs.lines.length <= 4);
  assert.match(abs.groupLine, /Thời tiết \(ERA5\)/);
});

test('reasonSentences: ô điển hình (mọi |φ − mean| nhỏ) -> nói rõ không có gì nổi bật', () => {
  const flat = { ...shap, features: shap.features.map((f) => ({ ...f, phi: f.mean_phi })) };
  const r = L.reasonSentences(flat, { relative: true });
  assert.equal(r.lines.length, 1);
  assert.match(r.lines[0].text, /Không đặc trưng nào đóng góp đáng kể/);
  assert.match(r.headline, /gần như bằng ô trung bình/);
});

test('reasonSentences: ô mát hơn trung bình', () => {
  const cool = { ...shap, features: shap.features.map((f) => (f.name === 'NDVI' ? { ...f, phi: -0.6, value: 0.7 } : f)) };
  const r = L.reasonSentences(cool, { relative: true });
  assert.match(r.headline, /mát hơn ô trung bình/);
  assert.match(r.lines[0].text, /làm mát bớt/);
});

// ---- tự kiểm chứng
test('driftBanner: bốn trạng thái + chờ ảnh', () => {
  const pending = [{ status: 'waiting' }, { status: 'expired' }];
  const ok = L.driftBanner({ drift: { status: 'ok', rolling_rmse: 2.44, ratio_vs_reference: 1.014, beats_persistence: true }, pending });
  assert.equal(ok.tone, 'ok');
  assert.match(ok.text, /2\.44/);
  assert.match(ok.text, /\+1%/);
  assert.match(ok.text, /1 lần chạy đang chờ/);
  const watch = L.driftBanner({ drift: { status: 'watch', rolling_rmse: 2.9, ratio_vs_reference: 1.2 }, pending: [] });
  assert.equal(watch.tone, 'warn');
  const bad = L.driftBanner({ drift: { status: 'retrain', rolling_rmse: 3.4, ratio_vs_reference: 1.4, beats_persistence: false }, pending: [] });
  assert.equal(bad.tone, 'bad');
  assert.match(bad.text, /không còn tốt hơn/);
  const none = L.driftBanner({ drift: { status: 'insufficient', n_runs: 1 }, pending: [] });
  assert.equal(none.tone, 'info');
  assert.equal(L.driftBanner(null).tone, 'info');
});

test('rollingChart: chuỗi cùng độ dài, hằng tham chiếu, độ phủ ra %', () => {
  const rows = [
    { date_obs: '2026-10-30', rmse: 1.8, rolling_rmse: 1.8, rolling_rmse_persistence: 3.6, rolling_rmse_climatology: 2.3, rolling_coverage: 0.8, nominal_coverage: 0.9 },
    { date_obs: '2026-11-04', rmse: 2.1, rolling_rmse: 1.96, rolling_rmse_persistence: null, rolling_rmse_climatology: 2.5, rolling_coverage: null, nominal_coverage: 0.9 },
  ];
  const c = L.rollingChart(rows, 2.4);
  assert.deepEqual(c.labels, ['30/10', '04/11']);
  assert.deepEqual(c.reference, [2.4, 2.4]);
  assert.deepEqual(c.persistence, [3.6, null]);
  approx(c.coverage[0], 80);
  assert.equal(c.coverage[1], null);
  assert.equal(L.rollingChart(rows, null).reference, null);
  assert.deepEqual(L.rollingChart([], 2).labels, []);
});

test('pairKey/parsePairKey/defaultPair', () => {
  const p = { date_t: '2026-10-30', date_obs: '2026-11-04', source: 'stored' };
  assert.deepEqual(L.parsePairKey(L.pairKey(p)), p);
  assert.equal(L.parsePairKey('x|y'), null);
  assert.equal(L.parsePairKey(null), null);
  const d = L.defaultPair([
    { date_t: 'a', date_obs: '2026-11-13', source: 'rematched', obs_rank: 2 },
    { date_t: 'b', date_obs: '2026-11-13', source: 'rematched', obs_rank: 1 },
    { date_t: 'c', date_obs: '2026-11-04', source: 'stored', obs_rank: 1 },
  ]);
  assert.equal(d.date_t, 'b'); // mới nhất, rank 1
  assert.equal(L.defaultPair([]), null);
});

test('columnar: kiểu cột, null -> NaN, cờ -> 0/1; widths & gridStats chỉ tính ô có dữ liệu', () => {
  const payload = {
    columns: ['point_id', 'lon', 'lat', 'ADM2_NAME', 'has_data', 'reason', 'LST_t', 'pred', 'lo', 'hi', 'oor'],
    rows: [
      [0, 106.1, 10.1, 'A', true, 'ok', 30, 33, 31.5, 34.5, false],
      [1, 106.2, 10.1, 'A', true, 'ok', 31, 35, 33, 38, true],
      [2, 106.3, 10.1, 'B', false, 'no_lst_t', null, null, null, null, false],
    ],
    n: 3,
  };
  const c = L.columnar(payload);
  assert.equal(c.n, 3);
  assert.ok(c.pred instanceof Float64Array && Number.isNaN(c.pred[2]));
  assert.ok(c.has_data instanceof Uint8Array);
  assert.deepEqual([...c.has_data], [1, 1, 0]);
  assert.deepEqual([...c.oor], [0, 1, 0]);
  assert.deepEqual(c.ADM2_NAME, ['A', 'A', 'B']);
  assert.deepEqual(c.reason, ['ok', 'ok', 'no_lst_t']);
  const w = L.widths(c);
  approx(w[0], 3); approx(w[1], 5); assert.ok(Number.isNaN(w[2]));
  const s = L.gridStats(c);
  assert.equal(s.nWith, 2); assert.equal(s.nNoData, 1); assert.equal(s.nOor, 1);
  approx(s.meanPred, 34); approx(s.meanWidth, 4); approx(s.medianWidth, 4);
  const empty = L.columnar({ columns: [], rows: [] });
  assert.equal(empty.n, 0);
});
