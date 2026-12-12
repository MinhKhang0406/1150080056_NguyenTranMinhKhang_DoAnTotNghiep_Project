"""
BƯỚC 18 — XU HƯỚNG SUHII 2019–2026 (Mann-Kendall / Theil-Sen) + XẾP HẠNG THEO QUẬN (nhóm 2: phân tích đô thị)
================================================================================================================
Dùng NGUYÊN định nghĩa SUHII của 07 (gọi chính hàm compute_suhii_by_date: đô thị 'Xây dựng' − nền 'Thực vật', trung bình có trọng số
diện tích, loại mặt nước, bỏ ngày thiếu nhóm) rồi hỏi: SUHII có xu hướng tăng/giảm trong giai đoạn quan sát không, và đơn vị hành chính
nào nóng lên nhanh hơn so với nền?

PHƯƠNG PHÁP
  * Chuỗi theo THÁNG (trung bình các ngày quan sát trong tháng) vì dữ liệu Landsat thưa/lệch mùa do mây — chuỗi theo ngày không đều.
  * Xu hướng chính = Mann-Kendall THEO MÙA (Hirsch & Slack 1984; 12 'mùa' = 12 tháng, chỉ so sánh cùng tháng khác năm → loại bỏ chu kỳ
    mùa) + độ dốc Theil-Sen (°C/năm) và khoảng tin cậy 95% (Gilbert 1987). Tháng nào chưa đủ --min_years năm thì bỏ.
    Năm 2026 CHƯA ĐỦ NĂM không gây lệch: mỗi tháng chỉ so với cùng tháng của các năm khác.
  * Chuỗi theo năm (dị thường so với trung bình tháng-khí hậu, nên mùa/tháng thiếu không làm lệch): cả năm dương lịch, mùa khô
    (12-4, 'năm mùa' = năm của tháng 4), mùa mưa (5-11). Cần >= số tháng tối thiểu mỗi năm (--min_months_year/dry/rainy).
  * Tự tương quan: chuỗi tháng thường tự tương quan dương → p của Mann-Kendall quá nhỏ. Báo lag-1 của dị thường và p_autocorr
    (phương sai S nhân (1+r1)/(1−r1) khi r1>0, kiểu 'hiệu chỉnh cỡ mẫu hiệu dụng' của Yue & Wang 2004). Kết luận nên dựa trên p_autocorr.
  * Độ nhạy: mỗi phép thử chạy hai biến thể — all_data và excl_last_year (bỏ năm cuối chưa đủ) — nếu hai kết quả khác dấu/ý nghĩa
    thì xu hướng KHÔNG vững.
  * Cùng phương pháp áp cho lst_urban_mean và lst_rural_mean: SUHII tăng vì đô thị nóng lên nhanh hơn, hay vì nền (thực vật) mát/nóng
    chậm hơn? (SUHII là hiệu nên tăng cả hai vẫn có thể không đổi.)

THEO QUẬN
  * Chỉ số quận: dT = LST trung bình các điểm của quận trong ngày − lst_rural_mean (nền tham chiếu toàn vùng cùng ngày của 07).
    dT_all dùng mọi điểm của quận (không phụ thuộc phân loại bề mặt nên không bị lệch khi một điểm đổi lớp theo ngày);
    dT_urban chỉ dùng điểm 'Xây dựng' của quận (gần định nghĩa SUHII hơn nhưng ít điểm/không đủ ở quận nông thôn).
  * Mỗi quận: mức trung bình, độ dốc Sen + CI, p_autocorr, p hiệu chỉnh FDR giữa các quận, hạng theo độ dốc (rank_trend, 1 = nóng lên
    nhanh nhất so với nền) và theo mức (rank_level). SO SÁNH ĐỘ DỐC giữa các quận, đừng so mức: mức phụ thuộc thành phần bề mặt của quận
    (vd Cần Giờ nhiều rừng ngập mặn/nước).

LƯU Ý khi viết báo cáo
  * 7–8 năm quan sát thưa là chuỗi ngắn: độ dốc Sen có CI rộng, p dễ không đạt dù xu hướng có thật; ngược lại một vài năm bất thường
    (El Niño 2023-24…) có thể tạo xu hướng giả. Ghi rõ đây là xu hướng MÔ TẢ trong giai đoạn quan sát, không ngoại suy.
  * Phân loại 'Xây dựng/Thực vật' bằng ngưỡng NDVI/NDBI/NDWI (đất trống có thể vào 'Xây dựng'); SUHII dựa trên điểm lấy mẫu của 04.
  * SUHII là phân tích mô tả, không phải 'rủi ro nhiệt' (đề cương yêu cầu tách LST / UHI / rủi ro nhiệt).

Đầu ra (--data_dir): suhii_trend_series.csv (chuỗi tháng toàn vùng), suhii_trend_annual.csv (chuỗi năm/mùa theo dị thường),
suhii_trend_summary.csv (kết quả kiểm định toàn vùng), suhii_trend_district.csv (xếp hạng quận), suhii_trend_district_series.csv
(chuỗi tháng từng quận — vẽ sparkline), figures/suhii_trend_*.png.

Cách chạy (không cần GEE; cần 03 và 07 cùng thư mục):
    python 18_suhii_trend.py
    python 18_suhii_trend.py --suhii_col suhii_incl_water --min_years 3
"""

