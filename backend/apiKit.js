// Tiện ích dùng chung cho các router mới của Nhóm 3 (forecastRoutes.js, metaRoutes.js).
// (urbanRoutes.js của Nhóm 2 giữ nguyên bản riêng để không đụng vào phần đã chạy ổn định.)
'use strict';

const rateLimit = require('express-rate-limit');
const { types: pgTypes } = require('pg');

const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

// Kiểu dữ liệu trả về từ pg cho các truy vấn đi qua `makeRunner`: BIGINT/NUMERIC -> số, DATE -> 'YYYY-MM-DD' nguyên văn
// (không đi qua Date của JS nên không lệch múi giờ).
const types = {
    getTypeParser(oid, format) {
        if (oid === 20 || oid === 1700) return (v) => (v === null ? null : Number(v));
        if (oid === 1082) return (v) => v;
        return pgTypes.getTypeParser(oid, format);
    },
};

// Cột lấy từ hằng số trong code (không bao giờ từ người dùng); luôn trong ngoặc kép vì có nhiều cột chữ hoa (ADM2_NAME, LST_pred_v2...)
const sel = (cols) => cols.map((c) => `"${c}"`).join(', ');

const round = (v, d) => (typeof v === 'number' && Number.isFinite(v) ? Math.round(v * 10 ** d) / 10 ** d : v);

// Ngày hợp lệ theo lịch (2019-13-45 khớp mẫu số nhưng không phải ngày thật) -> null
const pickDate = (v) => {
    if (typeof v !== 'string' || !DATE_RE.test(v)) return null;
    const d = new Date(`${v}T00:00:00Z`);
    return Number.isNaN(d.getTime()) || d.toISOString().slice(0, 10) !== v ? null : v;
};

// Số hữu hạn trong [min, max]; ngược lại null
const pickNumber = (v, min = -1e9, max = 1e9) => {
    if (typeof v !== 'string' || v.trim() === '') return null;
    const n = Number(v);
    return Number.isFinite(n) && n >= min && n <= max ? n : null;
};

const pickInt = (v, min = 0, max = 2 ** 31 - 1) => {
    const n = pickNumber(v, min, max);
    return n !== null && Number.isInteger(n) ? n : null;
};

const pickEnum = (v, allowed, fallback) => (allowed.includes(v) ? v : fallback);

// Bảng thiếu -> gợi ý chạy script nào
const HINTS = [
    [/^forecast_cells$/, 'Chạy 10_build_inference_grid.py → 10b_add_intervals_to_grid.py rồi `24_export_to_postgis_nhom3.py --tables cells`.'],
    [/^forecast_verification/, 'Chạy 22_verify_forecasts.py rồi `24_export_to_postgis_nhom3.py --tables verification`.'],
    [/^forecast_shap/, 'Chạy 23_explain_shap.py rồi `24_export_to_postgis_nhom3.py --tables shap`.'],
    [/^pipeline_/, 'Chạy `24_export_to_postgis_nhom3.py --tables status`.'],
];

function missingTable(err) {
    if (!err || err.code !== '42P01') return null;
    const m = /relation "([^"]+)"/.exec(err.message || '');
    const table = m ? m[1].replace(/^public\./, '') : null;
    const hit = HINTS.find(([re]) => table && re.test(table));
    return { status: 'missing', table, hint: `Chưa có bảng ${table || ''}. ${hit ? hit[1] : 'Chạy script Nhóm 3 tương ứng rồi 24_export_to_postgis_nhom3.py.'}` };
}

function makeRunner(pool) {
    return (text, values = []) => pool.query({ text, values, types });
}

// Bọc handler async: bảng thiếu -> 404 { status:'missing', hint }, lỗi khác -> 500 (không lộ chi tiết)
function handle(tag, fn) {
    return async (req, res, next) => {
        try {
            await fn(req, res, next);
        } catch (err) {
            const miss = missingTable(err);
            if (miss) return res.status(404).json(miss);
            console.error(`Lỗi ${tag}:`, err);
            return res.status(500).json({ status: 'error', error: 'Lỗi Server' });
        }
    };
}

// Kết quả truy vấn -> { columns, rows, n } gọn; rows[i][j] ứng với columns[j]
function compact(result, cols, digits = {}, def = 4) {
    const rows = result.rows.map((r) => cols.map((c) => round(r[c], digits[c] ?? (c === 'lon' || c === 'lat' ? 5 : def))));
    return { columns: cols, rows, n: rows.length };
}

function limiter(limit) {
    return rateLimit({
        windowMs: 15 * 60 * 1000,
        limit,
        standardHeaders: true,
        legacyHeaders: false,
        message: { status: 'error', error: 'Quá nhiều request, vui lòng thử lại sau ít phút.' },
    });
}

module.exports = { types, sel, round, pickDate, pickNumber, pickInt, pickEnum, missingTable, makeRunner, handle, compact, limiter, DATE_RE };
