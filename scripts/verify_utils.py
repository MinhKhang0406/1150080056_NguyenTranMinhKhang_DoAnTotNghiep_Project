"""
verify_utils.py — HÀM THUẦN (chỉ pandas/numpy) cho vòng đối chiếu dự báo vs thực đo (Nhóm 3, script 22/24)
===========================================================================================================
Không chạy trực tiếp, không import Earth Engine / mô hình => kiểm thử bằng pytest được (tests/test_verify_utils.py).

Ý tưởng "hệ thống tự kiểm chứng":
  * Mỗi lần chạy 10 sinh một lưới dự báo cho ngày t (forecast_grid_<t>.csv).
  * Khi một ảnh Landsat HỢP LỆ mới của ngày t' > t về, ta có "đáp án thật" tại cùng các ô lưới => tính sai số thật
    giữa dự báo (cho đúng khoảng cách delta = t' − t) và LST quan sát.
  * Mỗi cặp (t, t') là một "lần kiểm chứng"; chuỗi RMSE theo thời gian (kèm RMSE cuộn) cho thấy mô hình còn tốt không.

Quy ước:
  * obs_rank = thứ tự của t' trong các ngày hợp lệ SAU t (1 = ngày hợp lệ kế tiếp — đúng định nghĩa nhãn lúc huấn luyện của 04).
    Chuỗi 'tiêu đề' dùng obs_rank = 1; các hạng cao hơn vẫn lưu để xem mô hình suy giảm thế nào khi nhìn xa hơn.
  * source = 'stored' (đối chiếu đúng dự báo đã công bố cho delta đó) | 'rematched' (mô hình chạy lại với delta thật,
    chỉ dùng đặc trưng có tại t — không rò rỉ tương lai; xem 22_verify_forecasts.py).
  * Sai số = dự báo − quan sát (dương = dự báo nóng hơn thực).
"""

from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np
import pandas as pd

DATE_FMT = "%Y-%m-%d"
DONE_STATUSES = ("verified", "skipped_low_obs")  # trạng thái 'chốt' — không cần kiểm chứng lại
KEY_COLS = ["date_t", "date_obs", "source"]


# ---------------------------------------------------------------------
# NGÀY
# ---------------------------------------------------------------------

def parse_date(s) -> datetime:
    return datetime.strptime(str(s)[:10], DATE_FMT)


def days_between(a, b) -> int:
    """Số ngày từ a đến b (b − a)."""
    return (parse_date(b) - parse_date(a)).days


def add_days(date_str, days: int) -> str:
    return (parse_date(date_str) + timedelta(days=int(days))).strftime(DATE_FMT)


# ---------------------------------------------------------------------
# NGÀY QUAN SÁT HỢP LỆ (đồng bộ với 04_build_dataset.valid_dates_table)
# ---------------------------------------------------------------------

def frame_weights(frame: pd.DataFrame) -> pd.Series:
    """Trọng số diện tích của điểm khung = diện tích quận / số điểm của quận (cùng công thức với 04.frame_weights)."""
    n = frame.groupby("district_idx")["point_id"].transform("count")
    return pd.Series((frame["district_area_km2"] / n).to_numpy(), index=frame["point_id"].to_numpy())


def date_coverage(lst_long: pd.DataFrame, frame: pd.DataFrame) -> pd.Series:
    """Độ phủ LST hợp lệ theo DIỆN TÍCH (0..1) của từng ngày (cùng công thức với 04.compute_date_coverage)."""
    w = frame_weights(frame)
    tmp = lst_long[["date", "point_id"]].copy()
    tmp["w"] = tmp["point_id"].map(w)
    return (tmp.groupby("date")["w"].sum() / w.sum()).rename("coverage")


