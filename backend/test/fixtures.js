// Dữ liệu mẫu nhỏ cho test backend — dựng trong một SCHEMA TẠM của PostgreSQL (không đụng bảng thật), xoá sau khi chạy xong.
//
// Cần biến môi trường LST_DB_URL (hoặc TEST_DB_URL) trỏ tới một PostgreSQL bất kỳ (PostGIS không bắt buộc).
// Không có biến này -> các test cần DB tự bỏ qua (test không cần DB vẫn chạy).
//
// Pool dùng `search_path = <schema tạm>` nên các route (truy vấn tên bảng không kèm schema) đọc đúng dữ liệu mẫu;
// các bảng Nhóm 2 (urban_*) KHÔNG có trong schema tạm -> các route /api/urban/* trả 404 'missing' (cũng là một trường hợp cần test).
'use strict';

const fs = require('fs');
const path = require('path');
const { Pool } = require('pg');

const dbUrl = () => process.env.TEST_DB_URL || process.env.LST_DB_URL || null;

const iso = (d) => d.toISOString().slice(0, 10);
const addDays = (s, n) => iso(new Date(Date.parse(`${s}T00:00:00Z`) + n * 86400000));
const daysAgo = (n) => addDays(iso(new Date()), -n);

const RUNS = ['2026-10-25', '2026-10-30'];
const DELTAS = [1, 8];
const FEATURES = [
    ['LST_t', 'Nhiệt độ bề mặt hiện tại (LST tại t)', '°C', 'Trạng thái nhiệt hiện tại'],
    ['NDVI', 'Độ xanh thảm thực vật (NDVI)', null, 'Thảm phủ / đô thị'],
    ['NDBI', 'Mức xây dựng (NDBI)', null, 'Thảm phủ / đô thị'],
    ['NDWI', 'Độ ẩm / mặt nước (NDWI)', null, 'Thảm phủ / đô thị'],
    ['Temp_2m', 'Nhiệt độ không khí 2 m (ERA5)', '°C', 'Thời tiết (ERA5)'],
    ['Precip', 'Lượng mưa (ERA5)', 'mm', 'Thời tiết (ERA5)'],
    ['Humidity', 'Độ ẩm không khí (ERA5)', '%', 'Thời tiết (ERA5)'],
    ['Wind', 'Tốc độ gió (ERA5)', 'm/s', 'Thời tiết (ERA5)'],
    ['Solar', 'Bức xạ mặt trời (ERA5)', 'W/m²', 'Thời tiết (ERA5)'],
    ['delta_t', 'Khoảng dự báo δt (ngày)', 'ngày', 'Khoảng dự báo'],
    ['clim_t', 'Khí hậu tại ngày t (theo tháng/quận)', '°C', 'Trạng thái nhiệt hiện tại'],
    ['anom_t', 'Dị thường hiện tại (LST_t − khí hậu)', '°C', 'Trạng thái nhiệt hiện tại'],
    ['clim_target', 'Khí hậu tại ngày dự báo (theo tháng/quận)', '°C', 'Khí hậu mùa tại ngày dự báo'],
];
const NO_DATA_POINT = 5; // ô không có dữ liệu (không có LST tại t)
const OOR_POINT = 4; // ô có δt ngoài miền đã học (chỉ ở δt = 8)

async function insert(pool, table, rows) {
    if (!rows.length) return;
    const cols = Object.keys(rows[0]);
    const values = [];
    const marks = rows.map((r, i) => `(${cols.map((c, j) => { values.push(r[c]); return `$${i * cols.length + j + 1}`; }).join(',')})`);
    await pool.query(`INSERT INTO ${table} (${cols.map((c) => `"${c}"`).join(',')}) VALUES ${marks.join(',')}`, values);
}

