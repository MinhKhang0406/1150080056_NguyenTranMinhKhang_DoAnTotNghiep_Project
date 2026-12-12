// CẬP NHẬT 2026-09-09:
//   1. BỔ SUNG Rate Limiting (Tuần 11 đề cương: "Cấu hình Rate Limiting
//      chống spam request để bảo mật API" — bản trước hoàn toàn chưa có).
//   2. BỔ SUNG endpoint /api/boundary trả ranh giới hành chính (đọc từ
//      bảng admin_boundaries mà 09_export_to_postgis.py mới đẩy lên) —
//      cần để frontend vẽ layer boundary + hiển thị "không có dữ liệu"
//      cho vùng không có điểm dự báo nào (Tuần 12).
//   3. Đọc chuỗi kết nối DB từ biến môi trường LST_DB_URL trước (đồng bộ
//      với 09_export_to_postgis.py), có fallback cho máy dev cá nhân —
//      ĐỪNG commit mật khẩu thật lên Git, set LST_DB_URL trong .env khi
//      deploy thật.
//
// CẬP NHẬT 2026-11-14 (Nhóm 2 — Phân tích đô thị):
//   4. Gắn router /api/urban/* (hotspot Gi*, xu hướng SUHII, kịch bản phủ xanh,
//      case study đợt nóng) từ urbanRoutes.js — chỉ đọc các bảng do
//      scripts/21_export_to_postgis_urban.py đẩy lên.
//   5. express-rate-limit đã được thêm vào package.json (trước đây file này
//      require nó nhưng package.json không khai báo => `npm install` xong vẫn
//      sập khi khởi động với "Cannot find module 'express-rate-limit'").
//
// CẬP NHẬT 2026-11-16 (Nhóm 3 — WebGIS):
//   6. /api/forecast/*  : slider thời gian + δt, dải bất định, SHAP từng ô, tự kiểm chứng dự báo vs thực đo (forecastRoutes.js)
//   7. /api/health, /api/meta, /api/badge/data-updated.svg, /api/openapi.json, /api/docs (metaRoutes.js; đặc tả ở openapi.yaml)
//   8. nén gzip cho mọi phản hồi (compression) — bảng ô dự báo ~ vài MB JSON giảm còn ~1/6
//   9. tách `createApp(pool)` để kiểm thử được (backend/test/*.test.js); chạy `node server.js` vẫn như cũ.
//      Biến môi trường mới (đều tuỳ chọn): CORS_ORIGIN (danh sách origin, phân tách phẩy; mặc định cho phép tất cả),
//      TRUST_PROXY (đặt 1 khi chạy sau nginx/Render để giới hạn request theo IP thật).

const express = require('express');
const cors = require('cors');
const compression = require('compression');
const rateLimit = require('express-rate-limit');
const { Pool } = require('pg');
const urbanRoutes = require('./urbanRoutes');
const forecastRoutes = require('./forecastRoutes');
const metaRoutes = require('./metaRoutes');
const authRoutes = require('./authRoutes');

function createApp(pool) {
    const app = express();
    const tp = process.env.TRUST_PROXY;
    if (tp) app.set('trust proxy', /^\d+$/.test(tp) ? Number(tp) : tp);

    // Cho phép Frontend React truy cập
    app.use(cors(process.env.CORS_ORIGIN ? { origin: process.env.CORS_ORIGIN.split(',').map((s) => s.trim()) } : undefined));
    app.use(compression());

    // Các router có hạn mức riêng — đặt TRƯỚC apiLimiter chung để lượt xem tab/kéo slider không ăn vào hạn mức 100 request của /api/lst-data.
    app.use('/api/auth', authRoutes(pool));     // Đăng ký / đăng nhập / tài khoản (cần JWT_SECRET)
    app.use('/api', metaRoutes(pool));              // Nhóm 3: health, meta, badge, docs
    app.use('/api/urban', urbanRoutes(pool));       // Nhóm 2: phân tích đô thị
    app.use('/api/forecast', forecastRoutes(pool)); // Nhóm 3: dự báo theo thời gian, SHAP, tự kiểm chứng

    // Rate Limiting chống spam request (Tuần 11 - bảo mật API)
    const apiLimiter = rateLimit({
        windowMs: 15 * 60 * 1000, // cửa sổ 15 phút
        max: 100,                 // tối đa 100 request / IP / cửa sổ
        standardHeaders: true,
        legacyHeaders: false,
        message: { status: 'error', error: 'Quá nhiều request, vui lòng thử lại sau ít phút.' },
    });
    app.use('/api/', apiLimiter);

    // API Endpoint trả về dữ liệu dự báo LST
    app.get('/api/lst-data', async (req, res) => {
        try {
            const query = 'SELECT * FROM lst_predictions;';
            const result = await pool.query(query);

            res.json({
                status: 'success',
                total_points: result.rowCount,
                data: result.rows
            });
        } catch (err) {
            console.error('Lỗi truy vấn Database:', err);
            res.status(500).json({ status: 'error', error: 'Lỗi Server' });
        }
    });

    // API Endpoint trả về ranh giới hành chính (GeoJSON) — dùng để vẽ layer
    // boundary trên bản đồ và tính "quận/huyện nào có 0 điểm dự báo" để hiện
    // trạng thái "không có dữ liệu" ở frontend.
    app.get('/api/boundary', async (req, res) => {
        try {
            const query = `
                SELECT jsonb_build_object(
                    'type', 'FeatureCollection',
                    'features', COALESCE(jsonb_agg(feature), '[]'::jsonb)
                ) AS geojson
                FROM (
                    SELECT jsonb_build_object(
                        'type', 'Feature',
                        'geometry', ST_AsGeoJSON(geometry)::jsonb,
                        'properties', to_jsonb(t) - 'geometry'
                    ) AS feature
                    FROM admin_boundaries AS t
                ) AS features;
            `;
            const result = await pool.query(query);
            res.json({ status: 'success', data: result.rows[0].geojson });
        } catch (err) {
            console.error('Lỗi truy vấn ranh giới:', err);
            res.status(500).json({
                status: 'error',
                error: 'Lỗi Server — đã chạy 09_export_to_postgis.py để tạo bảng admin_boundaries chưa?'
            });
        }
    });

    return app;
}

function makePool() {
    // Đọc chuỗi kết nối từ biến môi trường trước (đồng bộ với 09_export_to_postgis.py):
    return new Pool({
        connectionString: process.env.LST_DB_URL || 'postgresql://postgres:123456@localhost:5432/postgres'
    });
}

if (require.main === module) {
    const app = createApp(makePool());
    const PORT = process.env.PORT || 3000;
    app.listen(PORT, () => {
        console.log(`🚀 Backend Server đã khởi chạy thành công!`);
        console.log(`👉 Dữ liệu dự báo:      http://localhost:${PORT}/api/lst-data`);
        console.log(`👉 Ranh giới hành chính: http://localhost:${PORT}/api/boundary`);
        console.log(`👉 Phân tích đô thị:     http://localhost:${PORT}/api/urban/status`);
        console.log(`👉 Dự báo theo thời gian: http://localhost:${PORT}/api/forecast/runs`);
        console.log(`👉 Trạng thái dữ liệu:   http://localhost:${PORT}/api/meta   (huy hiệu: /api/badge/data-updated.svg)`);
        console.log(`👉 Tài liệu API (OpenAPI): http://localhost:${PORT}/api/docs`);
    });
}

module.exports = { createApp, makePool };
