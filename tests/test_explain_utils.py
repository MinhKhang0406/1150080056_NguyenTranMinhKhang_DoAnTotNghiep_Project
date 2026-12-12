"""explain_utils.py — SHAP chính xác (TreeSHAP): tính cộng tính base + Σφ = dự báo, cho cả 4 họ mô hình và 3 kiểu target."""
import numpy as np
import pandas as pd
import pytest

import explain_utils as xu
from conftest import make_pairs


@pytest.fixture(scope="module")
def data():
    return make_pairs(n_dates=20, n_pts=45, delta=8, seed=5)


def _bundle(eu, df, key, variant_text):
    clim = eu.Climatology(min_n=5).fit(df)
    v = eu.Variant.parse(variant_text, clim)
    dfp = v.prepare(df)
    X, y = dfp[v.features], v.y(dfp)
    cut = int(len(df) * 0.8)
    model, _n, _t = eu.fit_model(key, X.iloc[:cut], y[:cut], X.iloc[cut:], y[cut:], n_jobs=1, max_estimators=30, rf_trees=15, min_leaf=5, es_rounds=10)
    return eu.make_bundle(model, v, key)


@pytest.mark.parametrize("key", ["xgb", "lgbm", "cat", "rf"])
@pytest.mark.parametrize("variant", ["absolute:base", "anomaly:aug"])
def test_shap_cong_tinh(eu, data, key, variant):
    b = _bundle(eu, data, key, variant)
    sample = data.sample(80, random_state=0)
    res = xu.explain(b, sample)
    assert res["phi"].shape == (80, len(b["features"]))
    assert xu.additivity_error(res) < 1e-3                       # °C: base_value + Σφ trùng dự báo của mô hình
    assert np.allclose(res["pred"], eu.predict_bundle(b, sample), atol=1e-3)   # và trùng đường dự báo chính thức (predict_bundle) dùng cho lưới 10b
    assert res["base_kind"] == variant.split(":")[0]


def test_shap_feature_khong_anh_huong_co_phi_bang_0(eu, data):
    d = data.copy()
    d["Wind"] = 3.0                                              # hằng số -> mô hình không thể tách theo Wind
    b = _bundle(eu, d, "xgb", "absolute:base")
    res = xu.explain(b, d.head(50))
    i = res["features"].index("Wind")
    assert np.abs(res["phi"][:, i]).max() < 1e-6


def test_shap_dau_dong_gop_hop_ly(eu, data):
    b = _bundle(eu, data, "xgb", "absolute:base")
    res = xu.explain(b, data.sample(300, random_state=1))
    i_ndvi = res["features"].index("NDVI")
    # LST_target giảm theo NDVI (−4·NDVI): NDVI cao hơn trung bình -> đóng góp ÂM (mát hơn)
    ndvi = res["values"]["NDVI"].to_numpy()
    assert np.corrcoef(ndvi, res["phi"][:, i_ndvi])[0, 1] < -0.5


def test_to_frame_va_summary_table(eu, data):
    b = _bundle(eu, data, "lgbm", "absolute:base")
    s = data.head(30)
    res = xu.explain(b, s)
    fr = xu.to_frame(res, s[["point_id", "date_t", "delta_t"]])
    assert len(fr) == 30 and "base_value" in fr and "pred_check" in fr
    for f in res["features"]:
        assert f"phi_{f}" in fr and f"val_{f}" in fr
    # cộng tính còn đúng SAU khi làm tròn 3 chữ số để lưu (sai số làm tròn tối đa ~ (F+1)·0.0005)
    phi_cols = [c for c in fr if c.startswith("phi_")]
    assert np.abs(fr["base_value"] + fr[phi_cols].sum(axis=1) - fr["pred_check"]).max() < 0.01
    st = xu.summary_table(res, "2025-01-01", 8)
    assert set(st.feature) == set(res["features"]) and (st.n == 30).all()
    assert st.mean_abs_phi.ge(st.mean_phi.abs() - 1e-12).all()   # |trung bình| <= trung bình của |.|


def test_top_reasons_sap_theo_do_lon_va_bo_phan_qua_nho():
    phi = {"NDVI": -1.2, "Temp_2m": 0.5, "Wind": 0.02, "Solar": -0.3}
    vals = {"NDVI": 0.15, "Temp_2m": 31.0, "Wind": 2.0, "Solar": 500.0}
    mean = {"NDVI": 0.45, "Temp_2m": 29.0, "Wind": 2.1, "Solar": 520.0}
    out = xu.top_reasons(phi, vals, mean, k=3, min_abs=0.1)
    assert len(out) == 3 and "NDVI" in out[0] and "−1.20" in out[0]
    assert "+0.50" in out[1] and not any("Wind" in o or "gió" in o for o in out)   # |φ| < 0.1 bị bỏ


def test_shap_xgboost_dung_som_van_cong_tinh(eu, data):
    """Hồi quy: Booster.predict mặc định dùng TẤT CẢ cây còn model.predict chỉ dùng đến best_iteration -> SHAP từng lệch 0.1-1 °C khi early stopping."""
    clim = eu.Climatology(min_n=5).fit(data)
    v = eu.Variant.parse("absolute:base", clim)
    dfp = v.prepare(data)
    X, y = dfp[v.features], v.y(dfp)
    cut = int(len(data) * 0.8)
    model, _n, _t = eu.fit_model("xgb", X.iloc[:cut], y[:cut], X.iloc[cut:], y[cut:], n_jobs=1, max_estimators=400, min_leaf=5, es_rounds=5)
    assert model.best_iteration + 1 < model.get_booster().num_boosted_rounds(), "điều kiện thử: early stopping phải thật sự dừng sớm"
    res = xu.explain(eu.make_bundle(model, v, "xgb"), data.sample(200, random_state=2))
    assert xu.additivity_error(res) < 1e-3
