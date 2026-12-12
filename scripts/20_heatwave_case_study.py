"""
BƯỚC 20 — CASE STUDY MỘT ĐỢT NÓNG MÙA KHÔ 2026: MÔ HÌNH BẮT ĐƯỢC GÌ, HỤT GÌ (nhóm 2: phân tích đô thị)
==========================================================================================================
Mùa khô 2026 = tháng 12/2025 → 4/2026 (classify_season của 03: mùa khô = tháng 12–4; đổi bằng --season_year).

'Đợt nóng' ở đây được ĐỊNH NGHĨA TỪ DỊ THƯỜNG LST trên các ngày Landsat quan sát được (không phải tiêu chí khí tượng chính thức 'nắng nóng' theo
nhiệt độ không khí cực đại, và không thấy được đợt nóng ngắn hơn chu kỳ bay qua/lọt giữa hai ảnh):
  * dị thường = LST − climatology (trung bình quận × tháng, chỉ học từ TRAIN, đúng bản dùng ở 11);
  * dị thường vùng của một ngày = trung bình có trọng số diện tích, CHỈ trên các đơn vị đã thấy ở Train (đơn vị chưa thấy dùng đường lùi
    của climatology, lệch hàng °C và có trọng số diện tích lớn — sẽ làm lệch cả ngưỡng); chỉ dùng ngày phủ >= --min_cover_frac số điểm;
  * ngày 'nóng' = dị thường vùng >= μ + z·σ (μ, σ lấy từ các ngày mùa khô thuộc giai đoạn Train; z = --z_thr, mặc định 1.0);
  * đợt = chuỗi ngày quan sát LIÊN TIẾP đều nóng (khoảng cách hai ngày liền kề <= --max_gap_days); chọn đợt có tổng phần vượt ngưỡng lớn nhất.
  Không có ngày nào vượt ngưỡng → lấy ngày dị thường lớn nhất và ghi detected=false. Tự đặt đợt: --episode 2026-03-20:2026-04-12.
  Đối chiếu độc lập: dị thường nhiệt độ không khí ERA5 (Temp_2m tại t) cùng các ngày đó (cột temp2m_anom).

Mô hình được đánh giá trên các dòng Test (mặc định test_temporal, t >= 2025) có ngày NHÃN rơi trong đợt, chia theo vị trí của ngày phát hành dự báo t:
  onset     — t TRƯỚC đợt (mô hình có đoán trước được cú tăng không? đây là phép thử khó nhất);
  sustained — t đã nằm trong đợt (trạng thái đã nóng → persistence thuận lợi);
  recovery  — t trong đợt, ngày nhãn SAU đợt (mô hình có 'ôm' cái nóng quá lâu không?).
  So với 4 baseline (Persistence, Climatology, Anomaly persistence, Damped anomaly) và với phần còn lại của mùa khô 2026 (dry_other).

Các câu hỏi và cách đo (tất cả trong heatwave_metrics.csv / heatwave_hotspot_overlap.csv / heatwave_district.csv):
  1. Bắt được MỨC nóng không? — capture_ratio = dị thường dự báo TB / dị thường quan sát TB (1 = bắt đủ; <1 = hụt; chỉ tính khi |dị thường quan sát| >= 0.5 °C); RMSE/MAE/bias.
  2. Bắt được ĐỈNH không? — hot10_bias: sai số TB trên 10% điểm nóng nhất (theo ngày) & độ dốc dự báo~quan sát (<1 = 'ép' cực trị về trung bình).
  3. Bắt được NƠI nóng không? — Spearman TB theo ngày giữa dự báo và quan sát; hotspot_hit = tỉ lệ ô thuộc top 10% nóng nhất dự báo trùng top 10%
     quan sát (ngẫu nhiên = 10%); so với Climatology (mẫu không gian tĩnh) và Persistence.
  4. Khoảng tin cậy có còn phủ không? — độ phủ [LST_lo, LST_hi] trong đợt, và trên 10% điểm nóng nhất (cực trị thường thủng khoảng).
  5. HỤT ở đâu? — heatwave_district.csv (đơn vị bị dự báo thấp/cao nhất), heatwave_misses.csv (ô quận-ngày sai lớn nhất).
  Mọi điều trên được viết thành các câu có số liệu trong heatwave_findings.md (sinh tự động, không viết tay).

GIỚI HẠN (đưa vào báo cáo): MỘT đợt (thường chỉ vài ngày Landsat) là ca minh hoạ, không phải kiểm định thống kê; vài ngày quan sát nên mọi
con số có độ bất định lớn; ngày phát hành t và ngày nhãn lệch nhau delta_t ngày nên 'onset' lẫn nhiều thời điểm khác nhau; climatology và
mô hình không biết đến thông tin khí tượng tương lai (đúng thiết kế chống rò rỉ của đồ án).

Đầu ra (--data_dir): heatwave_episode.json, heatwave_by_date.csv, heatwave_metrics.csv, heatwave_hotspot_overlap.csv, heatwave_district.csv,
heatwave_misses.csv, heatwave_points.csv, heatwave_findings.md, figures/heatwave_*.png.

Cách chạy (sau 11 và 13; cần dataset train/test của 04):
    python 20_heatwave_case_study.py
    python 20_heatwave_case_study.py --episode 2026-03-20:2026-04-12 --splits test_temporal,test_spatial
    python 20_heatwave_case_study.py --season_year 2025 --z_thr 0.8
"""

import argparse
import json
import os
import sys
import warnings

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import urban_utils as uu  # noqa: E402

DRY_MONTHS = [12, 1, 2, 3, 4]
CATS = ["onset", "sustained", "recovery"]
MIN_ANOM_RATIO = 0.5  # capture_ratio = dị thường dự báo / dị thường quan sát chỉ có nghĩa khi |dị thường quan sát| >= ngưỡng này (°C)