def valid_observation_dates(dates: pd.DataFrame, lst_long: pd.DataFrame, frame: pd.DataFrame, min_valid_frac: float) -> list:
    """Các ngày Landsat 'hợp lệ' (độ phủ theo diện tích >= min_valid_frac), tăng dần — cùng tiêu chí 04 dùng để ghép cặp (t, t_next).
    dates: bảng cache_lst_dates (cột date, status); chỉ lấy status == 'ok'."""
    d = dates.drop_duplicates("date", keep="last")
    d = d[d["status"] == "ok"]
    lst = lst_long.drop_duplicates(["date", "point_id"], keep="last")
    lst = lst[lst["date"].isin(d["date"])]
    cov = date_coverage(lst, frame)
    tbl = d[["date"]].merge(cov, left_on="date", right_index=True, how="left")
    tbl["coverage"] = tbl["coverage"].fillna(0.0)
    return sorted(tbl.loc[tbl["coverage"] >= min_valid_frac, "date"].astype(str).tolist())


def next_observations(date_t: str, valid_dates, max_horizon_days: int = 24, max_rank: int | None = None) -> list:
    """Các ngày quan sát hợp lệ SAU date_t, trong vòng max_horizon_days: [{date_obs, delta_actual, obs_rank}, ...].
    obs_rank đếm trên TẤT CẢ ngày hợp lệ sau t (1 = kế tiếp), nên ngày thứ 2 vẫn có hạng 2 dù ngày thứ 1 nằm ngoài tầm."""
    later = sorted(d for d in {str(x)[:10] for x in valid_dates} if d > str(date_t)[:10])
    out = []
    for rank, d in enumerate(later, start=1):
        gap = days_between(date_t, d)
        if gap > max_horizon_days or (max_rank is not None and rank > max_rank):
            break
        out.append({"date_obs": d, "delta_actual": gap, "obs_rank": rank})
    return out


# ---------------------------------------------------------------------
# GHÉP DỰ BÁO VỚI QUAN SÁT
# ---------------------------------------------------------------------

def coord_key(df: pd.DataFrame, nd: int = 5) -> pd.Series:
    """Khóa ghép theo tọa độ làm tròn (ổn định hơn point_id khi lưới được dựng lại)."""
    return df["lon"].round(nd).map(lambda v: f"{v:.{nd}f}") + "|" + df["lat"].round(nd).map(lambda v: f"{v:.{nd}f}")


def pair_forecast_with_obs(fc: pd.DataFrame, obs: pd.DataFrame, nd: int = 5):
    """Gắn LST quan sát (obs: lon, lat, LST_C) vào bảng dự báo (fc: lon, lat, ...) theo tọa độ.
    Trả về (bảng_ghép có cột LST_obs, tỉ_lệ_ô_dự_báo_khớp_được_tọa_độ). Ô không có quan sát (mây) có LST_obs = NaN."""
    o = obs[["lon", "lat", "LST_C"]].copy()
    o["_k"] = coord_key(o, nd)
    o = o.drop_duplicates("_k")
    f = fc.copy()
    f["_k"] = coord_key(f, nd)
    matched = float(f["_k"].isin(o["_k"]).mean()) if len(f) else 0.0
    out = f.merge(o[["_k", "LST_C"]].rename(columns={"LST_C": "LST_obs"}), on="_k", how="left").drop(columns="_k")
    return out, matched


# ---------------------------------------------------------------------
# CHỈ SỐ SAI SỐ
# ---------------------------------------------------------------------

def error_metrics(y_obs, y_pred) -> dict:
    y = np.asarray(y_obs, dtype=float)
    p = np.asarray(y_pred, dtype=float)
    ok = np.isfinite(y) & np.isfinite(p)
    y, p = y[ok], p[ok]
    n = int(len(y))
    if n < 2:
        return {"n": n, "rmse": np.nan, "mae": np.nan, "bias": np.nan, "r2": np.nan, "corr": np.nan}
    e = p - y
    ss_tot = float(((y - y.mean()) ** 2).sum())
    corr = float(np.corrcoef(y, p)[0, 1]) if y.std() > 0 and p.std() > 0 else np.nan
    return {
        "n": n, "rmse": float(np.sqrt(np.mean(e ** 2))), "mae": float(np.mean(np.abs(e))), "bias": float(np.mean(e)),
        "r2": float(1 - (e ** 2).sum() / ss_tot) if ss_tot > 0 else np.nan, "corr": corr,
    }


