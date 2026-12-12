// NHÓM 2 — PHÂN TÍCH ĐÔ THỊ: API đọc các bảng do scripts/21_export_to_postgis_urban.py đẩy lên.
//
// Gắn vào server.js bằng 2 dòng:
//     const urbanRoutes = require('./urbanRoutes');
//     app.use('/api/urban', urbanRoutes(pool));
//
// Chỉ ĐỌC (GET), không ghi gì vào CSDL. Không dùng PostGIS: điểm lấy từ cột lon/lat
// (bảng điểm có thêm cột geometry nhưng không cần đến ở đây), nên chạy được cả khi
// bạn chỉ chạy 21 với --tables suhii,heatwave hoặc DB thử không có PostGIS.
//
// Quy ước chung:
//   - Thành công:  { status: 'success', ... }
//   - Thiếu bảng:  HTTP 404 { status: 'missing', table, hint }  (chưa chạy script tương ứng + 21)
//   - Lỗi khác:    HTTP 500 { status: 'error', error }
//   - Bảng điểm trả dạng gọn { columns: [...], rows: [[...], ...] } để payload nhỏ.
//   - Cột DATE trả về chuỗi 'YYYY-MM-DD' nguyên văn (không đi qua Date của JS nên không lệch múi giờ);
//     BIGINT/NUMERIC trả về số (mặc định thư viện pg trả chuỗi). Chỉ áp dụng cho các truy vấn trong file này.

'use strict';

const express = require('express');
const rateLimit = require('express-rate-limit');
const { types: pgTypes } = require('pg');

const SCOPES = ['all', 'dry', 'rainy'];
const METRICS = ['dT_all', 'dT_urban'];
const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
const MAX_POINTS = 250000; // chặn an toàn, tránh trả về quá nhiều điểm trong một lần

// Bảng bắt buộc cho từng nhóm (để /status báo nhóm nào đã sẵn sàng)
const GROUP_TABLES = {
    hotspot: ['hotspot_gi_mean', 'hotspot_by_district', 'hotspot_dates_summary'],
    suhii: ['suhii_trend_series', 'suhii_trend_annual', 'suhii_trend_summary', 'suhii_trend_district', 'suhii_trend_district_series'],
    scenario: ['green_scenario_points', 'green_scenario_summary', 'green_scenario_dose_response', 'green_scenario_meta'],
    heatwave: ['heatwave_points', 'heatwave_by_date', 'heatwave_metrics', 'heatwave_hotspot_overlap', 'heatwave_district',
        'heatwave_misses', 'heatwave_episode'],
};
const OPTIONAL_TABLES = ['hotspot_meta', 'hotspot_forecast_grid', 'hotspot_gi_dates_points', 'heatwave_findings'];

const SCRIPT_OF = [
    [/^hotspot_/, '17_hotspot_gi.py'],
    [/^suhii_trend_/, '18_suhii_trend.py'],
    [/^green_scenario_/, '19_green_scenario.py'],
    [/^heatwave_/, '20_heatwave_case_study.py'],
];

// Kiểu dữ liệu trả về từ pg cho riêng các truy vấn trong file này
const types = {
    getTypeParser(oid, format) {
        if (oid === 20 || oid === 1700) return (v) => (v === null ? null : Number(v)); // int8, numeric
        if (oid === 1082) return (v) => v; // date -> 'YYYY-MM-DD'
        return pgTypes.getTypeParser(oid, format);
    },
};

// Tên cột lấy từ hằng số trong file này (không bao giờ từ người dùng); luôn đặt trong ngoặc kép vì nhiều cột
// có chữ hoa (ADM2_NAME, d_A, mean_dT...) và PostgreSQL sẽ đổi tên không ngoặc kép về chữ thường.
const sel = (cols) => cols.map((c) => `"${c}"`).join(', ');

const round = (v, d) => (typeof v === 'number' && Number.isFinite(v) ? Math.round(v * 10 ** d) / 10 ** d : v);

// Các cột do script 21 làm phẳng thành chuỗi JSON (xem _flat trong 21)
function parseJsonCols(row, cols) {
    if (!row) return row;
    const out = { ...row };
    for (const c of cols) {
        if (typeof out[c] === 'string' && out[c] !== '') {
            try { out[c] = JSON.parse(out[c]); } catch { /* giữ nguyên chuỗi */ }
        }
    }
    return out;
}

