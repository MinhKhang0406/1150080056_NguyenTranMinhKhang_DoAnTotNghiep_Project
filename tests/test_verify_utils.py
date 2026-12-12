"""verify_utils.py — lõi của vòng đối chiếu dự báo vs thực đo (22): ngày hợp lệ, hạng quan sát, ghép theo tọa độ, RMSE cuộn, cờ xuống cấp."""
import numpy as np
import pandas as pd
import pytest

import verify_utils as vu

DATES = ["2025-03-01", "2025-03-09", "2025-03-17", "2025-04-30"]


def test_ngay_va_cong_ngay():
    assert vu.days_between("2025-02-26", "2025-03-02") == 4          # qua ranh giới tháng, năm không nhuận
    assert vu.add_days("2024-02-27", 3) == "2024-03-01"               # năm nhuận
    assert vu.add_days("2025-03-01", -1) == "2025-02-28"


def test_next_observations_hang_va_tam_xa():
    out = vu.next_observations("2025-03-01", DATES, max_horizon_days=24)
    assert [(o["date_obs"], o["delta_actual"], o["obs_rank"]) for o in out] == [("2025-03-09", 8, 1), ("2025-03-17", 16, 2)]
    assert vu.next_observations("2025-03-01", DATES, 24, max_rank=1)[0]["date_obs"] == "2025-03-09"
    assert vu.next_observations("2025-03-17", DATES, 24) == []        # ảnh kế tiếp cách 44 ngày > tầm
    assert vu.next_observations("2025-04-30", DATES) == []            # ngày cuối: chưa có ảnh sau
    # chỉ lấy ngày SAU t (không tính chính t), bỏ trùng
    assert [o["date_obs"] for o in vu.next_observations("2025-03-09", DATES + ["2025-03-09"], 24)] == ["2025-03-17"]


def test_hang_dem_tren_tat_ca_ngay_hop_le_ke_ca_khi_ngay_dau_nam_ngoai_tam():
    out = vu.next_observations("2025-03-17", ["2025-04-30", "2025-05-05"], max_horizon_days=50)
    assert [(o["date_obs"], o["obs_rank"]) for o in out] == [("2025-04-30", 1), ("2025-05-05", 2)]


def test_ngay_hop_le_theo_dien_tich_giong_04(frame, build):
    dates = pd.DataFrame({"date": ["d1", "d2", "d3"], "status": ["ok", "ok", "error"]})
    lst = pd.concat([
        pd.DataFrame({"date": "d1", "point_id": frame.point_id, "LST_C": 30.0}),
        pd.DataFrame({"date": "d2", "point_id": frame[frame.district_idx == 0].point_id, "LST_C": 30.0}),   # chỉ quận 10 km2 -> ~0.9%
        pd.DataFrame({"date": "d3", "point_id": frame.point_id, "LST_C": 30.0}),                            # status != ok
    ])
    assert vu.valid_observation_dates(dates, lst, frame, 0.10) == ["d1"]
    # cùng tiêu chí với 04 (hai bản cài đặt không được lệch nhau)
    ref = build.valid_dates_table(dates[dates.status == "ok"], lst[lst.date != "d3"], frame, 0.10)
    assert vu.valid_observation_dates(dates, lst, frame, 0.10) == ref.loc[ref.valid, "date"].tolist()


def test_ghep_theo_toa_do_khong_theo_point_id():
    fc = pd.DataFrame({"point_id": [10, 11, 12], "lon": [106.123456, 106.2, 106.3], "lat": [10.1, 10.2, 10.3], "LST_pred": [30.0, 31.0, 32.0]})
    obs = pd.DataFrame({"point_id": [0, 1], "lon": [106.1234561, 106.3], "lat": [10.1000004, 10.3], "LST_C": [29.0, 33.0]})  # point_id khác hẳn; toạ độ lệch dưới 1e-5
    out, matched = vu.pair_forecast_with_obs(fc, obs)
    assert out["LST_obs"].tolist()[0] == 29.0 and np.isnan(out["LST_obs"].tolist()[1]) and out["LST_obs"].tolist()[2] == 33.0
    assert matched == pytest.approx(2 / 3)
    assert len(out) == len(fc)                                         # ghép trái: không nhân dòng


