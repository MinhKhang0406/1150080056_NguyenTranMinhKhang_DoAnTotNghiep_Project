"""
BƯỚC 19 — SIMULATOR KỊCH BẢN PHỦ XANH (nhóm 2: phân tích đô thị)
=================================================================
Tăng NDVI / giảm NDBI ở các ô trong phạm vi đã chọn, rồi cho mô hình v2 DỰ BÁO LẠI và xem LST dự báo thay đổi thế nào.

╔══════════════════════════════════════════════════════════════════════════════════════════════════════════════╗
║  ĐÂY LÀ KỊCH BẢN DỰA TRÊN MÔ HÌNH THỐNG KÊ (học TƯƠNG QUAN từ dữ liệu quan sát), KHÔNG phải ước lượng nhân quả    ║
║  và KHÔNG phải dự báo tác động của một chính sách phủ xanh cụ thể. Mọi file đầu ra đều mang dòng này.            ║
╚══════════════════════════════════════════════════════════════════════════════════════════════════════════════╝

Mô hình dự báo LST ở ngày kế tiếp từ trạng thái tại t. Hỏi 'nếu trạng thái tại t xanh hơn thì mô hình dự báo gì' có hai cách đặt giả định
(chạy CẢ HAI, báo cáo cạnh nhau; khoảng giữa A và B KHÔNG phải khoảng tin cậy):
  A — chỉ đổi NDVI/NDBI/NDWI, GIỮ NGUYÊN LST_t. LST_t là biến chi phối của mô hình (persistence) nên A chỉ đo phần ảnh hưởng mô hình gán
      RIÊNG cho các chỉ số này ngoài LST_t: thường nhỏ, vì mặt đất xanh hơn nhưng nhiệt tại t vẫn như cũ.
  B — đổi thêm LST_t theo quan hệ CẮT NGANG LST ~ NDVI+NDBI+NDWI trong cùng quận-cùng ngày (hồi quy sau khi trừ trung bình quận-ngày,
      ước lượng trên quan sát thật). Đây là một TƯƠNG QUAN (gồm cả khác biệt mật độ xây dựng, độ cao, ẩm, gần sông... đi kèm NDVI), không
      phải hiệu ứng nhân quả của việc trồng cây; với mô hình dự đoán phần chênh/dị thường, dịch LST_t sẽ truyền gần nguyên vẹn sang dự báo.

Các bước bảo vệ (mọi kết quả đều kèm cờ):
  * ΔNDBI và ΔNDWI mặc định đi theo ΔNDVI qua hệ số hồi quy quận-ngày (giữ điểm mới nằm trên 'đường' dữ liệu thật; --hold_ndwi để giữ NDWI,
    --dndbi để tự đặt). Kịch bản có sẵn chỉ cần ΔNDVI: nhe +0.05 | vua +0.10 | manh +0.20.
  * Cờ ngoại suy: điểm sau thay đổi mà LST_t/NDVI/NDBI/NDWI nằm ngoài [phân vị 0.5%, 99.5%] của TRAIN → extrapolated=True và KHÔNG tính vào
    số tổng hợp chính (vẫn có trong file điểm); mô hình cây không ngoại suy được.
  * Kiểm tra dấu/đơn điệu: đường liều-đáp ứng (nhân ΔNDVI 0 → 3 lần) phải giảm dần; tỉ lệ ô mô hình cho 'nóng lên' khi xanh hơn được báo cáo.
    Nếu kịch bản làm trung bình dự báo TĂNG (sai dấu) thì dấu hiệu mô hình không đáng tin cho câu hỏi này — đừng dùng con số.
  * Cạnh sai số: RMSE Validation của mô hình (≈1–2 °C) thường lớn hơn nhiều so với thay đổi do kịch bản; hiệu hai dự báo cùng mô hình triệt tiêu một
    phần sai số hệ thống nhưng KHÔNG cho biết mô hình có độ nhạy đúng với NDVI hay không (chưa được kiểm chứng bằng thí nghiệm).

Cách chọn nền: lưới dự báo mới nhất forecast_grid_v2_<t>.csv của 10b (hoặc --date); không có lưới thì lấy một ngày của test_temporal.csv.

Đầu ra (--data_dir): green_scenario_points.csv (ô bị thay đổi × kịch bản), green_scenario_summary.csv (toàn vùng + theo quận),
green_scenario_dose_response.csv, green_scenario_meta.json, figures/green_scenario_*.png.

Cách chạy:
    python 19_green_scenario.py                                   # 3 kịch bản có sẵn, mọi ô 'Xây dựng', delta_t gần 8 ngày nhất
    python 19_green_scenario.py --districts "Quận 1|Quận 3" --frac 0.3
    python 19_green_scenario.py --dndvi 0.15 --scope all --delta_t 7,14
    python 19_green_scenario.py --model_file best_model_v2.pkl,best_model_v2_tuned.pkl   # so độ nhất quán giữa mô hình
"""

