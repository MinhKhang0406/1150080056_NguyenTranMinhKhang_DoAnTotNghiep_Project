// NHÓM 3 — DỰ BÁO THEO THỜI GIAN, BẤT ĐỊNH, SHAP TỪNG Ô VÀ TỰ KIỂM CHỨNG.
// Đọc các bảng do scripts/24_export_to_postgis_nhom3.py đẩy lên:
//   forecast_cells                (lưới dự báo v2 mỏng — slider + ô vuông)
//   forecast_verification(+_rolling,_district,_cells,_meta)   (vòng đối chiếu dự báo vs thực đo — script 22)
//   forecast_shap(+_summary,_features,_meta)                  (SHAP từng ô — script 23)
//
// Gắn vào server.js:   app.use('/api/forecast', forecastRoutes(pool));
// Chỉ ĐỌC (GET). Không cần PostGIS (điểm lấy từ lon/lat); route vector tiles là tuỳ chọn và có điều kiện (xem /tiles).
// Quy ước trả lời giống urbanRoutes.js: success | missing (404 + hint) | not_found (404) | error (500).
// Bảng điểm trả dạng gọn { columns, rows, n }. Cột DATE là chuỗi 'YYYY-MM-DD'. BIGINT/NUMERIC là số.
'use strict';

const express = require('express');
const { makeRunner, handle, compact, sel, round, pickDate, pickNumber, pickInt, pickEnum, limiter } = require('./apiKit');

const MAX_POINTS = 250000;
const SOURCES = ['all', 'stored', 'rematched'];
const EMPTY_HINT_SHAP = 'SHAP chỉ có cho các lưới mới nhất (tham số --shap_runs của 24, mặc định 2).';