def test_error_metrics_va_skill():
    m = vu.error_metrics([30, 31, 32, 33], [31, 31, 31, 35])
    assert m["rmse"] == pytest.approx(np.sqrt((1 + 0 + 1 + 4) / 4)) and m["bias"] == pytest.approx(0.5) and m["n"] == 4
    assert vu.skill(1.0, 2.0) == pytest.approx(0.5)
    assert vu.skill(3.0, 2.0) == pytest.approx(-0.5)                   # kém hơn tham chiếu -> âm
    assert np.isnan(vu.skill(1.0, 0.0)) and np.isnan(vu.skill(None, 1.0))


def test_add_error_columns_dau_sai_so_va_do_phu_khoang():
    d = pd.DataFrame({"LST_obs": [30.0, 30.0, np.nan, 30.0], "LST_pred": [31.0, 28.0, 30.0, 30.0], "LST_lo": [29.0, 31.0, 28.0, np.nan], "LST_hi": [32.0, 33.0, 32.0, np.nan]})
    out = vu.add_error_columns(d)
    assert len(out) == 3                                                # bỏ ô không có quan sát (mây)
    assert out["error"].tolist() == [1.0, -2.0, 0.0]                    # dự báo − quan sát: dự báo cao hơn -> dương
    assert out["in_interval"].tolist()[:2] == [1.0, 0.0] and np.isnan(out["in_interval"].iloc[2])   # ô không có khoảng -> NaN, không tính là "ngoài"


def test_summarize_pairs_do_phu_quan_sat_va_baseline_cung_o():
    cells = pd.DataFrame({"LST_obs": [30.0, 32.0], "LST_pred": [30.5, 31.5], "LST_t": [28.0, 36.0], "LST_lo": [29.0, 30.0], "LST_hi": [31.0, 31.0]})
    s = vu.summarize_pairs(vu.add_error_columns(cells), n_forecast=10, nominal_coverage=0.9)
    assert s["n_verified"] == 2 and s["obs_coverage"] == pytest.approx(0.2)
    assert s["rmse"] == pytest.approx(0.5) and s["rmse_persistence"] == pytest.approx(np.sqrt((4 + 16) / 2))
    assert s["skill_vs_persistence"] == pytest.approx(1 - 0.5 / np.sqrt(10))
    assert s["coverage"] == pytest.approx(0.5)                          # ô 1 trong khoảng, ô 2 (32 > 31) ngoài


def _summary(rows):
    return pd.DataFrame(rows, columns=["date_t", "date_obs", "n_verified", "rmse", "rmse_persistence", "rmse_climatology", "coverage"])


def test_rolling_gop_theo_so_o_khong_lay_trung_binh_cac_rmse():
    s = _summary([("2025-01-01", "2025-01-09", 1000, 1.0, 2.0, 2.0, 0.9), ("2025-01-09", "2025-01-17", 10, 5.0, 2.0, 2.0, 0.5)])
    r = vu.rolling_pooled(s, window=2)
    pooled = np.sqrt((1000 * 1.0 + 10 * 25.0) / 1010)
    assert r["rolling_rmse"].iloc[1] == pytest.approx(pooled)
    assert pooled < (1.0 + 5.0) / 2                                     # lần ít ô (mây nhiều) không được tính ngang lần đủ ô
    assert r["rolling_coverage"].iloc[1] == pytest.approx((1000 * 0.9 + 10 * 0.5) / 1010)
    assert r["n_runs_in_window"].tolist() == [1, 2]
    assert r["cum_rmse"].iloc[1] == pytest.approx(pooled)