import argparse
import os
import sys
import unicodedata

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import urban_utils as uu  # noqa: E402

DISCLAIMER = ("KỊCH BẢN dựa trên mô hình thống kê (học tương quan), KHÔNG phải quan hệ nhân quả và không phải dự báo tác động của một chính sách cụ thể. "
              "A: chỉ đổi NDVI/NDBI/NDWI, giữ LST_t. B: đổi thêm LST_t theo quan hệ cắt ngang trong quận-ngày (tương quan). Khoảng giữa A và B không phải khoảng tin cậy.")
PRESETS = {"nhe": 0.05, "vua": 0.10, "manh": 0.20}
PRESET_LABEL = {"nhe": "Nhẹ (ΔNDVI +0.05)", "vua": "Vừa (ΔNDVI +0.10)", "manh": "Mạnh (ΔNDVI +0.20)"}
DOSE_MULT = [0.0, 0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0]
MOD_COLS = ["LST_t", "NDVI", "NDBI", "NDWI"]


def norm_name(s) -> str:
    s = unicodedata.normalize("NFKD", str(s)).replace("đ", "d").replace("Đ", "D")
    return "".join(ch for ch in s if ch.isalnum()).lower() if not isinstance(s, float) else ""


# ---------------------------------------------------------------------
# QUAN HỆ CẮT NGANG TRONG QUẬN-NGÀY (hệ số kèm theo ΔNDVI, hệ số B)
# ---------------------------------------------------------------------

def estimate_relations(obs: pd.DataFrame, n_boot: int, seed: int, min_group: int = 5) -> dict:
    """gamma_b, gamma_w: NDBI~NDVI và NDWI~NDVI; beta (3): LST ~ [NDVI, NDBI, NDWI] — đều sau khi trừ trung bình theo (ngày, quận).
    Bootstrap lấy lại mẫu theo NGÀY (các điểm cùng ngày tương quan mạnh) để có khoảng tin cậy."""
    d = obs[["date_t", "district_idx", "LST", "NDVI", "NDBI", "NDWI"]].dropna()
    keys = ["date_t", "district_idx"]
    n = d.groupby(keys)["LST"].transform("size")
    d = d[n >= min_group].copy()
    if len(d) < 500:
        raise SystemExit("❌ Quá ít quan sát (quận-ngày >= %d điểm) để ước lượng quan hệ cắt ngang LST~NDVI/NDBI/NDWI." % min_group)
    for c in ("LST", "NDVI", "NDBI", "NDWI"):
        d[c] = d[c] - d.groupby(keys)[c].transform("mean")
    dates = sorted(d["date_t"].unique())
    XtX = np.zeros((len(dates), 3, 3))
    Xty = np.zeros((len(dates), 3))
    for i, (_, h) in enumerate(d.groupby("date_t", sort=True)):
        X = h[["NDVI", "NDBI", "NDWI"]].to_numpy(float)
        XtX[i] = X.T @ X
        Xty[i] = X.T @ h["LST"].to_numpy(float)

    def solve(w):
        A = (w[:, None, None] * XtX).sum(0)
        b = (w[:, None] * Xty).sum(0)
        beta = np.linalg.solve(A + 1e-9 * np.eye(3), b)
        return A[0, 1] / A[0, 0], A[0, 2] / A[0, 0], beta

    g_b, g_w, beta = solve(np.ones(len(dates)))
    rng = np.random.default_rng(seed)
    boots = []
    for _ in range(n_boot):
        w = np.bincount(rng.integers(0, len(dates), len(dates)), minlength=len(dates)).astype(float)
        try:
            boots.append(solve(w))
        except np.linalg.LinAlgError:
            continue
    ci = lambda arr: [float(np.percentile(arr, 2.5)), float(np.percentile(arr, 97.5))]  # noqa: E731
    return {"gamma_b": float(g_b), "gamma_w": float(g_w), "beta": [float(x) for x in beta], "n_obs": int(len(d)), "n_dates": len(dates),
            "n_boot": len(boots), "gamma_b_ci": ci([b[0] for b in boots]), "gamma_w_ci": ci([b[1] for b in boots]),
            "boot": [(float(b[0]), float(b[1]), [float(x) for x in b[2]]) for b in boots]}


def scenario_vector(rel: dict, d_ndvi: float, d_ndbi, hold_ndwi: bool):
    d_ndbi = rel["gamma_b"] * d_ndvi if d_ndbi is None else d_ndbi
    d_ndwi = 0.0 if hold_ndwi else rel["gamma_w"] * d_ndvi
    shift = float(np.dot(rel["beta"], [d_ndvi, d_ndbi, d_ndwi]))
    boots = [float(np.dot(b[2], [d_ndvi, (b[0] * d_ndvi if d_ndbi is None else d_ndbi), 0.0 if hold_ndwi else b[1] * d_ndvi])) for b in rel["boot"]]
    return d_ndbi, d_ndwi, shift, [float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))]


