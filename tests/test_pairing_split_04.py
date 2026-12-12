"""04_build_dataset.py — ghép cặp (t, ngày hợp lệ kế tiếp), độ phủ theo DIỆN TÍCH, chia tập có purge. Không cần GEE."""
from argparse import Namespace

import numpy as np
import pandas as pd
import pytest

from conftest import make_frame

D1, D2, D3, D4 = "2025-01-05", "2025-01-13", "2025-01-21", "2025-01-29"


# ------------------------------------------------------------------------------------------------ độ phủ + ngày hợp lệ
def test_frame_weights_theo_dien_tich(build, frame):
    w = build.frame_weights(frame)
    assert w.sum() == pytest.approx(frame.drop_duplicates("district_idx")["district_area_km2"].sum())  # tổng = tổng diện tích
    assert w.loc[frame.loc[frame.district_idx == 2, "point_id"]].iloc[0] == pytest.approx(1000 / 4)    # diện tích quận / số điểm quận


def test_do_phu_tinh_theo_dien_tich_khong_theo_so_diem(build, frame):
    # ngày chỉ có 4 điểm của quận NHỎ NHẤT (10 km2): theo số điểm = 33% nhưng theo diện tích chỉ ~0.9%
    small = frame[frame.district_idx == 0]
    lst = pd.DataFrame({"date": D1, "point_id": small.point_id, "LST_C": 30.0})
    cov = build.compute_date_coverage(lst, frame)
    assert cov.loc[D1] == pytest.approx(10 / 1110)
    assert cov.loc[D1] < 0.10 < len(small) / len(frame)


def test_valid_dates_table_va_cap_lien_ke(build, frame):
    dates = pd.DataFrame({"date": [D1, D2, D3, D4], "status": "ok"})
    parts = [pd.DataFrame({"date": d, "point_id": frame.point_id, "LST_C": 30.0}) for d in (D1, D2, D4)]
    parts.append(pd.DataFrame({"date": D3, "point_id": frame[frame.district_idx == 0].point_id, "LST_C": 30.0}))  # ngày D3: độ phủ ~0.9%
    tbl = build.valid_dates_table(dates, pd.concat(parts), frame, 0.10)
    assert tbl.set_index("date")["valid"].to_dict() == {D1: True, D2: True, D3: False, D4: True}
    vd = tbl.loc[tbl.valid, "date"].tolist()
    assert build.pairs_from_valid(vd) == [(D1, D2), (D2, D4)]  # cặp (D2, D4) BỎ QUA ngày D3 không hợp lệ
    assert build.pairs_from_valid([D1]) == [] and build.pairs_from_valid([]) == []


# ------------------------------------------------------------------------------------------------ run_stage_pair
def _write_caches(path, frame, *, era5_dt_bad_date=None, fwd_eff=None, drop_point_at=None):
    """Cache LST/features tối thiểu: 4 ngày; D3 chỉ phủ quận nhỏ (không hợp lệ). LST = 20 + chỉ số ngày + point_id/100 để dễ kiểm nhãn."""
    day_idx = {D1: 0, D2: 1, D3: 2, D4: 3}
    lst_rows, feat_rows = [], []
    for d, k in day_idx.items():
        pts = frame if d != D3 else frame[frame.district_idx == 0]
        for pid in pts.point_id:
            if drop_point_at and d == drop_point_at[0] and pid == drop_point_at[1]:
                continue
            lst_rows.append({"date": d, "point_id": pid, "LST_C": 20 + k + pid / 100, "ST_UNC_K": 1.5})
        for pid in frame.point_id:
            feat_rows.append({"date": d, "point_id": pid, "NDVI": 0.4, "NDBI": 0.1, "NDWI": -0.2, "s2_n_img": 1, "Temp_2m": 28.0, "Precip": 0.0,
                              "Humidity": 70.0, "Wind": 2.0, "Solar": 500.0, "era5_dt_min": 90.0 if d == era5_dt_bad_date else 20.0})
    pd.DataFrame(lst_rows).to_csv(path / "cache_lst.csv", index=False)
    pd.DataFrame([{"date": d, "t_utc_ms": 0, "n_valid": 0, "n_frame": len(frame), "status": "ok", "msg": ""} for d in day_idx]).to_csv(path / "cache_lst_dates.csv", index=False)
    pd.DataFrame(feat_rows).to_csv(path / "cache_feat.csv", index=False)
    fe = fwd_eff or {}
    pd.DataFrame([{"date": d, "status": "ok", "fwd_eff": fe.get(d, 0), "n_points": len(frame), "n_complete": len(frame), "era5_dt_min": 20, "s2_n_img": 1, "msg": ""}
                  for d in day_idx]).to_csv(path / "cache_feat_dates.csv", index=False)