import argparse
import os
import sys

import numpy as np
import pandas as pd
from scipy.stats import norm

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import urban_utils as uu  # noqa: E402


def _period_index(g: pd.DataFrame) -> pd.PeriodIndex:
    dt = pd.to_datetime(pd.DataFrame({"year": g["year"], "month": g["month"], "day": 1}))
    return pd.PeriodIndex(dt, freq="M")


def lag1_monthly(g: pd.DataFrame) -> float:
    """lag-1 của dị thường tháng (trừ trung bình cùng tháng), chỉ tính trên các cặp tháng LIỀN KỀ cùng có dữ liệu."""
    if len(g) < 18:
        return float("nan")
    an = g["value"] - g.groupby("month")["value"].transform("mean")
    s = pd.Series(an.to_numpy(float), index=_period_index(g))
    s = s[~s.index.duplicated()].sort_index()
    s = s.reindex(pd.period_range(s.index.min(), s.index.max(), freq="M"))
    pair = pd.concat([s, s.shift(1)], axis=1).dropna()
    if len(pair) < 12 or pair.iloc[:, 0].std() == 0 or pair.iloc[:, 1].std() == 0:
        return float("nan")
    return float(pair.iloc[:, 0].corr(pair.iloc[:, 1]))


def _finish(r: dict, r1: float, alpha: float, span: float) -> dict:
    infl = (1 + r1) / (1 - r1) if np.isfinite(r1) and r1 > 0 else 1.0
    z = r.get("z", np.nan)
    r["lag1"] = r1
    r["p_autocorr"] = float(2 * norm.sf(abs(z) / np.sqrt(infl))) if np.isfinite(z) else np.nan
    if not np.isfinite(r.get("p_autocorr", np.nan)):
        r["trend_autocorr"] = r.get("trend", "không đủ dữ liệu")
    else:
        r["trend_autocorr"] = "không có xu hướng" if r["p_autocorr"] >= alpha else ("tăng" if z > 0 else "giảm")
    r["change_total"] = r["sen_slope"] * span if np.isfinite(r.get("sen_slope", np.nan)) else np.nan
    return r


def trend_monthly(g: pd.DataFrame, alpha: float, min_years: int, min_months: int = 6) -> dict:
    """g: cột year, month, value. Mann-Kendall theo mùa (tháng) + Sen."""
    if len(g) == 0:
        return _finish(uu.seasonal_mk_sen(np.array([]), np.array([]), np.array([])), np.nan, alpha, 0.0)
    r = uu.seasonal_mk_sen(g["month"].to_numpy(), g["year"].to_numpy(float), g["value"].to_numpy(float), alpha, min_per_season=min_years,
                           min_seasons=min_months)
    span = float(g["year"].max() - g["year"].min() + 1)
    return _finish(r, lag1_monthly(g), alpha, span)