# ---------------------------------------------------------------------
# NỀN: LƯỚI DỰ BÁO hoặc test_temporal
# ---------------------------------------------------------------------

def load_base(data_dir: str, args, eu):
    need = ["ADM1_NAME", "ADM2_NAME", "lon", "lat", "point_id", "date_t", "delta_t"] + [c for c in eu.FEATURES if c != "delta_t"]
    grids = uu.list_grids(data_dir, prefer_v2=True) if args.base in ("auto", "grid") else {}
    if grids:
        t = args.date or max(grids)
        if t not in grids:
            raise SystemExit(f"❌ Không có lưới cho ngày {t}. Có: {sorted(grids)}")
        g = uu.read_grid(grids[t])
        g["date_target"] = g["date_forecast"]
        miss = [c for c in need if c not in g.columns]
        if miss:
            raise SystemExit(f"❌ {os.path.basename(grids[t])} thiếu cột {miss}.")
        g = g[g["has_data"]].dropna(subset=[c for c in eu.FEATURES if c != "delta_t"]).reset_index(drop=True)
        avail = sorted(float(x) for x in g["delta_t"].unique())
        if args.delta_t == "auto":
            deltas = [min(avail, key=lambda x: abs(x - 8.0))]
        else:
            deltas = [float(x) for x in args.delta_t.split(",") if x.strip()]
            bad = [x for x in deltas if x not in avail]
            if bad:
                raise SystemExit(f"❌ Lưới không có delta_t {bad}; có: {avail}")
        g = g[g["delta_t"].isin(deltas)].reset_index(drop=True)
        g["w"] = 1.0  # lưới đều: mỗi ô đại diện cùng diện tích
        print(f"Nền: lưới {os.path.basename(grids[t])} — {g['point_id'].nunique():,} ô có dữ liệu, delta_t = {deltas}")
        return g, "grid"
    path = os.path.join(data_dir, "test_temporal.csv")
    if not os.path.exists(path):
        raise SystemExit("❌ Không có lưới dự báo (chạy 10 + 10b) và cũng không có test_temporal.csv.")
    df = pd.read_csv(path)
    t = args.date or df.groupby("date_t").size().idxmax()
    g = df[df["date_t"] == t].dropna(subset=eu.FEATURES).reset_index(drop=True)
    cnt = g.groupby("ADM2_NAME")["point_id"].transform("size")
    g["w"] = g["district_area_km2"] / cnt
    print(f"Nền: test_temporal.csv ngày {t} — {len(g):,} điểm (không có lưới dự báo; delta_t lấy theo từng dòng).")
    return g, "test"


def affected_mask(base: pd.DataFrame, args) -> np.ndarray:
    surf = np.asarray(uu.p03().classify_surface(base))
    m = np.ones(len(base), dtype=bool) if args.scope == "all" else (surf == ("Xây dựng" if args.scope == "urban" else "Thực vật"))
    if args.districts:
        want = {norm_name(x) for x in args.districts.split("|") if x.strip()}
        have = {norm_name(x) for x in base["ADM2_NAME"].unique()}
        miss = sorted(want - have)
        if miss:
            print(f"   ⚠️  Không khớp tên đơn vị: {miss}. Có: {sorted(base['ADM2_NAME'].unique())[:12]}...")
        m &= base["ADM2_NAME"].map(norm_name).isin(want).to_numpy()
    if args.frac < 1.0:
        # chọn ngẫu nhiên THEO ĐIỂM (cùng một điểm được chọn ở mọi delta_t)
        rng = np.random.default_rng(args.seed)
        ids = base.loc[m, "point_id"].unique()
        chosen = set(rng.choice(ids, size=max(1, int(round(args.frac * len(ids)))), replace=False))
        m &= base["point_id"].isin(chosen).to_numpy()
    return m


def train_ranges(data_dir: str, obs: pd.DataFrame) -> dict:
    p = os.path.join(data_dir, "train.csv")
    src = pd.read_csv(p, usecols=["LST_t", "NDVI", "NDBI", "NDWI"]) if os.path.exists(p) else obs.rename(columns={"LST": "LST_t"})[MOD_COLS]
    return {c: (float(src[c].quantile(0.005)), float(src[c].quantile(0.995))) for c in MOD_COLS}


