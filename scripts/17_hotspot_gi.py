"""
BƯỚC 17 — ĐIỂM NÓNG / ĐIỂM LẠNH BỀ MẶT THEO GETIS-ORD Gi* (nhóm 2: phân tích đô thị)
=======================================================================================
Gi* (Ord & Getis 1995) so tổng LST trong cửa sổ láng giềng (kể cả chính ô đó) với giá trị kỳ vọng nếu LST phân bố ngẫu nhiên
trong vùng: z > 0 lớn = cụm ô NÓNG HƠN mức chung của vùng một cách có ý nghĩa thống kê; z < 0 lớn = cụm lạnh. Đây là phân tích UHI
kinh điển (tương tự công cụ 'Hot Spot Analysis' của ArcGIS) và cho ra lớp bản đồ trực tiếp dùng được trên WebGIS.

Cách làm (chọn cách đo trước khi chạy — xem README_NHOM2.md mục 2):
  * Công thức giải tích (z-score) với trọng số NHỊ PHÂN CÓ TỰ THÂN; đã đối chiếu khớp esda.G_Local(star=True) tới ~1e-14
    (in ra khi chạy; tắt bằng --no_verify).
  * Trọng số: mặc định k láng giềng gần nhất (--weights knn --k 12) vì khung điểm của 04 lấy SỐ ĐIỂM BẰNG NHAU mỗi quận nên mật độ
    rất không đều (quận nhỏ dày, quận lớn thưa) — cửa sổ cố định theo khoảng cách sẽ cho quận nhỏ cả trăm láng giềng, quận lớn
    gần 0. Với lưới dự báo đều 1 km của 10 mặc định dùng bán kính (--grid_weights radius, bán kính = 2.5 × khoảng cách lưới).
  * Nhiều phép thử đồng thời → p được hiệu chỉnh FDR Benjamini-Hochberg (đúng cách ArcGIS): lớp 'Nóng 90/95/99%' nghĩa là
    p_FDR < 0.10 / 0.05 / 0.01. Cột cls_raw là lớp theo p THÔ (chỉ để đối chiếu — bản đồ dùng cls).

Bốn kiểu kết quả (đầu ra trong --data_dir):
  1. hotspot_gi_mean.csv     — theo ĐIỂM × phạm vi (scope = all | dry (mùa khô 12-4) | rainy (mùa mưa 5-11)):
                               Gi* trên LST trung bình theo điểm (mặc định là DỊ THƯỜNG so với trung bình diện tích của vùng cùng ngày,
                               --value anom; hoặc --value lst) + tần suất ô là điểm nóng/lạnh trên các ngày quan sát (freq_hot,
                               freq_cold, persist_label: nóng thường trực hay chỉ vài ngày).
  2. hotspot_by_district.csv — theo quận × scope: tỉ lệ điểm nóng/lạnh, z trung bình, tần suất nóng TB, xếp hạng.
  3. hotspot_dates_summary.csv + hotspot_gi_dates_points.csv — tóm tắt từng ngày; dữ liệu điểm của --export_last ngày gần nhất.
  4. hotspot_forecast_grid.csv — Gi* trên LST DỰ BÁO (LST_pred_v2 của 10b, hoặc LST_pred của 10) theo từng (ngày t, delta_t):
                               là điểm nóng CỦA DỰ BÁO, không phải điểm nóng quan sát; kèm cờ delta_t_out_of_range nếu có.
  Ảnh: figures/hotspot_gi_map.png, hotspot_frequency_map.png, hotspot_by_district.png.  Siêu dữ liệu: hotspot_meta.json.

LƯU Ý khi viết báo cáo:
  * 'Nóng' ở đây là TƯƠNG ĐỐI so với mặt bằng chung của vùng nghiên cứu (cụm ô nóng hơn trung bình), không phải ngưỡng nhiệt tuyệt đối
    và không phải 'rủi ro nhiệt' với sức khoẻ (đề cương yêu cầu tách LST / UHI / rủi ro nhiệt).
  * LST vệ tinh là nhiệt độ BỀ MẶT lúc Landsat bay qua (~10h30 sáng), không phải nhiệt độ không khí.
  * Dựa trên điểm lấy mẫu của 04 (không phải toàn raster); ngày chỉ được dùng khi phủ >= --min_cover_frac số điểm
    (ngày nhiều mây chỉ còn vài điểm làm lệch trung bình vùng và bản đồ).
  * Z-score giả định ngẫu nhiên; LST tự tương quan không gian mạnh nên z lớn dễ đạt — vì vậy bản đồ dùng p đã hiệu chỉnh FDR
    (hợp lệ dưới phụ thuộc dương). Dùng z để SẮP HẠNG cụm, đừng đọc con số p như xác suất 'chắc chắn'.

Cách chạy (không cần GEE; cần 03_prepare_features.py và 07_compute_suhii.py cùng thư mục):
    python 17_hotspot_gi.py
    python 17_hotspot_gi.py --weights radius --radius_km 4 --value lst --start 2023-01-01
    python 17_hotspot_gi.py --no_per_date          # bỏ phần tần suất theo ngày (nhanh hơn)
"""

