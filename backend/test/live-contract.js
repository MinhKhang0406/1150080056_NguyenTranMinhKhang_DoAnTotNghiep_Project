// Kiểm tra HỢP ĐỒNG trên CSDL THẬT: gọi mọi endpoint GET trong openapi.yaml và xác nhận phản hồi khớp schema.
//
//   LST_DB_URL=postgresql://... npm run test:live
//
// Khác api.test.js (dữ liệu mẫu trong schema tạm), script này đọc bảng thật của bạn — dùng sau khi chạy các script
// export (09/21/24) để biết API và đặc tả còn khớp nhau không. Chỉ ĐỌC. Thoát mã 1 nếu có phản hồi sai hợp đồng.
//
// Endpoint trả 404 'missing' (bảng chưa export) vẫn hợp lệ — được tính là "bỏ qua", không phải lỗi.
'use strict';

const fs = require('fs');
const path = require('path');
const YAML = require('yaml');
const Ajv2020 = require('ajv/dist/2020');
const { makePool } = require('../server');
const { startServer } = require('./helpers');

const spec = YAML.parse(fs.readFileSync(path.join(__dirname, '..', 'openapi.yaml'), 'utf8'));
const ajv = new Ajv2020({ strict: false, allErrors: true, validateFormats: false });
ajv.addSchema({ $id: 'spec.json', components: spec.components });
const rewrite = (schema) => JSON.parse(JSON.stringify(schema).replace(/"#\/components\//g, '"spec.json#/components/'));

// Tham số ví dụ cho các route bắt buộc tham số; đổi cho khớp dữ liệu của bạn nếu cần
const EXAMPLE = {
    '/api/forecast/shap': '?point_id=0',
    '/api/urban/suhii/district-series': '?district=Go%20Vap',
    '/api/forecast/tiles/{z}/{x}/{y}.pbf': null, // route tuỳ chọn cần PostGIS — gọi riêng bên dưới
};

(async () => {
    const pool = makePool();
    const srv = await startServer(pool);
    let bad = 0;
    let ok = 0;
    let skipped = 0;
    for (const p of Object.keys(spec.paths)) {
        if (p.includes('{')) continue;
        if (p === '/api/docs' || p === '/api/badge/data-updated.svg') continue;
        const url = p + (EXAMPLE[p] || '');
        const r = await srv.get(url);
        const documented = spec.paths[p].get.responses[String(r.status)];
        const resolved = documented && documented.$ref ? spec.components.responses[documented.$ref.split('/').pop()] : documented;
        let verdict = 'OK';
        if (!documented) verdict = `mã ${r.status} không có trong spec`;
        else if (r.json && resolved.content && resolved.content['application/json']) {
            const v = ajv.compile(rewrite(resolved.content['application/json'].schema));
            if (!v(r.json)) verdict = `sai schema: ${JSON.stringify(v.errors).slice(0, 400)}`;
        }
        const miss = r.status === 404 && r.json && r.json.status === 'missing';
        if (verdict !== 'OK') bad++;
        else if (miss) skipped++;
        else ok++;
        console.log(`${verdict === 'OK' ? (miss ? '·' : '✓') : '✗'} ${String(r.status).padEnd(3)} ${url}${verdict === 'OK' ? (miss ? '  (bảng chưa export)' : '') : `  ${verdict}`}`);
    }
    const tile = await srv.get('/api/forecast/tiles/10/800/500.pbf');
    const tileOk = [200, 204, 501].includes(tile.status) || (tile.status === 404 && tile.json && ['missing', 'not_found'].includes(tile.json.status));
    if (!tileOk) bad++;
    console.log(`${tileOk ? '✓' : '✗'} ${tile.status} /api/forecast/tiles/10/800/500.pbf  (501 = DB không có PostGIS/geometry)`);
    await srv.close();
    await pool.end();
    console.log(`\n${ok} khớp hợp đồng, ${skipped} bỏ qua (thiếu bảng), ${bad} sai.`);
    process.exit(bad ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