def run_one(bundle, eu, base, aff, d_ndvi, d_ndbi, d_ndwi, shift, ranges):
    """Trả DataFrame cho các ô bị thay đổi: dự báo nền / A / B, thay đổi, cờ ngoại suy."""
    X0 = base.copy()
    pred0 = eu.predict_bundle(bundle, X0)
    XA = base.copy()
    for c, dlt in (("NDVI", d_ndvi), ("NDBI", d_ndbi), ("NDWI", d_ndwi)):
        XA.loc[aff, c] = np.clip(XA.loc[aff, c].to_numpy(float) + dlt, -1.0, 1.0)
    predA = eu.predict_bundle(bundle, XA)
    XB = XA.copy()
    XB.loc[aff, "LST_t"] = XB.loc[aff, "LST_t"].to_numpy(float) + shift
    predB = eu.predict_bundle(bundle, XB)
    out = base.loc[aff, ["point_id", "lon", "lat", "ADM1_NAME", "ADM2_NAME", "date_t", "delta_t", "date_target", "w"]].copy()
    out = out.rename(columns={"date_target": "date_forecast"})
    out["ndvi_base"], out["ndvi_scen"] = base.loc[aff, "NDVI"].to_numpy(), XA.loc[aff, "NDVI"].to_numpy()
    out["ndbi_base"], out["ndbi_scen"] = base.loc[aff, "NDBI"].to_numpy(), XA.loc[aff, "NDBI"].to_numpy()
    out["lst_t_base"], out["lst_t_scen_B"] = base.loc[aff, "LST_t"].to_numpy(), XB.loc[aff, "LST_t"].to_numpy()
    out["pred_base"], out["pred_A"], out["pred_B"] = pred0[aff], predA[aff], predB[aff]
    out["d_A"], out["d_B"] = out["pred_A"] - out["pred_base"], out["pred_B"] - out["pred_base"]
    base_out = np.zeros(len(out), dtype=bool)
    scen_out = np.zeros(len(out), dtype=bool)
    for c in MOD_COLS:
        lo, hi = ranges[c]
        v0 = base.loc[aff, c].to_numpy(float)
        v1 = XB.loc[aff, c].to_numpy(float)
        base_out |= (v0 < lo) | (v0 > hi)
        scen_out |= (v1 < lo) | (v1 > hi)
    out["base_out_of_range"] = base_out
    out["scenario_out_of_range"] = scen_out
    out["extrapolated"] = base_out | scen_out  # hợp: trạng thái nền ĐÃ ngoài vùng đã học, hoặc kịch bản đẩy ra ngoài
    return out, pred0


def wstats(d: pd.Series, w: pd.Series) -> dict:
    d, w = d.to_numpy(float), w.to_numpy(float)
    if len(d) == 0:
        return {"mean": np.nan, "p10": np.nan, "p90": np.nan, "share_cooling": np.nan}
    return {"mean": uu.weighted_mean(d, w), "p10": float(np.percentile(d, 10)), "p90": float(np.percentile(d, 90)), "share_cooling": float((d < -1e-9).mean())}


def summarize(res: pd.DataFrame, base: pd.DataFrame, meta: dict) -> list:
    rows = []
    w_region = {dt: float(g["w"].sum()) for dt, g in base.groupby("delta_t")} if "delta_t" in base else {}
    for dt, g in res.groupby("delta_t"):
        for level, groups in (("city", [("", g)]), ("district", list(g.groupby("ADM2_NAME")))):
            for name, h in groups:
                v = h[~h["extrapolated"]]
                sa, sb = wstats(v["d_A"], v["w"]), wstats(v["d_B"], v["w"])
                row = {"model": meta["model"], "scenario": meta["scenario"], "scenario_label": meta["label"], "delta_t": dt, "level": level,
                       "ADM2_NAME": name or None, "n_affected": int(len(h)), "n_valid": int(len(v)), "share_extrapolated": float(h["extrapolated"].mean()),
                       "share_base_out_of_range": float(h["base_out_of_range"].mean()), "share_scenario_out_of_range": float(h["scenario_out_of_range"].mean()),
                       "d_ndvi": meta["d_ndvi"], "d_ndbi": meta["d_ndbi"], "d_ndwi": meta["d_ndwi"], "shift_lst_B": meta["shift"],
                       "mean_d_A": sa["mean"], "p10_d_A": sa["p10"], "p90_d_A": sa["p90"], "share_cooling_A": sa["share_cooling"],
                       "mean_d_B": sb["mean"], "p10_d_B": sb["p10"], "p90_d_B": sb["p90"], "share_cooling_B": sb["share_cooling"]}
                if level == "city":
                    tot = w_region.get(dt, np.nan)
                    row["effect_on_region_mean_A"] = float((v["d_A"] * v["w"]).sum() / tot) if tot else np.nan
                    row["effect_on_region_mean_B"] = float((v["d_B"] * v["w"]).sum() / tot) if tot else np.nan
                row["sign_ok_A"] = bool(np.isfinite(sa["mean"]) and sa["mean"] <= 1e-9)
                row["sign_ok_B"] = bool(np.isfinite(sb["mean"]) and sb["mean"] <= 1e-9)
                row["note"] = "kịch bản thống kê, không nhân quả"
                rows.append(row)
    return rows


