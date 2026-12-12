"""
BƯỚC 22 — VÒNG ĐỐI CHIẾU DỰ BÁO vs THỰC ĐO ("hệ thống tự kiểm chứng")                        [Nhóm 3 · mục 1]
=====================================================================================================
Mỗi lần 10 + 10b sinh lưới dự báo cho ngày t (forecast_grid_v2_<t>.csv). Khi ảnh Landsat hợp lệ của ngày t' > t về,
script này TỰ:
  1. tìm các lưới dự báo đang chờ kiểm chứng và các ngày quan sát hợp lệ mới (từ cache 04, cùng tiêu chí ghép cặp);
  2. lấy LST thật tại đúng các ô lưới của ngày t' (Earth Engine, lưu cache obs_grid_<t'>.csv — hoặc dùng file có sẵn);
  3. so dự báo CHO ĐÚNG khoảng cách delta = t' − t với LST thật => sai số thật từng ô (dự báo − quan sát);
  4. ghi bảng tóm tắt từng lần kiểm chứng (RMSE/MAE/bias/R², độ phủ khoảng tin cậy thực tế so với danh nghĩa,
     so với Persistence/Climatology), bảng theo quận, bảng theo ô, và RMSE CHẠY THEO THỜI GIAN (cửa sổ cuộn + tích lũy);
  5. đánh giá "mô hình có xuống cấp không" (so với RMSE lúc kiểm thử và so với Persistence) -> cờ gợi ý huấn luyện lại.

Hai nguồn dự báo cho một cặp (t, t'):
  stored     lưới dự báo ĐÃ CÔNG BỐ có đúng delta_t = t' − t (ví dụ bạn đã chọn delta_t = 8 mà ảnh về đúng ngày t+8);
  rematched  không có delta đó trong lưới -> chạy lại ĐÚNG mô hình/hiệu chuẩn đã dùng ở 10b với delta thật. Chỉ dùng đặc trưng
             có tại t (LST_t, NDVI/NDBI/NDWI, ERA5 lúc t — đã nằm trong forecast_grid) nên KHÔNG rò rỉ tương lai; delta_t vốn là
             đầu vào của bài toán (nhãn = LST ở ngày quan sát hợp lệ kế tiếp). Tắt bằng --no_rematch.
obs_rank = 1 là ngày hợp lệ KẾ TIẾP sau t (đúng định nghĩa nhãn lúc huấn luyện) — chuỗi 'tiêu đề' dùng hạng này;
hạng 2, 3... vẫn được lưu để xem sai số tăng thế nào khi nhìn xa hơn (--max_rank).

Idempotent: lần chạy sau chỉ xử lý cặp (t, t', nguồn) CHƯA có (--redo để làm lại). Chạy tuần tự sau 04 (ngày mới) và 10/10b (lưới mới).

Đầu ra (trong --data_dir):
    verification_summary.csv      mỗi dòng một lần kiểm chứng (kể cả bị bỏ: status + msg)
    verification_district.csv     theo quận/huyện
    verification_rolling.csv      chuỗi tiêu đề (obs_rank=1, đã kiểm chứng) kèm RMSE cuộn/tích lũy
    verification_cells/cells_<t>_<t'>_<nguồn>.csv.gz   sai số từng ô (dùng vẽ bản đồ sai số)
    verification_meta.json        RMSE tham chiếu, đánh giá xuống cấp, danh sách đang chờ, tham số
    obs_grid_<t'>.csv             cache LST thật tại ô lưới (point_id, lon, lat, LST_C)
    figures/verification_rmse_over_time.png

Cách chạy (từ scripts/):
    python 22_verify_forecasts.py --project YOUR_GEE_PROJECT        # tự lấy ảnh mới từ GEE nếu thiếu cache
    python 22_verify_forecasts.py --no_fetch                         # chỉ dùng obs_grid_*.csv đã có (không cần GEE)
    python 22_verify_forecasts.py --dry_run                          # chỉ liệt kê việc sẽ làm
    python 22_verify_forecasts.py --max_rank 3 --window 6 --redo
"""

import argparse
import glob
import importlib.util
import json
import os
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _THIS_DIR)
import verify_utils as vu  # noqa: E402

