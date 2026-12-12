"""
SINH DỮ LIỆU GIẢ cho Nhóm 3 (vòng đối chiếu dự báo vs thực đo, time slider, SHAP) — KHÔNG cần Earth Engine
========================================================================================================
Cần sẵn (trong --data_dir): train.csv + best_model_v2.pkl + interval_calibration.json (+ quantile_model_v2.pkl) + cache_lst.csv + sampling_frame.csv
(chạy tests/make_fake_data.py, 11, 13, tests/make_fake_obs.py trước — xem README_NHOM3).

Mô phỏng một chuỗi tuần: các ngày ảnh Landsat d_0 < d_1 < ... (cách nhau 2–9 ngày, có mây). Tại mỗi ngày hợp lệ d_j "hệ thống" phát hành
một lưới dự báo (forecast_grid_<d_j>.csv — sau đó chạy 10b để có bản v2 + khoảng tin cậy). Ảnh ngày d_{j+1} được dựng từ chính dự báo của
mô hình cho delta = d_{j+1} − d_j cộng nhiễu, và từ j >= --drift_from có thêm lệch hệ thống (mô phỏng mô hình xuống cấp) để thấy cờ
'watch/retrain' của 22. Có 2 ngày cố ý "xấu": một ngày độ phủ khung < 10% (không phải ngày hợp lệ) và một ngày hợp lệ theo khung nhưng
chỉ ~6% ô lưới có quan sát (-> 'skipped_low_obs').

Ghi vào --data_dir:  forecast_grid_<t>.csv (định dạng 10)  |  obs_grid_<ngày>.csv  |  cache_lst_dates.csv  |  cache_lst.csv (thêm ngày mới)
⚠️ Số liệu KHÔNG có ý nghĩa khoa học — chỉ để thử luồng.

    python ../tests/make_fake_nhom3.py --data_dir ../data_fake --runs 10 --grid_pts 3000
    python 10b_add_intervals_to_grid.py --data_dir ../data_fake --overwrite
    python 22_verify_forecasts.py --data_dir ../data_fake --no_fetch
"""
import argparse
import os
import sys
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
import eval_utils as eu  # noqa: E402

ERA5 = ["Temp_2m", "Precip", "Humidity", "Wind", "Solar"]


def make_grid(train: pd.DataFrame, n_pts: int, rng) -> pd.DataFrame:
    cent = train.groupby(["ADM1_NAME", "ADM2_NAME"])[["lon", "lat"]].mean().reset_index()
    lon0, lon1 = cent["lon"].min() - 0.05, cent["lon"].max() + 0.05
    lat0, lat1 = cent["lat"].min() - 0.05, cent["lat"].max() + 0.05
    # Lưới VUÔNG theo mét (như lưới UTM 1 km thật), hơi nghiêng 0,3° so với kinh-vĩ tuyến (độ hội tụ kinh tuyến của UTM ở TP.HCM)
    kx, ky = 111320 * np.cos(np.radians((lat0 + lat1) / 2)), 111320.0
    w, h = (lon1 - lon0) * kx, (lat1 - lat0) * ky
    step = np.sqrt(w * h / n_pts)
    gx, gy = np.meshgrid(np.arange(step / 2, w, step), np.arange(step / 2, h, step))
    th = np.radians(0.3)
    x = gx * np.cos(th) - gy * np.sin(th)
    y = gx * np.sin(th) + gy * np.cos(th)
    g = pd.DataFrame({"lon": (lon0 + x.ravel() / kx).round(6), "lat": (lat0 + y.ravel() / ky).round(6)})
    d2 = (g["lon"].to_numpy()[:, None] - cent["lon"].to_numpy()[None, :]) ** 2 + (g["lat"].to_numpy()[:, None] - cent["lat"].to_numpy()[None, :]) ** 2
    k = d2.argmin(axis=1)
    g["ADM1_NAME"], g["ADM2_NAME"] = cent["ADM1_NAME"].to_numpy()[k], cent["ADM2_NAME"].to_numpy()[k]
    # đặc trưng tĩnh lấy mẫu lại từ các dòng Train của cùng quận (giữ đúng phân phối)
    by = {a: grp for a, grp in train.groupby("ADM2_NAME")}
    rows = []
    for a2 in g["ADM2_NAME"]:
        grp = by[a2]
        rows.append(grp.iloc[int(rng.integers(0, len(grp)))])
    s = pd.DataFrame(rows).reset_index(drop=True)
    for c in ["NDVI", "NDBI", "NDWI", "LST_t"]:
        g[c] = s[c].to_numpy()
    g.insert(0, "point_id", np.arange(len(g)))
    return g


