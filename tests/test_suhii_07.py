"""07_compute_suhii.py — SUHII theo ngày, trung bình có trọng số DIỆN TÍCH quận (không theo số điểm lấy mẫu)."""
import numpy as np
import pandas as pd
import pytest


def _obs(date, spec):
    """spec: list (district_idx, area_km2, [(surface, LST, n_points), ...]). surface: 'urban' | 'veg' | 'water'."""
    surf = {"urban": dict(NDVI=0.1, NDBI=0.3, NDWI=-0.2), "veg": dict(NDVI=0.7, NDBI=-0.1, NDWI=-0.3), "water": dict(NDVI=0.0, NDBI=-0.2, NDWI=0.4)}
    rows, pid = [], 0
    for di, area, groups in spec:
        for kind, lst, n in groups:
            for _ in range(n):
                rows.append({"date_t": date, "point_id": pid, "LST": lst, "district_idx": di, "ADM2_NAME": f"Q{di}", "district_area_km2": area, **surf[kind]})
                pid += 1
    return pd.DataFrame(rows)


A = (0, 300.0, [("urban", 38.0, 5), ("veg", 32.0, 5)])   # quận lớn (300 km2): đô thị 38, thực vật 32
B = (1, 100.0, [("urban", 40.0, 5), ("veg", 30.0, 5)])   # quận nhỏ (100 km2): đô thị 40, thực vật 30


def test_suhii_trong_so_dien_tich(m07):
    out = m07.compute_suhii_by_date(_obs("2025-01-15", [A, B]), min_n=5)
    r = out.iloc[0]
    # trọng số điểm = diện tích quận / số điểm quận: A 30 / điểm, B 10 / điểm
    assert r.lst_urban_mean == pytest.approx((5 * 30 * 38 + 5 * 10 * 40) / (5 * 30 + 5 * 10))   # 38.5
    assert r.lst_rural_mean == pytest.approx((5 * 30 * 32 + 5 * 10 * 30) / (5 * 30 + 5 * 10))    # 31.5
    assert r.suhii == pytest.approx(7.0)
    assert r.suhii != pytest.approx(8.0)  # trung bình KHÔNG trọng số (39 - 31) sẽ ra 8: sai khi diện tích các quận chênh nhau
    assert (r.n_urban, r.n_veg, r.n_districts_urban) == (10, 10, 2)
    assert r.season == "Mùa khô"


def test_suhii_loai_ngay_thieu_nhom_hoac_it_diem(m07):
    ok = _obs("2025-07-01", [A, B])
    few = _obs("2025-07-09", [(0, 300.0, [("urban", 38.0, 3), ("veg", 32.0, 8)])])        # 3 điểm đô thị < min_n
    no_veg = _obs("2025-07-17", [(0, 300.0, [("urban", 38.0, 9)])])                       # thiếu hẳn nhóm thực vật
    out = m07.compute_suhii_by_date(pd.concat([ok, few, no_veg]), min_n=5)
    assert list(out.date_t) == ["2025-07-01"]       # không nội suy ngày thiếu số liệu
    assert out.iloc[0].season == "Mùa mưa"


def test_suhii_mat_nuoc_khong_tinh_vao_nong_thon_nhung_co_cot_rieng(m07):
    spec = [(0, 300.0, [("urban", 38.0, 5), ("veg", 32.0, 5), ("water", 28.0, 5)])]
    r = m07.compute_suhii_by_date(_obs("2025-01-15", spec), min_n=5).iloc[0]
    assert r.suhii == pytest.approx(6.0)                                           # 38 - 32
    assert r.lst_rural_incl_water_mean == pytest.approx((32 * 5 + 28 * 5) / 10)    # 30 (cùng trọng số)
    assert r.suhii_incl_water == pytest.approx(8.0)
    assert r.n_water == 5


def test_suhii_rong_tra_dung_cot(m07):
    out = m07.compute_suhii_by_date(_obs("2025-01-15", [(0, 10.0, [("urban", 38.0, 2), ("veg", 32.0, 2)])]), min_n=5)
    assert len(out) == 0 and list(out.columns) == list(m07.OUT_COLS)