import argparse
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import urban_utils as uu  # noqa: E402

SCOPES = [("all", "Cả năm"), ("dry", "Mùa khô"), ("rainy", "Mùa mưa")]
SCOPE_SEASON = {"all": None, "dry": "Mùa khô", "rainy": "Mùa mưa"}


def _fdr_cls(x, W):
    z, p = uu.gi_star(x, W)
    p_adj = uu.fdr_bh(p)
    return z, p, p_adj, uu.class_from_p(z, p_adj), uu.class_from_p(z, p)


def composite_by_scope(obs: pd.DataFrame, args) -> pd.DataFrame:
    """Gi* trên giá trị trung bình theo điểm cho từng scope."""
    rows = []
    for scope, season in SCOPE_SEASON.items():
        d = obs if season is None else obs[obs["season"] == season]
        if d["date_t"].nunique() < 3:
            print(f"   ⚠️  scope '{scope}': < 3 ngày — bỏ qua.")
            continue
        g = d.groupby("point_id").agg(lon=("lon", "first"), lat=("lat", "first"), ADM1_NAME=("ADM1_NAME", "first"),
                                      ADM2_NAME=("ADM2_NAME", "first"), district_idx=("district_idx", "first"),
                                      value=("val", "mean"), mean_lst=("LST", "mean"), n_obs=("LST", "size"),
                                      mean_ndvi=("NDVI", "mean"), mean_ndbi=("NDBI", "mean")).reset_index()
        g = g[g["n_obs"] >= args.min_obs].reset_index(drop=True)
        if len(g) < 50:
            print(f"   ⚠️  scope '{scope}': chỉ {len(g)} điểm có >= {args.min_obs} quan sát — bỏ qua.")
            continue
        xy = uu.xy_km(g["lon"], g["lat"])
        W = uu.make_weights(xy, args.weights, args.k, args.radius_km)
        z, p, p_adj, cls, cls_raw = _fdr_cls(g["value"].to_numpy(float), W)
        if not args.no_verify:
            dif = uu.verify_with_esda(g["value"].to_numpy(float), W)
            if dif is not None:
                print(f"   scope '{scope}': đối chiếu esda.G_Local(star=True) — sai khác lớn nhất của z = {dif:.1e}")
        g["scope"], g["z"], g["p"], g["p_fdr"], g["cls"], g["cls_raw"] = scope, z, p, p_adj, cls, cls_raw
        g["n_neighbors_mean"] = float(np.asarray(W.sum(axis=1)).mean() - 1)
        rows.append(g)
    if not rows:
        raise SystemExit("❌ Không scope nào đủ dữ liệu — kiểm tra --min_obs / khoảng ngày.")
    return pd.concat(rows, ignore_index=True)


