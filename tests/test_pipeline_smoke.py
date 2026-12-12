"""Chạy CẢ CHUỖI Nhóm 1-3 trên dữ liệu giả (không GEE, không CSDL): dữ liệu giả → 11 → 13 → dữ liệu giả Nhóm 3 → 10b → 22 → 23 → 24 --dry_run.
Mục đích: bắt lỗi "script này sinh file mà script kia không đọc được" sau mỗi lần sửa. Chậm (~30-90 giây) nên đánh dấu `slow`."""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

pytestmark = pytest.mark.slow
ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
TESTS = ROOT / "tests"


def _run(args, cwd=SCRIPTS):
    r = subprocess.run([sys.executable, "-u", *map(str, args)], cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    assert r.returncode == 0, f"{args[0]} lỗi (mã {r.returncode}):\n{r.stdout[-2500:]}\n{r.stderr[-2500:]}"
    return r.stdout


@pytest.fixture(scope="module")
def fake(tmp_path_factory):
    d = tmp_path_factory.mktemp("data_fake")
    _run([TESTS / "make_fake_data.py", "--out", d, "--pts", 25])
    _run(["11_improved_models.py", "--data_dir", d, "--models", "xgb", "--variants", "anomaly:aug", "--min_leaf", 10, "--n_jobs", 2])
    _run(["13_uncertainty_delta_t.py", "--data_dir", d, "--no_plots", "--n_perm", 1, "--min_leaf", 10, "--min_cal", 50, "--n_jobs", 2])
    _run([TESTS / "make_fake_obs.py", "--data_dir", d])
    _run([TESTS / "make_fake_nhom3.py", "--data_dir", d, "--runs", 6, "--grid_pts", 400])
    _run(["10b_add_intervals_to_grid.py", "--data_dir", d, "--overwrite"])
    out22 = _run(["22_verify_forecasts.py", "--data_dir", d, "--no_fetch"])
    out23 = _run(["23_explain_shap.py", "--data_dir", d, "--latest", 2])
    return d, out22, out23


def test_luoi_v2_co_khoang_tin_cay(fake):
    d, _a, _b = fake
    g = pd.read_csv(sorted(d.glob("forecast_grid_v2_*.csv"))[-1])
    ok = g[g["has_data"].astype(str).str.lower().isin(["true", "1"])]
    assert len(ok) > 0 and {"LST_pred_v2", "LST_lo", "LST_hi"} <= set(g.columns)
    assert (ok["LST_lo"] <= ok["LST_pred_v2"] + 1e-6).all() and (ok["LST_pred_v2"] <= ok["LST_hi"] + 1e-6).all()
    assert (g.loc[~g.index.isin(ok.index), "LST_pred_v2"].isna()).all()     # ô không dữ liệu: KHÔNG có số dự báo bịa ra


def test_kiem_chung_22_ghi_bang_va_rmse_chay(fake):
    d, out22, _b = fake
    summ = pd.read_csv(d / "verification_summary.csv")
    assert len(summ) >= 3 and {"date_t", "date_obs", "obs_rank", "rmse", "rmse_persistence", "n_verified"} <= set(summ.columns)
    assert "status" in summ.columns and "skipped_low_obs" in set(summ.status)      # ngày ít quan sát được ghi nhận là bị bỏ, không được tính vào RMSE
    ok = summ[summ.status == "verified"]
    head = ok[ok.obs_rank == 1]
    assert len(head) >= 2 and head["rmse"].notna().all() and (head["n_verified"] > 0).all()
    assert summ.loc[summ.status != "verified", "rmse"].isna().all()
    assert (d / "verification_rolling.csv").exists()
    meta = json.loads((d / "verification_meta.json").read_text(encoding="utf-8"))
    assert meta["drift"]["status"] in {"ok", "watch", "retrain", "insufficient"}
    # chạy lại không thêm dòng mới (idempotent)
    n1 = len(summ)
    _run(["22_verify_forecasts.py", "--data_dir", d, "--no_fetch"])
    assert len(pd.read_csv(d / "verification_summary.csv")) == n1


def test_shap_23_cong_tinh_va_chi_cho_luoi_moi_nhat(fake):
    d, _a, out23 = fake
    files = sorted((d / "shap").glob("forecast_shap_*.csv.gz"))
    assert 1 <= len(files) <= 2                                             # --latest 2: không tính bù lưới cũ
    meta = json.loads((d / "shap_meta.json").read_text(encoding="utf-8"))
    assert "sai số cộng tính" in out23 or meta.get("max_additivity_error", 0) < 1e-3
    s = pd.read_csv(files[-1])
    phi = [c for c in s.columns if c.startswith("phi_")]
    assert len(phi) >= 5
    assert np.abs(s["base_value"] + s[phi].sum(axis=1) - s["pred_check"]).max() < 0.02   # cộng tính sau khi làm tròn 3 chữ số
    assert np.abs(s["pred_check"] - s["LST_pred_v2"]).max() < 0.05          # SHAP khớp đúng dự báo đã công bố trên lưới
    _run(["23_explain_shap.py", "--data_dir", d, "--latest", 2])
    assert len(sorted((d / "shap").glob("forecast_shap_*.csv.gz"))) == len(files)  # chạy lại không tính bù thêm lưới cũ


def test_xuat_24_dry_run_dung_so_dong(fake):
    d, _a, _b = fake
    out = _run(["24_export_to_postgis_nhom3.py", "--data_dir", d, "--dry_run"])
    assert "forecast_cells" in out and "forecast_verification" in out and "forecast_shap" in out