def cloud_mask(g: pd.DataFrame, frac_clear: float, rng) -> np.ndarray:
    """True = có quan sát. Mây là các đĩa tròn phủ ~(1 − frac_clear) diện tích."""
    n = len(g)
    ok = np.ones(n, dtype=bool)
    lon, lat = g["lon"].to_numpy(), g["lat"].to_numpy()
    span = max(lon.max() - lon.min(), lat.max() - lat.min())
    target = 1.0 - frac_clear
    for _ in range(60):
        if (~ok).mean() >= target:
            break
        cx, cy = rng.uniform(lon.min(), lon.max()), rng.uniform(lat.min(), lat.max())
        r = rng.uniform(0.08, 0.22) * span
        ok &= ((lon - cx) ** 2 + (lat - cy) ** 2) > r * r
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data_dir", default="../data_fake")
    ap.add_argument("--runs", type=int, default=10, help="Số lưới dự báo (ngày t) được phát hành")
    ap.add_argument("--grid_pts", type=int, default=3000)
    ap.add_argument("--deltas", default="1,4,8,16")
    ap.add_argument("--start", default="2026-09-14")
    ap.add_argument("--drift_from", type=int, default=7, help="Từ lần phát hành thứ mấy mô hình bắt đầu lệch hệ thống")
    ap.add_argument("--drift", type=float, default=2.2)
    ap.add_argument("--noise", type=float, default=1.5)
    ap.add_argument("--seed", type=int, default=5)
    args = ap.parse_args()
    rng = np.random.default_rng(args.seed)
    dd = args.data_dir
    deltas = [float(x) for x in args.deltas.split(",")]

    train = pd.read_csv(os.path.join(dd, "train.csv"))
    bundle = eu.load_bundle(dd, "best_model_v2.pkl")
    grid = make_grid(train, args.grid_pts, rng)
    era_pool = train[ERA5].sample(400, random_state=args.seed).reset_index(drop=True)

    # --- chuỗi ngày ảnh: runs + 2 ngày để có ảnh kiểm chứng; chèn 2 ngày 'xấu'
    n_dates = args.runs + 3
    dates, d = [], datetime.strptime(args.start, "%Y-%m-%d")
    for _ in range(n_dates):
        dates.append(d.strftime("%Y-%m-%d"))
        d += timedelta(days=int(rng.integers(2, 10)))
    bad_frame_i, low_grid_i = 2, 4  # chỉ số trong `dates`
    frame = pd.read_csv(os.path.join(dd, "sampling_frame.csv"))
    lst_cache = pd.read_csv(os.path.join(dd, "cache_lst.csv"))
    lst_cache = lst_cache[lst_cache["date"] < args.start]  # xoá lần chạy trước (idempotent)
    new_lst = []
    date_frac = {}
    for i, ds in enumerate(dates):
        frac = 0.04 if i == bad_frame_i else float(rng.uniform(0.45, 0.95))
        date_frac[ds] = frac
        take = frame.sample(frac=min(frac, 1.0), random_state=int(rng.integers(0, 10 ** 6)))
        new_lst.append(pd.DataFrame({"date": ds, "point_id": take["point_id"].to_numpy(),
                                     "LST_C": rng.normal(32, 3, len(take)).round(3), "ST_UNC_K": rng.uniform(0.5, 2.9, len(take)).round(2)}))
    lst_all = pd.concat([lst_cache] + new_lst, ignore_index=True)
    lst_all.to_csv(os.path.join(dd, "cache_lst.csv"), index=False)
    nd = lst_all.groupby("date")["point_id"].nunique().rename("n_valid").reset_index()
    nd["t_utc_ms"] = (pd.to_datetime(nd["date"]).astype("int64") // 10 ** 6 + 3 * 3600 * 1000).astype("int64")
    nd["n_frame"], nd["status"], nd["msg"] = len(frame), "ok", ""
    nd[["date", "t_utc_ms", "n_valid", "n_frame", "status", "msg"]].to_csv(os.path.join(dd, "cache_lst_dates.csv"), index=False)

    # --- mô phỏng tuần tự
    cur = grid[["point_id", "lon", "lat", "ADM1_NAME", "ADM2_NAME", "NDVI", "NDBI", "NDWI", "LST_t"]].copy()
    run_no = 0
    valid_dates = [ds for ds in dates if date_frac[ds] >= 0.10]
    for ds in sorted(glob_old(dd)):
        os.remove(ds)
    obs_written = {}
    truth = cur["LST_t"].to_numpy(float)
    for j, ds in enumerate(valid_dates):
        # ---- ảnh quan sát của ngày ds (truth) — có mây
        idx_all = dates.index(ds)
        frac_clear = 0.06 if idx_all == low_grid_i else float(rng.uniform(0.55, 0.98))
        mask = cloud_mask(grid, frac_clear, rng)
        obs = grid[["point_id", "lon", "lat"]].copy()
        obs["LST_C"] = np.where(mask, np.round(truth, 3), np.nan)
        obs.to_csv(os.path.join(dd, f"obs_grid_{ds}.csv"), index=False)
        obs_written[ds] = float(mask.mean())

        # ---- phát hành lưới dự báo tại ds (trừ 2 ngày cuối: chờ ảnh)
        if run_no >= args.runs:
            continue
        era = era_pool.iloc[int(rng.integers(0, len(era_pool)))]
        base = cur.copy()
        base["LST_t"] = np.where(mask, truth, np.nan)  # ô bị mây ở ngày t thì không có LST_t -> no_lst_t
        bad = rng.random(len(base)) < 0.04
        reason = np.where(~mask, "no_lst_t", np.where(bad, "no_s2", "ok"))
        base.loc[reason == "no_s2", ["NDVI", "NDBI", "NDWI"]] = np.nan
        for c in ERA5:
            base[c] = float(era[c])
        base["reason"], base["has_data"] = reason, reason == "ok"
        base["surface_type"] = np.where(base["has_data"], np.where(base["NDVI"].fillna(0) > 0.4, "Thực vật", "Xây dựng"), "Không có dữ liệu")
        parts = []
        for dl in deltas:
            part = base.copy()
            part["date_t"], part["delta_t"] = ds, dl
            part["date_forecast"] = (datetime.strptime(ds, "%Y-%m-%d") + timedelta(days=int(dl))).strftime("%Y-%m-%d")
            part["LST_pred"] = part["LST_t"] + rng.normal(0, 0.8, len(part))  # 'dự báo v1' giả
            part["model"] = "xgb"
            parts.append(part)
        out = pd.concat(parts, ignore_index=True)
        out.to_csv(os.path.join(dd, f"forecast_grid_{ds}.csv"), index=False)
        run_no += 1

        # ---- dựng truth của ngày hợp lệ kế tiếp từ chính mô hình (+ nhiễu, + lệch khi 'xuống cấp')
        if j + 1 < len(valid_dates):
            nxt = valid_dates[j + 1]
            gap = (datetime.strptime(nxt, "%Y-%m-%d") - datetime.strptime(ds, "%Y-%m-%d")).days
            X = cur.copy()
            X["LST_t"] = truth
            for c in ERA5:
                X[c] = float(era[c])
            X["delta_t"], X["date_t"], X["date_target"] = float(gap), ds, nxt
            pred = eu.predict_bundle(bundle, X)
            bias = args.drift if run_no > args.drift_from else 0.0
            truth = pred + bias + rng.normal(0, args.noise, len(pred))
    print(f"✅ {run_no} lưới dự báo giả (forecast_grid_<t>.csv), {len(valid_dates)} ngày hợp lệ, {len(dates)} ngày ảnh (1 ngày độ phủ khung thấp, 1 ngày ít ô lưới)")
    print("   ngày ảnh:", ", ".join(f"{k}({v * 100:.0f}%)" for k, v in obs_written.items()))
    print("   Tiếp theo: python 10b_add_intervals_to_grid.py --data_dir", dd, "--overwrite")


def glob_old(dd: str) -> list:
    import glob

    return glob.glob(os.path.join(dd, "obs_grid_*.csv")) + glob.glob(os.path.join(dd, "forecast_grid_*.csv"))


if __name__ == "__main__":
    main()
