"""
BƯỚC 23 — SHAP TỪNG Ô: "VÌ SAO Ô NÀY NÓNG?"                                                      [Nhóm 3 · mục 3]
=====================================================================================================
Với mỗi lưới dự báo v2 (forecast_grid_v2_<t>.csv của 10b), tính đóng góp SHAP (°C) của từng đặc trưng cho từng ô và từng delta_t
bằng ĐÚNG mô hình đã dùng dự báo (best_model_v2.pkl). Frontend (trang /du-bao) hiện biểu đồ thác nước khi bấm vào một ô:
    LST dự báo = điểm xuất phát + Σ đóng góp từng đặc trưng
(điểm xuất phát và ý nghĩa tuỳ kiểu target absolute/delta/anomaly — xem explain_utils.py).

Cần: forecast_grid_v2_*.csv (10b) + best_model_v2.pkl (11/12). KHÔNG cần Earth Engine. Họ boosting (xgb/lgbm/cat) tính nhanh không cần gói
`shap`; Random Forest cần `pip install shap`.

Đầu ra (--data_dir):
    shap/forecast_shap_<t>.csv.gz   mỗi dòng (ô, delta_t): base_value, phi_<đặc trưng>, val_<đặc trưng>, pred_check
    shap_summary.csv                theo (t, delta_t, đặc trưng): giá trị TB vùng, đóng góp TB, |đóng góp| TB (độ quan trọng cục bộ)
    shap_meta.json                  danh sách đặc trưng + nhãn tiếng Việt + nhóm + kiểu điểm xuất phát + sai số cộng tính tối đa

Cách chạy (từ scripts/):
    python 23_explain_shap.py                       # chỉ xét 2 lưới mới nhất, lưới nào chưa có SHAP thì tính (mặc định --latest 2)
    python 23_explain_shap.py --latest 0            # tất cả
    python 23_explain_shap.py --date_t 2026-10-30 --delta_t 8 --max_rows 5000
    python 23_explain_shap.py --model_file best_model_v2_tuned.pkl --overwrite
"""

import argparse
import glob
import os
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _THIS_DIR)
import explain_utils as xu  # noqa: E402
import eval_utils as eu  # noqa: E402