def _pair(build, tmp_path, frame, max_delta_t=0, **kw):
    _write_caches(tmp_path, frame, **kw)
    build.run_stage_pair(Namespace(outdir=str(tmp_path), min_valid_frac=0.10, max_delta_t=max_delta_t, no_moran=True), frame)
    return pd.read_csv(tmp_path / "raw_dataset.csv")


def test_pair_nhan_la_ngay_hop_le_ke_tiep_khong_phai_ngay_lich_ke_tiep(build, tmp_path, frame):
    raw = _pair(build, tmp_path, frame)
    assert set(raw.date_t) == {D1, D2}                       # D4 là ngày cuối chuỗi -> không có nhãn; D3 không hợp lệ -> không làm t
    a = raw[raw.date_t == D1]
    b = raw[raw.date_t == D2]
    assert (a.date_target == D2).all() and (a.delta_t == 8).all()
    assert (b.date_target == D4).all() and (b.delta_t == 16).all()  # nhảy qua D3
    # nhãn = LST tại ngày nhãn, LST_t = LST tại t, đúng từng điểm
    assert np.allclose(b.LST_target, 20 + 3 + b.point_id / 100)
    assert np.allclose(b.LST_t, 20 + 1 + b.point_id / 100)
    assert len(a) == len(frame) and len(b) == len(frame)
    assert not raw.duplicated(["point_id", "date_t"]).any()


def test_pair_max_delta_t_loai_cap_xa(build, tmp_path, frame):
    raw = _pair(build, tmp_path, frame, max_delta_t=8)
    assert set(raw.date_t) == {D1}                           # cặp 16 ngày bị loại


def test_pair_diem_thieu_o_ngay_nhan_bi_bo(build, tmp_path, frame):
    raw = _pair(build, tmp_path, frame, drop_point_at=(D4, 3))
    b = raw[raw.date_t == D2]
    assert 3 not in set(b.point_id) and len(b) == len(frame) - 1   # mây che điểm 3 ở ngày nhãn
    assert 3 in set(raw[raw.date_t == D1].point_id)                # nhưng cặp khác vẫn giữ điểm đó


def test_pair_loai_era5_lech_gio_qua_60_phut(build, tmp_path, frame):
    raw = _pair(build, tmp_path, frame, era5_dt_bad_date=D2)
    assert set(raw.date_t) == {D1}                           # t = D2 có era5_dt_min = 90 > 60


def test_pair_bo_cap_khi_cua_so_sentinel_nhin_sau_qua_xa(build, tmp_path, frame):
    raw = _pair(build, tmp_path, frame, fwd_eff={D2: 10})    # D2: nhìn sau 10 ngày, delta_t = 16 cho phép tới 15 -> GIỮ
    assert set(raw.date_t) == {D1, D2}
    raw = _pair(build, tmp_path, frame, fwd_eff={D1: 10})    # D1: delta_t = 8 -> cho phép tối đa 7 ngày; 10 > 7 -> bỏ (rò rỉ thông tin tương lai)
    assert set(raw.date_t) == {D2}