# Cột của 3 bảng có thể RỖNG (khi không có dòng Test nào có ngày nhãn trong đợt). Ghi CSV chỉ có dòng tiêu đề thay vì file rỗng 2 byte,
# để 21_export_to_postgis_urban.py vẫn tạo được bảng (0 dòng) và tab "Đợt nóng" không báo "thiếu bảng".
OV_COLS = ["date_target", "method", "n_points", "hit_rate", "chance"]
DIST_COLS = ["ADM1_NAME", "ADM2_NAME", "n", "n_dates", "obs_anom_mean", "pred_anom_mean", "capture_ratio", "bias", "rmse", "persistence_bias", "coverage",
             "rank_underforecast"]
MISS_COLS = ["ADM2_NAME", "date_target", "n", "bias", "obs_anom", "pred_anom"]


def with_cols(df: pd.DataFrame, cols: list) -> pd.DataFrame:
    """DataFrame rỗng (không có cột) -> DataFrame rỗng có đủ cột; DataFrame có dữ liệu giữ nguyên."""
    return df.reindex(columns=cols) if len(df) == 0 else df


# ---------------------------------------------------------------------
# PHÁT HIỆN ĐỢT
# ---------------------------------------------------------------------

def regional_anomaly(obs: pd.DataFrame, clim, n_total: int) -> pd.DataFrame:
    o = obs.copy()
    o["clim"] = clim.lookup(o, "date_t")
    o["anom"] = o["LST"] - o["clim"]
    w = uu.area_weights(o)
    o["_w"], o["_wa"] = w, w * o["anom"].to_numpy(float)
    g = o.groupby("date_t").agg(sw=("_w", "sum"), swa=("_wa", "sum"), n_points=("LST", "size")).reset_index()
    g["anom"] = g["swa"] / g["sw"]
    g["coverage"] = g["n_points"] / n_total
    return g[["date_t", "anom", "n_points", "coverage"]]


def _peak_rank(info: dict, cur: pd.DataFrame, ra: pd.DataFrame) -> None:
    """Đỉnh dị thường vùng trong đợt và hạng của nó giữa mọi ngày mùa khô đủ phủ (mọi năm)."""
    allref = ra[ra["month"].isin(DRY_MONTHS)]
    sel = cur[cur["date_t"].isin(info["dates"])]
    peak = float(sel["anom"].max()) if len(sel) else float("nan")
    info["peak_anom_c"] = peak
    info["mean_anom_c"] = float(sel["anom"].mean()) if len(sel) else float("nan")
    if np.isfinite(peak):
        info["peak_rank_among_dry_dates"] = int((allref["anom"] > peak).sum() + 1)
    info["n_dry_dates_all_years"] = int(len(allref))


def detect_episode(ra: pd.DataFrame, args, train_end: str):
    y = args.season_year
    w0, w1 = f"{y - 1}-12-01", f"{y}-04-30"
    ra = ra[ra["coverage"] >= args.min_cover_frac].copy()
    ra["month"] = pd.to_datetime(ra["date_t"]).dt.month
    ref = ra[(ra["date_t"] <= train_end) & ra["month"].isin(DRY_MONTHS)]
    if len(ref) < 10:
        raise SystemExit("❌ Quá ít ngày mùa khô trong giai đoạn Train (>=10 ngày phủ đủ) để đặt ngưỡng dị thường.")
    mu, sd = float(ref["anom"].mean()), float(ref["anom"].std())
    thr = mu + args.z_thr * sd
    cur = ra[(ra["date_t"] >= w0) & (ra["date_t"] <= w1)].sort_values("date_t").reset_index(drop=True)
    if cur.empty:
        raise SystemExit(f"❌ Không có ngày quan sát đủ phủ trong mùa khô {y} ({w0} → {w1}). Dữ liệu chưa tới đó? Thử --season_year khác hoặc --min_cover_frac thấp hơn.")
    info = {"season_year": y, "season_window": [w0, w1], "mu": mu, "sigma": sd, "z_thr": args.z_thr, "threshold_anom_c": thr, "n_dates_in_window": int(len(cur)),
            "reference": f"{len(ref)} ngày mùa khô <= {train_end}"}
    if args.episode:
        s, e = args.episode.split(":")
        sel = cur[(cur["date_t"] >= s) & (cur["date_t"] <= e)]
        info.update({"detected": False, "manual": True, "start": s, "end": e, "dates": sel["date_t"].tolist()})
        _peak_rank(info, cur, ra)
        return info, cur
    cur["hot"] = cur["anom"] >= thr
    runs, run = [], []
    for i, r in cur.iterrows():
        if r["hot"] and (not run or (pd.Timestamp(r["date_t"]) - pd.Timestamp(run[-1]["date_t"])).days <= args.max_gap_days):
            run.append(r)
        else:
            if run:
                runs.append(run)
            run = [r] if r["hot"] else []
    if run:
        runs.append(run)
    if runs:
        best = max(runs, key=lambda rr: sum(x["anom"] - thr for x in rr))
        dates = [x["date_t"] for x in best]
        info.update({"detected": True, "manual": False, "start": dates[0], "end": dates[-1], "dates": dates, "n_runs_found": len(runs)})
    else:
        top = cur.loc[cur["anom"].idxmax()]
        info.update({"detected": False, "manual": False, "start": top["date_t"], "end": top["date_t"], "dates": [top["date_t"]], "n_runs_found": 0,
                     "warning": "Không ngày nào vượt ngưỡng; lấy ngày dị thường lớn nhất làm 'đợt' — kết luận yếu."})
    _peak_rank(info, cur, ra)
    return info, cur


# ---------------------------------------------------------------------
# ĐÁNH GIÁ
# ---------------------------------------------------------------------

def assign_category(df: pd.DataFrame, s: str, e: str) -> pd.Series:
    t, g = df["date_t"].astype(str), df["date_target"].astype(str)
    cat = np.full(len(df), "", dtype=object)
    tgt_in = (g >= s) & (g <= e)
    cat[(t < s) & tgt_in] = "onset"
    cat[(t >= s) & (t <= e) & tgt_in] = "sustained"
    cat[(t >= s) & (t <= e) & (g > e)] = "recovery"
    return pd.Series(cat, index=df.index)


def wmean(df: pd.DataFrame, col: str) -> float:
    return uu.weighted_mean(df[col], df["_w"])