module.exports = function urbanRoutes(pool) {
    const router = express.Router();

    // Hạn mức riêng cho /api/urban (mỗi tab tải vài request; trang chính vẫn giữ hạn mức 100 request/15 phút của /api/)
    router.use(rateLimit({
        windowMs: 15 * 60 * 1000,
        limit: 300,
        standardHeaders: true,
        legacyHeaders: false,
        message: { status: 'error', error: 'Quá nhiều request, vui lòng thử lại sau ít phút.' },
    }));

    const run = (text, values = []) => pool.query({ text, values, types });

    function handle(fn) {
        return async (req, res) => {
            try {
                await fn(req, res);
            } catch (err) {
                if (err && err.code === '42P01') { // undefined_table
                    const m = /relation "([^"]+)"/.exec(err.message || '');
                    const table = m ? m[1].replace(/^public\./, '') : null;
                    const hit = SCRIPT_OF.find(([re]) => table && re.test(table));
                    return res.status(404).json({
                        status: 'missing',
                        table,
                        hint: `Chưa có bảng ${table || ''}. Chạy ${hit ? hit[1] : 'script phân tích tương ứng (17–20)'} rồi 21_export_to_postgis_urban.py.`,
                    });
                }
                console.error('Lỗi /api/urban:', err);
                return res.status(500).json({ status: 'error', error: 'Lỗi Server' });
            }
        };
    }

    // Kết quả truy vấn -> { columns, rows } gọn; rows[i][j] ứng với columns[j]
    function compact(result, cols, digits = {}) {
        const rows = result.rows.map((r) => cols.map((c) => round(r[c], digits[c] ?? (c === 'lon' || c === 'lat' ? 5 : 4))));
        return { columns: cols, rows, n: rows.length };
    }

    const pickScope = (req) => (SCOPES.includes(req.query.scope) ? req.query.scope : 'all');
    const pickMetric = (req) => (METRICS.includes(req.query.metric) ? req.query.metric : 'dT_all');
    // Chỉ nhận ngày hợp lệ theo lịch (2019-13-45 khớp mẫu số nhưng PostgreSQL sẽ báo lỗi -> trả null, dùng ngày mặc định)
    const pickDate = (v) => {
        if (typeof v !== 'string' || !DATE_RE.test(v)) return null;
        const d = new Date(`${v}T00:00:00Z`);
        return Number.isNaN(d.getTime()) || d.toISOString().slice(0, 10) !== v ? null : v;
    };

    router.use((req, res, next) => {
        res.set('Cache-Control', 'public, max-age=60');
        next();
    });

    // ------------------------------------------------------------------ trạng thái
    router.get('/status', handle(async (req, res) => {
        const all = [...Object.values(GROUP_TABLES).flat(), ...OPTIONAL_TABLES];
        const r = await run(
            `SELECT t.name, (to_regclass('public.' || quote_ident(t.name)) IS NOT NULL) AS ok
               FROM unnest($1::text[]) AS t(name)`,
            [all]
        );
        const have = Object.fromEntries(r.rows.map((x) => [x.name, x.ok]));
        const groups = {};
        const missing = {};
        for (const [g, tables] of Object.entries(GROUP_TABLES)) {
            const miss = tables.filter((t) => !have[t]);
            groups[g] = miss.length === 0;
            if (miss.length) missing[g] = miss;
        }
        const optional = Object.fromEntries(OPTIONAL_TABLES.map((t) => [t, !!have[t]]));
        res.json({ status: 'success', groups, missing, optional });
    }));

    // ------------------------------------------------------------------ 1) HOTSPOT Gi*
    // layer=mean     : Gi* trên dị thường LST trung bình theo scope (all/dry/rainy)      [hotspot_gi_mean]
    // layer=forecast : Gi* trên LST dự báo của ngày date_t mới nhất (hoặc ?date=)          [hotspot_forecast_grid]
    // layer=date     : Gi* trên một ngày quan sát đã xuất (?date=YYYY-MM-DD)               [hotspot_gi_dates_points]
    router.get('/hotspot/points', handle(async (req, res) => {
        const layer = ['mean', 'forecast', 'date'].includes(req.query.layer) ? req.query.layer : 'mean';
        const date = pickDate(req.query.date);
        let result;
        let cols;
        let used = null;
        if (layer === 'mean') {
            const scope = pickScope(req);
            cols = ['point_id', 'lon', 'lat', 'ADM2_NAME', 'z', 'p_fdr', 'cls', 'cls_raw', 'value', 'mean_lst', 'n_obs', 'freq_hot', 'freq_cold'];
            result = await run(
                `SELECT ${sel(cols)} FROM hotspot_gi_mean WHERE scope = $1 LIMIT ${MAX_POINTS}`, [scope]);
            used = scope;
        } else if (layer === 'forecast') {
            cols = ['point_id', 'lon', 'lat', 'ADM2_NAME', 'date_t', 'date_forecast', 'delta_t', 'lst_forecast', 'z', 'p_fdr', 'cls', 'cls_raw'];
            result = await run(
                `SELECT ${sel(cols)} FROM hotspot_forecast_grid
                  WHERE date_t = COALESCE($1::date, (SELECT max(date_t) FROM hotspot_forecast_grid))
                  LIMIT ${MAX_POINTS}`, [date]);
            used = result.rows.length ? result.rows[0].date_t : null;
        } else {
            cols = ['point_id', 'lon', 'lat', 'ADM2_NAME', 'date_t', 'LST', 'z', 'p_fdr', 'cls'];
            result = await run(
                `SELECT ${sel(cols)} FROM hotspot_gi_dates_points
                  WHERE date_t = COALESCE($1::date, (SELECT max(date_t) FROM hotspot_gi_dates_points))
                  LIMIT ${MAX_POINTS}`, [date]);
            used = result.rows.length ? result.rows[0].date_t : null;
        }
        res.json({ status: 'success', layer, used, ...compact(result, cols, { z: 3, p_fdr: 5 }) });
    }));

    router.get('/hotspot/districts', handle(async (req, res) => {
        const scope = pickScope(req);
        const cols = ['scope', 'ADM1_NAME', 'ADM2_NAME', 'n_points', 'share_hot', 'share_hot99', 'share_cold', 'mean_z', 'mean_value',
            'mean_lst', 'mean_freq_hot', 'rank_share_hot', 'rank_mean_z'];
        const r = await run(
            `SELECT ${sel(cols)} FROM hotspot_by_district WHERE scope = $1 ORDER BY rank_share_hot NULLS LAST, "ADM2_NAME"`, [scope]);
        res.json({ status: 'success', scope, data: r.rows });
    }));

    router.get('/hotspot/dates', handle(async (req, res) => {
        const summary = await run(
            `SELECT ${sel(['date_t', 'season', 'n_points', 'coverage', 'used', 'mean_lst', 'share_hot', 'share_hot99', 'share_cold', 'max_z', 'min_z'])}
               FROM hotspot_dates_summary ORDER BY date_t`);
        // Hai bảng điểm là tuỳ chọn: thiếu thì trả danh sách rỗng thay vì báo lỗi
        const optionalDates = async (table) => {
            try { return (await run(`SELECT DISTINCT date_t FROM ${table} ORDER BY date_t DESC`)).rows.map((x) => x.date_t); }
            catch (e) { if (e.code === '42P01') return []; throw e; }
        };
        let meta = null;
        try {
            const m = await run('SELECT * FROM hotspot_meta LIMIT 1');
            meta = parseJsonCols(m.rows[0] || null, ['date_range']);
        } catch (e) { if (e.code !== '42P01') throw e; }
        res.json({
            status: 'success',
            meta,
            summary: summary.rows,
            observed_dates: await optionalDates('hotspot_gi_dates_points'),
            forecast_dates: await optionalDates('hotspot_forecast_grid'),
        });
    }));

    // ------------------------------------------------------------------ 2) XU HƯỚNG SUHII
    router.get('/suhii/trend', handle(async (req, res) => {
        const [series, annual, summary] = await Promise.all([
            run('SELECT year, month, suhii, n_dates FROM suhii_trend_series ORDER BY year, month'),
            run('SELECT metric, scope, year, anomaly_c, n_months, mean_c FROM suhii_trend_annual ORDER BY metric, scope, year'),
            run(`SELECT ${sel(['metric', 'method', 'scope', 'variant', 'n_obs', 'n_seasons_used', 'sen_slope_c_per_year', 'ci95_lo', 'ci95_hi',
                'change_over_period_c', 'z', 'p', 'tau', 'lag1', 'p_autocorr', 'trend', 'trend_autocorr'])}
                   FROM suhii_trend_summary ORDER BY metric, method, scope, variant`),
        ]);
        res.json({ status: 'success', series: series.rows, annual: annual.rows, summary: summary.rows });
    }));

    router.get('/suhii/districts', handle(async (req, res) => {
        const metric = pickMetric(req);
        const cols = ['metric', 'ADM1_NAME', 'ADM2_NAME', 'area_km2', 'n_dates', 'n_months', 'first_date', 'last_date', 'mean_dT', 'mean_dT_dry',
            'mean_dT_rainy', 'sen_slope_c_per_year', 'ci95_lo', 'ci95_hi', 'change_over_period_c', 'p', 'p_autocorr', 'p_fdr', 'trend', 'trend_fdr',
            'rank_trend', 'rank_level', 'n_districts_ranked'];
        const r = await run(
            `SELECT ${sel(cols)} FROM suhii_trend_district WHERE metric = $1 ORDER BY rank_trend NULLS LAST, "ADM2_NAME"`, [metric]);
        res.json({ status: 'success', metric, data: r.rows });
    }));

    router.get('/suhii/district-series', handle(async (req, res) => {
        const metric = pickMetric(req);
        const district = typeof req.query.district === 'string' ? req.query.district.slice(0, 120) : '';
        if (!district) return res.status(400).json({ status: 'error', error: 'Thiếu tham số district' });
        const r = await run(
            `SELECT year, month, "dT", n_dates FROM suhii_trend_district_series
              WHERE metric = $1 AND "ADM2_NAME" = $2 ORDER BY year, month`, [metric, district]);
        res.json({ status: 'success', metric, district, data: r.rows });
    }));

    // ------------------------------------------------------------------ 3) KỊCH BẢN PHỦ XANH
    // Luôn kèm disclaimer từ bảng meta; nếu thiếu thì dùng câu mặc định bên dưới để không bao giờ trả kịch bản mà không có cảnh báo.
    const DEFAULT_DISCLAIMER = 'KỊCH BẢN dựa trên mô hình thống kê (học tương quan), KHÔNG phải quan hệ nhân quả và không phải dự báo tác động của một chính sách cụ thể.';

    router.get('/scenario', handle(async (req, res) => {
        const [meta, summary, dose] = await Promise.all([
            run('SELECT * FROM green_scenario_meta LIMIT 1'),
            run(`SELECT ${sel(['model', 'scenario', 'scenario_label', 'delta_t', 'level', 'ADM2_NAME', 'n_affected', 'n_valid', 'share_extrapolated',
                'share_base_out_of_range', 'share_scenario_out_of_range', 'd_ndvi', 'd_ndbi', 'd_ndwi', 'shift_lst_B',
                'mean_d_A', 'p10_d_A', 'p90_d_A', 'share_cooling_A', 'mean_d_B', 'p10_d_B', 'p90_d_B', 'share_cooling_B',
                'effect_on_region_mean_A', 'effect_on_region_mean_B', 'sign_ok_A', 'sign_ok_B', 'note'])}
                   FROM green_scenario_summary ORDER BY model, delta_t, d_ndvi, level DESC, "ADM2_NAME"`),
            run(`SELECT ${sel(['model', 'delta_t', 'multiplier', 'd_ndvi', 'n_affected', 'n_fixed_set', 'share_extrapolated', 'share_flagged_any_dose',
                'mean_d_A', 'mean_d_B', 'mean_d_A_all', 'mean_d_B_all', 'note'])}
                   FROM green_scenario_dose_response ORDER BY model, delta_t, multiplier`),
        ]);
        const m = parseJsonCols(meta.rows[0] || {}, ['delta_t', 'train_ranges_005_995', 'models', 'monotone_checks', 'relations_json']);
        if (!m.disclaimer) m.disclaimer = DEFAULT_DISCLAIMER;
        const scenarios = [];
        const seen = new Set();
        for (const r of summary.rows) {
            if (!seen.has(r.scenario)) { seen.add(r.scenario); scenarios.push({ scenario: r.scenario, label: r.scenario_label, d_ndvi: r.d_ndvi }); }
        }
        res.json({
            status: 'success',
            disclaimer: m.disclaimer,
            meta: m,
            scenarios,
            models: [...new Set(summary.rows.map((r) => r.model))],
            delta_ts: [...new Set(summary.rows.map((r) => r.delta_t))],
            summary: summary.rows,
            dose: dose.rows,
        });
    }));

    router.get('/scenario/points', handle(async (req, res) => {
        const scenario = typeof req.query.scenario === 'string' ? req.query.scenario.slice(0, 40) : null;
        const model = typeof req.query.model === 'string' ? req.query.model.slice(0, 120) : null;
        const deltaT = req.query.delta_t !== undefined && Number.isFinite(Number(req.query.delta_t)) ? Number(req.query.delta_t) : null;
        const cols = ['lon', 'lat', 'ADM2_NAME', 'point_id', 'scenario', 'model', 'delta_t', 'ndvi_base', 'ndvi_scen', 'ndbi_base', 'ndbi_scen',
            'pred_base', 'pred_A', 'pred_B', 'd_A', 'd_B', 'extrapolated', 'base_out_of_range', 'scenario_out_of_range'];
        const r = await run(
            `SELECT ${sel(cols)} FROM green_scenario_points
              WHERE ($1::text IS NULL OR scenario = $1) AND ($2::text IS NULL OR model = $2)
                AND ($3::float8 IS NULL OR delta_t = $3)
              LIMIT ${MAX_POINTS}`, [scenario, model, deltaT]);
        res.json({
            status: 'success',
            disclaimer: DEFAULT_DISCLAIMER,
            ...compact(r, cols, { d_A: 3, d_B: 3, pred_base: 2, pred_A: 2, pred_B: 2 }),
        });
    }));

    // ------------------------------------------------------------------ 4) CASE STUDY ĐỢT NÓNG
    router.get('/heatwave', handle(async (req, res) => {
        const [episode, by_date, metrics, overlap, district, misses, pointDates] = await Promise.all([
            run('SELECT * FROM heatwave_episode LIMIT 1'),
            run(`SELECT ${sel(['date_target', 'n_points', 'n_districts', 'obs_mean', 'clim_mean', 'in_episode', 'pred_model', 'pred_persistence',
                'pred_climatology', 'pred_damped_anomaly', 'obs_anom', 'regional_anom_all_points', 'coverage_all_points', 'temp2m_anom'])}
                   FROM heatwave_by_date ORDER BY date_target`),
            run(`SELECT ${sel(['block', 'model', 'n', 'n_dates', 'rmse', 'mae', 'bias', 'obs_anom_mean', 'pred_anom_mean', 'capture_ratio',
                'hot10_bias', 'slope_pred_on_obs', 'spearman_mean_by_date'])} FROM heatwave_metrics`),
            run('SELECT date_target, method, n_points, hit_rate, chance FROM heatwave_hotspot_overlap ORDER BY date_target, method'),
            run(`SELECT ${sel(['ADM1_NAME', 'ADM2_NAME', 'n', 'n_dates', 'obs_anom_mean', 'pred_anom_mean', 'capture_ratio', 'bias', 'rmse',
                'persistence_bias', 'coverage', 'rank_underforecast'])} FROM heatwave_district ORDER BY rank_underforecast NULLS LAST`),
            run('SELECT "ADM2_NAME", date_target, n, bias, obs_anom, pred_anom FROM heatwave_misses ORDER BY bias'),
            run(`SELECT date_target, category, count(*) AS n FROM heatwave_points GROUP BY date_target, category ORDER BY date_target, category`),
        ]);
        let findings = null;
        try {
            const f = await run('SELECT markdown FROM heatwave_findings LIMIT 1');
            findings = f.rows[0] ? f.rows[0].markdown : null;
        } catch (e) { if (e.code !== '42P01') throw e; }
        res.json({
            status: 'success',
            episode: parseJsonCols(episode.rows[0] || null, ['season_window', 'ep_dates', 'splits', 'n_rows_by_category', 'interval']),
            findings,
            by_date: by_date.rows,
            metrics: metrics.rows,
            hotspot_overlap: overlap.rows,
            district: district.rows,
            misses: misses.rows,
            point_dates: pointDates.rows,
        });
    }));

    router.get('/heatwave/points', handle(async (req, res) => {
        const date = pickDate(req.query.date);
        const cols = ['point_id', 'lon', 'lat', 'ADM2_NAME', 'date_t', 'date_target', 'category', 'delta_t', 'LST_t', 'LST_target', 'LST_pred',
            'LST_lo', 'LST_hi', 'covered', 'clim_target', 'anom_obs', 'anom_pred', 'error'];
        const r = await run(
            `SELECT ${sel(cols)} FROM heatwave_points
              WHERE date_target = COALESCE($1::date, (SELECT min(date_target) FROM heatwave_points WHERE category = 'onset'))
              LIMIT ${MAX_POINTS}`, [date]);
        res.json({ status: 'success', ...compact(r, cols, { LST_t: 2, LST_target: 2, LST_pred: 2, LST_lo: 2, LST_hi: 2, anom_obs: 3, anom_pred: 3, error: 3 }) });
    }));

    return router;
};