def per_date_gi(obs: pd.DataFrame, n_points_total: int, args):
    """Gi* theo từng ngày -> (đếm theo điểm × scope, tóm tắt theo ngày, dữ liệu điểm của --export_last ngày cuối)."""
    dates = sorted(obs["date_t"].unique())
    counts = {s: {} for s, _ in SCOPES}  # scope -> point_id -> [n, n_hot, n_hot99, n_cold]
    summ = []
    kept = []
    for t in dates:
        d = obs[obs["date_t"] == t]
        cov = len(d) / n_points_total
        if cov < args.min_cover_frac or len(d) < args.min_points:
            summ.append({"date_t": t, "season": d["season"].iloc[0], "n_points": len(d), "coverage": cov, "used": False})
            continue
        xy = uu.xy_km(d["lon"], d["lat"])
        W = uu.make_weights(xy, args.weights, args.k, args.radius_km)
        z, p, p_adj, cls, _ = _fdr_cls(d["LST"].to_numpy(float), W)
        season = d["season"].iloc[0]
        summ.append({"date_t": t, "season": season, "n_points": len(d), "coverage": cov, "used": True,
                     "mean_lst": float(d["LST"].mean()), "share_hot": float((cls > 0).mean()), "share_hot99": float((cls == 3).mean()),
                     "share_cold": float((cls < 0).mean()), "max_z": float(np.nanmax(z)), "min_z": float(np.nanmin(z))})
        pid = d["point_id"].to_numpy()
        for scope, season_req in SCOPE_SEASON.items():
            if season_req is not None and season != season_req:
                continue
            c = counts[scope]
            for i, k in enumerate(pid):
                v = c.get(k)
                if v is None:
                    v = c[k] = [0, 0, 0, 0]
                v[0] += 1
                v[1] += int(cls[i] > 0)
                v[2] += int(cls[i] == 3)
                v[3] += int(cls[i] < 0)
        kept.append((t, d[["point_id", "lon", "lat", "ADM2_NAME", "LST"]].assign(date_t=t, z=z, p_fdr=p_adj, cls=cls)))
    pts = pd.concat([k[1] for k in kept[-args.export_last:]], ignore_index=True) if kept and args.export_last > 0 else pd.DataFrame()
    if len(pts):
        pts["label"] = uu.label_of(pts["cls"]).to_numpy()
    freq = []
    for scope, c in counts.items():
        for k, (n, nh, nh99, nc) in c.items():
            freq.append({"scope": scope, "point_id": k, "n_dates_gi": n, "n_hot_dates": nh, "n_hot99_dates": nh99, "n_cold_dates": nc,
                         "freq_hot": nh / n if n else np.nan, "freq_hot99": nh99 / n if n else np.nan, "freq_cold": nc / n if n else np.nan})
    return pd.DataFrame(freq), pd.DataFrame(summ), pts


def by_district(tab: pd.DataFrame) -> pd.DataFrame:
    out = []
    for scope, d in tab.groupby("scope"):
        g = d.groupby(["ADM1_NAME", "ADM2_NAME"]).agg(
            n_points=("point_id", "size"), share_hot=("cls", lambda s: float((s > 0).mean())), share_hot99=("cls", lambda s: float((s == 3).mean())),
            share_cold=("cls", lambda s: float((s < 0).mean())), mean_z=("z", "mean"), mean_value=("value", "mean"), mean_lst=("mean_lst", "mean"),
            mean_freq_hot=("freq_hot", "mean")).reset_index()
        g["scope"] = scope
        g["rank_share_hot"] = g["share_hot"].rank(ascending=False, method="min").astype(int)
        g["rank_mean_z"] = g["mean_z"].rank(ascending=False, method="min").astype(int)
        out.append(g)
    cols = ["scope", "ADM1_NAME", "ADM2_NAME", "n_points", "share_hot", "share_hot99", "share_cold", "mean_z", "mean_value", "mean_lst",
            "mean_freq_hot", "rank_share_hot", "rank_mean_z"]
    return pd.concat(out, ignore_index=True)[cols].sort_values(["scope", "rank_share_hot"]).reset_index(drop=True)