def skill(rmse_model, rmse_ref):
    """Skill = 1 − RMSE_mô_hình / RMSE_tham_chiếu (>0: tốt hơn tham chiếu)."""
    if rmse_model is None or rmse_ref is None or not np.isfinite(rmse_model) or not np.isfinite(rmse_ref) or rmse_ref <= 0:
        return np.nan
    return float(1.0 - rmse_model / rmse_ref)


def add_error_columns(pairs: pd.DataFrame) -> pd.DataFrame:
    """Thêm error (dự báo − quan sát), abs_error, in_interval (quan sát nằm trong [LST_lo, LST_hi]); bỏ ô không có quan sát/dự báo."""
    d = pairs.copy()
    d = d[d["LST_obs"].notna() & d["LST_pred"].notna()].copy()
    d["error"] = d["LST_pred"] - d["LST_obs"]
    d["abs_error"] = d["error"].abs()
    if {"LST_lo", "LST_hi"} <= set(d.columns):
        has_i = d["LST_lo"].notna() & d["LST_hi"].notna()
        d["in_interval"] = np.where(has_i, (d["LST_obs"] >= d["LST_lo"]) & (d["LST_obs"] <= d["LST_hi"]), np.nan)
    else:
        d["in_interval"] = np.nan
    return d


def summarize_pairs(cells: pd.DataFrame, n_forecast: int, nominal_coverage: float | None = None) -> dict:
    """Một dòng tóm tắt cho một lần kiểm chứng. cells = đầu ra của add_error_columns (đã có LST_obs, LST_pred, LST_t, ...).
    n_forecast = số ô có dự báo (để tính độ phủ quan sát = tỉ lệ ô có ảnh hợp lệ ở ngày t')."""
    m = error_metrics(cells["LST_obs"], cells["LST_pred"])
    out = {"n_forecast": int(n_forecast), "n_verified": m["n"], "obs_coverage": (m["n"] / n_forecast) if n_forecast else np.nan,
           "rmse": m["rmse"], "mae": m["mae"], "bias": m["bias"], "r2": m["r2"], "corr": m["corr"],
           "mean_obs": float(cells["LST_obs"].mean()) if len(cells) else np.nan,
           "mean_pred": float(cells["LST_pred"].mean()) if len(cells) else np.nan}
    # khoảng tin cậy: độ phủ thực nghiệm so với danh nghĩa
    if "in_interval" in cells and cells["in_interval"].notna().any():
        out["coverage"] = float(cells["in_interval"].dropna().astype(float).mean())
        out["mean_width"] = float((cells["LST_hi"] - cells["LST_lo"]).dropna().mean())
    else:
        out["coverage"], out["mean_width"] = np.nan, np.nan
    out["nominal_coverage"] = nominal_coverage if nominal_coverage is not None else np.nan
    # baseline trên CÙNG các ô
    if "LST_t" in cells and len(cells):
        mp = error_metrics(cells["LST_obs"], cells["LST_t"])
        out["rmse_persistence"], out["mae_persistence"] = mp["rmse"], mp["mae"]
    else:
        out["rmse_persistence"] = out["mae_persistence"] = np.nan
    if "clim_target" in cells and cells["clim_target"].notna().any():
        mc = error_metrics(cells["LST_obs"], cells["clim_target"])
        out["rmse_climatology"] = mc["rmse"]
    else:
        out["rmse_climatology"] = np.nan
    out["skill_vs_persistence"] = skill(out["rmse"], out["rmse_persistence"])
    out["skill_vs_climatology"] = skill(out["rmse"], out["rmse_climatology"])
    return out


