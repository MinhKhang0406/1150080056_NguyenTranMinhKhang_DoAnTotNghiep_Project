// Đồng bộ route <-> openapi.yaml bằng quét mã nguồn (không cần DB, không phụ thuộc cấu trúc nội bộ của Express):
//   - mọi route GET khai báo trong server.js / metaRoutes.js / urbanRoutes.js / forecastRoutes.js phải có trong spec;
//   - mọi path trong spec phải có route thật;
//   - API chỉ đọc: không có POST/PUT/PATCH/DELETE.
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');
const YAML = require('yaml');

const DIR = path.join(__dirname, '..');
// tệp -> tiền tố nơi router được gắn (xem createApp trong server.js)
const FILES = { 'server.js': '', 'metaRoutes.js': '/api', 'urbanRoutes.js': '/api/urban', 'forecastRoutes.js': '/api/forecast' };

const toOpenApi = (p) => p.replace(/:(\w+)/g, '{$1}');

function routesInCode() {
    const found = [];
    const bad = [];
    for (const [file, prefix] of Object.entries(FILES)) {
        const src = fs.readFileSync(path.join(DIR, file), 'utf8').replace(/\/\/.*$/gm, ''); // bỏ chú thích dòng
        for (const m of src.matchAll(/\b(?:router|app)\.(get|post|put|patch|delete)\(\s*(['"`])([^'"`]+)\2/g)) {
            if (m[1] !== 'get') bad.push(`${m[1].toUpperCase()} ${prefix}${m[3]} (${file})`);
            else found.push(toOpenApi(prefix + m[3]));
        }
    }
    return { found, bad };
}

const spec = YAML.parse(fs.readFileSync(path.join(DIR, 'openapi.yaml'), 'utf8'));

test('API chỉ đọc: không có route ghi', () => {
    assert.deepEqual(routesInCode().bad, []);
});

test('mọi route GET trong mã đều được mô tả trong openapi.yaml', () => {
    const { found } = routesInCode();
    assert.ok(found.length >= 20, `quét được quá ít route (${found.length}) — regex hỏng?`);
    const missing = found.filter((p) => !spec.paths[p]);
    assert.deepEqual(missing, [], `route chưa có trong spec: ${missing.join(', ')}`);
});

test('mọi path trong openapi.yaml đều có route thật', () => {
    const { found } = routesInCode();
    const extra = Object.keys(spec.paths).filter((p) => !found.includes(p));
    assert.deepEqual(extra, [], `spec mô tả path không tồn tại: ${extra.join(', ')}`);
});

test('spec: chỉ khai báo GET, mỗi thao tác có summary và ít nhất một response', () => {
    for (const [p, item] of Object.entries(spec.paths)) {
        assert.deepEqual(Object.keys(item), ['get'], `${p} có method khác GET`);
        assert.ok(item.get.summary, `${p} thiếu summary`);
        assert.ok(Object.keys(item.get.responses || {}).length > 0, `${p} thiếu responses`);
    }
});

test('spec: tham số path {x} khớp khai báo parameters', () => {
    for (const [p, item] of Object.entries(spec.paths)) {
        const inPath = [...p.matchAll(/\{(\w+)\}/g)].map((m) => m[1]);
        const declared = (item.get.parameters || []).filter((x) => x.in === 'path').map((x) => x.name);
        assert.deepEqual(declared.sort(), inPath.sort(), `${p}: tham số path không khớp`);
    }
});