def monthly_series(df: pd.DataFrame, value_col: str, date_col: str = "date_t", min_dates: int = 1) -> pd.DataFrame:
    d = pd.to_datetime(df[date_col])
    g = pd.DataFrame({"year": d.dt.year, "month": d.dt.month, "value": df[value_col].to_numpy(float)}).dropna()
    g = g.groupby(["year", "month"]).agg(value=("value", "mean"), n_dates=("value", "size")).reset_index()
    return g[g["n_dates"] >= min_dates].reset_index(drop=True)


def annual_anomaly(g: pd.DataFrame, scope: str, min_months: int) -> pd.DataFrame:
    """Chuỗi năm của dị thường (value − trung bình tháng-khí hậu): scope all = năm dương lịch; dry = tháng 12-4 theo 'năm mùa'; rainy = 5-11."""
    a = g.copy()
    a["anom"] = a["value"] - a.groupby("month")["value"].transform("mean")
    a["season_year"] = a["year"] + (a["month"] == 12).astype(int)
    if scope == "dry":
        a = a[a["month"].isin([12, 1, 2, 3, 4])]
        key = "season_year"
    elif scope == "rainy":
        a = a[a["month"].isin(range(5, 12))]
        key = "year"
    else:
        key = "year"
    o = a.groupby(key).agg(anom=("anom", "mean"), n_months=("anom", "size"), mean_value=("value", "mean")).reset_index().rename(columns={key: "year"})
    return o[o["n_months"] >= min_months].reset_index(drop=True)


def trend_annual(an: pd.DataFrame, alpha: float) -> dict:
    if len(an) < 5:
        return _finish(uu.mk_sen(np.array([]), np.array([]), alpha), np.nan, alpha, 0.0)
    r = uu.mk_sen(an["year"].to_numpy(float), an["anom"].to_numpy(float), alpha, min_n=5)
    return _finish(r, uu.lag1_autocorr(an["anom"].to_numpy(float)), alpha, float(an["year"].max() - an["year"].min()))


def region_trends(by_date: pd.DataFrame, args):
    """-> (bảng kết quả, chuỗi tháng toàn vùng, chuỗi năm)"""
    metrics = [args.suhii_col, "lst_urban_mean", "lst_rural_mean"]
    rows, annual_rows, series = [], [], []
    for met in metrics:
        g = monthly_series(by_date, met, min_dates=args.min_dates_month)
        if met == args.suhii_col:
            series.append(g.assign(metric=met))
        last_year = int(g["year"].max()) if len(g) else 0
        for variant, gg in (("all_data", g), ("excl_last_year", g[g["year"] < last_year])):
            r = trend_monthly(gg, args.alpha, args.min_years)
            rows.append({"metric": met, "method": "seasonal_mk_monthly", "scope": "all", "variant": variant, "n_obs": r["n"], "n_seasons_used": r.get("n_seasons"), **r})
            for scope, mm in (("all", args.min_months_year), ("dry", args.min_months_dry), ("rainy", args.min_months_rainy)):
                an = annual_anomaly(gg, scope, mm)
                r = trend_annual(an, args.alpha)
                rows.append({"metric": met, "method": "annual_anomaly_mk", "scope": scope, "variant": variant, "n_obs": len(an), "n_seasons_used": None, **r})
                if variant == "all_data":
                    annual_rows.append(an.assign(metric=met, scope=scope))
    res = pd.DataFrame(rows)
    ren = {"n": "n_total"}
    res = res.rename(columns=ren)
    cols = ["metric", "method", "scope", "variant", "n_obs", "n_seasons_used", "sen_slope", "ci_lo", "ci_hi", "change_total", "z", "p", "tau", "lag1", "p_autocorr",
            "trend", "trend_autocorr"]
    res = res[cols].rename(columns={"sen_slope": "sen_slope_c_per_year", "ci_lo": "ci95_lo", "ci_hi": "ci95_hi", "change_total": "change_over_period_c"})
    series = pd.concat(series, ignore_index=True)
    return res, series, pd.concat(annual_rows, ignore_index=True)