SUMMARY_COLS = [
    "date_t", "date_obs", "source", "status", "msg", "delta_actual", "obs_rank", "model_v2", "interval_method",
    "n_forecast", "n_verified", "obs_coverage", "rmse", "mae", "bias", "r2", "corr", "mean_obs", "mean_pred",
    "coverage", "nominal_coverage", "mean_width", "rmse_persistence", "mae_persistence", "rmse_climatology",
    "skill_vs_persistence", "skill_vs_climatology", "delta_t_out_of_range", "verified_at",
]
CELL_COLS = ["point_id", "lon", "lat", "ADM1_NAME", "ADM2_NAME", "date_t", "date_obs", "source", "delta_actual",
             "LST_t", "LST_pred", "LST_lo", "LST_hi", "LST_obs", "error", "abs_error", "in_interval"]
DISTRICT_COLS = ["date_t", "date_obs", "source", "ADM1_NAME", "ADM2_NAME", "n", "rmse", "mae", "bias", "coverage"]
BASE_KEEP = ["point_id", "lon", "lat", "ADM1_NAME", "ADM2_NAME", "LST_t", "NDVI", "NDBI", "NDWI",
             "Temp_2m", "Precip", "Humidity", "Wind", "Solar"]


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _as_bool(s: pd.Series) -> pd.Series:
    return s.astype(str).str.lower().isin(["true", "1"])


def _read_csv(path):
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        return None
    try:
        return pd.read_csv(path)
    except pd.errors.EmptyDataError:
        return None


# ---------------------------------------------------------------------
# NẠP LƯỚI DỰ BÁO
# ---------------------------------------------------------------------

def load_runs(data_dir: str, only_date: str | None = None) -> dict:
    """date_t -> DataFrame lưới dự báo. Ưu tiên forecast_grid_v2_<t>.csv (có LST_pred_v2 + khoảng tin cậy); chưa có thì dùng bản gốc
    (cột LST_pred của 06, không có khoảng, không chạy lại được)."""
    runs = {}
    for path in sorted(glob.glob(os.path.join(data_dir, "forecast_grid_*.csv"))):
        base = os.path.basename(path)
        is_v2 = base.startswith("forecast_grid_v2_")
        t = base.replace("forecast_grid_v2_", "").replace("forecast_grid_", "").replace(".csv", "")
        if only_date and t != only_date:
            continue
        if t in runs and not is_v2:
            continue  # đã có bản v2 của ngày này
        df = _read_csv(path)
        if df is None or not len(df):
            continue
        need = {"point_id", "lon", "lat", "delta_t", "has_data"}
        if not need <= set(df.columns):
            print(f"   ⚠️  {base} thiếu cột {sorted(need - set(df.columns))} — bỏ qua.")
            continue
        df = df.copy()
        df["has_data"] = _as_bool(df["has_data"])
        df["date_t"] = t
        df["_v2"] = is_v2
        runs[t] = df
    return runs


# ---------------------------------------------------------------------
# NGÀY QUAN SÁT HỢP LỆ
# ---------------------------------------------------------------------

def find_valid_dates(data_dir: str, min_valid_frac: float, extra: list | None) -> tuple:
    """(danh_sách_ngày_hợp_lệ, nguồn_mô_tả). Dùng cache của 04 (cache_lst_dates/cache_lst/sampling_frame) nếu đủ;
    không có thì dùng các ngày của obs_grid_*.csv đã có (việc lọc độ phủ khi đó do --min_obs_frac đảm nhiệm)."""
    if extra:
        return sorted(set(extra)), "tham số --obs_dates"
    dates = _read_csv(os.path.join(data_dir, "cache_lst_dates.csv"))
    lst = _read_csv(os.path.join(data_dir, "cache_lst.csv"))
    frame = _read_csv(os.path.join(data_dir, "sampling_frame.csv"))
    if dates is not None and lst is not None and frame is not None:
        return vu.valid_observation_dates(dates, lst, frame, min_valid_frac), "cache của 04 (cache_lst_dates + cache_lst + sampling_frame)"
    files = sorted(glob.glob(os.path.join(data_dir, "obs_grid_*.csv")))
    got = [os.path.basename(f)[len("obs_grid_"):-len(".csv")] for f in files]
    return got, ("các file obs_grid_*.csv có sẵn (thiếu cache của 04 nên không lọc được độ phủ theo diện tích)" if got else "không có")


# ---------------------------------------------------------------------
# QUAN SÁT TẠI Ô LƯỚI
# ---------------------------------------------------------------------

def obs_path(data_dir: str, date_obs: str) -> str:
    return os.path.join(data_dir, f"obs_grid_{date_obs}.csv")


