-- Lược đồ các bảng Nhóm 3 (khớp 24_export_to_postgis_nhom3.py) dùng cho test backend.
-- Sinh từ CSDL thử nghiệm bằng pg_dump -s; chạy trong schema tạm nên không đụng dữ liệu thật.

CREATE TABLE forecast_cells (
    point_id bigint,
    lon double precision,
    lat double precision,
    "ADM1_NAME" text,
    "ADM2_NAME" text,
    "LST_t" double precision,
    "NDVI" double precision,
    "NDBI" double precision,
    "NDWI" double precision,
    "Temp_2m" double precision,
    "Precip" double precision,
    "Humidity" double precision,
    "Wind" double precision,
    "Solar" double precision,
    reason text,
    has_data boolean,
    surface_type text,
    date_t date,
    delta_t double precision,
    date_forecast date,
    "LST_pred" double precision,
    "LST_pred_v2" double precision,
    "LST_lo" double precision,
    "LST_hi" double precision,
    delta_t_out_of_range boolean,
    interval_method text,
    interval_coverage double precision,
    model_v2 text
);

CREATE TABLE forecast_shap (
    point_id bigint,
    date_t date,
    delta_t double precision,
    base_value double precision,
    "phi_LST_t" double precision,
    "phi_NDVI" double precision,
    "phi_NDBI" double precision,
    "phi_NDWI" double precision,
    "phi_Temp_2m" double precision,
    "phi_Precip" double precision,
    "phi_Humidity" double precision,
    "phi_Wind" double precision,
    "phi_Solar" double precision,
    phi_delta_t double precision,
    phi_clim_t double precision,
    phi_anom_t double precision,
    phi_clim_target double precision,
    "val_LST_t" double precision,
    "val_NDVI" double precision,
    "val_NDBI" double precision,
    "val_NDWI" double precision,
    "val_Temp_2m" double precision,
    "val_Precip" double precision,
    "val_Humidity" double precision,
    "val_Wind" double precision,
    "val_Solar" double precision,
    val_delta_t double precision,
    val_clim_t double precision,
    val_anom_t double precision,
    val_clim_target double precision,
    pred_check double precision,
    "LST_pred_v2" double precision
);

CREATE TABLE forecast_shap_features (
    ord bigint,
    name text,
    label text,
    unit text,
    grp text
);

CREATE TABLE forecast_shap_meta (
    created text,
    model text,
    model_key text,
    base_kind text,
    base_kind_text text,
    max_additivity_error double precision,
    note text
);

CREATE TABLE forecast_shap_summary (
    date_t date,
    delta_t double precision,
    feature text,
    label text,
    mean_value double precision,
    mean_phi double precision,
    mean_abs_phi double precision,
    n bigint
);

CREATE TABLE forecast_verification (
    date_t date,
    date_obs date,
    source text,
    status text,
    msg text,
    delta_actual bigint,
    obs_rank bigint,
    model_v2 text,
    interval_method text,
    n_forecast bigint,
    n_verified bigint,
    obs_coverage double precision,
    rmse double precision,
    mae double precision,
    bias double precision,
    r2 double precision,
    corr double precision,
    mean_obs double precision,
    mean_pred double precision,
    coverage double precision,
    nominal_coverage double precision,
    mean_width double precision,
    rmse_persistence double precision,
    mae_persistence double precision,
    rmse_climatology double precision,
    skill_vs_persistence double precision,
    skill_vs_climatology double precision,
    delta_t_out_of_range boolean,
    verified_at text
);

CREATE TABLE forecast_verification_cells (
    point_id bigint,
    lon double precision,
    lat double precision,
    "ADM1_NAME" text,
    "ADM2_NAME" text,
    date_t date,
    date_obs date,
    source text,
    delta_actual bigint,
    "LST_t" double precision,
    "LST_pred" double precision,
    "LST_lo" double precision,
    "LST_hi" double precision,
    "LST_obs" double precision,
    error double precision,
    abs_error double precision,
    in_interval double precision
);

CREATE TABLE forecast_verification_district (
    date_t date,
    date_obs date,
    source text,
    "ADM1_NAME" text,
    "ADM2_NAME" text,
    n bigint,
    rmse double precision,
    mae double precision,
    bias double precision,
    coverage double precision
);

CREATE TABLE forecast_verification_meta (
    created text,
    "window" bigint,
    max_rank bigint,
    max_horizon_days bigint,
    n_forecast_runs bigint,
    n_verified_pairs bigint,
    n_headline bigint,
    model text,
    reference_rmse double precision,
    latest_forecast_t date,
    latest_obs_date date,
    valid_dates_source text,
    drift_status text,
    drift_ratio_vs_reference double precision,
    drift_beats_persistence boolean,
    drift_n_runs bigint,
    drift_rolling_rmse double precision,
    drift_reference_rmse double precision,
    drift_retrain_recommended boolean,
    pending_json text
);

CREATE TABLE forecast_verification_rolling (
    date_t date,
    date_obs date,
    source text,
    status text,
    msg text,
    delta_actual bigint,
    obs_rank bigint,
    model_v2 text,
    interval_method text,
    n_forecast bigint,
    n_verified bigint,
    obs_coverage double precision,
    rmse double precision,
    mae double precision,
    bias double precision,
    r2 double precision,
    corr double precision,
    mean_obs double precision,
    mean_pred double precision,
    coverage double precision,
    nominal_coverage double precision,
    mean_width double precision,
    rmse_persistence double precision,
    mae_persistence double precision,
    rmse_climatology double precision,
    skill_vs_persistence double precision,
    skill_vs_climatology double precision,
    delta_t_out_of_range boolean,
    verified_at text,
    rolling_rmse double precision,
    rolling_rmse_persistence double precision,
    rolling_rmse_climatology double precision,
    rolling_coverage double precision,
    cum_rmse double precision,
    n_runs_in_window double precision
);

CREATE TABLE pipeline_runs (
    run_at text,
    git_sha text,
    run_source text,
    observed_until date,
    latest_forecast_t date,
    n_forecast_runs bigint,
    drift_status text
);

CREATE TABLE pipeline_status (
    observed_until date,
    latest_forecast_t date,
    n_forecast_runs bigint,
    n_cells bigint,
    n_cells_with_data bigint,
    deltas text,
    cell_size_m double precision,
    model_v2 text,
    latest_obs_date date,
    n_verified_pairs bigint,
    rolling_rmse double precision,
    reference_rmse double precision,
    drift_status text,
    retrain_recommended boolean,
    n_pending_runs bigint,
    git_sha text,
    run_at text,
    run_source text
);