def district_tables(obs: pd.DataFrame, by_date: pd.DataFrame, args):
    ref = by_date.set_index("date_t")["lst_rural_mean"]
    o = obs[obs["date_t"].isin(ref.index)].copy()
    o["ref"] = o["date_t"].map(ref)
    keys = ["date_t", "district_idx"]
    info = o.groupby("district_idx").agg(ADM1_NAME=("ADM1_NAME", "first"), ADM2_NAME=("ADM2_NAME", "first"), area_km2=("district_area_km2", "first"))
    out_rows, series_all = [], []
    for metric, sub, min_n in (("dT_all", o, args.min_n_district), ("dT_urban", o[o["surface_type"] == "Xây dựng"], args.min_n_district_urban)):
        g = sub.groupby(keys).agg(n=("LST", "size"), lst=("LST", "mean"), ref=("ref", "first")).reset_index()
        g = g[g["n"] >= min_n]
        g["dT"] = g["lst"] - g["ref"]
        g["season"] = uu.p03().classify_season(g["date_t"])
        results = []
        for did, h in g.groupby("district_idx"):
            ms = monthly_series(h, "dT", min_dates=1)
            if len(ms) == 0:
                continue
            series_all.append(ms.assign(metric=metric, district_idx=did))
            r = trend_monthly(ms, args.alpha, args.min_years_district, min_months=6)
            results.append({"metric": metric, "district_idx": did, "n_dates": int(len(h)), "n_months": int(len(ms)), "mean_dT": float(h["dT"].mean()),
                            "mean_dT_dry": float(h.loc[h["season"] == "Mùa khô", "dT"].mean()), "mean_dT_rainy": float(h.loc[h["season"] == "Mùa mưa", "dT"].mean()),
                            "first_date": str(h["date_t"].min()), "last_date": str(h["date_t"].max()), **{k: r[k] for k in ("sen_slope", "ci_lo", "ci_hi", "z", "p", "tau", "lag1", "p_autocorr", "trend", "trend_autocorr", "change_total")}})
        if not results:
            continue
        d = pd.DataFrame(results)
        ok = d["p_autocorr"].notna()
        d["p_fdr"] = np.nan
        d.loc[ok, "p_fdr"] = uu.fdr_bh(d.loc[ok, "p_autocorr"].to_numpy())
        d["trend_fdr"] = np.where(d["p_fdr"].isna(), "không đủ dữ liệu",
                                  np.where(d["p_fdr"] >= args.alpha, "không có xu hướng", np.where(d["z"] > 0, "tăng", "giảm")))
        d["rank_trend"] = d["sen_slope"].rank(ascending=False, method="min")
        d["rank_level"] = d["mean_dT"].rank(ascending=False, method="min")
        d["n_districts_ranked"] = int(d["sen_slope"].notna().sum())
        out_rows.append(d)
    if not out_rows:
        raise SystemExit("❌ Không quận nào đủ dữ liệu — giảm --min_n_district hoặc kiểm tra dữ liệu.")
    dist = pd.concat(out_rows, ignore_index=True).merge(info.reset_index(), on="district_idx", how="left")
    dist = dist.rename(columns={"sen_slope": "sen_slope_c_per_year", "ci_lo": "ci95_lo", "ci_hi": "ci95_hi", "change_total": "change_over_period_c"})
    for c in ("rank_trend", "rank_level"):
        dist[c] = dist[c].astype("Int64")
    first = ["metric", "ADM1_NAME", "ADM2_NAME", "district_idx", "area_km2", "n_dates", "n_months", "first_date", "last_date", "mean_dT", "mean_dT_dry", "mean_dT_rainy",
            "sen_slope_c_per_year", "ci95_lo", "ci95_hi", "change_over_period_c", "z", "p", "tau", "lag1", "p_autocorr", "p_fdr", "trend", "trend_autocorr", "trend_fdr",
            "rank_trend", "rank_level", "n_districts_ranked"]
    dist = dist[first].sort_values(["metric", "rank_trend"]).reset_index(drop=True)
    series = pd.concat(series_all, ignore_index=True).merge(info.reset_index(), on="district_idx", how="left")
    series = series.rename(columns={"value": "dT"})[["metric", "district_idx", "ADM2_NAME", "year", "month", "dT", "n_dates"]]
    return dist, series