def _load_module(name: str, fname: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(_THIS_DIR, fname))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def fetch_obs_gee(args, grid: pd.DataFrame, date_obs: str) -> pd.DataFrame:
    """LST thật (°C) tại các ô lưới của ngày date_obs từ Earth Engine — CÙNG bộ mặt nạ/ngưỡng đã dùng khi dựng dataset
    (đọc từ cache_manifest.json như 10_build_inference_grid.py)."""
    if not args.project:
        raise RuntimeError("thiếu --project (cần cho Earth Engine); hoặc dùng --no_fetch với obs_grid_*.csv có sẵn")
    pf = _load_module("prepare_features", "03_prepare_features.py")
    bd = _load_module("build_dataset", "04_build_dataset.py")
    mp = os.path.join(args.data_dir, "cache_manifest.json")
    manifest = {}
    if os.path.exists(mp):
        with open(mp, "r", encoding="utf-8") as f:
            manifest = json.load(f)
    lst_p = manifest.get("lst", {})
    mask_kwargs = dict(zscore_threshold=lst_p.get("zscore_threshold", 3.0), focal_radius_px=lst_p.get("focal_radius_px", 2),
                       apply_zscore=True, max_st_unc_k=lst_p.get("max_st_unc_k", pf.DEFAULT_MAX_ST_UNC_K))
    pf.init_ee(args.project)
    roi = pf.load_boundary_roi(args.boundary)
    img = bd._lst_image_for_date(roi, date_obs, mask_kwargs).select("LST_C")
    vals = pf.reduce_at_points(img, grid[["point_id", "lon", "lat"]], ["LST_C"], label=date_obs)
    out = grid[["point_id", "lon", "lat"]].merge(vals[["point_id", "LST_C"]], on="point_id", how="left")
    return out


def get_obs(args, grid: pd.DataFrame, date_obs: str):
    """(bảng_obs | None, thông_điệp). Dùng cache obs_grid_<ngày>.csv; thiếu thì lấy từ GEE (trừ khi --no_fetch)."""
    path = obs_path(args.data_dir, date_obs)
    if os.path.exists(path) and not args.refetch:
        o = _read_csv(path)
        if o is not None and {"lon", "lat", "LST_C"} <= set(o.columns):
            return o, "cache"
    if args.no_fetch:
        return None, f"chưa có {os.path.basename(path)} và đang --no_fetch"
    try:
        o = fetch_obs_gee(args, grid, date_obs)
    except Exception as e:  # noqa: BLE001
        return None, f"không lấy được ảnh {date_obs} từ GEE ({type(e).__name__}: {str(e)[:120]})"
    o.to_csv(path, index=False)
    return o, "GEE"


# ---------------------------------------------------------------------
# DỰ BÁO CHO ĐÚNG delta
# ---------------------------------------------------------------------

class Rematcher:
    """Nạp 1 lần mô hình v2 + hiệu chuẩn + (tuỳ chọn) mô hình phân vị để chạy lại dự báo với delta thật."""

    def __init__(self, data_dir: str, model_file: str):
        import eval_utils as eu

        self.eu = eu
        self.bundle = eu.load_bundle(data_dir, model_file)
        self.calib = eu.load_json(os.path.join(data_dir, "interval_calibration.json"))
        if self.calib is None:
            raise SystemExit("❌ Không thấy interval_calibration.json — chạy 13_uncertainty_delta_t.py trước (hoặc dùng --no_rematch).")
        qpath = os.path.join(data_dir, "quantile_model_v2.pkl")
        self.qbundle = None
        if os.path.exists(qpath) and "cqr" in self.calib:
            import pickle

            with open(qpath, "rb") as f:
                self.qbundle = pickle.load(f)
        v = eu.Variant.from_dict(self.bundle["variant"])
        self.clim = v.clim
        self.model_label = f"{self.bundle['model_name']}|{self.bundle['target_mode']}:{self.bundle['feature_set']}"
        self.nominal = float(self.calib.get("coverage", np.nan))

    def predict(self, base: pd.DataFrame, delta: float, date_t: str, date_obs: str, method: str) -> pd.DataFrame:
        X = base.copy()
        X["delta_t"] = float(delta)
        X["date_t"] = date_t
        X["date_target"] = date_obs
        use = "cqr" if (method == "cqr" and self.qbundle is not None) else "conformal"
        o = self.eu.predict_with_interval(self.bundle, self.calib, X, use, self.qbundle if use == "cqr" else None)
        out = base.copy()
        out["LST_pred"], out["LST_lo"], out["LST_hi"] = o["LST_pred"].to_numpy(), o["LST_lo"].to_numpy(), o["LST_hi"].to_numpy()
        out["delta_t_out_of_range"] = o["delta_t_out_of_range"].to_numpy()
        return out, use


