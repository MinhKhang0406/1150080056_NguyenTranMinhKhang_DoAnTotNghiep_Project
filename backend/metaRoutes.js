// NHÓM 3 — TRẠNG THÁI HỆ THỐNG: /api/health, /api/meta, huy hiệu "dữ liệu cập nhật tới…", tài liệu OpenAPI.
//
// Gắn vào server.js (TRƯỚC apiLimiter chung):   app.use('/api', metaRoutes(pool));
// Mỗi route tự có hạn mức riêng (không đếm lặp với hạn mức chung của /api/).
//
//   GET /api/health                      kiểm tra sống + kết nối DB   (dùng cho Docker/Render healthcheck)
//   GET /api/meta                        pipeline_status (+ tuổi dữ liệu, độ 'tươi')
//   GET /api/badge/data-updated.svg      huy hiệu SVG kiểu shields.io — nhúng được vào README/báo cáo/trang web
//   GET /api/openapi.json  /api/docs     đặc tả OpenAPI 3.1 và giao diện Swagger UI
'use strict';

const fs = require('fs');
const path = require('path');
const express = require('express');
const YAML = require('yaml');
const { makeRunner, handle, round, limiter } = require('./apiKit');

const SPEC_PATH = path.join(__dirname, 'openapi.yaml');
const FRESH_DAYS = 10; // chạy hàng tuần + độ trễ Landsat: quá 10 ngày chưa có ảnh mới là bắt đầu "cũ"
const STALE_DAYS = 21;

const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

function ageDays(dateStr, now = new Date()) {
    if (!dateStr) return null;
    const d = new Date(`${String(dateStr).slice(0, 10)}T00:00:00Z`);
    if (Number.isNaN(d.getTime())) return null;
    const today = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate());
    return Math.max(0, Math.floor((today - d.getTime()) / 86400000)); // ngày ở tương lai (đồng hồ lệch/dữ liệu thử) tính là 0
}

function freshness(age) {
    if (age === null) return 'unknown';
    if (age <= FRESH_DAYS) return 'fresh';
    if (age <= STALE_DAYS) return 'stale';
    return 'old';
}

const COLORS = { fresh: '#2ea44f', stale: '#dfb317', old: '#d73a49', unknown: '#9f9f9f' };

// Huy hiệu SVG tự dựng (không phụ thuộc dịch vụ ngoài). Độ rộng chữ ước lượng 6.4 px/ký tự (font 11 px Verdana/DejaVu).
function badgeSvg(label, value, color) {
    const w = (t) => Math.round(String(t).length * 6.4 + 12);
    const lw = w(label);
    const vw = w(value);
    const total = lw + vw;
    return `<svg xmlns="http://www.w3.org/2000/svg" width="${total}" height="20" role="img" aria-label="${esc(label)}: ${esc(value)}">
<title>${esc(label)}: ${esc(value)}</title>
<linearGradient id="s" x2="0" y2="100%"><stop offset="0" stop-color="#bbb" stop-opacity=".1"/><stop offset="1" stop-opacity=".1"/></linearGradient>
<clipPath id="r"><rect width="${total}" height="20" rx="3" fill="#fff"/></clipPath>
<g clip-path="url(#r)"><rect width="${lw}" height="20" fill="#555"/><rect x="${lw}" width="${vw}" height="20" fill="${color}"/><rect width="${total}" height="20" fill="url(#s)"/></g>
<g fill="#fff" text-anchor="middle" font-family="Verdana,Geneva,DejaVu Sans,sans-serif" font-size="11">
<text x="${lw / 2}" y="14">${esc(label)}</text><text x="${lw + vw / 2}" y="14">${esc(value)}</text></g></svg>`;
}

function loadSpec() {
    return YAML.parse(fs.readFileSync(SPEC_PATH, 'utf8'));
}

module.exports = function metaRoutes(pool) {
    const router = express.Router();
    const run = makeRunner(pool);
    const lim = limiter(300);

    router.get('/health', lim, async (req, res) => {
        try {
            await pool.query('SELECT 1');
            res.set('Cache-Control', 'no-store').json({ status: 'ok', db: true, uptime_s: Math.round(process.uptime()) });
        } catch {
            res.set('Cache-Control', 'no-store').status(503).json({ status: 'degraded', db: false, uptime_s: Math.round(process.uptime()) });
        }
    });

    async function readStatus() {
        const r = await run('SELECT * FROM pipeline_status LIMIT 1');
        const s = r.rows[0];
        if (!s) return null;
        const age = ageDays(s.observed_until);
        return { ...s, cell_size_m: round(s.cell_size_m, 1), rolling_rmse: round(s.rolling_rmse, 3), reference_rmse: round(s.reference_rmse, 3),
            data_age_days: age, freshness: freshness(age) };
    }

    router.get('/meta', lim, handle('/api/meta', async (req, res) => {
        const s = await readStatus();
        if (!s) return res.status(404).json({ status: 'missing', table: 'pipeline_status', hint: 'Chạy `24_export_to_postgis_nhom3.py --tables status`.' });
        res.set('Cache-Control', 'public, max-age=300').json({ status: 'success', data: s });
    }));

    router.get('/badge/data-updated.svg', lim, async (req, res) => {
        let label = 'dữ liệu cập nhật';
        let value = 'chưa có dữ liệu';
        let color = COLORS.unknown;
        try {
            const s = await readStatus();
            if (s && s.observed_until) {
                value = String(s.observed_until).slice(0, 10);
                color = COLORS[s.freshness] || COLORS.unknown;
            }
        } catch { /* giữ "chưa có dữ liệu" */ }
        res.set({ 'Content-Type': 'image/svg+xml; charset=utf-8', 'Cache-Control': 'public, max-age=600' }).send(badgeSvg(label, value, color));
    });

    router.get('/openapi.json', lim, (req, res) => {
        try {
            res.set('Cache-Control', 'public, max-age=300').json(loadSpec());
        } catch (err) {
            console.error('Lỗi đọc openapi.yaml:', err);
            res.status(500).json({ status: 'error', error: 'Không đọc được openapi.yaml' });
        }
    });

    // Swagger UI từ CDN (phiên bản cố định) — không thêm dependency; cần Internet ở trình duyệt người xem
    router.get('/docs', lim, (req, res) => {
        res.set('Content-Type', 'text/html; charset=utf-8').send(`<!doctype html>
<html lang="vi"><head><meta charset="utf-8"><title>API — WebGIS LST TP.HCM</title><meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="stylesheet" href="https://unpkg.com/swagger-ui-dist@5.17.14/swagger-ui.css"></head>
<body><div id="ui"></div>
<script src="https://unpkg.com/swagger-ui-dist@5.17.14/swagger-ui-bundle.js"></script>
<script>window.onload=function(){window.ui=SwaggerUIBundle({url:'./openapi.json',dom_id:'#ui',deepLinking:true});};</script></body></html>`);
    });

    return router;
};

module.exports.ageDays = ageDays;
module.exports.freshness = freshness;
module.exports.badgeSvg = badgeSvg;
