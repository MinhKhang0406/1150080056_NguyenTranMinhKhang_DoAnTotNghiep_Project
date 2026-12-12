"""Cấu hình chung cho pytest: đưa scripts/ vào sys.path, các fixture dữ liệu nhỏ dựng trong bộ nhớ (KHÔNG cần Earth Engine/CSDL).

Chạy:
    pip install -r requirements-dev.txt
    pytest                 # tất cả (kể cả test chậm ~1-2 phút dựng dữ liệu giả)
    pytest -m "not slow"   # nhanh (vài giây - vài chục giây)
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


def pytest_configure(config):
    config.addinivalue_line("markers", "slow: dựng dữ liệu giả + chạy cả chuỗi script (vài chục giây - vài phút)")


@pytest.fixture(scope="session")
def scripts_dir():
    return SCRIPTS


@pytest.fixture(scope="session")
def uu():
    import urban_utils
    return urban_utils


@pytest.fixture(scope="session")
def build():
    """Module 04_build_dataset.py (tên bắt đầu bằng số nên phải nạp bằng importlib)."""
    import urban_utils
    return urban_utils.load_script("04_build_dataset.py", "build_dataset")


@pytest.fixture(scope="session")
def m07():
    import urban_utils
    return urban_utils.load_script("07_compute_suhii.py", "compute_suhii")


@pytest.fixture(scope="session")
def p03():
    import urban_utils
    return urban_utils.load_script("03_prepare_features.py", "prepare_features_t")


@pytest.fixture(scope="session")
def eu():
    import eval_utils
    return eval_utils


# ---------------------------------------------------------------------------------------------------------------- dữ liệu mẫu
DISTRICTS = [  # (ADM1, ADM2, diện tích km2) — diện tích chênh nhau 100 lần như quận lõi vs huyện lớn
    ("TP Ho Chi Minh", "Quan 1", 10.0),
    ("TP Ho Chi Minh", "Cu Chi", 100.0),
    ("Binh Duong", "Dau Tieng", 1000.0),
]


def make_frame(n_per: int = 4) -> pd.DataFrame:
    """Khung lấy mẫu nhỏ: 3 quận x n_per điểm, cột đúng như 04 (FRAME_COLS)."""
    rows, pid = [], 0
    for di, (a1, a2, area) in enumerate(DISTRICTS):
        for k in range(n_per):
            rows.append({"point_id": pid, "lon": 106.6 + 0.01 * pid, "lat": 10.7 + 0.01 * di, "district_idx": di,
                         "ADM1_NAME": a1, "ADM2_NAME": a2, "district_area_km2": area})
            pid += 1
    return pd.DataFrame(rows)


@pytest.fixture()
def frame():
    return make_frame(4)


def make_pairs(n_dates: int = 30, n_pts: int = 40, delta: int = 8, start: str = "2022-01-01", seed: int = 0) -> pd.DataFrame:
    """Bảng (t, nhãn ở t+delta) nhỏ có đủ cột mô hình dùng (FEATURE_COLS + LST_target + định danh). LST phụ thuộc đặc trưng nên mô hình học được."""
    rng = np.random.default_rng(seed)
    dates = pd.date_range(start, periods=n_dates, freq=f"{delta}D")
    rows = []
    for d in dates:
        seas = 3.0 * np.sin(2 * np.pi * d.dayofyear / 365.0)
        for pid in range(n_pts):
            di = pid % 3
            ndvi = np.clip(rng.normal(0.5 - 0.15 * (di == 0), 0.12), 0.05, 0.9)
            ndbi = np.clip(rng.normal(0.1 + 0.2 * (di == 0), 0.08), -0.3, 0.6)
            ndwi = rng.normal(-0.2, 0.05)
            temp = 28 + seas + rng.normal(0, 0.8)
            lst_t = 30 + seas + 5 * (0.5 - ndvi) + rng.normal(0, 0.6)
            rows.append({
                "point_id": pid, "lon": 106.6 + 0.01 * pid, "lat": 10.7 + 0.01 * di, "date_t": d.strftime("%Y-%m-%d"),
                "date_target": (d + pd.Timedelta(days=delta)).strftime("%Y-%m-%d"), "ADM1_NAME": DISTRICTS[di][0], "ADM2_NAME": DISTRICTS[di][1],
                "district_area_km2": DISTRICTS[di][2], "LST_t": lst_t, "NDVI": ndvi, "NDBI": ndbi, "NDWI": ndwi, "Temp_2m": temp,
                "Precip": max(0.0, rng.normal(2, 2)), "Humidity": rng.normal(75, 8), "Wind": abs(rng.normal(3, 1)), "Solar": rng.normal(600, 80),
                "delta_t": float(delta), "era5_dt_min": 20.0, "s2_n_img": 1, "st_unc_t": 1.5, "st_unc_target": 1.5,
                "LST_target": 0.0, "moran_outlier": False,
            })
    df = pd.DataFrame(rows)
    df["LST_target"] = (0.6 * df["LST_t"] + 0.4 * df["Temp_2m"] + 4 * (0.5 - df["NDVI"]) + rng.normal(0, 0.4, len(df)))
    return df