def district_table(cells: pd.DataFrame) -> pd.DataFrame:
    """RMSE/MAE/bias/độ phủ khoảng theo (ADM1, ADM2) của một lần kiểm chứng."""
    rows = []
    for (a1, a2), g in cells.groupby(["ADM1_NAME", "ADM2_NAME"], dropna=False):
        m = error_metrics(g["LST_obs"], g["LST_pred"])
        cov = float(g["in_interval"].dropna().astype(float).mean()) if g["in_interval"].notna().any() else np.nan
        rows.append({"ADM1_NAME": a1, "ADM2_NAME": a2, "n": m["n"], "rmse": m["rmse"], "mae": m["mae"], "bias": m["bias"], "coverage": cov})
    return pd.DataFrame(rows, columns=["ADM1_NAME", "ADM2_NAME", "n", "rmse", "mae", "bias", "coverage"])


# ---------------------------------------------------------------------
# RMSE CHẠY THEO THỜI GIAN
# ---------------------------------------------------------------------

def _pooled(n: np.ndarray, v: np.ndarray, square: bool) -> float:
    """Trung bình có trọng số n của v (square=True: v là RMSE -> gộp bình phương rồi căn)."""
    ok = np.isfinite(v) & (n > 0)
    if not ok.any():
        return np.nan
    w = n[ok].astype(float)
    x = v[ok].astype(float)
    if square:
        return float(np.sqrt(np.sum(w * x ** 2) / w.sum()))
    return float(np.sum(w * x) / w.sum())


def rolling_pooled(summary: pd.DataFrame, window: int = 4) -> pd.DataFrame:
    """Thêm các cột RMSE cuộn vào bảng tóm tắt đã lọc (mỗi dòng = một lần kiểm chứng, đã sắp theo date_obs).
    Gộp theo số ô n (pooled MSE) chứ không lấy trung bình các RMSE — lần kiểm chứng ít ô (mây nhiều) không bị tính ngang lần đủ ô.
      rolling_rmse / rolling_rmse_persistence / rolling_rmse_climatology : cửa sổ `window` lần gần nhất (gồm lần hiện tại)
      rolling_coverage                                                   : độ phủ khoảng tin cậy thực nghiệm (gộp theo n)
      cum_rmse                                                           : RMSE tích lũy từ lần đầu đến lần hiện tại
      n_runs_in_window                                                   : số lần thực sự có trong cửa sổ (< window ở đầu chuỗi)"""
    if window < 1:
        raise ValueError("window phải >= 1")
    s = summary.sort_values(["date_obs", "date_t"]).reset_index(drop=True).copy()
    cols = ["rolling_rmse", "rolling_rmse_persistence", "rolling_rmse_climatology", "rolling_coverage", "cum_rmse", "n_runs_in_window"]
    for c in cols:
        s[c] = np.nan
    n = s["n_verified"].to_numpy(dtype=float)
    for i in range(len(s)):
        lo = max(0, i - window + 1)
        sl = slice(lo, i + 1)
        s.loc[i, "rolling_rmse"] = _pooled(n[sl], s["rmse"].to_numpy(float)[sl], True)
        s.loc[i, "rolling_rmse_persistence"] = _pooled(n[sl], s["rmse_persistence"].to_numpy(float)[sl], True)
        s.loc[i, "rolling_rmse_climatology"] = _pooled(n[sl], s["rmse_climatology"].to_numpy(float)[sl], True)
        s.loc[i, "rolling_coverage"] = _pooled(n[sl], s["coverage"].to_numpy(float)[sl], False)
        s.loc[i, "cum_rmse"] = _pooled(n[: i + 1], s["rmse"].to_numpy(float)[: i + 1], True)
        s.loc[i, "n_runs_in_window"] = i + 1 - lo
    return s


