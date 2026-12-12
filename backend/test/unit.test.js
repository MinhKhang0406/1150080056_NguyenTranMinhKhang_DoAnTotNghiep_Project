// Test KHÔNG cần CSDL: hàm thuần của apiKit/metaRoutes, /api/health khi DB sập, /api/openapi.json, /api/docs.
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const kit = require('../apiKit');
const { ageDays, freshness, badgeSvg } = require('../metaRoutes');
const { startServer, deadPool } = require('./helpers');

test('pickDate: chỉ nhận ngày có thật theo lịch', () => {
    assert.equal(kit.pickDate('2026-10-30'), '2026-10-30');
    assert.equal(kit.pickDate('2024-02-29'), '2024-02-29'); // năm nhuận
    assert.equal(kit.pickDate('2026-02-29'), null);
    assert.equal(kit.pickDate('2026-13-01'), null);
    assert.equal(kit.pickDate('2026-1-5'), null);
    assert.equal(kit.pickDate(undefined), null);
    assert.equal(kit.pickDate(['2026-10-30', '2026-10-31']), null); // ?date_t=a&date_t=b
    assert.equal(kit.pickDate("2026-10-30'; DROP TABLE x;--"), null);
});

test('pickNumber / pickInt: biên và dữ liệu rác', () => {
    assert.equal(kit.pickNumber('8', 0, 365), 8);
    assert.equal(kit.pickNumber('0.5', 0, 365), 0.5);
    assert.equal(kit.pickNumber('-1', 0, 365), null);
    assert.equal(kit.pickNumber('366', 0, 365), null);
    assert.equal(kit.pickNumber('abc'), null);
    assert.equal(kit.pickNumber(''), null);
    assert.equal(kit.pickNumber('Infinity'), null);
    assert.equal(kit.pickNumber(undefined), null);
    assert.equal(kit.pickInt('12'), 12);
    assert.equal(kit.pickInt('1.5'), null);
    assert.equal(kit.pickInt('-3'), null);
});

test('pickEnum: giá trị lạ -> mặc định', () => {
    assert.equal(kit.pickEnum('dry', ['all', 'dry'], 'all'), 'dry');
    assert.equal(kit.pickEnum('x', ['all', 'dry'], 'all'), 'all');
    assert.equal(kit.pickEnum(undefined, ['all', 'dry'], null), null);
});

test('sel: đặt cột trong ngoặc kép (cột có chữ hoa)', () => {
    assert.equal(kit.sel(['point_id', 'ADM2_NAME']), '"point_id", "ADM2_NAME"');
});

test('compact: làm tròn và giữ thứ tự cột', () => {
    const out = kit.compact({ rows: [{ lon: 106.123456789, lat: 10.1, pred: 33.456789, n: 3 }] }, ['lon', 'lat', 'pred', 'n'], { pred: 2 });
    assert.deepEqual(out.columns, ['lon', 'lat', 'pred', 'n']);
    assert.deepEqual(out.rows, [[106.12346, 10.1, 33.46, 3]]);
    assert.equal(out.n, 1);
});

test('missingTable: nhận diện lỗi 42P01 và gợi ý đúng script', () => {
    assert.equal(kit.missingTable(new Error('x')), null);
    const m = kit.missingTable({ code: '42P01', message: 'relation "forecast_shap" does not exist' });
    assert.equal(m.status, 'missing');
    assert.equal(m.table, 'forecast_shap');
    assert.match(m.hint, /23_explain_shap\.py/);
    const v = kit.missingTable({ code: '42P01', message: 'relation "public.forecast_verification_meta" does not exist' });
    assert.equal(v.table, 'forecast_verification_meta');
    assert.match(v.hint, /22_verify_forecasts\.py/);
});

test('ageDays / freshness: ngưỡng 10 và 21 ngày', () => {
    const now = new Date('2026-11-16T12:00:00Z');
    assert.equal(ageDays('2026-11-16', now), 0);
    assert.equal(ageDays('2026-11-06', now), 10);
    assert.equal(ageDays('2026-11-30', now), 0); // tương lai -> 0, không âm
    assert.equal(ageDays(null, now), null);
    assert.equal(ageDays('không phải ngày', now), null);
    assert.equal(freshness(null), 'unknown');
    assert.equal(freshness(0), 'fresh');
    assert.equal(freshness(10), 'fresh');
    assert.equal(freshness(11), 'stale');
    assert.equal(freshness(21), 'stale');
    assert.equal(freshness(22), 'old');
});

test('badgeSvg: SVG hợp lệ, thoát ký tự đặc biệt', () => {
    const svg = badgeSvg('dữ liệu cập nhật', '2026-11-13', '#2ea44f');
    assert.match(svg, /^<svg /);
    assert.match(svg, /2026-11-13/);
    assert.match(svg, /#2ea44f/);
    const evil = badgeSvg('a', '<script>"x"</script>', '#000');
    assert.ok(!evil.includes('<script>'));
    assert.match(evil, /&lt;script&gt;/);
});

test('/api/health: DB sập -> 503 degraded', async () => {
    const s = await startServer(deadPool);
    try {
        const r = await s.get('/api/health');
        assert.equal(r.status, 503);
        assert.equal(r.json.status, 'degraded');
        assert.equal(r.json.db, false);
        assert.equal(r.headers.get('cache-control'), 'no-store');
    } finally { await s.close(); }
});

test('/api/openapi.json và /api/docs: không cần DB', async () => {
    const s = await startServer(deadPool);
    try {
        const spec = await s.get('/api/openapi.json');
        assert.equal(spec.status, 200);
        assert.match(spec.json.openapi, /^3\.1/);
        assert.ok(Object.keys(spec.json.paths).length >= 20);
        const docs = await s.get('/api/docs');
        assert.equal(docs.status, 200);
        assert.match(docs.headers.get('content-type'), /text\/html/);
        assert.match(docs.text, /openapi\.json/);
    } finally { await s.close(); }
});

test('badge khi DB sập: vẫn trả SVG "chưa có dữ liệu" (không lỗi 500)', async () => {
    const s = await startServer(deadPool);
    try {
        const r = await s.get('/api/badge/data-updated.svg');
        assert.equal(r.status, 200);
        assert.match(r.headers.get('content-type'), /image\/svg\+xml/);
        assert.match(r.text, /chưa có dữ liệu/);
    } finally { await s.close(); }
});
