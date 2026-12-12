"""
explain_utils.py — SHAP từng ô cho mô hình dự báo v2 (Nhóm 3 · mục 3). Dùng bởi 23_explain_shap.py và tests/.
=============================================================================================================
Tính đóng góp SHAP chính xác (TreeSHAP) bằng chính thư viện của từng họ mô hình — không cần gói `shap` cho 3 họ boosting:
    xgb  -> Booster.predict(DMatrix, pred_contribs=True)
    lgbm -> LGBMRegressor.predict(X, pred_contrib=True)
    cat  -> CatBoostRegressor.get_feature_importance(Pool, type='ShapValues')
    rf   -> shap.TreeExplainer (cần `pip install shap`; Random Forest không có đường tắt riêng)

Cộng tính (kiểm tra trong tests/test_explain_utils.py):
    LST_dự_báo = base_value + Σ_i φ_i        với   base_value = base_row + E[f]
        base_row : phần "điểm xuất phát" tuỳ kiểu target của variant (absolute: 0 | delta: LST_t | anomaly: khí hậu tại ngày nhãn)
        E[f]     : giá trị kỳ vọng của mô hình trên tập huấn luyện
        φ_i      : đóng góp của đặc trưng i, đơn vị °C — dương = đẩy dự báo NÓNG hơn điểm xuất phát
SHAP giải thích điểm dự báo của mô hình, KHÔNG phải quan hệ nhân quả ngoài đời thực (ví dụ NDVI thấp "đóng góp" nóng vì mô hình học
tương quan đó từ dữ liệu, không chứng minh trồng cây sẽ làm mát đúng chừng ấy).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

FEATURE_LABELS = {
    "LST_t": "Nhiệt độ bề mặt hiện tại (LST tại t)",
    "NDVI": "Độ xanh thảm thực vật (NDVI)",
    "NDBI": "Mức xây dựng (NDBI)",
    "NDWI": "Độ ẩm / mặt nước (NDWI)",
    "Temp_2m": "Nhiệt độ không khí 2 m (ERA5)",
    "Precip": "Lượng mưa (ERA5)",
    "Humidity": "Độ ẩm không khí (ERA5)",
    "Wind": "Tốc độ gió (ERA5)",
    "Solar": "Bức xạ mặt trời (ERA5)",
    "delta_t": "Khoảng dự báo δt (ngày)",
    "clim_t": "Khí hậu tại ngày t (theo tháng/quận)",
    "anom_t": "Dị thường hiện tại (LST_t − khí hậu)",
    "clim_target": "Khí hậu tại ngày dự báo (theo tháng/quận)",
}
FEATURE_UNITS = {"LST_t": "°C", "Temp_2m": "°C", "Precip": "mm", "Humidity": "%", "Wind": "m/s", "Solar": "W/m²",
                 "delta_t": "ngày", "clim_t": "°C", "anom_t": "°C", "clim_target": "°C"}
GROUPS = {
    "Trạng thái nhiệt hiện tại": ["LST_t", "anom_t", "clim_t"],
    "Khí hậu mùa tại ngày dự báo": ["clim_target"],
    "Thảm phủ / đô thị": ["NDVI", "NDBI", "NDWI"],
    "Thời tiết (ERA5)": ["Temp_2m", "Precip", "Humidity", "Wind", "Solar"],
    "Khoảng dự báo": ["delta_t"],
}
BASE_KIND_TEXT = {
    "absolute": "Mô hình dự báo trực tiếp LST; điểm xuất phát = LST trung bình của dữ liệu huấn luyện.",
    "delta": "Mô hình dự báo MỨC THAY ĐỔI so với LST hiện tại; điểm xuất phát = LST tại t + thay đổi trung bình.",
    "anomaly": "Mô hình dự báo DỊ THƯỜNG so với khí hậu; điểm xuất phát = khí hậu tại ngày dự báo + dị thường trung bình.",
}


def _prepare(bundle: dict, df: pd.DataFrame):
    """(Variant, bảng đã thêm clim_*, X mô hình, base_row)."""
    import eval_utils as eu

    v = eu.Variant.from_dict(bundle["variant"])
    dfp = v.prepare(df)
    X = dfp[v.features].astype(float)
    return v, dfp, X, v.base(dfp)


def raw_contributions(bundle: dict, X: pd.DataFrame):
    """(phi [n × F], expected_value) trong không gian target của mô hình (chưa cộng base_row)."""
    key = bundle.get("model_key")
    model = bundle["model"]
    cols = list(X.columns)
    if key == "xgb":
        import xgboost as xgb

        dm = xgb.DMatrix(X, feature_names=cols)
        # Booster.predict mặc định dùng TẤT CẢ cây, còn model.predict (sklearn) chỉ dùng cây đến best_iteration khi có early stopping
        # -> không ép iteration_range thì SHAP lệch dự báo (đã thấy 0.1–1 °C). Phải dùng đúng cùng số cây.
        try:
            rng = (0, int(model.best_iteration) + 1)
        except (AttributeError, TypeError, ValueError):
            rng = (0, 0)  # không early stopping: toàn bộ cây
        c = model.get_booster().predict(dm, pred_contribs=True, iteration_range=rng)
        return np.asarray(c[:, :-1], dtype=float), float(np.mean(c[:, -1]))
    if key == "lgbm":
        c = np.asarray(model.predict(X, pred_contrib=True), dtype=float)
        return c[:, :-1], float(np.mean(c[:, -1]))
    if key == "cat":
        from catboost import Pool

        c = np.asarray(model.get_feature_importance(Pool(X), type="ShapValues"), dtype=float)
        return c[:, :-1], float(np.mean(c[:, -1]))
    if key == "rf":
        try:
            import shap
        except ImportError as e:  # noqa: BLE001
            raise SystemExit("❌ Random Forest cần gói `shap` để tính SHAP: pip install shap") from e
        ex = shap.TreeExplainer(model)
        phi = np.asarray(ex.shap_values(X, check_additivity=False), dtype=float)
        ev = ex.expected_value
        return phi, float(np.mean(ev))
    raise SystemExit(f"❌ Họ mô hình '{key}' chưa hỗ trợ SHAP (xgb|lgbm|cat|rf).")


def explain(bundle: dict, df: pd.DataFrame) -> dict:
    """SHAP cho từng dòng của df (cần cột đặc trưng + date_t, date_target, ADM1_NAME, ADM2_NAME nếu variant cần khí hậu).
    Trả dict: features, phi [n×F], values (DataFrame đặc trưng), base_value [n], base_row [n], expected, pred [n], pred_model [n], base_kind."""
    v, _dfp, X, base_row = _prepare(bundle, df)
    phi, expected = raw_contributions(bundle, X)
    base_value = base_row + expected
    pred_model = np.asarray(bundle["model"].predict(X), dtype=float) + base_row
    return {"features": list(X.columns), "phi": phi, "values": X.reset_index(drop=True), "base_value": base_value, "base_row": base_row,
            "expected": expected, "pred": base_value + phi.sum(axis=1), "pred_model": pred_model, "base_kind": v.mode}


def additivity_error(res: dict) -> float:
    """max |(base_value + Σφ) − dự_báo_mô_hình| (°C) — phải ≈ 0 (sai số float)."""
    return float(np.max(np.abs(res["pred"] - res["pred_model"]))) if len(res["pred"]) else 0.0


def to_frame(res: dict, ids: pd.DataFrame, decimals: int = 3) -> pd.DataFrame:
    """Bảng 'rộng' để lưu/đẩy DB: ids (point_id, date_t, delta_t, ...) + base_value + phi_<f> + val_<f> + pred_check."""
    out = ids.reset_index(drop=True).copy()
    out["base_value"] = res["base_value"]
    for i, f in enumerate(res["features"]):
        out[f"phi_{f}"] = res["phi"][:, i]
    for f in res["features"]:
        out[f"val_{f}"] = res["values"][f].to_numpy()
    out["pred_check"] = res["pred"]
    num = [c for c in out.columns if c.startswith(("phi_", "val_")) or c in ("base_value", "pred_check")]
    out[num] = out[num].round(decimals)
    return out


def summary_table(res: dict, date_t: str, delta_t) -> pd.DataFrame:
    """Tóm tắt toàn vùng cho một (date_t, delta_t): trung bình giá trị đặc trưng, đóng góp trung bình, |đóng góp| trung bình."""
    rows = []
    for i, f in enumerate(res["features"]):
        rows.append({"date_t": date_t, "delta_t": float(delta_t), "feature": f, "label": FEATURE_LABELS.get(f, f),
                     "mean_value": float(res["values"][f].mean()), "mean_phi": float(res["phi"][:, i].mean()),
                     "mean_abs_phi": float(np.abs(res["phi"][:, i]).mean()), "n": int(len(res["phi"]))})
    return pd.DataFrame(rows)


def top_reasons(phi_row: dict, values_row: dict, mean_values: dict, k: int = 3, min_abs: float = 0.1) -> list:
    """Câu giải thích ngắn (tiếng Việt) cho một ô: các đặc trưng đẩy nóng/mát nhiều nhất. Dùng để kiểm thử logic trùng với frontend."""
    items = sorted(((f, p) for f, p in phi_row.items()), key=lambda x: -abs(x[1]))
    out = []
    for f, p in items[:k]:
        if abs(p) < min_abs:
            continue
        lab = FEATURE_LABELS.get(f, f)
        out.append(f"{lab} = {values_row[f]:.2f} (TB vùng {mean_values.get(f, float('nan')):.2f}) → {'+' if p > 0 else '−'}{abs(p):.2f} °C")
    return out