def forecast_hotspots(data_dir: str, args) -> pd.DataFrame:
    grids = uu.list_grids(data_dir, prefer_v2=True)
    if not grids:
        print("   (Không có forecast_grid_*.csv — bỏ qua Gi* trên lưới dự báo; chạy 10 và 10b trước nếu cần.)")
        return pd.DataFrame()
    parts = []
    for t, path in grids.items():
        g = uu.read_grid(path)
        col = "LST_pred_v2" if "LST_pred_v2" in g.columns and g["LST_pred_v2"].notna().any() else "LST_pred"
        if col not in g.columns:
            print(f"   ⚠️  {os.path.basename(path)} không có LST_pred — bỏ qua.")
            continue
        for dt, h in g[g["has_data"] & g[col].notna()].groupby("delta_t"):
            h = h.reset_index(drop=True)
            if len(h) < max(args.k + 2, 30):
                continue
            xy = uu.xy_km(h["lon"], h["lat"])
            if args.grid_weights == "radius":
                if args.grid_radius_km > 0:
                    rad = args.grid_radius_km
                else:
                    from scipy.spatial import cKDTree

                    nn = cKDTree(xy).query(xy, k=2)[0][:, 1]
                    rad = 2.5 * float(np.median(nn))
                W = uu.radius_weights(xy, rad)
            else:
                W = uu.knn_weights(xy, args.k)
            z, p, p_adj, cls, cls_raw = _fdr_cls(h[col].to_numpy(float), W)
            o = pd.DataFrame({"point_id": h["point_id"], "lon": h["lon"], "lat": h["lat"], "ADM2_NAME": h.get("ADM2_NAME"),
                              "date_t": h["date_t"] if "date_t" in h else t, "delta_t": dt,
                              "date_forecast": h["date_forecast"] if "date_forecast" in h else None,
                              "lst_forecast": h[col].to_numpy(float), "lst_source": col, "z": z, "p_fdr": p_adj, "cls": cls, "cls_raw": cls_raw})
            if "delta_t_out_of_range" in h.columns:
                o["delta_t_out_of_range"] = h["delta_t_out_of_range"].astype(str).str.lower().isin(["true", "1"]).to_numpy()
            parts.append(o)
            print(f"   lưới {t} delta_t={dt:g}: {len(o)} ô, nóng {int((cls > 0).sum())} | lạnh {int((cls < 0).sum())} (nguồn {col})")
    if not parts:
        return pd.DataFrame()
    out = pd.concat(parts, ignore_index=True)
    out["label"] = uu.label_of(out["cls"]).to_numpy()
    return out


# ---------------------------------------------------------------------
# ẢNH
# ---------------------------------------------------------------------