def dose_response(bundle, eu, base, aff, rel, ranges, args, model_name):
    """Trung bình thay đổi theo mức nhân ΔNDVI. Số chính tính trên TẬP CỐ ĐỊNH: các ô không bị cờ ngoại suy ở BẤT KỲ mức nào — để mọi mức
    so trên cùng một tập ô (nếu không, tập ô hợp lệ đổi theo liều và đường cong không so sánh được)."""
    runs = []
    for m in DOSE_MULT:
        d_ndvi = m * PRESETS[args.dose_scenario]
        d_ndbi, d_ndwi, shift, _ = scenario_vector(rel, d_ndvi, args.dndbi, args.hold_ndwi)
        for dt, idx in base.groupby("delta_t").groups.items():
            b = base.loc[idx].reset_index(drop=True)
            a = aff[base.index.get_indexer(idx)]
            if not a.any():
                continue
            r, _ = run_one(bundle, eu, b, a, d_ndvi, d_ndbi, d_ndwi, shift, ranges)
            runs.append((m, d_ndvi, dt, r))
    rows = []
    for dt in sorted({x[2] for x in runs}):
        rs = [x for x in runs if x[2] == dt]
        bad = np.zeros(len(rs[0][3]), dtype=bool)
        for _, _, _, r in rs:
            bad |= r["extrapolated"].to_numpy()
        for m, d_ndvi, _, r in rs:
            f = r[~bad]
            rows.append({"model": model_name, "delta_t": dt, "multiplier": m, "d_ndvi": d_ndvi, "n_affected": len(r), "n_fixed_set": int(len(f)),
                         "share_extrapolated": float(r["extrapolated"].mean()), "share_flagged_any_dose": float(bad.mean()),
                         "mean_d_A": uu.weighted_mean(f["d_A"], f["w"]), "mean_d_B": uu.weighted_mean(f["d_B"], f["w"]),
                         "mean_d_A_all": uu.weighted_mean(r["d_A"], r["w"]), "mean_d_B_all": uu.weighted_mean(r["d_B"], r["w"]),
                         "note": "kịch bản thống kê, không nhân quả"})
    return pd.DataFrame(rows)


def monotone_checks(dr: pd.DataFrame) -> dict:
    out = {}
    for (m, dt), g in dr.groupby(["model", "delta_t"]):
        g = g.sort_values("multiplier")
        for k in ("A", "B"):
            v = g[f"mean_d_{k}"].to_numpy(float)
            v = v[np.isfinite(v)]
            out[f"{m}|delta_t={dt:g}|{k}"] = {"non_increasing": bool(len(v) > 1 and np.all(np.diff(v) <= 1e-6)),
                                              "end_value": float(v[-1]) if len(v) else None}
    return out


# ---------------------------------------------------------------------
# ẢNH
# ---------------------------------------------------------------------

def _foot(fig, text, eu):
    import textwrap

    fig.text(0.01, 0.005, textwrap.fill(text, width=int(fig.get_figwidth() * 16)), fontsize=7, color=eu.MUTED, va="bottom")


