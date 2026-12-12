"""eval_utils.py — chỉ số, nhóm delta_t, walk-forward có purge, conformal theo nhóm delta_t, climatology (chỉ học từ Train)."""
import numpy as np
import pandas as pd
import pytest

from conftest import make_pairs


def test_metrics_khop_cong_thuc_tay(eu):
    y = np.array([30.0, 32.0, 34.0, 36.0])
    p = np.array([31.0, 31.0, 35.0, 38.0])      # sai số +1, -1, +1, +2
    m = eu.metrics(y, p)
    assert m["rmse"] == pytest.approx(np.sqrt((1 + 1 + 1 + 4) / 4))
    assert m["mae"] == pytest.approx(1.25) and m["bias"] == pytest.approx(0.75) and m["n"] == 4
    assert m["r2"] == pytest.approx(1 - 7 / 20)  # ss_tot = 20


def test_metrics_bo_nan_va_chuoi_qua_ngan(eu):
    m = eu.metrics([1.0, np.nan, 3.0], [1.0, 2.0, np.nan])
    assert m["n"] == 1 and np.isnan(m["rmse"])


def test_delta_bin_bien(eu):
    got = list(eu.delta_bin([1, 3, 3.5, 8, 9, 16, 16.5, 40, np.nan]))
    assert got == ["1-3", "1-3", "4-8", "4-8", "9-16", "9-16", ">16", ">16", None]


def test_conformal_quantile_huu_han_mau(eu):
    s = np.arange(1, 101, dtype=float)
    assert eu.conformal_quantile(s, 0.9) == 91.0          # phần tử thứ ceil(101 * 0.9) = 91
    assert eu.conformal_quantile(s[:5], 0.9) == 5.0       # n nhỏ: k bị chặn ở n -> lấy giá trị lớn nhất, không vượt
    assert np.isnan(eu.conformal_quantile([], 0.9))


def test_conformal_phu_dung_muc_danh_nghia_tren_du_lieu_trao_doi_duoc(eu):
    rng = np.random.default_rng(0)
    cal, new = np.abs(rng.normal(0, 1, 2000)), np.abs(rng.normal(0, 1, 20000))
    q = eu.conformal_quantile(cal, 0.9)
    assert (new <= q).mean() == pytest.approx(0.9, abs=0.02)


def test_fit_binned_conformal_nhom_thua_dung_gia_tri_than_trong(eu):
    rng = np.random.default_rng(1)
    delta = np.r_[np.full(500, 2.0), np.full(500, 6.0), np.full(10, 12.0)]       # nhóm 9-16 chỉ 10 mẫu < min_cal
    scores = np.r_[np.abs(rng.normal(0, 1, 500)), np.abs(rng.normal(0, 3, 500)), np.abs(rng.normal(0, 0.1, 10))]
    cfg = eu.fit_binned_conformal(scores, delta, coverage=0.9, min_cal=200)
    b = cfg["bins"]
    assert b["4-8"] > b["1-3"]                                   # delta xa hơn -> khoảng rộng hơn (dữ liệu thiết kế như vậy)
    assert b["9-16"] >= max(cfg["global"], b["4-8"])             # nhóm thưa KHÔNG được hẹp hơn nhóm gần hơn
    assert cfg["n"]["9-16"] == 10 and cfg["n"][">16"] == 0
    q = eu.lookup_q(cfg, [1, 5, 12, 30, np.nan])
    assert q[0] == b["1-3"] and q[1] == b["4-8"] and q[2] == b["9-16"] and q[3] == b[">16"] and q[4] == cfg["global"]


def test_walk_forward_purge_khong_ro_ri(eu):
    df = make_pairs(n_dates=40, n_pts=5, delta=8)
    splits = eu.purged_walk_forward_splits(df, n_splits=3)
    assert len(splits) == 3
    t, tn = pd.to_datetime(df["date_t"]).to_numpy(), pd.to_datetime(df["date_target"]).to_numpy()
    prev_val_end = None
    for tr, va in splits:
        assert not set(tr) & set(va)
        assert tn[tr].max() < t[va].min()                # NHÃN của train không chạm tới khối xác thực (purge)
        assert t[tr].max() < t[va].min()                 # xác thực luôn ở TƯƠNG LAI của train
        if prev_val_end is not None:
            assert t[va].min() > prev_val_end            # các khối xác thực nối tiếp, không chồng nhau
        prev_val_end = t[va].max()


def test_walk_forward_bao_loi_khi_qua_it_ngay(eu):
    with pytest.raises(SystemExit):
        eu.purged_walk_forward_splits(make_pairs(n_dates=1, n_pts=3), n_splits=3)


def test_climatology_chi_hoc_tu_train_va_khu_trung(eu):
    df = make_pairs(n_dates=30, n_pts=30, delta=8, seed=2)
    clim = eu.Climatology(min_n=5).fit(df)
    c = clim.lookup(df, "date_t")
    assert len(c) == len(df) and np.isfinite(c).all()
    # khí hậu tháng 1 phải xấp xỉ trung bình LST (t và nhãn) tháng 1 của Train
    jan = pd.to_datetime(df.date_t).dt.month == 1
    assert abs(c[jan.to_numpy()].mean() - df.loc[jan, "LST_t"].mean()) < 2.0
    # đơn vị chưa từng thấy (Test không gian) -> đường lùi theo (nhóm NDVI, tháng): vẫn ra số hữu hạn
    unseen = df.head(20).copy()
    unseen["ADM2_NAME"], unseen["ADM1_NAME"] = "Huyen Moi", "Tinh Moi"
    assert np.isfinite(clim.lookup(unseen, "date_t")).all()


def test_climatology_luu_doc_lai_cho_ket_qua_y_het(eu):
    df = make_pairs(n_dates=20, n_pts=20, seed=3)
    a = eu.Climatology(min_n=5).fit(df)
    b = eu.Climatology.from_dict(a.to_dict())
    assert np.allclose(a.lookup(df, "date_target"), b.lookup(df, "date_target"))


def test_variant_target_va_du_bao_nhat_quan(eu):
    df = make_pairs(n_dates=20, n_pts=20, seed=4)
    clim = eu.Climatology(min_n=5).fit(df)
    for text in ("absolute:base", "delta:base", "anomaly:aug"):
        v = eu.Variant.parse(text, clim)
        dfp = v.prepare(df)
        y = v.y(dfp)
        assert np.allclose(y + v.base(dfp), df["LST_target"])           # biến đổi target khả nghịch
        class Perfect:                                                    # mô hình "hoàn hảo" trên target đã biến đổi -> dự báo trả đúng LST gốc
            def predict(self, X): return y
        assert np.allclose(v.predict(Perfect(), dfp), df["LST_target"])
    with pytest.raises(ValueError):
        eu.Variant("khong_co", "base")