# ------------------------------------------------------------------------------------------------ chia tập + purge
def _raw_for_split(build, rows):
    """rows: list (date_t, date_target, ADM2_NAME). Mỗi dòng đủ cột RAW_HEADER_COLS."""
    out = []
    for i, (t, tn, adm2) in enumerate(rows):
        r = {c: 0.0 for c in build.RAW_HEADER_COLS}
        r.update(point_id=i, lon=106.0 + i * 1e-3, lat=10.0, date_t=t, date_target=tn, district_idx=0, ADM1_NAME="TP Ho Chi Minh", ADM2_NAME=adm2,
                 district_area_km2=100.0, delta_t=float((pd.Timestamp(tn) - pd.Timestamp(t)).days), moran_outlier=False)
        out.append(r)
    return pd.DataFrame(out, columns=build.RAW_HEADER_COLS)


def test_split_purge_va_khong_ro_ri(build, tmp_path):
    rows = [
        ("2022-06-01", "2022-06-09", "Quan 1"),   # train
        ("2023-05-01", "2023-05-09", "Quan 1"),   # train
        ("2023-12-28", "2024-01-05", "Quan 1"),   # t thuộc 2023, nhãn 2024 -> KHÔNG train/val/test (purge)
        ("2024-03-01", "2024-03-09", "Quan 1"),   # val
        ("2024-12-28", "2025-01-05", "Quan 1"),   # t 2024, nhãn 2025 -> purge
        ("2025-02-01", "2025-02-09", "Quan 1"),   # test thời gian
        ("2022-07-01", "2022-07-09", "Cần Giờ"),  # quận không gian: vào test_spatial dù ngày nào, kể cả tên có dấu
        ("2025-03-01", "2025-03-09", "Can Gio"),
    ]
    raw_path = tmp_path / "raw_dataset.csv"
    _raw_for_split(build, rows).to_csv(raw_path, index=False)
    build.split_dataset(str(raw_path), str(tmp_path), ["Can Gio"])
    tr, va, te, sp = (pd.read_csv(tmp_path / f) for f in ("train.csv", "val.csv", "test_temporal.csv", "test_spatial.csv"))
    assert sorted(tr.date_t) == ["2022-06-01", "2023-05-01"]
    assert list(va.date_t) == ["2024-03-01"]
    assert list(te.date_t) == ["2025-02-01"]
    assert sorted(sp.date_t) == ["2022-07-01", "2025-03-01"] and set(sp.ADM2_NAME) == {"Cần Giờ", "Can Gio"}
    # hai dòng bị purge không xuất hiện ở đâu cả
    all_t = set(tr.date_t) | set(va.date_t) | set(te.date_t) | set(sp.date_t)
    assert "2023-12-28" not in all_t and "2024-12-28" not in all_t
    # bất biến chống rò rỉ giữa các tập thời gian
    assert tr.date_target.max() < va.date_t.min() and va.date_target.max() < te.date_t.min()
    assert not ({"Cần Giờ", "Can Gio"} & (set(tr.ADM2_NAME) | set(va.ADM2_NAME) | set(te.ADM2_NAME)))  # quận spatial không lọt vào tập thời gian
    summ = pd.read_csv(tmp_path / "split_summary.csv").set_index("tap")
    assert summ.loc["Train", "n_dong"] == 2 and summ.loc["Test không gian", "n_dong"] == 2


def test_split_bao_loi_khi_thieu_cot_hoac_rong(build, tmp_path):
    p = tmp_path / "raw_dataset.csv"
    _raw_for_split(build, []).to_csv(p, index=False)
    with pytest.raises(SystemExit):
        build.split_dataset(str(p), str(tmp_path), ["Can Gio"])
    pd.DataFrame({"a": [1]}).to_csv(p, index=False)
    with pytest.raises(SystemExit):
        build.split_dataset(str(p), str(tmp_path), ["Can Gio"])