def figures(pts, summ, dr, outdir, eu, args):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    os.makedirs(outdir, exist_ok=True)
    foot = "KỊCH BẢN dựa trên mô hình thống kê (tương quan), không phải quan hệ nhân quả. A: giữ LST_t. B: LST_t đổi theo quan hệ cắt ngang trong quận-ngày."
    model0 = dr["model"].iloc[0]
    d0 = sorted(dr["delta_t"].unique())[0]
    g = dr[(dr["model"] == model0) & (dr["delta_t"] == d0)].sort_values("d_ndvi")
    fig, ax = plt.subplots(figsize=(7.6, 4.8), facecolor=eu.SURFACE)
    ax.plot(g["d_ndvi"], g["mean_d_A"], marker="o", color=eu.PALETTE[0], label="A: giữ LST_t")
    ax.plot(g["d_ndvi"], g["mean_d_B"], marker="o", color=eu.PALETTE[1], label="B: LST_t đổi theo quan hệ cắt ngang")
    bad = g[g["share_extrapolated"] > 0.5]
    if len(bad):
        ax.axvspan(bad["d_ndvi"].min() - 0.005, g["d_ndvi"].max() + 0.01, color=eu.GRID, alpha=0.7, zorder=0)
        ax.text(bad["d_ndvi"].min(), ax.get_ylim()[1], "  >50% ô ngoại suy", va="top", fontsize=8.5, color=eu.MUTED)
    ax.axhline(0, color=eu.AXIS, linewidth=0.8)
    ax.set_xlabel("ΔNDVI áp cho các ô trong phạm vi", color=eu.INK2)
    ax.set_ylabel("Thay đổi LST dự báo TB (°C)", color=eu.INK2)
    ax.set_title(f"Liều–đáp ứng ({model0}, delta_t={d0:g} ngày)", loc="left", fontsize=11, color=eu.INK)
    eu.style_axes(ax)
    ax.legend(frameon=False, fontsize=9)
    _foot(fig, foot + " Vùng xám: >50% ô ngoại suy (số ở đó không đáng tin).", eu)
    fig.tight_layout(rect=(0, 0.08, 1, 1))
    fig.savefig(os.path.join(outdir, "green_scenario_dose_response.png"), dpi=160, facecolor=eu.SURFACE)
    plt.close(fig)

    sc = args.dose_scenario if args.dose_scenario in pts["scenario"].unique() else pts["scenario"].iloc[0]
    p = pts[(pts["scenario"] == sc) & (pts["model"] == model0) & (pts["delta_t"] == d0)]
    p = p[~p["extrapolated"]]
    if len(p):
        lim = max(0.05, float(np.nanpercentile(np.abs(np.concatenate([p["d_A"], p["d_B"]])), 98)))
        fig, axes = plt.subplots(1, 2, figsize=(11, 5.6), facecolor=eu.SURFACE)
        for ax, k, ttl in ((axes[0], "d_A", "A: giữ LST_t"), (axes[1], "d_B", "B: LST_t đổi theo quan hệ cắt ngang")):
            s = uu.scatter_map(ax, p["lon"], p["lat"], p[k], cmap="RdBu_r", vmin=-lim, vmax=lim, s=18, title=ttl)
            ax.set_facecolor(eu.SURFACE)
        fig.subplots_adjust(left=0.02, right=0.88, bottom=0.12, top=0.88, wspace=0.05)
        cax = fig.add_axes([0.91, 0.25, 0.015, 0.5])
        cb = fig.colorbar(s, cax=cax)
        cb.set_label("Thay đổi LST dự báo (°C); xanh = mát hơn", color=eu.INK2)
        fig.suptitle(f"Kịch bản '{PRESET_LABEL.get(sc, sc)}' — ô bị thay đổi (ô ngoại suy ẩn)", x=0.01, ha="left", fontsize=11, color=eu.INK)
        _foot(fig, foot, eu)
        fig.savefig(os.path.join(outdir, "green_scenario_map.png"), dpi=160, facecolor=eu.SURFACE)
        plt.close(fig)

    dd = summ[(summ["model"] == model0) & (summ["scenario"] == sc) & (summ["delta_t"] == d0) & (summ["level"] == "district")].dropna(subset=["mean_d_A"])
    if len(dd):
        dd = dd.sort_values("mean_d_B", ascending=False)
        fig, ax = plt.subplots(figsize=(8, 0.42 * len(dd) + 1.8), facecolor=eu.SURFACE)
        y = np.arange(len(dd))[::-1]
        ax.barh(y + 0.17, dd["mean_d_A"], height=0.32, color=eu.PALETTE[0], label="A: giữ LST_t")
        ax.barh(y - 0.17, dd["mean_d_B"], height=0.32, color=eu.PALETTE[1], label="B: LST_t đổi theo quan hệ cắt ngang")
        ax.axvline(0, color=eu.INK2, linewidth=0.8)
        ax.set_yticks(y)
        ax.set_yticklabels(dd["ADM2_NAME"], color=eu.INK2)
        ax.set_xlabel("Thay đổi LST dự báo TB trên các ô bị thay đổi (°C)", color=eu.INK2)
        ax.set_title(f"Theo đơn vị — kịch bản '{PRESET_LABEL.get(sc, sc)}'", loc="left", fontsize=11, color=eu.INK)
        eu.style_axes(ax)
        ax.grid(axis="x", color=eu.GRID, linewidth=0.6)
        ax.grid(axis="y", visible=False)
        ax.legend(frameon=False, fontsize=9, loc="upper center", bbox_to_anchor=(0.5, -0.24), ncol=2)
        _foot(fig, foot, eu)
        fig.tight_layout(rect=(0, 0.08, 1, 1))
        fig.savefig(os.path.join(outdir, "green_scenario_district.png"), dpi=160, facecolor=eu.SURFACE)
        plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data_dir", default="../data")
    ap.add_argument("--source", choices=["auto", "cache", "raw"], default="auto", help="Nguồn quan sát để ước lượng quan hệ cắt ngang (như 07)")
    ap.add_argument("--model_file", default="best_model_v2.pkl", help="Một hoặc nhiều file, phân tách bởi dấu phẩy")
    ap.add_argument("--base", choices=["auto", "grid", "test"], default="auto")
    ap.add_argument("--date", default=None, help="Ngày t của lưới (mặc định: lưới mới nhất)")
    ap.add_argument("--delta_t", default="auto", help="auto = delta_t của lưới gần 8 ngày nhất; hoặc danh sách vd 7,14")
    ap.add_argument("--scenarios", default="nhe,vua,manh", help=f"Chọn trong {list(PRESETS)}")
    ap.add_argument("--dndvi", type=float, default=None, help="Thêm kịch bản 'custom' với ΔNDVI này")
    ap.add_argument("--dndbi", type=float, default=None, help="ΔNDBI (mặc định: hệ số hồi quy quận-ngày × ΔNDVI)")
    ap.add_argument("--hold_ndwi", action="store_true", help="Giữ NDWI cố định (mặc định NDWI đi theo ΔNDVI)")
    ap.add_argument("--scope", choices=["urban", "all", "vegetated"], default="urban", help="Ô bị thay đổi: 'Xây dựng' (classify_surface), mọi ô, hoặc 'Thực vật'")
    ap.add_argument("--districts", default=None, help="Giới hạn trong các đơn vị, phân tách bằng |, vd \"Quận 1|Quận 3\" (so khớp không dấu/khoảng trắng)")
    ap.add_argument("--frac", type=float, default=1.0, help="Tỉ lệ ô trong phạm vi được thay đổi (chọn ngẫu nhiên theo điểm)")
    ap.add_argument("--dose_scenario", choices=list(PRESETS), default="vua", help="Kịch bản làm mốc cho đường liều-đáp ứng và ảnh")
    ap.add_argument("--n_boot", type=int, default=300)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--no_figures", action="store_true")
    args = ap.parse_args()
    if not 0 < args.frac <= 1:
        raise SystemExit("❌ --frac phải trong (0, 1].")

    eu = uu.import_eval_utils()
    print("=" * 110 + "\n" + DISCLAIMER + "\n" + "=" * 110)
    obs = uu.load_obs(args.data_dir, args.source)
    rel = estimate_relations(obs, args.n_boot, args.seed)
    print(f"\nQuan hệ cắt ngang trong quận-ngày ({rel['n_obs']:,} quan sát, {rel['n_dates']} ngày):")
    print(f"   NDBI = {rel['gamma_b']:+.3f}·NDVI  CI95 [{rel['gamma_b_ci'][0]:+.3f}, {rel['gamma_b_ci'][1]:+.3f}] | NDWI = {rel['gamma_w']:+.3f}·NDVI  CI95 [{rel['gamma_w_ci'][0]:+.3f}, {rel['gamma_w_ci'][1]:+.3f}]")
    print(f"   LST ~ NDVI/NDBI/NDWI: β = {[round(b, 3) for b in rel['beta']]}")
    ranges = train_ranges(args.data_dir, obs)
    base, base_kind = load_base(args.data_dir, args, eu)
    aff = affected_mask(base, args)
    n_pts = int(base.loc[aff, "point_id"].nunique())
    if n_pts == 0:
        raise SystemExit("❌ Không có ô nào trong phạm vi (xem --scope/--districts).")
    print(f"Phạm vi: scope={args.scope}{', ' + args.districts if args.districts else ''}, frac={args.frac} → {n_pts:,} ô bị thay đổi / {base['point_id'].nunique():,} ô có dữ liệu")

    scen = [(s, PRESETS[s], PRESET_LABEL[s]) for s in args.scenarios.split(",") if s.strip() in PRESETS]
    if args.dndvi is not None:
        scen.append(("custom", args.dndvi, f"Tuỳ chọn (ΔNDVI {args.dndvi:+.2f})"))
    if not scen:
        raise SystemExit("❌ Không có kịch bản nào hợp lệ.")

    pts_all, summ_rows, dr_all, meta_models = [], [], [], {}
    for mf in [x.strip() for x in args.model_file.split(",") if x.strip()]:
        bundle = eu.load_bundle(args.data_dir, mf)
        mname = f"{bundle['model_name']}|{bundle['target_mode']}:{bundle['feature_set']}"
        print(f"\nMô hình {mname} ({mf})")
        if "LST_pred_v2" in base.columns and base["LST_pred_v2"].notna().any():
            p0 = eu.predict_bundle(bundle, base)
            diff = float(np.nanmax(np.abs(p0 - base["LST_pred_v2"].to_numpy(float))))
            print(f"   đối chiếu dự báo nền với LST_pred_v2 của 10b: chênh lớn nhất {diff:.4f} °C" + ("" if diff < 1e-3 else "  ⚠️ khác mô hình đã dùng ở 10b (bình thường nếu --model_file khác)"))
        for key, d_ndvi, label in scen:
            d_ndbi, d_ndwi, shift, shift_ci = scenario_vector(rel, d_ndvi, args.dndbi, args.hold_ndwi)
            r, _ = run_one(bundle, eu, base, aff, d_ndvi, d_ndbi, d_ndwi, shift, ranges)
            r["model"], r["scenario"], r["scenario_label"], r["note"] = mname, key, label, "kịch bản thống kê, không nhân quả"
            pts_all.append(r)
            meta = {"model": mname, "scenario": key, "label": label, "d_ndvi": d_ndvi, "d_ndbi": d_ndbi, "d_ndwi": d_ndwi, "shift": shift}
            summ_rows += summarize(r, base, meta)
            city = [x for x in summ_rows if x["model"] == mname and x["scenario"] == key and x["level"] == "city"]
            for c in city:
                print(f"   {label:<20} delta_t={c['delta_t']:g}: A {c['mean_d_A']:+.3f} °C | B {c['mean_d_B']:+.3f} °C (dịch LST_t {shift:+.2f} [{shift_ci[0]:+.2f}, {shift_ci[1]:+.2f}]); "
                      f"ngoại suy {c['share_extrapolated']:.0%} (nền đã ngoài vùng học {c['share_base_out_of_range']:.0%}), mát hơn: A {c['share_cooling_A']:.0%} / B {c['share_cooling_B']:.0%} số ô")
        dr = dose_response(bundle, eu, base, aff, rel, ranges, args, mname)
        dr_all.append(dr)
        meta_models[mname] = {"model_file": mf, "val_rmse": bundle.get("val_rmse"), "n_trees": bundle.get("n_trees")}

    pts = pd.concat(pts_all, ignore_index=True)
    summ = pd.DataFrame(summ_rows)
    dr = pd.concat(dr_all, ignore_index=True)
    mono = monotone_checks(dr)
    out = lambda f: os.path.join(args.data_dir, f)  # noqa: E731
    cols = ["model", "scenario", "scenario_label", "point_id", "lon", "lat", "ADM1_NAME", "ADM2_NAME", "date_t", "delta_t", "date_forecast", "w", "ndvi_base", "ndvi_scen",
            "ndbi_base", "ndbi_scen", "lst_t_base", "lst_t_scen_B", "pred_base", "pred_A", "pred_B", "d_A", "d_B", "extrapolated", "base_out_of_range", "scenario_out_of_range", "note"]
    pts[cols].round(4).to_csv(out("green_scenario_points.csv"), index=False)
    summ.round(4).to_csv(out("green_scenario_summary.csv"), index=False)
    dr.round(4).to_csv(out("green_scenario_dose_response.csv"), index=False)
    meta_json = {"created": eu.now_iso(), "disclaimer": DISCLAIMER, "base": base_kind, "date_t": str(base["date_t"].iloc[0]), "delta_t": sorted(float(x) for x in base["delta_t"].unique()),
                 "scope": args.scope, "districts": args.districts, "frac": args.frac, "n_points_affected": n_pts, "hold_ndwi": args.hold_ndwi,
                 "relations": {k: v for k, v in rel.items() if k != "boot"}, "train_ranges_005_995": ranges, "models": meta_models, "dose_scenario": args.dose_scenario,
                 "dose_multipliers": DOSE_MULT, "monotone_checks": mono,
                 "warning": "RMSE Validation của mô hình thường lớn hơn nhiều thay đổi do kịch bản; độ nhạy của mô hình với NDVI chưa được kiểm chứng bằng thí nghiệm."}
    eu.save_json(out("green_scenario_meta.json"), meta_json)

    bad = [k for k, v in mono.items() if not v["non_increasing"]]
    print("\nKiểm tra đơn điệu (xanh hơn → LST dự báo không tăng): " + ("ĐẠT ở mọi mô hình/delta_t/kịch bản A,B." if not bad else f"KHÔNG ĐẠT ở: {bad} — mô hình không nhất quán về chiều, đừng dùng con số này."))
    wrong = summ[(summ["level"] == "city") & (~summ["sign_ok_A"] | ~summ["sign_ok_B"])]
    if len(wrong):
        print(f"⚠️  {len(wrong)} dòng toàn vùng có trung bình dự báo TĂNG khi xanh hơn (sai dấu): xem sign_ok_A/B trong green_scenario_summary.csv.")
    if not args.no_figures:
        figures(pts, summ, dr, out("figures"), eu, args)
        print(f"Ảnh: {out('figures')}/green_scenario_*.png")
    print("\n" + DISCLAIMER + "\n✅ Xong 19. Đẩy vào CSDL: python 21_export_to_postgis_urban.py --tables scenario")


if __name__ == "__main__":
    main()