def block_metrics(d: pd.DataFrame, models: dict, block: str) -> list:
    rows = []
    if len(d) == 0:
        return rows
    y = d["LST_target"].to_numpy(float)
    obs_anom = wmean(d, "anom_obs")
    for name, col in models.items():
        p = d[col].to_numpy(float)
        err = p - y
        r = {"block": block, "model": name, "n": int(len(d)), "n_dates": int(d["date_target"].nunique()), "rmse": float(np.sqrt(np.mean(err ** 2))),
             "mae": float(np.mean(np.abs(err))), "bias": float(np.mean(err)), "obs_anom_mean": obs_anom, "pred_anom_mean": uu.weighted_mean(p - d["clim_target"], d["_w"])}
        r["capture_ratio"] = r["pred_anom_mean"] / obs_anom if abs(obs_anom) >= MIN_ANOM_RATIO else np.nan
        # đỉnh: 10% nóng nhất THEO NGÀY nhãn
        hot = d.groupby("date_target")["LST_target"].transform(lambda s: s >= s.quantile(0.9)).to_numpy()
        r["hot10_bias"] = float(np.mean(err[hot])) if hot.any() else np.nan
        r["slope_pred_on_obs"] = float(np.polyfit(y, p, 1)[0]) if len(d) > 5 and np.std(y) > 0 else np.nan
        sp = []
        for _, g in d.groupby("date_target"):
            if len(g) >= 20 and g["LST_target"].nunique() > 1 and g[col].nunique() > 1:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    sp.append(spearmanr(g[col], g["LST_target"])[0])
        r["spearman_mean_by_date"] = float(np.mean(sp)) if sp else np.nan
        rows.append(r)
    return rows


def hotspot_overlap(d: pd.DataFrame, methods: dict, q: float = 0.9) -> pd.DataFrame:
    rows = []
    for dt, g in d.groupby("date_target"):
        if len(g) < 30:
            continue
        obs_hot = (g["LST_target"] >= g["LST_target"].quantile(q)).to_numpy()
        for name, col in methods.items():
            ph = (g[col] >= g[col].quantile(q)).to_numpy()
            rows.append({"date_target": dt, "method": name, "n_points": int(len(g)), "hit_rate": float((obs_hot & ph).sum() / max(ph.sum(), 1)), "chance": 1 - q})
    out = pd.DataFrame(rows)
    return out


def district_table(d: pd.DataFrame, model_col: str) -> pd.DataFrame:
    rows = []
    for (a1, a2), g in d.groupby(["ADM1_NAME", "ADM2_NAME"]):
        err = g[model_col] - g["LST_target"]
        oa = wmean(g, "anom_obs")
        pa = uu.weighted_mean(g[model_col] - g["clim_target"], g["_w"])
        rows.append({"ADM1_NAME": a1, "ADM2_NAME": a2, "n": int(len(g)), "n_dates": int(g["date_target"].nunique()), "obs_anom_mean": oa, "pred_anom_mean": pa,
                     "capture_ratio": pa / oa if abs(oa) >= MIN_ANOM_RATIO else np.nan, "bias": float(err.mean()), "rmse": float(np.sqrt((err ** 2).mean())),
                     "persistence_bias": float((g["Persistence"] - g["LST_target"]).mean()), "coverage": float(g["covered"].mean()) if "covered" in g and g["covered"].notna().any() else np.nan})
    out = pd.DataFrame(rows).sort_values("bias").reset_index(drop=True)
    out["rank_underforecast"] = np.arange(1, len(out) + 1)
    return out


def by_date_table(df: pd.DataFrame, models: dict, ra: pd.DataFrame, temp: pd.DataFrame, info: dict) -> pd.DataFrame:
    rows = []
    for dt, g in df.groupby("date_target"):
        r = {"date_target": dt, "n_points": int(len(g)), "n_districts": int(g["ADM2_NAME"].nunique()), "obs_mean": wmean(g, "LST_target"),
             "clim_mean": wmean(g, "clim_target"), "in_episode": bool(info["start"] <= dt <= info["end"])}
        for name, col in models.items():
            r[f"pred_{name}"] = wmean(g, col)
        r["obs_anom"] = r["obs_mean"] - r["clim_mean"]
        rows.append(r)
    out = pd.DataFrame(rows)
    out = out.merge(ra[["date_t", "anom", "coverage"]].rename(columns={"date_t": "date_target", "anom": "regional_anom_all_points", "coverage": "coverage_all_points"}), on="date_target", how="left")
    out = out.merge(temp.rename(columns={"date_t": "date_target"}), on="date_target", how="left")
    return out.sort_values("date_target").reset_index(drop=True)


# ---------------------------------------------------------------------
# FINDINGS
# ---------------------------------------------------------------------

def _pct(x):
    return "n/a" if x is None or not np.isfinite(x) else f"{x:.0%}"


def _ratio(x):
    """capture_ratio dạng %, ký hiệu '>300%' khi mẫu số quá nhỏ làm tỉ lệ vô nghĩa."""
    if x is None or not np.isfinite(x):
        return "n/a"
    return ">300%" if x > 3 else f"{x:.0%}"


def _f(x, d=2):
    return "n/a" if x is None or not np.isfinite(x) else f"{x:+.{d}f}"