def make_figures(tab, dist, outdir, eu, args):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D

    os.makedirs(outdir, exist_ok=True)
    scopes = [(s, n) for s, n in SCOPES if (tab["scope"] == s).any()]
    fig, axes = plt.subplots(1, len(scopes), figsize=(5.4 * len(scopes), 5.6), squeeze=False, facecolor=eu.SURFACE)
    for ax, (s, name) in zip(axes[0], scopes):
        d = tab[tab["scope"] == s]
        order = d["cls"].abs().to_numpy().argsort(kind="stable")  # ô có ý nghĩa vẽ sau (nằm trên)
        d = d.iloc[order]
        uu.scatter_map(ax, d["lon"], d["lat"], None, color=[uu.HOT_COLORS[int(c)] for c in d["cls"]], s=14,
                       title=f"{name}  (n={len(d):,})")
        ax.set_facecolor(eu.SURFACE)
    hand = [Line2D([0], [0], marker="s", linestyle="", markersize=8, color=uu.HOT_COLORS[c], label=uu.HOT_LABELS[c]) for c in (3, 2, 1, 0, -1, -2, -3)]
    fig.legend(handles=hand, loc="lower center", bbox_to_anchor=(0.5, 0.035), ncol=7, frameon=False, fontsize=9, labelcolor=eu.INK2)
    val = "dị thường LST so với trung bình vùng cùng ngày" if args.value == "anom" else "LST trung bình"
    fig.suptitle(f"Điểm nóng / lạnh Getis-Ord Gi* trên {val} (p hiệu chỉnh FDR)", x=0.01, ha="left", fontsize=12, color=eu.INK)
    fig.text(0.01, 0.005, f"Nóng/lạnh là TƯƠNG ĐỐI so với mặt bằng chung của vùng, không phải ngưỡng tuyệt đối. Trọng số: "
             f"{'k=' + str(args.k) + ' láng giềng gần nhất' if args.weights == 'knn' else 'bán kính ' + str(args.radius_km) + ' km'} (có tự thân).",
             fontsize=8, color=eu.MUTED)
    fig.tight_layout(rect=(0, 0.10, 1, 0.95))
    fig.savefig(os.path.join(outdir, "hotspot_gi_map.png"), dpi=160, facecolor=eu.SURFACE)
    plt.close(fig)

    d = tab[(tab["scope"] == "all") & tab["freq_hot"].notna()]
    if len(d):
        fig, ax = plt.subplots(figsize=(7, 6), facecolor=eu.SURFACE)
        d = d.sort_values("freq_hot")
        sc = uu.scatter_map(ax, d["lon"], d["lat"], d["freq_hot"], cmap="YlOrRd", vmin=0, vmax=max(0.5, float(d["freq_hot"].quantile(0.98))), s=16,
                            title="Tần suất ô là điểm nóng (Gi*, FDR) trên các ngày quan sát")
        ax.set_facecolor(eu.SURFACE)
        cb = fig.colorbar(sc, ax=ax, shrink=0.7)
        cb.set_label("Tỉ lệ ngày là điểm nóng", color=eu.INK2)
        fig.tight_layout()
        fig.savefig(os.path.join(outdir, "hotspot_frequency_map.png"), dpi=160, facecolor=eu.SURFACE)
        plt.close(fig)

    dd = dist[dist["scope"] == "all"].sort_values("share_hot", ascending=False).head(20)
    if len(dd):
        fig, ax = plt.subplots(figsize=(7.5, 0.34 * len(dd) + 1.6), facecolor=eu.SURFACE)
        y = np.arange(len(dd))[::-1]
        ax.barh(y, dd["share_hot"] * 100, color=eu.PALETTE[1], height=0.65, label="Điểm nóng (>=90% sau FDR)")
        ax.barh(y, dd["share_hot99"] * 100, color=uu.HOT_COLORS[3], height=0.65, label="trong đó mức 99%")
        ax.set_yticks(y)
        ax.set_yticklabels(dd["ADM2_NAME"], color=eu.INK2)
        ax.set_xlabel("% số điểm lấy mẫu của đơn vị thuộc cụm nóng (cả năm)", color=eu.INK2)
        eu.style_axes(ax)
        ax.grid(axis="x", color=eu.GRID, linewidth=0.6)
        ax.grid(axis="y", visible=False)
        ax.legend(frameon=False, loc="lower right", fontsize=9)
        ax.set_title("Đơn vị có nhiều điểm nóng nhất (20 đầu)", loc="left", fontsize=11, color=eu.INK)
        fig.tight_layout()
        fig.savefig(os.path.join(outdir, "hotspot_by_district.png"), dpi=160, facecolor=eu.SURFACE)
        plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data_dir", default="../data")
    ap.add_argument("--source", choices=["auto", "cache", "raw"], default="auto", help="Nguồn quan sát (như 07)")
    ap.add_argument("--value", choices=["anom", "lst"], default="anom",
                    help="anom = LST trừ trung bình diện tích của vùng cùng ngày (bỏ hiệu ứng ngày nóng/lạnh chung); lst = LST thô")
    ap.add_argument("--weights", choices=["knn", "radius"], default="knn")
    ap.add_argument("--k", type=int, default=12, help="Số láng giềng (knn) — chưa kể chính ô")
    ap.add_argument("--radius_km", type=float, default=3.0, help="Bán kính (km) khi --weights radius")
    ap.add_argument("--grid_weights", choices=["radius", "knn"], default="radius", help="Trọng số cho lưới dự báo đều")
    ap.add_argument("--grid_radius_km", type=float, default=0.0, help="Bán kính cho lưới dự báo (km); 0 = 2.5 × khoảng cách lưới")
    ap.add_argument("--min_obs", type=int, default=8, help="Số ngày quan sát tối thiểu của một điểm để vào bản đồ trung bình")
    ap.add_argument("--min_cover_frac", type=float, default=0.4, help="Chỉ dùng ngày phủ >= tỉ lệ này số điểm của khung")
    ap.add_argument("--min_points", type=int, default=100, help="Số điểm tối thiểu trong một ngày để chạy Gi* theo ngày")
    ap.add_argument("--start", default=None)
    ap.add_argument("--end", default=None)
    ap.add_argument("--no_per_date", action="store_true", help="Bỏ Gi* theo từng ngày (không có tần suất nóng)")
    ap.add_argument("--export_last", type=int, default=3, help="Xuất dữ liệu điểm của N ngày gần nhất (0 = không xuất)")
    ap.add_argument("--no_verify", action="store_true", help="Bỏ bước đối chiếu với esda.G_Local")
    ap.add_argument("--no_forecast", action="store_true", help="Bỏ Gi* trên lưới dự báo")
    ap.add_argument("--no_figures", action="store_true")
    args = ap.parse_args()

    eu = uu.import_eval_utils()
    obs = uu.load_obs(args.data_dir, args.source)
    if args.start:
        obs = obs[obs["date_t"] >= args.start]
    if args.end:
        obs = obs[obs["date_t"] <= args.end]
    if obs.empty:
        raise SystemExit("❌ Không có quan sát nào trong khoảng ngày đã chọn.")
    n_total = int(obs["point_id"].nunique())
    print(f"{len(obs):,} quan sát | {n_total:,} điểm | {obs['date_t'].nunique()} ngày ({obs['date_t'].min()} → {obs['date_t'].max()})")

    # lọc ngày phủ thấp trước khi tính trung bình vùng/composite
    cov = obs.groupby("date_t")["point_id"].transform("size") / n_total
    obs = obs[cov >= args.min_cover_frac].copy()
    if obs.empty:
        raise SystemExit(f"❌ Không ngày nào phủ >= {args.min_cover_frac:.0%} số điểm — giảm --min_cover_frac.")
    print(f"Giữ {obs['date_t'].nunique()} ngày phủ >= {args.min_cover_frac:.0%} số điểm.")
    w = uu.area_weights(obs)
    obs["_w"] = w
    obs["_wl"] = w * obs["LST"].to_numpy(float)
    gm = obs.groupby("date_t").agg(sw=("_w", "sum"), swl=("_wl", "sum"))
    obs["date_mean"] = obs["date_t"].map(gm["swl"] / gm["sw"])
    obs["val"] = obs["LST"] - obs["date_mean"] if args.value == "anom" else obs["LST"]

    print(f"\n[1] Gi* trên giá trị trung bình theo điểm ({args.value}, trọng số {args.weights}):")
    tab = composite_by_scope(obs, args)

    if not args.no_per_date:
        print("\n[2] Gi* theo từng ngày (tần suất là điểm nóng):")
        freq, dsum, dpts = per_date_gi(obs, n_total, args)
        print(f"   {int(dsum['used'].sum())}/{len(dsum)} ngày đủ phủ để chạy Gi*.")
        tab = tab.merge(freq, on=["scope", "point_id"], how="left")
        tab["persist_label"] = uu.persistence_label(tab["freq_hot"].to_numpy(float))
    else:
        dsum, dpts = pd.DataFrame(), pd.DataFrame()
        for c in ("n_dates_gi", "n_hot_dates", "n_hot99_dates", "n_cold_dates", "freq_hot", "freq_hot99", "freq_cold"):
            tab[c] = np.nan
        tab["persist_label"] = "Không đủ dữ liệu"
    tab["label"] = uu.label_of(tab["cls"]).to_numpy()
    tab["value_kind"] = args.value
    cols = ["scope", "point_id", "lon", "lat", "ADM1_NAME", "ADM2_NAME", "value_kind", "value", "mean_lst", "mean_ndvi", "mean_ndbi", "n_obs", "z", "p", "p_fdr",
            "cls", "label", "cls_raw", "n_dates_gi", "n_hot_dates", "n_hot99_dates", "n_cold_dates", "freq_hot", "freq_hot99", "freq_cold", "persist_label",
            "district_idx", "n_neighbors_mean"]
    tab = tab[cols]

    dist = by_district(tab)
    out = lambda f: os.path.join(args.data_dir, f)  # noqa: E731
    tab.to_csv(out("hotspot_gi_mean.csv"), index=False)
    dist.to_csv(out("hotspot_by_district.csv"), index=False)
    if len(dsum):
        dsum.to_csv(out("hotspot_dates_summary.csv"), index=False)
    if len(dpts):
        dpts.to_csv(out("hotspot_gi_dates_points.csv"), index=False)

    print("\n[3] Gi* trên lưới dự báo:")
    fg = pd.DataFrame() if args.no_forecast else forecast_hotspots(args.data_dir, args)
    if len(fg):
        fg.to_csv(out("hotspot_forecast_grid.csv"), index=False)

    meta = {"created": eu.now_iso(), "value": args.value, "weights": args.weights, "k": args.k, "radius_km": args.radius_km, "min_obs": args.min_obs,
            "min_cover_frac": args.min_cover_frac, "n_points": n_total, "n_dates_used": int(obs["date_t"].nunique()),
            "date_range": [str(obs["date_t"].min()), str(obs["date_t"].max())], "fdr": "Benjamini-Hochberg",
            "class_levels": "p_FDR < 0.10 / 0.05 / 0.01 -> 90 / 95 / 99%",
            "note": "Nóng/lạnh là tương đối so với mặt bằng chung của vùng; LST bề mặt ~10h30, không phải nhiệt độ không khí; không phải rủi ro nhiệt."}
    eu.save_json(out("hotspot_meta.json"), meta)

    print("\nTóm tắt (scope 'all'):")
    a = tab[tab["scope"] == "all"]
    print(f"   Điểm nóng (FDR<0.10): {(a['cls'] > 0).mean():.1%} | mức 99%: {(a['cls'] == 3).mean():.1%} | lạnh: {(a['cls'] < 0).mean():.1%} "
          f"| cls_raw nóng (không hiệu chỉnh): {(a['cls_raw'] > 0).mean():.1%}")
    top = dist[dist["scope"] == "all"].head(5)
    print("   5 đơn vị nhiều điểm nóng nhất: " + "; ".join(f"{r.ADM2_NAME} ({r.share_hot:.0%})" for r in top.itertuples()))
    if not args.no_figures:
        make_figures(tab, dist, out("figures"), eu, args)
        print(f"   Ảnh: {out('figures')}/hotspot_*.png")
    print("\n✅ Xong 17. Đẩy vào CSDL: python 21_export_to_postgis_urban.py --tables hotspot")


if __name__ == "__main__":
    main()