def test_rolling_cua_so_truot():
    s = _summary([(f"2025-01-{i:02d}", f"2025-02-{i:02d}", 100, float(i), 9.0, 9.0, 0.9) for i in range(1, 6)])
    r = vu.rolling_pooled(s, window=2)
    assert r["rolling_rmse"].iloc[4] == pytest.approx(np.sqrt((16 + 25) / 2))     # chỉ 2 lần gần nhất
    assert r["cum_rmse"].iloc[4] == pytest.approx(np.sqrt((1 + 4 + 9 + 16 + 25) / 5))
    with pytest.raises(ValueError):
        vu.rolling_pooled(s, window=0)


def _roll(rmse, pers, n_runs):
    return pd.DataFrame({"rolling_rmse": [rmse] * n_runs, "rolling_rmse_persistence": [pers] * n_runs})


@pytest.mark.parametrize("rmse,pers,runs,status", [
    (1.00, 2.0, 5, "ok"),
    (1.15, 2.0, 5, "ok"),          # đúng ngưỡng watch: chưa vượt (ratio > 1.15 mới báo)
    (1.20, 2.0, 5, "watch"),
    (1.31, 2.0, 5, "retrain"),
    (1.00, 0.9, 5, "retrain"),     # không còn thắng persistence -> huấn luyện lại, dù RMSE vẫn sát tham chiếu
    (3.00, 1.0, 2, "insufficient"),  # chưa đủ số lần kiểm chứng -> không kết luận
])
def test_drift_assessment_nguong(rmse, pers, runs, status):
    out = vu.drift_assessment(_roll(rmse, pers, runs), ref_rmse=1.0, watch=1.15, retrain=1.30, min_runs=3)
    assert out["status"] == status
    assert out["retrain_recommended"] == (status == "retrain")


def test_drift_khong_co_tham_chieu_chi_dua_vao_persistence():
    out = vu.drift_assessment(_roll(1.0, 2.0, 4), ref_rmse=None)
    assert out["status"] == "ok" and out["beats_persistence"] is True and np.isnan(out["ratio_vs_reference"])
    assert vu.drift_assessment(pd.DataFrame(columns=["rolling_rmse", "rolling_rmse_persistence"]), 1.0)["status"] == "insufficient"


def test_reference_rmse_chon_dung_dong():
    m = pd.DataFrame({"kind": ["baseline", "model", "model"], "model": ["Persistence", "CatBoost", "CatBoost"], "variant": ["-", "anomaly:aug", "anomaly:aug"],
                      "scenario": ["Thời gian", "Thời gian", "Không gian"], "rmse": [5.0, 1.7, 2.4]})
    assert vu.reference_rmse(m, "CatBoost", "anomaly:aug") == 1.7
    assert vu.reference_rmse(m, "CatBoost", "anomaly:aug", scenario="Không gian") == 2.4
    assert vu.reference_rmse(m, "XGBoost", "anomaly:aug") is None and vu.reference_rmse(None, "x", "y") is None


def test_pending_runs_va_tinh_idempotent():
    valid = ["2025-03-09", "2025-04-30"]
    runs = ["2025-03-01", "2025-03-09", "2025-04-30", "2025-05-02"]
    done = {("2025-03-01", "2025-03-09")}                               # lưới 03-01 đã chốt với ảnh 03-09
    pend = {p["date_t"]: p["status"] for p in vu.pending_runs(runs, valid, done)}
    assert "2025-03-01" not in pend                                     # đã chốt -> không xuất hiện lại (chạy lại không đổi kết quả)
    assert pend["2025-03-09"] == "expired"                              # ảnh kế tiếp là 04-30, cách 52 ngày > 24
    assert pend["2025-05-02"] == "waiting"                              # chưa có ảnh hợp lệ nào sau t
    assert vu.pending_runs(runs, valid, done) == vu.pending_runs(runs, valid, done)
