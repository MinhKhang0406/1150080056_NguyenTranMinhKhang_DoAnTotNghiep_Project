// Test API Nhóm 3 trên dữ liệu mẫu trong schema tạm (cần LST_DB_URL; không có thì bỏ qua) + kiểm tra HỢP ĐỒNG với openapi.yaml.
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');
const YAML = require('yaml');
const Ajv2020 = require('ajv/dist/2020');
const fx = require('./fixtures');
const { startServer } = require('./helpers');

const spec = YAML.parse(fs.readFileSync(path.join(__dirname, '..', 'openapi.yaml'), 'utf8'));
const SKIP = fx.dbUrl() ? false : 'đặt LST_DB_URL (hoặc TEST_DB_URL) để chạy test CSDL';

// ---------------------------------------------------------------- ajv: mọi schema trong spec phải biên dịch được ($ref đúng)
const ajv = new Ajv2020({ strict: false, allErrors: true, validateFormats: false });
ajv.addSchema({ $id: 'spec.json', components: spec.components });
const rewrite = (schema) => JSON.parse(JSON.stringify(schema).replace(/"#\/components\//g, '"spec.json#/components/'));
const validators = new Map();
function validatorFor(p, status, mime = 'application/json') {
    const key = `${p}|${status}|${mime}`;
    if (!validators.has(key)) {
        const resp = spec.paths[p].get.responses[status];
        const resolved = resp && resp.$ref ? spec.components.responses[resp.$ref.split('/').pop()] : resp;
        const content = resolved && resolved.content && resolved.content[mime];
        validators.set(key, content ? ajv.compile(rewrite(content.schema)) : null);
    }
    return validators.get(key);
}

test('spec: mọi schema/response biên dịch được và $ref không đứt', () => {
    let n = 0;
    for (const [p, item] of Object.entries(spec.paths)) {
        for (const [status, resp] of Object.entries(item.get.responses)) {
            const resolved = resp.$ref ? spec.components.responses[resp.$ref.split('/').pop()] : resp;
            for (const mime of Object.keys((resolved && resolved.content) || {})) {
                if (mime === 'application/json') { assert.ok(validatorFor(p, status, mime), `${p} ${status}`); n++; }
            }
        }
    }
    assert.ok(n > 30, `chỉ biên dịch được ${n} schema`);
});

// ---------------------------------------------------------------- phần cần CSDL
let ctx = null;
let srv = null;
const contractLog = [];

test.before(async () => {
    ctx = await fx.setup();
    if (ctx) srv = await startServer(ctx.pool);
});
test.after(async () => {
    if (srv) await srv.close();
    if (ctx) await ctx.teardown();
});

// Gọi một route, xác nhận mã trả về nằm trong spec và thân khớp schema của đúng mã đó
async function call(p, specPath, expectStatus) {
    const r = await srv.get(p);
    if (expectStatus !== undefined) assert.equal(r.status, expectStatus, `${p} -> ${r.status} ${r.text.slice(0, 200)}`);
    const documented = spec.paths[specPath].get.responses[String(r.status)];
    assert.ok(documented, `${specPath}: mã ${r.status} không có trong spec (${r.text.slice(0, 150)})`);
    if (r.json) {
        const v = validatorFor(specPath, String(r.status));
        assert.ok(v, `${specPath} ${r.status}: spec không có schema JSON`);
        assert.ok(v(r.json), `${specPath} ${r.status} sai hợp đồng: ${JSON.stringify(v.errors).slice(0, 600)}`);
        contractLog.push(`${specPath} ${r.status}`);
    }
    return r;
}
const col = (body, name) => body.columns.indexOf(name);

test('GET /api/forecast/runs', { skip: SKIP }, async () => {
    const r = await call('/api/forecast/runs', '/api/forecast/runs', 200);
    assert.deepEqual(r.json.runs.map((x) => x.date_t), fx.RUNS);
    assert.equal(r.json.latest, '2026-10-30');
    assert.deepEqual(r.json.runs[1].deltas, fx.DELTAS);
    assert.equal(r.json.runs[1].n_cells, 6);
    assert.equal(r.json.runs[1].n_with_data, 5);
    assert.equal(r.json.runs[1].has_shap, true);
    assert.equal(r.json.runs[0].has_shap, false);
    assert.equal(r.json.cell_size_m, 1500.4);
    // lần 10-30 có hai cặp stored/rematched cho cùng ngày quan sát
    assert.equal(r.json.runs[1].verified.length, 2);
    assert.ok(r.headers.get('cache-control').includes('max-age=300'));
});

test('GET /api/forecast/points: mặc định = lần mới nhất, δt nhỏ nhất', { skip: SKIP }, async () => {
    const r = await call('/api/forecast/points', '/api/forecast/points', 200);
    assert.equal(r.json.used.date_t, '2026-10-30');
    assert.equal(r.json.used.delta_t, 1);
    assert.equal(r.json.used.date_forecast, '2026-10-31');
    assert.equal(r.json.n, 6);
    assert.deepEqual(r.json.reasons, { no_lst_t: 1 });
    assert.deepEqual(r.json.columns, ['point_id', 'lon', 'lat', 'ADM2_NAME', 'has_data', 'reason', 'LST_t', 'pred', 'lo', 'hi', 'oor']);
});

test('GET /api/forecast/points: chọn δt gần nhất và ô không có dữ liệu', { skip: SKIP }, async () => {
    const r = await call('/api/forecast/points?date_t=2026-10-25&delta_t=6', '/api/forecast/points', 200);
    assert.equal(r.json.used.delta_t, 8); // |8−6| < |1−6|
    assert.equal(r.json.requested.delta_t, 6);
    const nodata = r.json.rows.find((row) => row[col(r.json, 'point_id')] === fx.NO_DATA_POINT);
    assert.equal(nodata[col(r.json, 'has_data')], false);
    assert.equal(nodata[col(r.json, 'reason')], 'no_lst_t');
    assert.equal(nodata[col(r.json, 'pred')], null);
    const oor = r.json.rows.find((row) => row[col(r.json, 'point_id')] === fx.OOR_POINT);
    assert.equal(oor[col(r.json, 'oor')], true);
    // khoảng tin cậy bao quanh dự báo
    for (const row of r.json.rows.filter((x) => x[col(r.json, 'has_data')])) {
        assert.ok(row[col(r.json, 'lo')] < row[col(r.json, 'pred')] && row[col(r.json, 'pred')] < row[col(r.json, 'hi')]);
    }
});

test('GET /api/forecast/points: tham số sai -> 400, ngày không có -> 404', { skip: SKIP }, async () => {
    for (const q of ['date_t=2026-13-45', 'date_t=abc', 'delta_t=abc', 'delta_t=-1', 'delta_t=999', 'date_t=2026-10-30&delta_t=1;DROP']) {
        const r = await call(`/api/forecast/points?${q}`, '/api/forecast/points', 400);
        assert.equal(r.json.status, 'error');
    }
    const r = await call('/api/forecast/points?date_t=2025-01-01', '/api/forecast/points', 404);
    assert.equal(r.json.status, 'not_found');
    // tham số rỗng = bỏ trống
    await call('/api/forecast/points?date_t=&delta_t=', '/api/forecast/points', 200);
});

test('GET /api/forecast/shap: cộng phi + base_value = dự báo; sắp theo |phi|', { skip: SKIP }, async () => {
    const r = await call('/api/forecast/shap?point_id=2&date_t=2026-10-30&delta_t=8', '/api/forecast/shap', 200);
    const sum = r.json.features.reduce((a, f) => a + f.phi, 0);
    assert.ok(Math.abs(r.json.base_value + sum - r.json.point.pred) < 0.01, 'tính cộng được vỡ');
    assert.ok(Math.abs(r.json.pred_check - r.json.point.pred) < 0.01);
    assert.equal(r.json.features[0].name, 'Solar'); // |+1.0| lớn nhất
    assert.ok(r.json.features.every((f) => Number.isFinite(f.mean_phi)), 'thiếu mean_phi cho chế độ "so với ô trung bình"');
    const abs = r.json.features.map((f) => Math.abs(f.phi));
    assert.deepEqual([...abs].sort((a, b) => b - a), abs);
    assert.equal(r.json.features.length, fx.FEATURES.length);
    assert.equal(r.json.point.ADM2_NAME, 'Quan 1');
    // tổng theo nhóm cũng khớp
    assert.ok(Math.abs(r.json.groups.reduce((a, g) => a + g.phi, 0) - sum) < 0.01);
    assert.match(r.json.meta.note, /không phải nhân quả/);
});

test('GET /api/forecast/shap: lỗi và thiếu', { skip: SKIP }, async () => {
    await call('/api/forecast/shap', '/api/forecast/shap', 400);
    await call('/api/forecast/shap?point_id=-1', '/api/forecast/shap', 400);
    await call('/api/forecast/shap?point_id=abc', '/api/forecast/shap', 400);
    const nodata = await call(`/api/forecast/shap?point_id=${fx.NO_DATA_POINT}&date_t=2026-10-30&delta_t=8`, '/api/forecast/shap', 404);
    assert.equal(nodata.json.status, 'not_found');
    const old = await call('/api/forecast/shap?point_id=1&date_t=2026-10-25', '/api/forecast/shap', 404); // lần cũ không có SHAP
    assert.equal(old.json.status, 'not_found');
});

test('GET /api/forecast/shap/summary', { skip: SKIP }, async () => {
    const r = await call('/api/forecast/shap/summary?delta_t=8', '/api/forecast/shap/summary', 200);
    assert.equal(r.json.used.delta_t, 8);
    assert.equal(r.json.data.length, fx.FEATURES.length);
});

test('GET /api/forecast/verification/summary: RMSE theo thời gian + drift + pending', { skip: SKIP }, async () => {
    const r = await call('/api/forecast/verification/summary', '/api/forecast/verification/summary', 200);
    assert.equal(r.json.meta.drift.status, 'ok');
    assert.equal(r.json.meta.drift.retrain_recommended, false);
    assert.equal(r.json.meta.drift.beats_persistence, true);
    assert.equal(r.json.meta.reference_rmse, 2.4);
    assert.equal(r.json.meta.pending[0].status, 'waiting');
    assert.equal(r.json.rolling.length, 2);
    assert.ok(r.json.rolling[0].date_obs < r.json.rolling[1].date_obs, 'chuỗi phải xếp theo thời gian');
    assert.equal(r.json.rolling[1].rolling_rmse, 1.96);
    // cặp bị bỏ vẫn có mặt kèm lý do
    const skipped = r.json.runs.find((x) => x.status === 'skipped_low_obs');
    assert.ok(skipped && skipped.msg);
    assert.equal(skipped.rmse, null);
});

test('GET /api/forecast/verification/pairs|cells|districts', { skip: SKIP }, async () => {
    const pairs = await call('/api/forecast/verification/pairs', '/api/forecast/verification/pairs', 200);
    assert.equal(pairs.json.pairs.length, 2); // (rematched, stored) cho cặp 10-30 -> 11-04
    // mặc định ưu tiên nguồn stored
    const cells = await call('/api/forecast/verification/cells', '/api/forecast/verification/cells', 200);
    assert.equal(cells.json.used.source, 'stored');
    assert.equal(cells.json.n, 5);
    const e = col(cells.json, 'error');
    const pred = col(cells.json, 'LST_pred');
    const obs = col(cells.json, 'LST_obs');
    for (const row of cells.json.rows) assert.ok(Math.abs(row[e] - (row[pred] - row[obs])) < 0.02, 'error = dự báo − quan sát');
    const re = await call('/api/forecast/verification/cells?source=rematched&date_t=2026-10-30&date_obs=2026-11-04', '/api/forecast/verification/cells', 200);
    assert.equal(re.json.used.source, 'rematched');
    await call('/api/forecast/verification/cells?date_obs=2020-01-01', '/api/forecast/verification/cells', 404);
    await call('/api/forecast/verification/cells?source=bogus', '/api/forecast/verification/cells', 400);
    await call('/api/forecast/verification/cells?date_t=2026-02-30', '/api/forecast/verification/cells', 400);
    const d = await call('/api/forecast/verification/districts', '/api/forecast/verification/districts', 200);
    assert.equal(d.json.data.length, 2);
    await call('/api/forecast/verification/districts?source=nope', '/api/forecast/verification/districts', 400);
});

test('GET /api/forecast/tiles: 501 khi không có PostGIS/geometry, 400 khi z/x/y sai', { skip: SKIP }, async () => {
    await call('/api/forecast/tiles/abc/1/1.pbf', '/api/forecast/tiles/{z}/{x}/{y}.pbf', 400);
    const r = await srv.get('/api/forecast/tiles/10/800/500.pbf');
    // Fixture không có cột geometry -> 501. (Trên DB có PostGIS + geometry sẽ là 200/204 — không kiểm ở đây.)
    assert.ok([200, 204, 501].includes(r.status), `mã ${r.status}`);
    if (r.status === 501) assert.equal(r.json.status, 'unsupported');
});

test('GET /api/meta và huy hiệu: dữ liệu mới -> xanh', { skip: SKIP }, async () => {
    const r = await call('/api/meta', '/api/meta', 200);
    assert.equal(r.json.data.freshness, 'fresh');
    assert.equal(r.json.data.data_age_days, 3);
    assert.equal(r.json.data.cell_size_m, 1500.4);
    assert.equal(r.json.data.retrain_recommended, false);
    const b = await srv.get('/api/badge/data-updated.svg');
    assert.equal(b.status, 200);
    assert.ok(b.text.includes(r.json.data.observed_until));
    assert.ok(b.text.includes('#2ea44f'));
});

test('GET /api/health: có DB -> ok', { skip: SKIP }, async () => {
    const r = await call('/api/health', '/api/health', 200);
    assert.equal(r.json.status, 'ok');
});

test('bảng thiếu -> 404 missing kèm gợi ý (không phải 500)', { skip: SKIP }, async () => {
    // schema tạm không có bảng Nhóm 2 -> các route urban phải báo 'missing'
    const r = await call('/api/urban/hotspot/points', '/api/urban/hotspot/points', 404);
    assert.equal(r.json.status, 'missing');
    assert.match(r.json.hint, /17_hotspot_gi\.py/);
    const s = await call('/api/urban/status', '/api/urban/status', 200);
    assert.equal(s.json.groups.hotspot, false);
    await call('/api/urban/suhii/district-series', '/api/urban/suhii/district-series', 400); // thiếu district
});

test('nén gzip: phản hồi lớn giảm kích thước khi trình duyệt cho phép', { skip: SKIP }, async () => {
    // Node fetch tự gửi Accept-Encoding và giải nén; dùng http thô để đo byte truyền thật.
    // Dùng openapi.json (~30 KB) vì `compression` bỏ qua thân < 1 KB.
    const http = require('http');
    const url = new URL(`${srv.base}/api/openapi.json`);
    const size = (enc) => new Promise((resolve, reject) => {
        http.get(url, { headers: { 'Accept-Encoding': enc } }, (res) => {
            let n = 0;
            res.on('data', (c) => { n += c.length; });
            res.on('end', () => resolve({ n, encoding: res.headers['content-encoding'] || 'identity' }));
        }).on('error', reject);
    });
    const raw = await size('identity');
    const gz = await size('gzip');
    assert.equal(raw.encoding, 'identity');
    assert.equal(gz.encoding, 'gzip');
    assert.ok(gz.n < raw.n * 0.35, `gzip ${gz.n} B so với ${raw.n} B`);
});

test('ETag: gửi lại If-None-Match -> 304', { skip: SKIP }, async () => {
    const first = await srv.get('/api/forecast/runs');
    const etag = first.headers.get('etag');
    assert.ok(etag);
    // fetch() của Node tự thêm `Cache-Control: no-cache` khi có If-None-Match (làm Express coi là không còn "tươi"),
    // nên dùng http thô như trình duyệt/CDN thật khi xác nhận lại bản đã lưu.
    const http = require('http');
    const status = await new Promise((resolve, reject) => {
        http.get(`${srv.base}/api/forecast/runs`, { headers: { 'If-None-Match': etag } }, (res) => { res.resume(); res.on('end', () => resolve(res.statusCode)); }).on('error', reject);
    });
    assert.equal(status, 304);
});

test('hợp đồng: đã kiểm bao nhiêu phản hồi', { skip: SKIP }, () => {
    assert.ok(new Set(contractLog).size >= 15, `chỉ kiểm ${new Set(contractLog).size} cặp (path, mã)`);
});