async function seed(pool) {
    // ---- lưới dự báo: 2 lần chạy × 2 δt × 6 ô
    const cells = [];
    for (const t of RUNS) {
        for (const d of DELTAS) {
            for (let i = 0; i < 6; i++) {
                const nodata = i === NO_DATA_POINT;
                const pred = 33 + i * 0.5 + d * 0.05;
                cells.push({
                    point_id: i, lon: 106.6 + 0.015 * i, lat: 10.7, ADM1_NAME: 'Ho Chi Minh', ADM2_NAME: i < 3 ? 'Quan 1' : 'Go Vap',
                    LST_t: nodata ? null : 32 + i * 0.4, NDVI: 0.3, NDBI: 0.1, NDWI: -0.1, Temp_2m: 27, Precip: 0, Humidity: 80, Wind: 2, Solar: 250,
                    reason: nodata ? 'no_lst_t' : null, has_data: !nodata, surface_type: 'urban',
                    date_t: t, delta_t: d, date_forecast: addDays(t, d),
                    LST_pred: nodata ? null : pred, LST_pred_v2: nodata ? null : pred, LST_lo: nodata ? null : pred - 1.7, LST_hi: nodata ? null : pred + 1.7,
                    delta_t_out_of_range: i === OOR_POINT && d === 8, interval_method: 'cqr', interval_coverage: 0.9, model_v2: 'CatBoost|anomaly:aug',
                });
            }
        }
    }
    await insert(pool, 'forecast_cells', cells);

    // ---- SHAP cho lần chạy mới nhất, δt = 8 (phi cộng lại đúng bằng pred − base_value)
    await insert(pool, 'forecast_shap_features', FEATURES.map(([name, label, unit, grp], ord) => ({ ord, name, label, unit, grp })));
    const shap = [];
    for (let i = 0; i < 6; i++) {
        if (i === NO_DATA_POINT) continue;
        const pred = 33 + i * 0.5 + 8 * 0.05;
        const row = { point_id: i, date_t: '2026-10-30', delta_t: 8, base_value: pred - 0.7, pred_check: pred, LST_pred_v2: pred };
        for (const [name] of FEATURES) { row[`phi_${name}`] = 0; row[`val_${name}`] = 1; }
        row.phi_NDVI = -0.5; row.phi_Solar = 1.0; row.phi_LST_t = 0.2;
        shap.push(row);
    }
    await insert(pool, 'forecast_shap', shap);
    await insert(pool, 'forecast_shap_summary', FEATURES.map(([name, label]) => ({
        date_t: '2026-10-30', delta_t: 8, feature: name, label, mean_value: 1, mean_phi: 0.1, mean_abs_phi: 0.2, n: 5,
    })));
    await insert(pool, 'forecast_shap_meta', [{
        created: '2026-11-15T00:00:00Z', model: 'CatBoost|anomaly:aug', model_key: 'cat', base_kind: 'anomaly',
        base_kind_text: 'Điểm xuất phát = khí hậu + dị thường trung bình.', max_additivity_error: 1e-14, note: 'SHAP giải thích mô hình, không phải nhân quả.',
    }]);

    // ---- kiểm chứng
    const ver = (t, o, src, status, rank, delta, rmse, extra = {}) => ({
        date_t: t, date_obs: o, source: src, status, msg: status === 'verified' ? 'obs: cache' : 'chỉ 5/6 ô — dưới ngưỡng', delta_actual: delta, obs_rank: rank,
        model_v2: 'CatBoost|anomaly:aug', interval_method: 'cqr', n_forecast: 5, n_verified: status === 'verified' ? 5 : 1, obs_coverage: 0.9,
        rmse, mae: rmse * 0.8, bias: 0.1, r2: 0.6, corr: 0.8, mean_obs: 34, mean_pred: 34.1, coverage: 0.8, nominal_coverage: 0.9, mean_width: 3.4,
        rmse_persistence: rmse * 2, mae_persistence: rmse * 1.6, rmse_climatology: rmse * 1.3, skill_vs_persistence: 0.5, skill_vs_climatology: 0.23,
        delta_t_out_of_range: false, verified_at: '2026-11-15T00:00:00Z', ...extra,
    });
    const vRows = [
        ver('2026-10-25', '2026-10-30', 'rematched', 'verified', 1, 5, 1.8),
        ver('2026-10-30', '2026-11-04', 'rematched', 'verified', 1, 5, 2.1),
        ver('2026-10-30', '2026-11-04', 'stored', 'verified', 1, 5, 2.0),
        ver('2026-10-30', '2026-11-13', 'rematched', 'skipped_low_obs', 2, 14, null, { rmse: null, mae: null, bias: null, r2: null, corr: null, coverage: null }),
    ];
    await insert(pool, 'forecast_verification', vRows);
    await insert(pool, 'forecast_verification_rolling', [
        { ...ver('2026-10-25', '2026-10-30', 'rematched', 'verified', 1, 5, 1.8), rolling_rmse: 1.8, rolling_rmse_persistence: 3.6, rolling_rmse_climatology: 2.3, rolling_coverage: 0.8, cum_rmse: 1.8, n_runs_in_window: 1 },
        { ...ver('2026-10-30', '2026-11-04', 'rematched', 'verified', 1, 5, 2.1), rolling_rmse: 1.96, rolling_rmse_persistence: 3.9, rolling_rmse_climatology: 2.5, rolling_coverage: 0.8, cum_rmse: 1.96, n_runs_in_window: 2 },
    ]);
    const vcells = [];
    for (const [src, off] of [['rematched', 0], ['stored', 0.1]]) {
        for (let i = 0; i < 5; i++) {
            const pred = 33 + i * 0.5 + 8 * 0.05;
            const obs = pred - 0.3 + (i - 2) * 0.4 + off;
            vcells.push({
                point_id: i, lon: 106.6 + 0.015 * i, lat: 10.7, ADM1_NAME: 'Ho Chi Minh', ADM2_NAME: i < 3 ? 'Quan 1' : 'Go Vap',
                date_t: '2026-10-30', date_obs: '2026-11-04', source: src, delta_actual: 5, LST_t: 32 + i * 0.4, LST_pred: pred, LST_lo: pred - 1.7, LST_hi: pred + 1.7,
                LST_obs: obs, error: pred - obs, abs_error: Math.abs(pred - obs), in_interval: Math.abs(pred - obs) <= 1.7 ? 1 : 0,
            });
        }
    }
    await insert(pool, 'forecast_verification_cells', vcells);
    await insert(pool, 'forecast_verification_district', ['Quan 1', 'Go Vap'].flatMap((q) => ['rematched', 'stored'].map((src) => ({
        date_t: '2026-10-30', date_obs: '2026-11-04', source: src, ADM1_NAME: 'Ho Chi Minh', ADM2_NAME: q, n: 3, rmse: 2.0, mae: 1.6, bias: 0.2, coverage: 0.8,
    }))));
    await insert(pool, 'forecast_verification_meta', [{
        created: '2026-11-15T00:00:00Z', window: 4, max_rank: 2, max_horizon_days: 24, n_forecast_runs: 2, n_verified_pairs: 3, n_headline: 2,
        model: 'CatBoost|anomaly:aug', reference_rmse: 2.4, latest_forecast_t: '2026-10-30', latest_obs_date: '2026-11-04', valid_dates_source: 'cache',
        drift_status: 'ok', drift_ratio_vs_reference: 0.82, drift_beats_persistence: true, drift_n_runs: 2, drift_rolling_rmse: 1.96, drift_reference_rmse: 2.4,
        drift_retrain_recommended: false,
        pending_json: JSON.stringify([{ date_t: '2026-11-08', status: 'waiting', earliest_check: '2026-11-09' }]),
    }]);

    // ---- trạng thái pipeline: dữ liệu mới nhất cách đây 3 ngày -> 'fresh'
    await insert(pool, 'pipeline_status', [{
        observed_until: daysAgo(3), latest_forecast_t: '2026-10-30', n_forecast_runs: 2, n_cells: 6, n_cells_with_data: 5, deltas: '1,8', cell_size_m: 1500.4,
        model_v2: 'CatBoost|anomaly:aug', latest_obs_date: '2026-11-04', n_verified_pairs: 3, rolling_rmse: 1.96, reference_rmse: 2.4, drift_status: 'ok',
        retrain_recommended: false, n_pending_runs: 1, git_sha: null, run_at: '2026-11-15T00:00:00Z', run_source: 'test',
    }]);
    await insert(pool, 'pipeline_runs', [{
        run_at: '2026-11-15T00:00:00Z', git_sha: null, run_source: 'test', observed_until: daysAgo(3), latest_forecast_t: '2026-10-30', n_forecast_runs: 2, drift_status: 'ok',
    }]);
}