module.exports = function forecastRoutes(pool) {
    const router = express.Router();
    const run = makeRunner(pool);

    // Mỗi lần kéo slider là một request nên hạn mức riêng cao hơn các router khác
    router.use(limiter(900));
    // Dữ liệu chỉ đổi mỗi lần chạy lại pipeline (hàng tuần): cho phép trình duyệt/CDN giữ 5 phút; ETag do Express tự sinh.
    router.use((req, res, next) => {
        res.set('Cache-Control', 'public, max-age=300');
        next();
    });

    // Đọc & kiểm tra tham số query. Có mặt mà sai -> 400 (trả về null để handler dừng); vắng mặt hoặc rỗng -> null (= mặc định).
    const has = (v) => v !== undefined && v !== '';
    function params(req, res, want) {
        const out = {};
        for (const k of want) {
            const v = req.query[k];
            if (k === 'date_t' || k === 'date_obs') {
                out[k] = has(v) ? pickDate(v) : null;
                if (has(v) && out[k] === null) { res.status(400).json({ status: 'error', error: `${k} phải là ngày hợp lệ YYYY-MM-DD` }); return null; }
            } else if (k === 'delta_t') {
                out[k] = has(v) ? pickNumber(v, 0, 365) : null;
                if (has(v) && out[k] === null) { res.status(400).json({ status: 'error', error: 'delta_t phải là số ngày trong [0, 365]' }); return null; }
            } else if (k === 'source') {
                out[k] = has(v) ? pickEnum(v, SOURCES, null) : 'all';
                if (out[k] === null) { res.status(400).json({ status: 'error', error: `source phải thuộc {${SOURCES.join(', ')}}` }); return null; }
            }
        }
        return out;
    }

    // bảng có thể chưa tồn tại (chưa chạy script) -> null thay vì lỗi
    async function tryRun(text, values) {
        try {
            return await run(text, values);
        } catch (err) {
            if (err && err.code === '42P01') return null;
            throw err;
        }
    }

    // Chọn lần chạy (date_t) và delta_t gần nhất có trong bảng `table`. date_t bỏ trống -> lần mới nhất.
    // Trả null nếu date_t được chỉ định mà không có; delta_t bỏ trống -> nhỏ nhất.
    async function resolveRun(table, dateT, delta) {
        // Bảng SHAP không lưu date_forecast -> suy ra date_t + δt (làm tròn ngày); lưới dự báo dùng giá trị đã lưu
        const fc = table === 'forecast_cells' ? 'min(date_forecast)' : '(date_t + round(delta_t)::int)';
        const r = await run(
            `SELECT date_t, delta_t, ${fc} AS date_forecast FROM "${table}"
              WHERE date_t = COALESCE($1::date, (SELECT max(date_t) FROM "${table}"))
              GROUP BY date_t, delta_t
              ORDER BY abs(delta_t - COALESCE($2::float8, delta_t)), delta_t
              LIMIT 1`,
            [dateT, delta]
        );
        return r.rows[0] || null;
    }

    // ------------------------------------------------------------------ danh sách lần chạy (cho time slider)
    router.get('/runs', handle('/api/forecast/runs', async (req, res) => {
        const [cells, ver, shap, st] = await Promise.all([
            run(`SELECT date_t, count(DISTINCT point_id) AS n_cells,
                        count(DISTINCT point_id) FILTER (WHERE has_data) AS n_with_data,
                        array_agg(DISTINCT delta_t ORDER BY delta_t) AS deltas,
                        min(model_v2) AS model_v2, min(interval_method) AS interval_method, min(interval_coverage) AS interval_coverage
                   FROM forecast_cells GROUP BY date_t ORDER BY date_t`),
            tryRun(`SELECT date_t, date_obs, delta_actual, source, obs_rank, rmse, n_verified
                      FROM forecast_verification WHERE status = 'verified' ORDER BY date_obs`),
            tryRun('SELECT DISTINCT date_t FROM forecast_shap'),
            tryRun('SELECT cell_size_m FROM pipeline_status LIMIT 1'),
        ]);
        const verBy = {};
        for (const v of (ver ? ver.rows : [])) (verBy[v.date_t] = verBy[v.date_t] || []).push({
            date_obs: v.date_obs, delta_actual: v.delta_actual, source: v.source, obs_rank: v.obs_rank, rmse: round(v.rmse, 3), n: v.n_verified,
        });
        const shapSet = new Set((shap ? shap.rows : []).map((x) => x.date_t));
        const runs = cells.rows.map((r) => ({
            date_t: r.date_t, n_cells: r.n_cells, n_with_data: r.n_with_data, deltas: r.deltas,
            model_v2: r.model_v2, interval_method: r.interval_method, interval_coverage: round(r.interval_coverage, 3),
            verified: verBy[r.date_t] || [], has_shap: shapSet.has(r.date_t),
        }));
        res.json({
            status: 'success', runs, latest: runs.length ? runs[runs.length - 1].date_t : null,
            cell_size_m: st && st.rows[0] ? round(st.rows[0].cell_size_m, 1) : null,
        });
    }));

    // ------------------------------------------------------------------ điểm/ô của một lần chạy + một delta_t
    // ?date_t=YYYY-MM-DD (mặc định mới nhất)  ?delta_t=số ngày (mặc định nhỏ nhất; không có thì lấy giá trị gần nhất)
    // cột: pred = LST dự báo v2, lo/hi = khoảng tin cậy, oor = delta_t nằm ngoài miền đã học, has_data=false -> ô "không có dữ liệu" (reason)
    router.get('/points', handle('/api/forecast/points', async (req, res) => {
        const q = params(req, res, ['date_t', 'delta_t']);
        if (!q) return;
        const dateT = q.date_t;
        const delta = q.delta_t;
        const used = await resolveRun('forecast_cells', dateT, delta);
        if (!used) return res.status(404).json({ status: 'not_found', hint: dateT ? `Không có lưới dự báo của ngày ${dateT}. Xem /api/forecast/runs.` : 'Chưa có lưới dự báo nào.' });
        const cols = ['point_id', 'lon', 'lat', 'ADM2_NAME', 'has_data', 'reason', 'LST_t', 'pred', 'lo', 'hi', 'oor'];
        const [pts, meta] = await Promise.all([
            run(`SELECT point_id, lon, lat, "ADM2_NAME", has_data, reason, "LST_t", "LST_pred_v2" AS pred, "LST_lo" AS lo, "LST_hi" AS hi,
                        COALESCE(delta_t_out_of_range, false) AS oor
                   FROM forecast_cells WHERE date_t = $1::date AND delta_t = $2::float8 ORDER BY point_id LIMIT ${MAX_POINTS}`, [used.date_t, used.delta_t]),
            run(`SELECT min(model_v2) AS model_v2, min(interval_method) AS interval_method, min(interval_coverage) AS interval_coverage
                   FROM forecast_cells WHERE date_t = $1::date AND delta_t = $2::float8`, [used.date_t, used.delta_t]),
        ]);
        const reasons = {};
        for (const r of pts.rows) if (!r.has_data) reasons[r.reason || 'unknown'] = (reasons[r.reason || 'unknown'] || 0) + 1;
        const m = meta.rows[0] || {};
        res.json({
            status: 'success',
            used: { date_t: used.date_t, delta_t: used.delta_t, date_forecast: used.date_forecast },
            requested: { date_t: dateT, delta_t: delta },
            model: m.model_v2 || null, interval_method: m.interval_method || null, interval_coverage: round(m.interval_coverage, 3) ?? null,
            reasons,
            ...compact(pts, cols, { pred: 2, lo: 2, hi: 2, LST_t: 2 }),
        });
    }));

    // ------------------------------------------------------------------ SHAP của một ô
    // ?point_id= (bắt buộc)  ?date_t=  ?delta_t=
    router.get('/shap', handle('/api/forecast/shap', async (req, res) => {
        const pointId = pickInt(req.query.point_id);
        if (pointId === null) return res.status(400).json({ status: 'error', error: 'Thiếu hoặc sai point_id (số nguyên không âm)' });
        const q = params(req, res, ['date_t', 'delta_t']);
        if (!q) return;
        const used = await resolveRun('forecast_shap', q.date_t, q.delta_t);
        if (!used) return res.status(404).json({ status: 'not_found', hint: EMPTY_HINT_SHAP });
        const row = (await run('SELECT * FROM forecast_shap WHERE date_t = $1::date AND delta_t = $2::float8 AND point_id = $3',
            [used.date_t, used.delta_t, pointId])).rows[0];
        if (!row) {
            return res.status(404).json({ status: 'not_found', hint: `Ô ${pointId} không có SHAP cho lần chạy ${used.date_t} (δt=${used.delta_t}) — ô không có dữ liệu thì không có dự báo. ${EMPTY_HINT_SHAP}` });
        }
        const [feat, means, cell, meta] = await Promise.all([
            run('SELECT ord, name, label, unit, grp FROM forecast_shap_features ORDER BY ord'),
            run('SELECT feature, mean_value, mean_phi, mean_abs_phi FROM forecast_shap_summary WHERE date_t = $1::date AND delta_t = $2::float8', [used.date_t, used.delta_t]),
            run(`SELECT lon, lat, "ADM2_NAME", "ADM1_NAME", "LST_pred_v2" AS pred, "LST_lo" AS lo, "LST_hi" AS hi, "LST_t"
                   FROM forecast_cells WHERE date_t = $1::date AND delta_t = $2::float8 AND point_id = $3`, [used.date_t, used.delta_t, pointId]),
            run('SELECT * FROM forecast_shap_meta LIMIT 1'),
        ]);
        const mean = Object.fromEntries(means.rows.map((m) => [m.feature, m]));
        const features = feat.rows.map((f) => ({
            name: f.name, label: f.label, unit: f.unit, group: f.grp,
            value: round(row[`val_${f.name}`], 3), mean_value: round(mean[f.name] ? mean[f.name].mean_value : null, 3),
            phi: round(row[`phi_${f.name}`], 3), mean_phi: round(mean[f.name] ? mean[f.name].mean_phi : null, 4),
            mean_abs_phi: round(mean[f.name] ? mean[f.name].mean_abs_phi : null, 3),
        })).sort((a, b) => Math.abs(b.phi || 0) - Math.abs(a.phi || 0));
        const groups = {};
        for (const f of features) groups[f.group || 'Khác'] = (groups[f.group || 'Khác'] || 0) + (f.phi || 0);
        const c = cell.rows[0] || {};
        const m = meta.rows[0] || {};
        res.json({
            status: 'success',
            point: { point_id: pointId, lon: round(c.lon, 5), lat: round(c.lat, 5), ADM1_NAME: c.ADM1_NAME, ADM2_NAME: c.ADM2_NAME,
                date_t: used.date_t, delta_t: used.delta_t, date_forecast: used.date_forecast,
                pred: round(c.pred, 2), lo: round(c.lo, 2), hi: round(c.hi, 2), LST_t: round(c.LST_t, 2) },
            base_value: round(row.base_value, 3), pred_check: round(row.pred_check, 3),
            features, groups: Object.entries(groups).map(([name, phi]) => ({ name, phi: round(phi, 3) })).sort((a, b) => Math.abs(b.phi || 0) - Math.abs(a.phi || 0)),
            meta: { model: m.model || null, base_kind: m.base_kind || null, base_kind_text: m.base_kind_text || null, note: m.note || null,
                max_additivity_error: m.max_additivity_error ?? null },
        });
    }));

    // Độ quan trọng cục bộ của đặc trưng cho cả lần chạy (TB |φ|)
    router.get('/shap/summary', handle('/api/forecast/shap/summary', async (req, res) => {
        const q = params(req, res, ['date_t', 'delta_t']);
        if (!q) return;
        const used = await resolveRun('forecast_shap_summary', q.date_t, q.delta_t);
        if (!used) return res.status(404).json({ status: 'not_found', hint: 'Chưa có shap_summary.' });
        const r = await run(`SELECT feature, label, mean_value, mean_phi, mean_abs_phi, n FROM forecast_shap_summary
                              WHERE date_t = $1::date AND delta_t = $2::float8 ORDER BY mean_abs_phi DESC`, [used.date_t, used.delta_t]);
        res.json({ status: 'success', used: { date_t: used.date_t, delta_t: used.delta_t }, data: r.rows });
    }));

    // ------------------------------------------------------------------ TỰ KIỂM CHỨNG: tóm tắt + RMSE chạy theo thời gian
    router.get('/verification/summary', handle('/api/forecast/verification/summary', async (req, res) => {
        const [runs, roll, meta] = await Promise.all([
            run(`SELECT ${sel(['date_t', 'date_obs', 'source', 'status', 'msg', 'delta_actual', 'obs_rank', 'n_forecast', 'n_verified', 'obs_coverage',
                'rmse', 'mae', 'bias', 'r2', 'coverage', 'nominal_coverage', 'mean_width', 'rmse_persistence', 'rmse_climatology',
                'skill_vs_persistence', 'skill_vs_climatology'])}
                   FROM forecast_verification ORDER BY date_obs, date_t, source`),
            run(`SELECT ${sel(['date_t', 'date_obs', 'source', 'delta_actual', 'n_verified', 'rmse', 'rolling_rmse', 'rolling_rmse_persistence',
                'rolling_rmse_climatology', 'rolling_coverage', 'cum_rmse', 'n_runs_in_window', 'coverage', 'nominal_coverage'])}
                   FROM forecast_verification_rolling ORDER BY date_obs, date_t`),
            run('SELECT * FROM forecast_verification_meta LIMIT 1'),
        ]);
        const m = meta.rows[0] || {};
        let pending = [];
        try { pending = JSON.parse(m.pending_json || '[]'); } catch { /* giữ [] */ }
        const num = (rows) => rows.map((r) => Object.fromEntries(Object.entries(r).map(([k, v]) => [k, typeof v === 'number' ? round(v, 4) : v])));
        res.json({
            status: 'success',
            meta: {
                model: m.model || null, reference_rmse: round(m.reference_rmse, 3) ?? null, window: m.window ?? null, max_rank: m.max_rank ?? null,
                latest_forecast_t: m.latest_forecast_t || null, latest_obs_date: m.latest_obs_date || null, n_verified_pairs: m.n_verified_pairs ?? null,
                drift: {
                    status: m.drift_status || 'insufficient', ratio_vs_reference: round(m.drift_ratio_vs_reference, 3) ?? null,
                    beats_persistence: m.drift_beats_persistence ?? null, rolling_rmse: round(m.drift_rolling_rmse, 3) ?? null,
                    n_runs: m.drift_n_runs ?? null, retrain_recommended: !!m.drift_retrain_recommended,
                },
                pending,
            },
            runs: num(runs.rows), rolling: num(roll.rows),
        });
    }));

    // Chọn một cặp (date_t, date_obs, source) có sai số theo ô; mặc định cặp mới nhất (ưu tiên nguồn 'stored')
    async function resolvePair(q) {
        const { date_t: dateT, date_obs: dateObs, source } = q;
        const r = await run(
            `SELECT date_t, date_obs, source, delta_actual FROM forecast_verification_cells
              WHERE ($1::date IS NULL OR date_t = $1::date) AND ($2::date IS NULL OR date_obs = $2::date) AND ($3 = 'all' OR source = $3)
              GROUP BY date_t, date_obs, source, delta_actual
              ORDER BY date_obs DESC, date_t DESC, (source = 'stored') DESC LIMIT 1`, [dateT, dateObs, source]);
        return r.rows[0] || null;
    }

    router.get('/verification/pairs', handle('/api/forecast/verification/pairs', async (req, res) => {
        const r = await run(
            `SELECT c.date_t, c.date_obs, c.source, c.delta_actual, count(*) AS n, v.obs_rank, v.rmse, v.coverage
               FROM forecast_verification_cells c
               LEFT JOIN forecast_verification v ON v.date_t = c.date_t AND v.date_obs = c.date_obs AND v.source = c.source AND v.status = 'verified'
              GROUP BY c.date_t, c.date_obs, c.source, c.delta_actual, v.obs_rank, v.rmse, v.coverage
              ORDER BY c.date_obs DESC, c.date_t DESC`);
        res.json({ status: 'success', pairs: r.rows.map((p) => ({ ...p, rmse: round(p.rmse, 3), coverage: round(p.coverage, 3) })) });
    }));

    // Sai số thật từng ô của một cặp: error = dự báo − quan sát (°C)
    router.get('/verification/cells', handle('/api/forecast/verification/cells', async (req, res) => {
        const q = params(req, res, ['date_t', 'date_obs', 'source']);
        if (!q) return;
        const pair = await resolvePair(q);
        if (!pair) return res.status(404).json({ status: 'not_found', hint: 'Không có cặp kiểm chứng nào khớp (chỉ giữ các cặp mới nhất, tham số --cells_runs của 24). Xem /api/forecast/verification/pairs.' });
        const cols = ['point_id', 'lon', 'lat', 'ADM2_NAME', 'LST_t', 'LST_pred', 'LST_lo', 'LST_hi', 'LST_obs', 'error', 'in_interval'];
        const r = await run(`SELECT ${sel(cols)} FROM forecast_verification_cells
                              WHERE date_t = $1::date AND date_obs = $2::date AND source = $3 ORDER BY point_id LIMIT ${MAX_POINTS}`,
            [pair.date_t, pair.date_obs, pair.source]);
        res.json({ status: 'success', used: pair, ...compact(r, cols, { LST_t: 2, LST_pred: 2, LST_lo: 2, LST_hi: 2, LST_obs: 2, error: 2, in_interval: 0 }) });
    }));

    router.get('/verification/districts', handle('/api/forecast/verification/districts', async (req, res) => {
        const q = params(req, res, ['date_t', 'date_obs', 'source']);
        if (!q) return;
        const { date_t: dateT, date_obs: dateObs, source } = q;
        const pair = await run(
            `SELECT date_t, date_obs, source FROM forecast_verification_district
              WHERE ($1::date IS NULL OR date_t = $1::date) AND ($2::date IS NULL OR date_obs = $2::date) AND ($3 = 'all' OR source = $3)
              GROUP BY date_t, date_obs, source ORDER BY date_obs DESC, date_t DESC, (source = 'stored') DESC LIMIT 1`, [dateT, dateObs, source]);
        if (!pair.rows[0]) return res.status(404).json({ status: 'not_found', hint: 'Không có cặp kiểm chứng nào khớp.' });
        const p = pair.rows[0];
        const r = await run(`SELECT "ADM1_NAME", "ADM2_NAME", n, rmse, mae, bias, coverage FROM forecast_verification_district
                              WHERE date_t = $1::date AND date_obs = $2::date AND source = $3 ORDER BY rmse DESC NULLS LAST`, [p.date_t, p.date_obs, p.source]);
        res.json({ status: 'success', used: p, data: r.rows.map((x) => ({ ...x, rmse: round(x.rmse, 3), mae: round(x.mae, 3), bias: round(x.bias, 3), coverage: round(x.coverage, 3) })) });
    }));

    // ------------------------------------------------------------------ VECTOR TILES (tuỳ chọn — cần PostGIS ≥ 3.0 và bảng forecast_cells có cột geometry)
    // GET /api/forecast/tiles/{z}/{x}/{y}.pbf?date_t=&delta_t=    — mỗi ô là một HÌNH VUÔNG cạnh `cell_size_m` mét trên mặt đất (đã hiệu chỉnh độ giãn của EPSG:3857), id đối tượng = point_id, thuộc tính: pred, lo, hi, has_data
    // Khi chạy với DB không có PostGIS: trả 501 kèm hướng dẫn (giao diện mặc định không cần route này — dùng lớp ô vuông canvas).
    router.get('/tiles/:z/:x/:y.pbf', handle('/api/forecast/tiles', async (req, res) => {
        const z = pickInt(req.params.z, 0, 22);
        const x = pickInt(req.params.x, 0, 2 ** 22);
        const y = pickInt(req.params.y.replace(/\.pbf$/, ''), 0, 2 ** 22);
        if (z === null || x === null || y === null) return res.status(400).json({ status: 'error', error: 'z/x/y không hợp lệ' });
        const q = params(req, res, ['date_t', 'delta_t']);
        if (!q) return;
        const used = await resolveRun('forecast_cells', q.date_t, q.delta_t);
        if (!used) return res.status(404).json({ status: 'not_found', hint: 'Chưa có lưới dự báo.' });
        const size = (await tryRun('SELECT cell_size_m FROM pipeline_status LIMIT 1')) || { rows: [] };
        const half = ((size.rows[0] && size.rows[0].cell_size_m) || 1000) / 2;
        let tile;
        try {
            tile = await pool.query({
                text: `WITH env AS (SELECT ST_TileEnvelope($1::int, $2::int, $3::int) AS g),
                            c AS (SELECT point_id, "LST_pred_v2" AS pred, "LST_lo" AS lo, "LST_hi" AS hi, has_data,
                                         ST_Expand(ST_Transform(geometry, 3857), $6::float8 / cos(radians(lat))) AS sq
                                    FROM forecast_cells, env
                                   WHERE date_t = $4::date AND delta_t = $5::float8 AND ST_Transform(geometry, 3857) && env.g),
                            m AS (SELECT point_id, pred, lo, hi, has_data, ST_AsMVTGeom(sq, (SELECT g FROM env), 4096, 64, true) AS geom FROM c)
                    SELECT ST_AsMVT(m.*, 'cells', 4096, 'geom', 'point_id') AS mvt FROM m WHERE geom IS NOT NULL`,
                values: [z, x, y, used.date_t, used.delta_t, half * 1.0],
            });
        } catch (err) {
            if (err && (err.code === '42883' || err.code === '42703' || /geometry|ST_/i.test(err.message || ''))) {
                return res.status(501).json({ status: 'unsupported', hint: 'Cần PostgreSQL có PostGIS và bảng forecast_cells có cột geometry (24_export_to_postgis_nhom3.py tự thêm khi dò thấy PostGIS). Xem README_NHOM3 mục vector tiles.' });
            }
            throw err;
        }
        const buf = tile.rows[0] && tile.rows[0].mvt;
        res.set('Content-Type', 'application/vnd.mapbox-vector-tile');
        res.status(buf && buf.length ? 200 : 204).send(buf && buf.length ? buf : '');
    }));

    return router;
};