def _summary_line(info, met, ov, mname, ivcov, me, best) -> str:
    """Một dòng 'Bắt được: … | Hụt: …' sinh theo ngưỡng quy ước (nêu ở cuối dòng) — để đọc nhanh; chi tiết và số liệu ở các mục dưới."""
    got, miss = [], []
    h_m = ov[ov["method"] == mname]["hit_rate"].mean() if len(ov) else np.nan
    if np.isfinite(me["spearman_mean_by_date"]) and me["spearman_mean_by_date"] >= 0.6 and np.isfinite(h_m) and h_m >= 0.3:
        got.append(f"nơi nóng (Spearman {me['spearman_mean_by_date']:.2f}, trùng top-10% {h_m:.0%})")
    if np.isfinite(me["capture_ratio"]) and me["capture_ratio"] >= 0.8:
        got.append(f"mức nóng (capture {_ratio(me['capture_ratio'])})")
    if me["rmse"] < best["rmse"]:
        got.append(f"sai số thấp hơn mọi baseline ({me['rmse']:.2f} vs {best['rmse']:.2f} °C)")
    if np.isfinite(me["capture_ratio"]) and me["capture_ratio"] < 0.5:
        miss.append(f"mức nóng (capture {_ratio(me['capture_ratio'])})")
    if np.isfinite(me["hot10_bias"]) and me["hot10_bias"] <= -1.0:
        miss.append(f"đỉnh (10% ô nóng nhất thấp hơn thực {abs(me['hot10_bias']):.1f} °C)")
    on = met[(met["block"] == "onset") & (met["model"] == mname)]
    if len(on) and (not np.isfinite(on.iloc[0]["capture_ratio"]) or on.iloc[0]["capture_ratio"] < 0.5) and np.isfinite(on.iloc[0]["bias"]) and on.iloc[0]["bias"] <= -1.0:
        miss.append(f"cú tăng đột ngột (onset: bias {on.iloc[0]['bias']:+.1f} °C)")
    rc = met[(met["block"] == "recovery") & (met["model"] == mname)]
    if len(rc) and rc.iloc[0]["bias"] >= 1.0:
        miss.append(f"'ôm' nóng sau đợt (recovery: bias {rc.iloc[0]['bias']:+.1f} °C)")
    if ivcov is not None and np.isfinite(ivcov.get("episode", np.nan)) and ivcov["episode"] < ivcov["nominal"] - 0.05:
        miss.append(f"khoảng tin cậy bị thủng (phủ {ivcov['episode']:.0%} < {ivcov['nominal']:.0%})")
    return ("**Tóm tắt tự động** — Bắt được: " + ("; ".join(got) if got else "không mục nào đạt ngưỡng") + ". Hụt: " + ("; ".join(miss) if miss else "không mục nào chạm ngưỡng") +
            ". (Ngưỡng quy ước: Spearman >= 0.6 và trùng top-10% >= 30%; capture >= 80% là 'bắt', < 50% là 'hụt'; hot10_bias <= -1 °C; onset bias <= -1 °C; recovery bias >= +1 °C; "
            "phủ khoảng thấp hơn mức đặt quá 5 điểm %.)")


def write_findings(path, info, met, ov, dist, mname, ivcov, args):
    m = met[met["block"] == "episode_target"]
    lines = []
    if m.empty:
        lines = ["Không có dòng Test nào có ngày nhãn trong đợt — không đánh giá được."]
    else:
        me = m[m["model"] == mname].iloc[0]
        bl = m[m["model"] != mname]
        best = bl.loc[bl["rmse"].idxmin()]
        lines.append(f"**Đợt nóng:** {info['start']} → {info['end']} ({len(info['dates'])} ngày quan sát Landsat); " +
                     ("phát hiện tự động" if info.get("detected") else "KHÔNG ngày nào vượt ngưỡng — đây là ngày dị thường lớn nhất" if not info.get("manual") else "đặt thủ công") +
                     f". Đỉnh dị thường vùng {_f(info.get('peak_anom_c'))} °C so với climatology" +
                     (f" (xếp hạng {info['peak_rank_among_dry_dates']}/{info['n_dry_dates_all_years']} ngày mùa khô đủ phủ)" if "peak_rank_among_dry_dates" in info else "") + ".")
        if np.isfinite(info.get("temp2m_anom_mean", np.nan)):
            lines.append(f"Đối chiếu ERA5: dị thường nhiệt độ không khí 2 m TB {_f(info['temp2m_anom_mean'])} °C trong các ngày đó.")
        lines.append(f"**Dòng đánh giá:** {int(me['n']):,} dòng Test ({int(me['n_dates'])} ngày nhãn) — chỉ là ca minh hoạ, không phải kiểm định thống kê.")
        lines.append("")
        lines.append(_summary_line(info, met, ov, mname, ivcov, me, best))
        lines.append("")
        lines.append("### Nơi nóng và sai số chung")
        sp = me["spearman_mean_by_date"]
        h_m = ov[(ov["method"] == mname)]["hit_rate"].mean() if len(ov) else np.nan
        h_c = ov[(ov["method"] == "Climatology")]["hit_rate"].mean() if len(ov) else np.nan
        h_p = ov[(ov["method"] == "Persistence")]["hit_rate"].mean() if len(ov) else np.nan
        lines.append(f"- **Nơi nóng:** Spearman trung bình theo ngày giữa dự báo và quan sát = {_f(sp)}; top 10% ô nóng nhất dự báo trùng top 10% quan sát {_pct(h_m)} "
                     f"(ngẫu nhiên 10%; Climatology {_pct(h_c)}, Persistence {_pct(h_p)}).")
        lines.append(f"- **Sai số:** RMSE {me['rmse']:.2f} °C so với baseline tốt nhất trong đợt là {best['model']} {best['rmse']:.2f} °C "
                     f"({'mô hình tốt hơn' if me['rmse'] < best['rmse'] else 'mô hình KHÔNG tốt hơn'}).")
        lines.append("")
        lines.append("### Mức nóng, đỉnh và diễn biến theo giai đoạn")
        cr = me["capture_ratio"]
        word = ("không xác định (|dị thường quan sát| < 0.5 °C)" if not np.isfinite(cr) else "dự báo nóng HƠN thực" if cr > 1.2 else "gần đủ" if cr >= 0.8 else "một phần" if cr >= 0.5
                else "ít" if cr >= 0.2 else "gần như không bắt được" if cr >= 0 else "KHÔNG bắt được (dự báo ngược chiều dị thường)")
        pr = m[m["model"] == "Persistence"]["capture_ratio"].iloc[0] if (m["model"] == "Persistence").any() else np.nan
        da = m[m["model"] == "Damped anomaly"]["capture_ratio"].iloc[0] if (m["model"] == "Damped anomaly").any() else np.nan
        lines.append(f"- **Mức nóng:** mô hình: {word} (capture_ratio {_ratio(cr)}; Persistence {_ratio(pr)}, Damped anomaly {_ratio(da)}); dị thường quan sát TB {_f(me['obs_anom_mean'])} °C, dự báo {_f(me['pred_anom_mean'])} °C; bias {_f(me['bias'])} °C.")
        lines.append(f"- **Đỉnh:** trên 10% ô nóng nhất mỗi ngày, sai số TB {_f(me['hot10_bias'])} °C (âm = dự báo thấp hơn thực); độ dốc dự báo~quan sát {me['slope_pred_on_obs']:.2f} (<1 = ép cực trị về trung bình).")
        names = {"onset": "onset (t trước đợt)", "sustained": "sustained (t trong đợt)", "recovery": "recovery (nhãn sau đợt)"}
        for c in ("onset", "sustained", "recovery"):
            mc = met[(met["block"] == c) & (met["model"] == mname)]
            if len(mc):
                mc = mc.iloc[0]
                pcl = met[(met["block"] == c) & (met["model"] == "Persistence")]
                lines.append(f"- **{names[c]}** — {int(mc['n']):,} dòng, {int(mc['n_dates'])} ngày nhãn: dị thường quan sát {_f(mc['obs_anom_mean'])} → dự báo {_f(mc['pred_anom_mean'])} °C"
                             + (f" (capture {_ratio(mc['capture_ratio'])})" if np.isfinite(mc["capture_ratio"]) else "") + f"; bias {_f(mc['bias'])} °C, RMSE {mc['rmse']:.2f}"
                             + (f" (Persistence RMSE {pcl.iloc[0]['rmse']:.2f})" if len(pcl) else "") + ".")
        if len(dist):
            w = dist.head(3)
            lines.append("- **Đơn vị bị dự báo thấp nhất:** " + "; ".join(f"{r.ADM2_NAME} (bias {_f(r.bias)} °C, n={r.n})" for r in w.itertuples()) + ".")
        if ivcov is not None and np.isfinite(ivcov.get("episode", np.nan)):
            lines.append("")
            lines.append("### Khoảng tin cậy")
            cmp_ = "đạt/vượt mức đặt" if ivcov["episode"] >= ivcov["nominal"] - 0.02 else "THẤP hơn mức đặt"
            lines.append(f"- Độ phủ [LST_lo, LST_hi] trong đợt {_pct(ivcov['episode'])} (đặt {_pct(ivcov['nominal'])}: {cmp_}); trên 10% ô nóng nhất {_pct(ivcov['episode_hot10'])}; "
                         f"ngoài đợt trong mùa khô {_pct(ivcov.get('dry_other', np.nan))}. Độ rộng TB {ivcov['episode_width']:.2f} °C. "
                         f"Quan sát vượt cận trên {_pct(ivcov['share_obs_above_hi_episode'])}, thấp hơn cận dưới {_pct(ivcov['share_obs_below_lo_episode'])}.")
    lines += ["", "### Cần nhớ khi trích dẫn",
              "- Một đợt, vài ngày quan sát: ca minh hoạ, không thay cho kiểm định thống kê trên toàn Test.",
              "- 'Đợt nóng' xác định từ dị thường LST trên ngày Landsat, không phải tiêu chí khí tượng chính thức; đợt ngắn lọt giữa hai ảnh sẽ không thấy.",
              "- Dự báo dùng ERA5 chỉ tại ngày t (không biết thời tiết tương lai), nên 'onset' khó về nguyên tắc — hụt ở đó không phải lỗi mã.",
              "- Số liệu do script tự sinh; mọi câu có số đều truy được về heatwave_metrics.csv / heatwave_hotspot_overlap.csv / heatwave_district.csv."]
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"# Case study đợt nóng mùa khô {args.season_year}\n\n" + "\n".join(lines) + "\n")