ID_COLS = ["point_id", "date_t", "delta_t"]
ADDITIVITY_TOL = 0.01  # °C; sai số float thật chỉ cỡ 1e-5, lệch lớn hơn = SHAP và dự báo dùng không cùng một mô hình/số cây
NEED = ["point_id", "lon", "lat", "ADM1_NAME", "ADM2_NAME", "date_t", "date_forecast", "delta_t", "has_data"] + eu.FEATURES[:-1]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data_dir", default="../data")
    ap.add_argument("--model_file", default="best_model_v2.pkl")
    ap.add_argument("--date_t", default=None, help="Chỉ một ngày t")
    ap.add_argument("--latest", type=int, default=2, help="Chỉ xét N lưới MỚI NHẤT (trong đó lưới nào chưa có SHAP thì tính; 0 = tất cả các lưới)")
    ap.add_argument("--delta_t", default=None, help="Chỉ các delta_t này (vd 4,8); mặc định tất cả có trong lưới")
    ap.add_argument("--max_rows", type=int, default=0, help="Mỗi (t, delta_t) chỉ lấy mẫu tối đa N ô (0 = tất cả) — dùng khi Random Forest chạy chậm")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--overwrite", action="store_true")
    args = ap.parse_args()

    dd = args.data_dir
    files = sorted(glob.glob(os.path.join(dd, "forecast_grid_v2_*.csv")))
    if args.date_t:
        files = [f for f in files if os.path.basename(f) == f"forecast_grid_v2_{args.date_t}.csv"]
    if not files:
        raise SystemExit(f"❌ Không thấy forecast_grid_v2_*.csv trong {dd} — chạy 10_build_inference_grid.py rồi 10b_add_intervals_to_grid.py.")
    out_dir = os.path.join(dd, "shap")
    os.makedirs(out_dir, exist_ok=True)
    # --latest N = chỉ xét N lưới MỚI NHẤT (rồi trong đó bỏ lưới đã có SHAP). Lọc "chưa có SHAP" TRƯỚC khi cắt N sẽ khiến mỗi lần
    # chạy hàng tuần lại lùi về tính bù một lưới cũ (tốn thời gian + đĩa, mà web chỉ dùng vài lưới mới nhất).
    if args.latest and args.latest > 0:
        files = files[-args.latest:]
    todo = [f for f in files if args.overwrite or not os.path.exists(os.path.join(out_dir, os.path.basename(f).replace("forecast_grid_v2_", "forecast_shap_").replace(".csv", ".csv.gz")))]
    if not todo:
        print("Không có lưới nào cần tính SHAP (đã đủ; dùng --overwrite để tính lại).")
    bundle = eu.load_bundle(dd, args.model_file)
    only = {float(x) for x in args.delta_t.split(",")} if args.delta_t else None
    print(f"Mô hình: {bundle['model_name']} / {bundle['target_mode']}:{bundle['feature_set']} — {len(bundle['features'])} đặc trưng")
    rng = np.random.default_rng(args.seed)

    summ_path = os.path.join(dd, "shap_summary.csv")
    summ_old = pd.read_csv(summ_path) if os.path.exists(summ_path) else pd.DataFrame()
    summ_new, worst = [], 0.0
    for path in todo:
        g = pd.read_csv(path)
        miss = [c for c in NEED if c not in g.columns]
        if miss:
            print(f"   ⚠️  {os.path.basename(path)} thiếu cột {miss} — bỏ qua.")
            continue
        g["has_data"] = g["has_data"].astype(str).str.lower().isin(["true", "1"])
        g = g[g["has_data"]]
        t = str(g["date_t"].iloc[0]) if len(g) else os.path.basename(path)[len("forecast_grid_v2_"):-4]
        parts = []
        for dl, grp in g.groupby("delta_t"):
            if only is not None and float(dl) not in only:
                continue
            if args.max_rows and len(grp) > args.max_rows:
                grp = grp.iloc[np.sort(rng.choice(len(grp), args.max_rows, replace=False))]
            X = grp.copy()
            X["date_target"] = X["date_forecast"]
            res = xu.explain(bundle, X)
            err = xu.additivity_error(res)
            worst = max(worst, err)
            if err > ADDITIVITY_TOL:
                raise SystemExit(f"❌ SHAP KHÔNG cộng tính ở t={dl} / lưới {os.path.basename(path)}: sai số tối đa {err:.3f} °C > {ADDITIVITY_TOL} °C "
                                 f"(base + Σφ phải trùng dự báo của mô hình). Dừng trước khi ghi file để không đẩy giải thích sai lên web — "
                                 f"kiểm tra phiên bản xgboost/lightgbm/catboost và file mô hình.")
            ids = grp[["point_id", "date_t", "delta_t"]].reset_index(drop=True)
            fr = xu.to_frame(res, ids)
            fr["LST_pred_v2"] = grp["LST_pred_v2"].to_numpy() if "LST_pred_v2" in grp.columns else np.nan
            parts.append(fr)
            summ_new.append(xu.summary_table(res, t, dl))
        if not parts:
            continue
        out = pd.concat(parts, ignore_index=True)
        op = os.path.join(out_dir, os.path.basename(path).replace("forecast_grid_v2_", "forecast_shap_").replace(".csv", ".csv.gz"))
        out.to_csv(op, index=False)
        gap = (out["pred_check"] - out["LST_pred_v2"]).abs().max() if out["LST_pred_v2"].notna().any() else float("nan")
        print(f"   ✅ t={t}: {len(out):,} dòng (ô × delta_t) -> {os.path.relpath(op, dd)} | |SHAP − LST_pred_v2| tối đa {gap:.3f} °C (làm tròn 3 chữ số)")

    if summ_new:
        add = pd.concat(summ_new, ignore_index=True)
        if len(summ_old):
            old = summ_old.merge(add[["date_t", "delta_t"]].drop_duplicates(), on=["date_t", "delta_t"], how="left", indicator=True)
            summ_old = old[old["_merge"] == "left_only"].drop(columns="_merge")
        pd.concat([summ_old, add], ignore_index=True).sort_values(["date_t", "delta_t", "feature"]).to_csv(summ_path, index=False)

    v = eu.Variant.from_dict(bundle["variant"])
    meta = {
        "created": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "model": f"{bundle['model_name']}|{bundle['target_mode']}:{bundle['feature_set']}", "model_key": bundle["model_key"],
        "base_kind": v.mode, "base_kind_text": xu.BASE_KIND_TEXT[v.mode],
        "features": [{"name": f, "label": xu.FEATURE_LABELS.get(f, f), "unit": xu.FEATURE_UNITS.get(f, "")} for f in v.features],
        "groups": {k: [f for f in fs if f in v.features] for k, fs in xu.GROUPS.items()},
        "max_additivity_error": worst,
        "note": "SHAP giải thích điểm dự báo của mô hình, không phải quan hệ nhân quả ngoài đời thực.",
    }
    eu.save_json(os.path.join(dd, "shap_meta.json"), meta)
    print(f"\n✅ shap_meta.json + shap_summary.csv đã cập nhật (sai số cộng tính tối đa {worst:.2e} °C). Đẩy DB: python 24_export_to_postgis_nhom3.py --tables shap")


if __name__ == "__main__":
    main()