# ---------------------------------------------------------------------
# ẢNH
# ---------------------------------------------------------------------

def figures(series, annual, summ, dist, outdir, eu, args):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    os.makedirs(outdir, exist_ok=True)
    met = args.suhii_col
    g = series[series["metric"] == met].copy()
    row = summ[(summ["metric"] == met) & (summ["method"] == "seasonal_mk_monthly") & (summ["variant"] == "all_data")]
    row = row.iloc[0] if len(row) else None
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(12.5, 4.6), facecolor=eu.SURFACE, gridspec_kw={"width_ratios": [1.7, 1]})
    if len(g):
        x = g["year"] + (g["month"] - 0.5) / 12.0
        dry = g["month"].isin([12, 1, 2, 3, 4]).to_numpy()
        a1.scatter(x[dry], g["value"][dry], s=26, color=eu.PALETTE[1], label="Mùa khô (12-4)", zorder=3)
        a1.scatter(x[~dry], g["value"][~dry], s=26, color=eu.PALETTE[0], label="Mùa mưa (5-11)", zorder=3)
        a1.plot(x, g["value"], color=eu.AXIS, linewidth=0.8, zorder=2)
        if row is not None and np.isfinite(row["sen_slope_c_per_year"]):
            slope = row["sen_slope_c_per_year"]
            # đường Sen trên dị thường theo mùa: đặt qua trung vị của (y − slope·t)
            tt = x.to_numpy(float)
            yy = g["value"].to_numpy(float)
            adj = yy - g.groupby("month")["value"].transform("mean").to_numpy(float)  # bỏ mùa
            b = float(np.median(adj - slope * tt)) + float(np.mean(yy))
            xs = np.array([tt.min(), tt.max()])
            a1.plot(xs, b + slope * xs, color=eu.INK, linewidth=2, label=f"Theil-Sen {slope:+.3f} °C/năm", zorder=4)
        a1.set_ylabel("SUHII (°C), trung bình tháng", color=eu.INK2)
        eu.style_axes(a1)
        a1.legend(frameon=False, fontsize=9, loc="best")
        ttl = f"{met}: chuỗi tháng"
        if row is not None and np.isfinite(row["p"]):
            ttl += f" | Mann-Kendall theo mùa: p={row['p']:.3f}, p_autocorr={row['p_autocorr']:.3f}, lag-1={row['lag1']:.2f}"
        a1.set_title(ttl, loc="left", fontsize=10, color=eu.INK)
    an = annual[(annual["metric"] == met)]
    for sc, col, lab in (("dry", eu.PALETTE[1], "Mùa khô"), ("rainy", eu.PALETTE[0], "Mùa mưa"), ("all", eu.INK2, "Cả năm")):
        d = an[an["scope"] == sc]
        if len(d):
            a2.plot(d["year"], d["anom"], marker="o", color=col, label=lab, linewidth=1.6 if sc != "all" else 1.0, linestyle="-" if sc != "all" else "--")
    a2.axhline(0, color=eu.AXIS, linewidth=0.8)
    a2.set_ylabel("Dị thường SUHII (°C)", color=eu.INK2)
    a2.set_title("Dị thường theo năm / mùa (so với khí hậu tháng)", loc="left", fontsize=10, color=eu.INK)
    eu.style_axes(a2)
    a2.legend(frameon=False, fontsize=9)
    fig.text(0.01, 0.005, "Chuỗi ngắn, quan sát thưa vì mây: mô tả xu hướng trong giai đoạn quan sát, không ngoại suy. Năm cuối chưa đủ năm; xem biến thể excl_last_year.",
             fontsize=8, color=eu.MUTED)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(os.path.join(outdir, "suhii_trend_series.png"), dpi=160, facecolor=eu.SURFACE)
    plt.close(fig)

    d = dist[(dist["metric"] == "dT_all") & dist["sen_slope_c_per_year"].notna()].sort_values("sen_slope_c_per_year", ascending=False)
    if len(d):
        if len(d) > 30:
            d = pd.concat([d.head(15), d.tail(15)])
        fig, ax = plt.subplots(figsize=(8, 0.3 * len(d) + 1.8), facecolor=eu.SURFACE)
        y = np.arange(len(d))[::-1]
        col = [eu.PALETTE[1] if (t == "tăng") else (eu.PALETTE[0] if t == "giảm" else eu.AXIS) for t in d["trend_fdr"]]
        ax.barh(y, d["sen_slope_c_per_year"], color=col, height=0.62)
        ax.errorbar(d["sen_slope_c_per_year"], y, xerr=[d["sen_slope_c_per_year"] - d["ci95_lo"], d["ci95_hi"] - d["sen_slope_c_per_year"]], fmt="none", ecolor=eu.INK2, elinewidth=0.9, capsize=2)
        ax.axvline(0, color=eu.INK2, linewidth=0.8)
        ax.set_yticks(y)
        ax.set_yticklabels(d["ADM2_NAME"], color=eu.INK2)
        ax.set_xlabel("Độ dốc Theil-Sen của chênh nhiệt quận − nền tham chiếu (°C/năm), CI 95%", color=eu.INK2)
        eu.style_axes(ax)
        ax.grid(axis="x", color=eu.GRID, linewidth=0.6)
        ax.grid(axis="y", visible=False)
        from matplotlib.patches import Patch

        ax.legend(handles=[Patch(color=eu.PALETTE[1], label="Tăng, có ý nghĩa (FDR)"), Patch(color=eu.PALETTE[0], label="Giảm, có ý nghĩa (FDR)"), Patch(color=eu.AXIS, label="Chưa có ý nghĩa")],
                  frameon=False, fontsize=8.5, loc="lower right")
        ax.set_title("Xu hướng nóng lên so với nền theo đơn vị (hạng 1 = trên cùng)", loc="left", fontsize=11, color=eu.INK)
        fig.tight_layout()
        fig.savefig(os.path.join(outdir, "suhii_trend_district.png"), dpi=160, facecolor=eu.SURFACE)
        plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data_dir", default="../data")
    ap.add_argument("--source", choices=["auto", "cache", "raw"], default="auto")
    ap.add_argument("--suhii_col", choices=["suhii", "suhii_incl_water"], default="suhii", help="suhii = nền chỉ thực vật (mặc định của 07)")
    ap.add_argument("--min_n", type=int, default=10, help="Số điểm tối thiểu mỗi nhóm đô thị/thực vật trong ngày (như 07)")
    ap.add_argument("--min_dates_month", type=int, default=1, help="Số ngày tối thiểu trong tháng để tháng đó vào chuỗi")
    ap.add_argument("--min_years", type=int, default=4, help="Số năm tối thiểu của MỘT tháng (toàn vùng) để tháng đó vào Mann-Kendall theo mùa")
    ap.add_argument("--min_years_district", type=int, default=3, help="Như trên nhưng cho chuỗi từng quận (thưa hơn)")
    ap.add_argument("--min_months_year", type=int, default=8, help="Số tháng có dữ liệu tối thiểu cho một 'năm' (cả năm)")
    ap.add_argument("--min_months_dry", type=int, default=3, help="... cho một mùa khô (5 tháng 12-4)")
    ap.add_argument("--min_months_rainy", type=int, default=4, help="... cho một mùa mưa (7 tháng 5-11)")
    ap.add_argument("--min_n_district", type=int, default=8, help="Số điểm tối thiểu của quận trong ngày (dT_all)")
    ap.add_argument("--min_n_district_urban", type=int, default=5, help="Số điểm 'Xây dựng' tối thiểu của quận trong ngày (dT_urban)")
    ap.add_argument("--alpha", type=float, default=0.05)
    ap.add_argument("--no_figures", action="store_true")
    args = ap.parse_args()

    eu = uu.import_eval_utils()
    obs = uu.load_obs(args.data_dir, args.source)
    by_date = uu.m07().compute_suhii_by_date(obs, "LST", "date_t", args.min_n)
    if by_date.empty:
        raise SystemExit("❌ Không ngày nào đủ điểm đô thị + thực vật để tính SUHII — giảm --min_n.")
    print(f"SUHII theo ngày: {len(by_date)} ngày ({by_date['date_t'].min()} → {by_date['date_t'].max()}), trung bình {by_date['suhii'].mean():.2f} °C")

    summ, series, annual = region_trends(by_date, args)
    dist, dseries = district_tables(obs, by_date, args)

    out = lambda f: os.path.join(args.data_dir, f)  # noqa: E731
    series.drop(columns="metric").rename(columns={"value": args.suhii_col}).to_csv(out("suhii_trend_series.csv"), index=False)
    annual.rename(columns={"anom": "anomaly_c", "mean_value": "mean_c"}).to_csv(out("suhii_trend_annual.csv"), index=False)
    summ.to_csv(out("suhii_trend_summary.csv"), index=False)
    dist.to_csv(out("suhii_trend_district.csv"), index=False)
    dseries.to_csv(out("suhii_trend_district_series.csv"), index=False)

    print("\nToàn vùng (độ dốc Sen °C/năm | p | p_autocorr | lag-1 | kết luận theo p_autocorr):")
    show = summ[summ["metric"] == args.suhii_col]
    for r in show.itertuples():
        print(f"   {r.method:<20} {r.scope:<5} {r.variant:<15} n={r.n_obs:<3} "
              f"{r.sen_slope_c_per_year:+.3f} [{r.ci95_lo:+.3f}, {r.ci95_hi:+.3f}] p={r.p:.3f} p_ac={r.p_autocorr:.3f} r1={r.lag1:.2f} → {r.trend_autocorr}")
    for met in ("lst_urban_mean", "lst_rural_mean"):
        r = summ[(summ["metric"] == met) & (summ["method"] == "seasonal_mk_monthly") & (summ["variant"] == "all_data")]
        if len(r):
            r = r.iloc[0]
            print(f"   [{met}] {r['sen_slope_c_per_year']:+.3f} °C/năm, p_autocorr={r['p_autocorr']:.3f} → {r['trend_autocorr']}")
    d = dist[dist["metric"] == "dT_all"].dropna(subset=["sen_slope_c_per_year"])
    if len(d):
        print(f"\nTheo đơn vị (dT_all, {len(d)} đơn vị): {int((d['trend_fdr'] == 'tăng').sum())} tăng / {int((d['trend_fdr'] == 'giảm').sum())} giảm có ý nghĩa sau FDR.")
        print("   Nóng lên nhanh nhất so với nền: " + "; ".join(f"{r.ADM2_NAME} ({r.sen_slope_c_per_year:+.2f})" for r in d.head(3).itertuples()))
        print("   Ngược lại nhiều nhất:           " + "; ".join(f"{r.ADM2_NAME} ({r.sen_slope_c_per_year:+.2f})" for r in d.tail(3).iloc[::-1].itertuples()))
    if not args.no_figures:
        figures(series, annual, summ, dist, out("figures"), eu, args)
        print(f"   Ảnh: {out('figures')}/suhii_trend_*.png")
    print("\n✅ Xong 18. Đẩy vào CSDL: python 21_export_to_postgis_urban.py --tables suhii")


if __name__ == "__main__":
    main()