# ---------------------------------------------------------------------
# ẢNH
# ---------------------------------------------------------------------

def figures(bd, df, info, mname, outdir, eu, args):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    os.makedirs(outdir, exist_ok=True)
    d = pd.to_datetime(bd["date_target"])
    s, e = pd.Timestamp(info["start"]), pd.Timestamp(info["end"])
    fig, axes = plt.subplots(2, 1, figsize=(10.5, 6.6), facecolor=eu.SURFACE, sharex=True, gridspec_kw={"height_ratios": [2.2, 1]})
    ax = axes[0]
    ax.axvspan(s - pd.Timedelta(days=1), e + pd.Timedelta(days=1), color=eu.GRID, alpha=0.9, zorder=0)
    ax.axhline(0, color=eu.AXIS, linewidth=0.8)
    ax.plot(d, bd["obs_anom"], marker="o", color=eu.INK, linewidth=1.4, label="Quan sát", zorder=5)
    ax.plot(d, bd[f"pred_{mname}"] - bd["clim_mean"], marker="D", color=eu.PALETTE[1], linewidth=1.4, label=f"Mô hình ({mname})", zorder=4)
    ax.plot(d, bd["pred_Persistence"] - bd["clim_mean"], marker="s", markersize=4, color=eu.PALETTE[0], linewidth=1.0, linestyle="--", label="Persistence", zorder=3)
    ax.plot(d, bd["pred_Damped anomaly"] - bd["clim_mean"], marker="^", markersize=4, color=eu.PALETTE[2], linewidth=1.0, linestyle=":", label="Damped anomaly", zorder=3)
    ax.set_ylabel("Dị thường LST ngày nhãn (°C)\nso với climatology", color=eu.INK2)
    ax.set_title(f"Mùa khô {args.season_year}: dị thường quan sát và dự báo (vùng xám = đợt nóng {info['start']} → {info['end']})", loc="left", fontsize=11, color=eu.INK)
    eu.style_axes(ax)
    ax.legend(frameon=False, fontsize=9, ncol=2, loc="lower right")
    a2 = axes[1]
    if "temp2m_anom" in bd and bd["temp2m_anom"].notna().any():
        ok = bd["temp2m_anom"].notna()
        a2.bar(d[ok], bd.loc[ok, "temp2m_anom"], width=2.0, color=eu.PALETTE[3])
        a2.axvspan(s - pd.Timedelta(days=1), e + pd.Timedelta(days=1), color=eu.GRID, alpha=0.9, zorder=0)
    a2.axhline(0, color=eu.AXIS, linewidth=0.8)
    a2.set_ylabel("ERA5 Temp_2m\ndị thường (°C)", color=eu.INK2)
    eu.style_axes(a2)
    fig.text(0.01, 0.005, "Đợt nóng xác định từ dị thường LST trên ngày Landsat (không phải tiêu chí khí tượng chính thức). Dự báo phát hành ở t, so với LST ngày nhãn; ERA5 chỉ tại t.",
             fontsize=7.5, color=eu.MUTED)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(os.path.join(outdir, "heatwave_timeline.png"), dpi=160, facecolor=eu.SURFACE)
    plt.close(fig)

    ep = df[df["category"].isin(CATS[:2])]
    if len(ep) > 5:
        fig, ax = plt.subplots(figsize=(6.2, 6.0), facecolor=eu.SURFACE)
        col = {"onset": eu.PALETTE[1], "sustained": eu.PALETTE[0]}
        for c in ("onset", "sustained"):
            g = ep[ep["category"] == c]
            if len(g):
                ax.scatter(g["LST_target"], g["pred"], s=8, alpha=0.35, color=col[c], linewidths=0, label=f"{c} (n={len(g):,})")
        lo, hi = float(min(ep["LST_target"].min(), ep["pred"].min())), float(max(ep["LST_target"].max(), ep["pred"].max()))
        ax.plot([lo, hi], [lo, hi], color=eu.INK, linewidth=1, label="1:1")
        if np.std(ep["LST_target"]) > 0:
            k, b = np.polyfit(ep["LST_target"], ep["pred"], 1)
            ax.plot([lo, hi], [b + k * lo, b + k * hi], color=eu.PALETTE[5], linewidth=1.5, linestyle="--", label=f"hồi quy: độ dốc {k:.2f}")
        ax.set_xlabel("LST quan sát ngày nhãn (°C)", color=eu.INK2)
        ax.set_ylabel(f"LST dự báo ({mname}) (°C)", color=eu.INK2)
        ax.set_title("Dự báo vs quan sát, ngày nhãn trong đợt nóng", loc="left", fontsize=11, color=eu.INK)
        eu.style_axes(ax)
        ax.grid(axis="x", color=eu.GRID, linewidth=0.6)
        ax.legend(frameon=False, fontsize=9, loc="upper left")
        fig.tight_layout()
        fig.savefig(os.path.join(outdir, "heatwave_scatter.png"), dpi=160, facecolor=eu.SURFACE)
        plt.close(fig)

    inn = df[df["category"].isin(CATS[:2])]
    if len(inn):
        pk = inn.groupby("date_target")["anom_obs"].mean().idxmax()
        g = inn[inn["date_target"] == pk]
        if len(g) >= 20:
            lim = max(1.0, float(np.nanpercentile(np.abs(np.concatenate([g["anom_obs"], g["anom_pred"]])), 98)))
            elim = max(0.5, float(np.nanpercentile(np.abs(g["error"]), 98)))
            fig, axes = plt.subplots(1, 3, figsize=(15, 5.4), facecolor=eu.SURFACE)
            fig.subplots_adjust(left=0.01, right=0.99, bottom=0.14, top=0.86, wspace=0.06)
            s1 = uu.scatter_map(axes[0], g["lon"], g["lat"], g["anom_obs"], cmap="RdBu_r", vmin=-lim, vmax=lim, s=22, title="Dị thường QUAN SÁT")
            uu.scatter_map(axes[1], g["lon"], g["lat"], g["anom_pred"], cmap="RdBu_r", vmin=-lim, vmax=lim, s=22, title="Dị thường DỰ BÁO")
            s3 = uu.scatter_map(axes[2], g["lon"], g["lat"], g["error"], cmap="PuOr_r", vmin=-elim, vmax=elim, s=22, title="Sai số (dự báo − quan sát)")
            for a in axes:
                a.set_facecolor(eu.SURFACE)
            c1 = fig.colorbar(s1, ax=axes[:2], orientation="horizontal", fraction=0.05, pad=0.02, shrink=0.5)
            c1.set_label("°C so với climatology", color=eu.INK2)
            c3 = fig.colorbar(s3, ax=axes[2], orientation="horizontal", fraction=0.05, pad=0.02, shrink=0.8)
            c3.set_label("°C (tím = dự báo thấp hơn thực)", color=eu.INK2)
            fig.suptitle(f"Ngày nhãn {pk}: nơi nóng quan sát vs dự báo", x=0.01, ha="left", fontsize=12, color=eu.INK)
            fig.savefig(os.path.join(outdir, "heatwave_peak_map.png"), dpi=160, facecolor=eu.SURFACE)
            plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data_dir", default="../data")
    ap.add_argument("--source", choices=["auto", "cache", "raw"], default="auto")
    ap.add_argument("--model_file", default="best_model_v2.pkl")
    ap.add_argument("--method", choices=["auto", "conformal", "cqr"], default="auto")
    ap.add_argument("--splits", default="test_temporal", help="Tập Test dùng đánh giá (phân tách bởi dấu phẩy): test_temporal, test_spatial")
    ap.add_argument("--season_year", type=int, default=2026, help="Mùa khô của năm này (12 năm trước → 4)")
    ap.add_argument("--episode", default=None, help="Đặt thủ công START:END (ngày YYYY-MM-DD); mặc định tự phát hiện")
    ap.add_argument("--z_thr", type=float, default=1.0, help="Ngưỡng ngày nóng = μ + z·σ của dị thường vùng mùa khô giai đoạn Train")
    ap.add_argument("--max_gap_days", type=int, default=16, help="Khoảng cách tối đa giữa hai ngày quan sát liền kề trong cùng một đợt")
    ap.add_argument("--min_cover_frac", type=float, default=0.4, help="Chỉ dùng ngày phủ >= tỉ lệ này số điểm")
    ap.add_argument("--train_end", default="2023-12-31", help="Hết giai đoạn Train (để đặt ngưỡng)")
    ap.add_argument("--no_figures", action="store_true")
    args = ap.parse_args()

    eu = uu.import_eval_utils()
    sp = eu.load_splits(args.data_dir, verbose=False)
    use = [s.strip() for s in args.splits.split(",") if s.strip()]
    bad = [s for s in use if s not in sp]
    if bad:
        raise SystemExit(f"❌ --splits không hợp lệ: {bad}. Hợp lệ: {list(sp)}")
    if "test_spatial" in use:
        print("⚠️  test_spatial gồm đơn vị CHƯA thấy ở Train: climatology dùng đường lùi (theo nhóm NDVI) nên dị thường/capture_ratio ở đó lệch hệ thống — "
              "chỉ dùng để xem khả năng chuyển sang quận mới, không để kết luận về mức nóng.")
    ev = pd.concat([sp[s].assign(split=s) for s in use if len(sp[s])], ignore_index=True)
    if ev.empty:
        raise SystemExit("❌ Tập Test đã chọn rỗng.")
    ev["date_t"], ev["date_target"] = ev["date_t"].astype(str), ev["date_target"].astype(str)
    train = sp["train"]

    bundle = eu.load_bundle(args.data_dir, args.model_file)
    v = eu.Variant.from_dict(bundle["variant"])
    meta = eu.load_json(os.path.join(args.data_dir, "compare_meta.json")) or {}
    clim = v.clim if v.clim is not None else eu.Climatology(meta.get("min_clim_n", 20)).fit(train)
    damped = eu.DampedAnomaly(clim).fit(train)
    mname = f"{bundle['model_name']}|{bundle['target_mode']}:{bundle['feature_set']}"

    calib = eu.load_json(os.path.join(args.data_dir, "interval_calibration.json"))
    qb, method = None, args.method
    if calib is not None and method in ("auto", "cqr"):
        qpath = os.path.join(args.data_dir, "quantile_model_v2.pkl")
        if os.path.exists(qpath) and "cqr" in calib:
            import pickle

            with open(qpath, "rb") as f:
                qb = pickle.load(f)
            method = "cqr"
        elif method == "cqr":
            raise SystemExit("❌ --method cqr cần quantile_model_v2.pkl và mục 'cqr' trong interval_calibration.json (chạy 13).")
        else:
            method = "conformal"
    if calib is not None:
        iv = eu.predict_with_interval(bundle, calib, ev, method, qb)
        ev["pred"], ev["lo"], ev["hi"] = iv["LST_pred"].to_numpy(), iv["LST_lo"].to_numpy(), iv["LST_hi"].to_numpy()
        ev["covered"] = ((ev["LST_target"] >= ev["lo"]) & (ev["LST_target"] <= ev["hi"])).astype(float)
        nominal = float(calib["coverage"])
    else:
        print("⚠️  Không có interval_calibration.json (chạy 13) — bỏ phần khoảng tin cậy.")
        ev["pred"] = eu.predict_bundle(bundle, ev)
        ev["lo"] = ev["hi"] = np.nan
        ev["covered"] = np.nan
        nominal = np.nan
    base = eu.baseline_predictions(ev, clim, damped)
    for k, arr in base.items():
        ev[k] = arr
    ev[mname] = ev["pred"]
    models = {mname: "pred", "Persistence": "Persistence", "Climatology": "Climatology", "Anomaly persistence": "Anomaly persistence", "Damped anomaly": "Damped anomaly"}
    ev["clim_target"] = clim.lookup(ev, "date_target")
    ev["anom_obs"] = ev["LST_target"] - ev["clim_target"]
    ev["anom_pred"] = ev["pred"] - ev["clim_target"]
    ev["error"] = ev["pred"] - ev["LST_target"]
    ev["district_idx"] = pd.factorize(ev["ADM1_NAME"].astype(str) + "|" + ev["ADM2_NAME"].astype(str))[0]
    ev["_w"] = uu.area_weights(ev, "date_target", "LST_target")

    # phát hiện đợt từ TOÀN BỘ quan sát (nhiều điểm hơn tập cặp)
    obs = uu.load_obs(args.data_dir, args.source)
    # chỉ dùng đơn vị ĐÃ THẤY ở Train: đơn vị chưa thấy (Test không gian: thường là các quận lớn nông thôn, trọng số diện tích rất lớn) rơi vào đường lùi
    # của climatology (theo nhóm NDVI), lệch hàng °C, làm dị thường vùng lệch hệ thống và ngưỡng 'nóng' vô nghĩa.
    seen = set(train["ADM2_NAME"].unique())
    n_unseen = int((~obs["ADM2_NAME"].isin(seen)).sum())
    obs = obs[obs["ADM2_NAME"].isin(seen)].reset_index(drop=True)
    if obs.empty:
        raise SystemExit("❌ Không có quan sát nào thuộc đơn vị đã thấy ở Train — kiểm tra tên ADM2_NAME giữa sampling_frame và train.csv.")
    if n_unseen:
        print(f"(Phát hiện đợt chỉ dùng đơn vị đã thấy ở Train; bỏ {n_unseen:,} quan sát của đơn vị chưa thấy.)")
    n_total = int(obs["point_id"].nunique())
    ra = regional_anomaly(obs, clim, n_total)
    info, cur = detect_episode(ra, args, args.train_end)
    s, e = info["start"], info["end"]
    print(f"\nĐợt nóng: {s} → {e} ({len(info['dates'])} ngày quan sát; "
          f"{'tự phát hiện' if info.get('detected') else 'thủ công' if info.get('manual') else 'KHÔNG vượt ngưỡng — lấy ngày dị thường lớn nhất'}); "
          f"ngưỡng {info['threshold_anom_c']:+.2f} °C (μ={info['mu']:+.2f}, σ={info['sigma']:.2f}); đỉnh {info.get('peak_anom_c', float('nan')):+.2f} °C")

    ev["category"] = assign_category(ev, s, e)
    w0, w1 = info["season_window"]
    in_season = (ev["date_target"] >= w0) & (ev["date_target"] <= w1)
    blocks = {"episode_target": ev["category"].isin(CATS[:2]), "onset": ev["category"] == "onset", "sustained": ev["category"] == "sustained",
              "recovery": ev["category"] == "recovery", "dry_other": in_season & ~ev["category"].isin(CATS), "test_all": pd.Series(True, index=ev.index)}
    rows = []
    for b, mk in blocks.items():
        rows += block_metrics(ev[mk], models, b)
    met = pd.DataFrame(rows)
    if met.empty or not (met["block"] == "episode_target").any():
        print("⚠️  Không có dòng Test nào có ngày nhãn trong đợt — kiểm tra --splits/--episode. (Đợt trong thời gian Test? t >= 2025)")

    # trùng khớp nơi nóng
    epd = ev[blocks["episode_target"]]
    ov = hotspot_overlap(epd, {mname: "pred", "Climatology": "Climatology", "Persistence": "Persistence"}) if len(epd) else pd.DataFrame()
    dist = district_table(epd, "pred") if len(epd) else pd.DataFrame()
    misses = pd.DataFrame()
    if len(epd):
        c = epd.groupby(["ADM2_NAME", "date_target"]).agg(n=("pred", "size"), bias=("error", "mean"), obs_anom=("anom_obs", "mean"), pred_anom=("anom_pred", "mean")).reset_index()
        misses = c[c["n"] >= 5].sort_values("bias").head(15).reset_index(drop=True)

    # khoảng tin cậy
    ivcov = None
    if calib is not None and len(epd):
        hot = epd.groupby("date_target")["LST_target"].transform(lambda x: x >= x.quantile(0.9)).to_numpy()
        do = ev[blocks["dry_other"]]
        ivcov = {"nominal": nominal, "method": method, "episode": float(epd["covered"].mean()), "episode_hot10": float(epd.loc[hot, "covered"].mean()) if hot.any() else np.nan,
                 "episode_width": float((epd["hi"] - epd["lo"]).mean()), "dry_other": float(do["covered"].mean()) if len(do) else np.nan,
                 "share_obs_above_hi_episode": float((epd["LST_target"] > epd["hi"]).mean()), "share_obs_below_lo_episode": float((epd["LST_target"] < epd["lo"]).mean())}
        print(f"Khoảng {method}: phủ trong đợt {ivcov['episode']:.0%} (đặt {nominal:.0%}); 10% ô nóng nhất {ivcov['episode_hot10']:.0%}; ngoài đợt trong mùa khô {ivcov['dry_other']:.0%}")

    # nhiệt độ không khí ERA5 (tại t) làm đối chiếu
    allsp = pd.concat([sp[k][["date_t", "Temp_2m"]] for k in ("train", "val", "test_temporal", "test_spatial") if len(sp[k])], ignore_index=True)
    allsp["date_t"] = allsp["date_t"].astype(str)
    tdate = allsp.groupby("date_t")["Temp_2m"].mean().reset_index()
    tdate["month"] = pd.to_datetime(tdate["date_t"]).dt.month
    tclim = tdate[tdate["date_t"] <= args.train_end].groupby("month")["Temp_2m"].mean()
    tdate["temp2m_anom"] = tdate["Temp_2m"] - tdate["month"].map(tclim)
    tdate = tdate[["date_t", "temp2m_anom"]]
    info["temp2m_anom_mean"] = float(tdate[tdate["date_t"].isin(info["dates"])]["temp2m_anom"].mean()) if info["dates"] else float("nan")

    bd_src = ev[(ev["date_target"] >= (pd.Timestamp(w0) - pd.Timedelta(days=0)).strftime("%Y-%m-%d")) & (ev["date_target"] <= w1)]
    bd = by_date_table(bd_src, {mname: "pred", "Persistence": "Persistence", "Climatology": "Climatology", "Damped anomaly": "Damped anomaly"}, ra, tdate, info)
    bd = bd.rename(columns={f"pred_{mname}": "pred_model", "pred_Persistence": "pred_persistence", "pred_Climatology": "pred_climatology",
                            "pred_Damped anomaly": "pred_damped_anomaly"})

    out = lambda f: os.path.join(args.data_dir, f)  # noqa: E731
    info.update({"model": mname, "method": method, "splits": use, "created": eu.now_iso(), "n_eval_rows_total": int(len(ev)), "n_rows_by_category": ev["category"].value_counts().to_dict(),
                 "interval": ivcov, "definition_note": "Đợt nóng định nghĩa từ dị thường LST trên ngày Landsat, không phải tiêu chí khí tượng chính thức; chỉ là ca minh hoạ."})
    eu.save_json(out("heatwave_episode.json"), json.loads(json.dumps(info, default=lambda o: o.item() if hasattr(o, "item") else str(o))))
    met.to_csv(out("heatwave_metrics.csv"), index=False)
    with_cols(ov, OV_COLS).to_csv(out("heatwave_hotspot_overlap.csv"), index=False)
    with_cols(dist, DIST_COLS).to_csv(out("heatwave_district.csv"), index=False)
    with_cols(misses, MISS_COLS).to_csv(out("heatwave_misses.csv"), index=False)
    bd.to_csv(out("heatwave_by_date.csv"), index=False)
    pts = ev[ev["category"] != ""][["point_id", "lon", "lat", "ADM1_NAME", "ADM2_NAME", "date_t", "date_target", "delta_t", "category", "LST_t", "LST_target", "pred", "lo", "hi", "covered",
                                    "clim_target", "anom_obs", "anom_pred", "error"]].rename(columns={"pred": "LST_pred", "lo": "LST_lo", "hi": "LST_hi"})
    pts.round(4).to_csv(out("heatwave_points.csv"), index=False)
    write_findings(out("heatwave_findings.md"), info, met, ov, dist, mname, ivcov, args)

    if len(met):
        print("\nTrong đợt (ngày nhãn thuộc đợt):")
        for r in met[met["block"] == "episode_target"].itertuples():
            print(f"   {r.model:<34} RMSE {r.rmse:5.2f} | bias {r.bias:+5.2f} | capture {r.capture_ratio:+5.2f} | hot10 bias {r.hot10_bias:+5.2f} | Spearman {r.spearman_mean_by_date:+.2f}")
    if not args.no_figures and len(bd):
        figures(bd.rename(columns={"pred_model": f"pred_{mname}", "pred_persistence": "pred_Persistence", "pred_damped_anomaly": "pred_Damped anomaly"}), ev, info, mname, out("figures"), eu, args)
        print(f"\nẢnh: {out('figures')}/heatwave_*.png")
    print(f"Kết luận tự sinh: {out('heatwave_findings.md')}\n✅ Xong 20. Đẩy vào CSDL: python 21_export_to_postgis_urban.py --tables heatwave")


if __name__ == "__main__":
    main()