// Tạo schema tạm + bảng + dữ liệu mẫu. Trả về { pool, schema, teardown } hoặc null khi không có DB.
async function setup() {
    const url = dbUrl();
    if (!url) return null;
    const schema = `nhom3_test_${process.pid}_${Date.now() % 100000}`;
    const admin = new Pool({ connectionString: url, max: 1 });
    try {
        await admin.query(`CREATE SCHEMA "${schema}"`);
    } catch (err) {
        await admin.end();
        throw new Error(`Không kết nối được CSDL kiểm thử (${err.message}). Đặt LST_DB_URL tới một PostgreSQL chạy được, hoặc bỏ biến này để bỏ qua test DB.`);
    }
    const pool = new Pool({ connectionString: url, options: `-c search_path="${schema}"`, max: 4 });
    await pool.query(fs.readFileSync(path.join(__dirname, 'fixtures', 'schema.sql'), 'utf8'));
    await seed(pool);
    return {
        pool, schema,
        async teardown() {
            await pool.end();
            await admin.query(`DROP SCHEMA "${schema}" CASCADE`);
            await admin.end();
        },
    };
}

module.exports = { setup, dbUrl, RUNS, DELTAS, FEATURES, NO_DATA_POINT, OOR_POINT, addDays, daysAgo };