def clim_target(clim, frame: pd.DataFrame, date_obs: str):
    if clim is None or not len(frame):
        return np.full(len(frame), np.nan)
    f = frame.copy()
    f["date_target"] = date_obs
    return clim.lookup(f, "date_target")


# ---------------------------------------------------------------------
# VÒNG CHÍNH
# ---------------------------------------------------------------------

def load_state(data_dir: str):
    s = _read_csv(os.path.join(data_dir, "verification_summary.csv"))
    d = _read_csv(os.path.join(data_dir, "verification_district.csv"))
    if s is None:
        s = pd.DataFrame(columns=SUMMARY_COLS)
    if d is None:
        d = pd.DataFrame(columns=DISTRICT_COLS)
    return s, d


def done_keys(summary: pd.DataFrame) -> set:
    ok = summary[summary["status"].isin(vu.DONE_STATUSES)]
    return {(r.date_t, r.date_obs, r.source) for r in ok.itertuples()}


def process_pair(args, run_df, date_t, nxt, rem, ref_cache) -> tuple:
    """Kiểm chứng một cặp (t, t'). Trả (dòng_tóm_tắt, bảng_ô | None, bảng_quận | None, nguồn)."""
    date_obs, delta_actual, rank = nxt["date_obs"], nxt["delta_actual"], nxt["obs_rank"]
    has = run_df[run_df["has_data"]]
    base_cols = [c for c in BASE_KEEP if c in has.columns]
    base = has.drop_duplicates("point_id")[base_cols].reset_index(drop=True)
    row = {"date_t": date_t, "date_obs": date_obs, "delta_actual": delta_actual, "obs_rank": rank,
           "n_forecast": int(len(base)), "verified_at": now_iso()}
    if not len(base):
        return {**row, "source": "stored", "status": "skipped_low_obs", "msg": "lưới không có ô nào has_data"}, None, None, "stored"

    # nguồn dự báo
    stored = has[(has["delta_t"] - delta_actual).abs() < 0.5].drop_duplicates("point_id")
    use_stored = len(stored) > 0
    if use_stored:
        source = "stored"
        if run_df["_v2"].iloc[0] and "LST_pred_v2" in stored.columns:
            fc = stored[base_cols].copy()
            fc["LST_pred"] = stored["LST_pred_v2"].to_numpy()
            fc["LST_lo"] = stored["LST_lo"].to_numpy() if "LST_lo" in stored.columns else np.nan
            fc["LST_hi"] = stored["LST_hi"].to_numpy() if "LST_hi" in stored.columns else np.nan
            fc["delta_t_out_of_range"] = _as_bool(stored["delta_t_out_of_range"]).to_numpy() if "delta_t_out_of_range" in stored.columns else False
            method = str(stored["interval_method"].iloc[0]) if "interval_method" in stored.columns else "conformal"
            model_label = str(stored["model_v2"].iloc[0]) if "model_v2" in stored.columns else "v2"
            nominal = float(stored["interval_coverage"].iloc[0]) if "interval_coverage" in stored.columns else np.nan
        else:  # chỉ có bản gốc (06)
            fc = stored[base_cols].copy()
            fc["LST_pred"] = stored["LST_pred"].to_numpy() if "LST_pred" in stored.columns else np.nan
            fc["LST_lo"] = fc["LST_hi"] = np.nan
            fc["delta_t_out_of_range"] = False
            method, model_label, nominal = "none", str(stored["model"].iloc[0]) if "model" in stored.columns else "v1", np.nan
    else:
        source = "rematched"
        if rem is None or not run_df["_v2"].iloc[0]:
            return {**row, "source": "rematched", "status": "no_forecast",
                    "msg": f"lưới t={date_t} không có delta_t≈{delta_actual} và không chạy lại được (--no_rematch hoặc chỉ có bản v1)"}, None, None, "rematched"
        method0 = str(has["interval_method"].iloc[0]) if "interval_method" in has.columns else "conformal"
        fc, method = rem.predict(base, delta_actual, date_t, date_obs, method0)
        model_label, nominal = rem.model_label, rem.nominal
    row.update({"source": source, "model_v2": model_label, "interval_method": method})

    # quan sát thật
    grid = run_df.drop_duplicates("point_id")[["point_id", "lon", "lat"]].reset_index(drop=True)
    key = (date_obs, int(len(grid)))
    if key not in ref_cache:
        ref_cache[key] = get_obs(args, grid, date_obs)
    obs, how = ref_cache[key]
    if obs is None:
        return {**row, "status": "no_obs", "msg": how}, None, None, source
    pairs, matched = vu.pair_forecast_with_obs(fc, obs)
    if matched < 0.5:
        return {**row, "status": "grid_mismatch",
                "msg": f"chỉ {matched * 100:.0f}% ô lưới khớp tọa độ với {os.path.basename(obs_path(args.data_dir, date_obs))} "
                       f"(lưới khác?) — xoá file đó hoặc dùng --refetch"}, None, None, source

    # baseline khí hậu trên cùng ô
    clim = rem.clim if rem is not None else None
    if clim is not None:
        pairs["clim_target"] = clim_target(clim, pairs.assign(date_t=date_t), date_obs)
    cells = vu.add_error_columns(pairs)
    frac = len(cells) / max(len(base), 1)
    if len(cells) < args.min_cells or frac < args.min_obs_frac:
        return {**row, "status": "skipped_low_obs", "n_verified": int(len(cells)), "obs_coverage": frac,
                "msg": f"chỉ {len(cells)}/{len(base)} ô ({frac * 100:.1f}%) có quan sát hợp lệ — dưới ngưỡng "
                       f"(--min_obs_frac {args.min_obs_frac}, --min_cells {args.min_cells}); thường do mây"}, None, None, source

    summ = vu.summarize_pairs(cells, n_forecast=len(base), nominal_coverage=nominal)
    summ["delta_t_out_of_range"] = bool(cells["delta_t_out_of_range"].astype(bool).mean() > 0.5) if "delta_t_out_of_range" in cells else False
    cells["date_t"], cells["date_obs"], cells["source"], cells["delta_actual"] = date_t, date_obs, source, delta_actual
    dist = vu.district_table(cells)
    dist.insert(0, "source", source)
    dist.insert(0, "date_obs", date_obs)
    dist.insert(0, "date_t", date_t)
    cells_out = cells[[c for c in CELL_COLS if c in cells.columns]].copy()
    for c in ("LST_t", "LST_pred", "LST_lo", "LST_hi", "LST_obs", "error", "abs_error"):
        if c in cells_out:
            cells_out[c] = cells_out[c].round(3)
    return {**row, **summ, "status": "verified", "msg": f"obs: {how}"}, cells_out, dist, source