def reference_rmse(metrics: pd.DataFrame | None, model_name: str, variant: str, scenario: str = "Thời gian"):
    """RMSE tham chiếu lúc huấn luyện: dòng kind != baseline, đúng model/variant/kịch bản trong metrics_improved.csv (11). None nếu không thấy."""
    if metrics is None or not len(metrics):
        return None
    m = metrics
    sel = m[(m["kind"] != "baseline") & (m["model"] == model_name) & (m["variant"] == variant) & (m["scenario"] == scenario)]
    if not len(sel):
        return None
    v = float(sel.iloc[0]["rmse"])
    return v if np.isfinite(v) else None


def drift_assessment(rolling: pd.DataFrame, ref_rmse: float | None, watch: float = 1.15, retrain: float = 1.30, min_runs: int = 3) -> dict:
    """Đánh giá 'mô hình có xuống cấp không' từ dòng cuối của bảng rolling_pooled.
    ngưỡng watch/retrain là QUY ƯỚC của đồ án (không phải chuẩn thống kê); hai tín hiệu:
      (1) rolling_rmse / ref_rmse    : so với sai số lúc kiểm thử
      (2) rolling_rmse vs persistence: mô hình còn thắng baseline đơn giản nhất không
    status: 'insufficient' (< min_runs lần) | 'ok' | 'watch' | 'retrain'."""
    base = {"status": "insufficient", "ratio_vs_reference": np.nan, "beats_persistence": None, "n_runs": int(len(rolling)),
            "rolling_rmse": np.nan, "reference_rmse": ref_rmse, "retrain_recommended": False}
    if not len(rolling):
        return base
    last = rolling.iloc[-1]
    base["rolling_rmse"] = float(last["rolling_rmse"]) if np.isfinite(last["rolling_rmse"]) else np.nan
    rp = last.get("rolling_rmse_persistence", np.nan)
    if np.isfinite(base["rolling_rmse"]) and np.isfinite(rp):
        base["beats_persistence"] = bool(base["rolling_rmse"] < rp)
    if ref_rmse and np.isfinite(base["rolling_rmse"]):
        base["ratio_vs_reference"] = float(base["rolling_rmse"] / ref_rmse)
    if len(rolling) < min_runs:
        return base
    ratio = base["ratio_vs_reference"]
    if base["beats_persistence"] is False or (np.isfinite(ratio) and ratio > retrain):
        base["status"] = "retrain"
    elif np.isfinite(ratio) and ratio > watch:
        base["status"] = "watch"
    else:
        base["status"] = "ok"
    base["retrain_recommended"] = base["status"] == "retrain"
    return base


# ---------------------------------------------------------------------
# TRẠNG THÁI: CÁI GÌ CÒN CHỜ ẢNH
# ---------------------------------------------------------------------

def pending_runs(run_dates, valid_dates, done_keys, max_horizon_days: int = 24) -> list:
    """Các lưới dự báo (date_t) CHƯA có lần kiểm chứng 'chốt' nào ở obs_rank = 1 — còn chờ ảnh Landsat hợp lệ kế tiếp.
    done_keys: tập (date_t, date_obs). Trả [{date_t, status, earliest_check}] với status:
      'waiting' (chưa có ngày hợp lệ nào sau t) | 'unverified' (đã có ngày hợp lệ nhưng chưa kiểm chứng) | 'expired' (quá tầm max_horizon_days)."""
    out = []
    done_t = {k[0] for k in done_keys}
    last_valid = max((str(x)[:10] for x in valid_dates), default=None)
    for t in sorted({str(x)[:10] for x in run_dates}):
        if t in done_t:
            continue
        nxt = next_observations(t, valid_dates, max_horizon_days, max_rank=1)
        if nxt:
            out.append({"date_t": t, "status": "unverified", "earliest_check": nxt[0]["date_obs"]})
        else:
            expired = last_valid is not None and days_between(t, last_valid) > max_horizon_days
            out.append({"date_t": t, "status": "expired" if expired else "waiting", "earliest_check": None})
    return out