def headline(summary: pd.DataFrame, source_filter: str = "all") -> pd.DataFrame:
    """Chuỗi tiêu đề: đã kiểm chứng, obs_rank = 1 (ngày hợp lệ kế tiếp). Mỗi (t, t') chỉ một dòng: ưu tiên 'stored' hơn 'rematched'."""
    h = summary[(summary["status"] == "verified") & (summary["obs_rank"] == 1)].copy()
    if source_filter != "all":
        h = h[h["source"] == source_filter]
    h["_pref"] = (h["source"] != "stored").astype(int)
    h = h.sort_values(["date_obs", "date_t", "_pref"]).drop_duplicates(["date_t", "date_obs"], keep="first").drop(columns="_pref")
    return h.reset_index(drop=True)


def plot_over_time(roll: pd.DataFrame, ref_rmse, path: str) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    INK, MUTED, GRID = "#0b0b0b", "#898781", "#e1e0d9"
    BLUE, ORANGE, GREEN = "#2a78d6", "#eb6834", "#1baf7a"
    fig, (ax, ax2) = plt.subplots(2, 1, figsize=(9, 6.4), sharex=True, gridspec_kw={"height_ratios": [3, 1.6]})
    x = pd.to_datetime(roll["date_obs"])
    ax.plot(x, roll["rmse"], "o", color=BLUE, alpha=0.55, ms=5, label="RMSE từng lần kiểm chứng")
    ax.plot(x, roll["rolling_rmse"], "-", color=BLUE, lw=2.2, label="RMSE cuộn (mô hình)")
    if roll["rolling_rmse_persistence"].notna().any():
        ax.plot(x, roll["rolling_rmse_persistence"], "--", color=ORANGE, lw=1.8, label="RMSE cuộn (Persistence)")
    if roll["rolling_rmse_climatology"].notna().any():
        ax.plot(x, roll["rolling_rmse_climatology"], ":", color=GREEN, lw=1.8, label="RMSE cuộn (Climatology)")
    if ref_rmse:
        ax.axhline(ref_rmse, color=MUTED, lw=1, ls="-.")
        ax.text(x.iloc[0], ref_rmse, f" RMSE lúc kiểm thử = {ref_rmse:.2f}", va="bottom", color=MUTED, fontsize=8)
    ax.set_ylabel("RMSE (°C)")
    ax.set_title("Tự kiểm chứng: dự báo vs LST Landsat thật theo thời gian", loc="left", color=INK, fontsize=11)
    ax.legend(frameon=False, fontsize=8, ncol=2)
    ax2.plot(x, roll["rolling_coverage"] * 100, "-", color=BLUE, lw=2)
    nom = roll["nominal_coverage"].dropna()
    if len(nom):
        ax2.axhline(float(nom.iloc[-1]) * 100, color=MUTED, lw=1, ls="-.")
    ax2.set_ylabel("Độ phủ khoảng (%)")
    ax2.set_xlabel("Ngày ảnh Landsat đối chiếu")
    for a in (ax, ax2):
        for s in ("top", "right"):
            a.spines[s].set_visible(False)
        a.grid(axis="y", color=GRID, lw=0.6)
        a.set_axisbelow(True)
    fig.autofmt_xdate()
    fig.tight_layout()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data_dir", default="../data")
    ap.add_argument("--project", default=None, help="GEE Cloud Project ID (chỉ cần khi phải lấy ảnh mới từ Earth Engine)")
    ap.add_argument("--boundary", default="../data/hcmc_boundary.geojson")
    ap.add_argument("--date_t", default=None, help="Chỉ kiểm chứng lưới dự báo của ngày t này")
    ap.add_argument("--obs_dates", default=None, help="Ép danh sách ngày quan sát hợp lệ (YYYY-MM-DD,phân tách phẩy) thay vì đọc cache 04")
    ap.add_argument("--min_valid_frac", type=float, default=0.10, help="Ngưỡng độ phủ để một ngày Landsat là 'hợp lệ' (giống 04)")
    ap.add_argument("--min_obs_frac", type=float, default=0.10, help="Tối thiểu tỉ lệ ô lưới có quan sát ở ngày t' để tính là một lần kiểm chứng")
    ap.add_argument("--min_cells", type=int, default=30, help="Tối thiểu số ô có quan sát")
    ap.add_argument("--max_horizon_days", type=int, default=24, help="Chỉ kiểm chứng với ảnh cách t tối đa chừng này ngày")
    ap.add_argument("--max_rank", type=int, default=2, help="Kiểm chứng tới ngày hợp lệ thứ mấy sau t (1 = chỉ ngày kế tiếp)")
    ap.add_argument("--window", type=int, default=4, help="Cửa sổ RMSE cuộn (số lần kiểm chứng)")
    ap.add_argument("--model_file", default="best_model_v2.pkl")
    ap.add_argument("--no_rematch", action="store_true", help="Chỉ đối chiếu các dự báo đã công bố (không chạy lại mô hình với delta thật)")
    ap.add_argument("--no_fetch", action="store_true", help="Không gọi Earth Engine; chỉ dùng obs_grid_*.csv đã có")
    ap.add_argument("--refetch", action="store_true", help="Lấy lại obs_grid từ Earth Engine kể cả khi đã có cache")
    ap.add_argument("--redo", action="store_true", help="Kiểm chứng lại cả các cặp đã chốt")
    ap.add_argument("--keep_cells", type=int, default=0, help="Giữ file ô của tối đa N lần kiểm chứng gần nhất trên đĩa (0 = giữ hết)")
    ap.add_argument("--watch", type=float, default=1.15, help="Ngưỡng RMSE cuộn / RMSE kiểm thử để báo 'theo dõi'")
    ap.add_argument("--retrain", type=float, default=1.30, help="Ngưỡng báo 'nên huấn luyện lại'")
    ap.add_argument("--ref_rmse", type=float, default=None, help="RMSE tham chiếu (mặc định: lấy từ metrics_improved.csv, kịch bản 'Thời gian')")
    ap.add_argument("--dry_run", action="store_true", help="Chỉ liệt kê việc sẽ làm, không đọc ảnh/không ghi file")
    args = ap.parse_args()

    data_dir = args.data_dir
    runs = load_runs(data_dir, args.date_t)
    if not runs:
        raise SystemExit(f"❌ Không thấy forecast_grid_*.csv trong {data_dir} — chạy 10_build_inference_grid.py (và 10b) trước.")
    extra = [x.strip() for x in args.obs_dates.split(",") if x.strip()] if args.obs_dates else None
    valid, vsrc = find_valid_dates(data_dir, args.min_valid_frac, extra)
    print(f"Lưới dự báo: {len(runs)} ngày t ({min(runs)} → {max(runs)}) | ngày quan sát hợp lệ: {len(valid)} (nguồn: {vsrc})")
    if not valid:
        print("⚠️  Chưa có ngày quan sát nào — chạy `04_build_dataset.py --stage lst` (ngày mới) hoặc đặt obs_grid_<ngày>.csv.")

    summary, district = load_state(data_dir)
    summary["obs_rank"] = pd.to_numeric(summary["obs_rank"], errors="coerce")
    done = set() if args.redo else done_keys(summary)

    # --- việc cần làm
    todo = []
    for t, df in runs.items():
        for nxt in vu.next_observations(t, valid, args.max_horizon_days, args.max_rank):
            has_stored = ((df.loc[df["has_data"], "delta_t"] - nxt["delta_actual"]).abs() < 0.5).any()
            src = "stored" if has_stored else "rematched"
            if (t, nxt["date_obs"], src) in done:
                continue
            todo.append((t, nxt, src))
    print(f"\nCần kiểm chứng: {len(todo)} cặp (t, t')" + (f" — đã chốt trước đó: {len(done)}" if done else ""))
    for t, nxt, src in todo[:40]:
        print(f"   t={t} → t'={nxt['date_obs']}  (delta={nxt['delta_actual']} ngày, hạng {nxt['obs_rank']}, nguồn {src})")
    if len(todo) > 40:
        print(f"   ... và {len(todo) - 40} cặp nữa")
    if args.dry_run:
        print("\n(--dry_run: không ghi gì.)")
        return

    rem = None
    if not args.no_rematch and any(s == "rematched" for _, _, s in todo):
        try:
            rem = Rematcher(data_dir, args.model_file)
        except SystemExit as e:
            print(f"   ⚠️  Không nạp được mô hình để chạy lại ({e}) — các cặp 'rematched' sẽ bị bỏ.")
    elif not args.no_rematch:
        try:
            rem = Rematcher(data_dir, args.model_file)  # vẫn cần khí hậu cho baseline Climatology
        except (SystemExit, Exception):  # noqa: BLE001
            rem = None

    new_rows, new_dist, ref_cache = [], [], {}
    cells_dir = os.path.join(data_dir, "verification_cells")
    os.makedirs(cells_dir, exist_ok=True)
    for t, nxt, _src in todo:
        res, cells, dist, source = process_pair(args, runs[t], t, nxt, rem, ref_cache)
        new_rows.append(res)
        tag = f"t={t} → t'={nxt['date_obs']} [{source}]"
        if res["status"] == "verified":
            cov = f", khoảng {res['coverage'] * 100:.0f}%" if np.isfinite(res.get("coverage", np.nan)) else ""
            print(f"   ✅ {tag}: RMSE {res['rmse']:.2f} °C | MAE {res['mae']:.2f} | bias {res['bias']:+.2f} | "
                  f"{res['n_verified']}/{res['n_forecast']} ô{cov} | skill vs Persistence {res['skill_vs_persistence'] * 100:+.0f}%")
            cells.to_csv(os.path.join(cells_dir, f"cells_{t}_{nxt['date_obs']}_{source}.csv.gz"), index=False)
            new_dist.append(dist)
        else:
            print(f"   ➖ {tag}: {res['status']} — {res['msg']}")

    # --- gộp với trạng thái cũ (cặp mới ghi đè cặp cũ cùng khóa)
    add = pd.DataFrame(new_rows)
    if len(add):
        for c in SUMMARY_COLS:
            if c not in add.columns:
                add[c] = np.nan
        keys = {(r.date_t, r.date_obs, r.source) for r in add.itertuples()}
        keep = summary[[(r.date_t, r.date_obs, r.source) not in keys for r in summary.itertuples()]] if len(summary) else summary
        summary = pd.concat([keep, add[SUMMARY_COLS]], ignore_index=True)
        if new_dist:
            nd = pd.concat(new_dist, ignore_index=True)
            dk = {(r.date_t, r.date_obs, r.source) for r in nd.itertuples()}
            dkeep = district[[(r.date_t, r.date_obs, r.source) not in dk for r in district.itertuples()]] if len(district) else district
            district = pd.concat([dkeep, nd[DISTRICT_COLS]], ignore_index=True)
    summary = summary.reindex(columns=SUMMARY_COLS).sort_values(["date_obs", "date_t", "source"]).reset_index(drop=True)
    summary.to_csv(os.path.join(data_dir, "verification_summary.csv"), index=False)
    district.to_csv(os.path.join(data_dir, "verification_district.csv"), index=False)

    # --- chuỗi tiêu đề + cuộn + xuống cấp
    h = headline(summary)
    roll = vu.rolling_pooled(h, args.window) if len(h) else h
    roll.to_csv(os.path.join(data_dir, "verification_rolling.csv"), index=False)

    metrics = _read_csv(os.path.join(data_dir, "metrics_improved.csv"))
    model_label = h["model_v2"].dropna().iloc[-1] if len(h) and h["model_v2"].notna().any() else None
    ref = args.ref_rmse
    if ref is None and model_label and "|" in model_label:
        name, variant = model_label.split("|", 1)
        ref = vu.reference_rmse(metrics, name, variant)
    drift = vu.drift_assessment(roll, ref, args.watch, args.retrain) if len(roll) else vu.drift_assessment(pd.DataFrame(), ref)
    pend = vu.pending_runs(runs.keys(), valid, {(r.date_t, r.date_obs) for r in summary[summary["status"].isin(vu.DONE_STATUSES) & (summary["obs_rank"] == 1)].itertuples()},
                           args.max_horizon_days)
    meta = {
        "created": now_iso(), "window": args.window, "max_rank": args.max_rank, "max_horizon_days": args.max_horizon_days,
        "n_forecast_runs": len(runs), "n_verified_pairs": int((summary["status"] == "verified").sum()),
        "n_headline": int(len(h)), "model": model_label, "reference_rmse": ref, "drift": drift, "pending": pend,
        "latest_forecast_t": max(runs), "latest_obs_date": h["date_obs"].max() if len(h) else None,
        "valid_dates_source": vsrc,
    }
    for k, v in list(meta["drift"].items()):
        if isinstance(v, float) and not np.isfinite(v):
            meta["drift"][k] = None
    with open(os.path.join(data_dir, "verification_meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2, default=lambda o: None if (isinstance(o, float) and not np.isfinite(o)) else str(o))

    if len(roll):
        try:
            plot_over_time(roll, ref, os.path.join(data_dir, "figures", "verification_rmse_over_time.png"))
        except Exception as e:  # noqa: BLE001
            print(f"   ⚠️  Không vẽ được hình RMSE theo thời gian ({type(e).__name__}: {str(e)[:80]})")

    if args.keep_cells and args.keep_cells > 0:
        files = sorted(glob.glob(os.path.join(cells_dir, "cells_*.csv.gz")), key=lambda p: os.path.basename(p).split("_")[2])
        for p in files[: max(0, len(files) - args.keep_cells)]:
            os.remove(p)

    # --- báo cáo
    print("\n" + "=" * 78)
    print(f"TỔNG KẾT: {int((summary['status'] == 'verified').sum())} lần kiểm chứng xong | "
          f"{len(h)} lần ở chuỗi tiêu đề (hạng 1) | {len(pend)} lưới còn chờ ảnh")
    if len(roll):
        cols = ["date_t", "date_obs", "delta_actual", "source", "n_verified", "rmse", "rolling_rmse", "rolling_rmse_persistence", "coverage"]
        print(roll[cols].round(2).tail(12).to_string(index=False))
    print(f"\nĐánh giá xuống cấp: {drift['status']}"
          + (f" | RMSE cuộn {drift['rolling_rmse']:.2f} vs RMSE kiểm thử {ref:.2f} (x{drift['ratio_vs_reference']:.2f})" if ref and drift.get("rolling_rmse") and drift.get("ratio_vs_reference") else "")
          + (" | thắng Persistence" if drift.get("beats_persistence") else (" | KHÔNG thắng Persistence" if drift.get("beats_persistence") is False else "")))
    if drift["status"] == "retrain":
        print("   ⚠️  Gợi ý: nên huấn luyện lại (04 --stage all → 11 → 13) — ngưỡng là quy ước của đồ án, xem README_NHOM3.")
    for p in pend[:8]:
        print(f"   ⏳ lưới t={p['date_t']}: {p['status']}" + (f" (có thể kiểm chứng với ảnh {p['earliest_check']})" if p["earliest_check"] else ""))
    print(f"\n✅ Đã ghi verification_summary/district/rolling.csv, verification_meta.json, verification_cells/ vào {data_dir}.")
    print("   Đẩy vào CSDL: python 24_export_to_postgis_nhom3.py --tables verification")


if __name__ == "__main__":
    main()
