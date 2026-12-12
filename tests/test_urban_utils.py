"""
KIỂM CHỨNG các hàm thống kê tự cài trong urban_utils.py (Gi*, FDR, Mann-Kendall, Theil-Sen) bằng thư viện độc lập
===================================================================================================================
Chạy:  python ../tests/test_urban_utils.py  hoặc  pytest tests/     (từ thư mục scripts/ hoặc gốc đồ án; cần esda, libpysal, scipy; pymannkendall là TUỲ CHỌN để đối chiếu thêm)

Mỗi mục in PASS/FAIL; thoát mã 1 nếu có mục FAIL.
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
sys.path.insert(0, os.getcwd())
import urban_utils as uu  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""))
    if not ok:
        FAILS.append(name)
        if "pytest" in sys.modules:  # chạy bằng pytest thì mục không đạt phải làm test thất bại
            raise AssertionError(f"{name} [{detail}]")


def test_gi_vs_esda():
    rng = np.random.default_rng(0)
    xy = rng.uniform(0, 30, (900, 2))
    x = rng.normal(30, 2, 900) + 3 * np.exp(-((xy[:, 0] - 10) ** 2 + (xy[:, 1] - 10) ** 2) / 20)
    for kind in ("radius", "knn"):
        W = uu.make_weights(xy, kind, k=12, radius_km=3.0)
        d = uu.verify_with_esda(x, W)
        check(f"Gi* khớp esda.G_Local(star=True) — trọng số {kind}", d is not None and d < 1e-8, f"max|dz|={d}")


def test_planted_hotspot():
    rng = np.random.default_rng(1)
    g = np.stack(np.meshgrid(np.arange(40.0), np.arange(40.0)), -1).reshape(-1, 2)  # lưới 1 km
    x = rng.normal(30, 1.0, len(g))
    inside = (np.abs(g[:, 0] - 10) < 4) & (np.abs(g[:, 1] - 10) < 4)
    cold = (np.abs(g[:, 0] - 30) < 4) & (np.abs(g[:, 1] - 30) < 4)
    x[inside] += 2.5
    x[cold] -= 2.5
    W = uu.radius_weights(g, 2.5)
    z, p = uu.gi_star(x, W)
    cls = uu.class_from_p(z, uu.fdr_bh(p))
    core = (np.abs(g[:, 0] - 10) < 2) & (np.abs(g[:, 1] - 10) < 2)
    corec = (np.abs(g[:, 0] - 30) < 2) & (np.abs(g[:, 1] - 30) < 2)
    far = (np.abs(g[:, 0] - 25) < 3) & (np.abs(g[:, 1] - 10) < 3)  # vùng không có gì
    check("Gi*: lõi cụm nóng cấy sẵn được gắn 'nóng' (>= 95% ô)", (cls[core] > 0).mean() >= 0.95, f"{(cls[core] > 0).mean():.0%}")
    check("Gi*: lõi cụm lạnh cấy sẵn được gắn 'lạnh' (>= 95% ô)", (cls[corec] < 0).mean() >= 0.95, f"{(cls[corec] < 0).mean():.0%}")
    check("Gi*: vùng trống không bị gắn nhãn nhiều (<= 10% sai)", (cls[far] != 0).mean() <= 0.10, f"{(cls[far] != 0).mean():.0%}")


def test_fdr():
    p = np.array([0.001, 0.008, 0.039, 0.041, 0.042, 0.06, 0.074, 0.205, 0.212, 0.216, np.nan])
    adj = uu.fdr_bh(p)
    m = 10
    srt = np.sort(p[:10])
    manual = np.minimum.accumulate((srt * m / np.arange(1, m + 1))[::-1])[::-1]
    check("FDR Benjamini-Hochberg khớp tính tay", np.allclose(adj[:10], manual) and np.isnan(adj[10]))


def test_mk_vs_pymk():
    try:
        import pymannkendall as pmk
    except Exception:  # noqa: BLE001
        print("SKIP đối chiếu pymannkendall (chưa cài: pip install pymannkendall)")
        return
    rng = np.random.default_rng(2)
    for tag, n, slope, ties in (("có xu hướng", 30, 0.05, False), ("không xu hướng", 25, 0.0, False), ("nhiều giá trị trùng", 28, 0.03, True)):
        t = np.arange(n, dtype=float)
        y = slope * t + rng.normal(0, 1.0, n)
        if ties:
            y = np.round(y)
        r = uu.mk_sen(t, y)
        o = pmk.original_test(y)
        check(f"Mann-Kendall [{tag}]: z và p khớp pymannkendall", abs(r["z"] - o.z) < 1e-9 and abs(r["p"] - o.p) < 1e-9, f"z {r['z']:.4f} vs {o.z:.4f}")
        check(f"Theil-Sen [{tag}]: độ dốc khớp pymannkendall", abs(r["sen_slope"] - o.slope) < 1e-9, f"{r['sen_slope']:.5f} vs {o.slope:.5f}")
        check(f"Theil-Sen [{tag}]: CI chứa độ dốc", r["ci_lo"] <= r["sen_slope"] <= r["ci_hi"])
    # theo mùa: chuỗi tháng đủ 8 năm, có chu kỳ mùa mạnh + xu hướng
    yrs, months = np.meshgrid(np.arange(8), np.arange(1, 13), indexing="ij")
    seas = 4 * np.sin(2 * np.pi * months / 12)
    y = 0.08 * yrs + seas + rng.normal(0, 0.6, yrs.shape)
    r = uu.seasonal_mk_sen(months.ravel(), 2019.0 + yrs.ravel(), y.ravel(), min_per_season=3, min_seasons=3)
    o = pmk.seasonal_test(y.ravel(), period=12)
    check("Mann-Kendall theo mùa: z và p khớp pymannkendall.seasonal_test", abs(r["z"] - o.z) < 1e-9 and abs(r["p"] - o.p) < 1e-9, f"z {r['z']:.4f} vs {o.z:.4f}")
    check("Mann-Kendall theo mùa: độ dốc Sen quanh 0.08 °C/năm", abs(r["sen_slope"] - 0.08) < 0.04, f"{r['sen_slope']:.3f}")


def test_sen_vs_scipy():
    from scipy.stats import theilslopes

    rng = np.random.default_rng(3)
    t = np.arange(40, dtype=float)
    y = 0.1 * t + rng.normal(0, 1, 40)
    r = uu.mk_sen(t, y)
    s = theilslopes(y, t)
    check("Theil-Sen khớp scipy.stats.theilslopes (độ dốc)", abs(r["sen_slope"] - s[0]) < 1e-12)
    check("Khoảng tin cậy Sen cùng cỡ với scipy (chênh < 50%)", abs((r["ci_hi"] - r["ci_lo"]) - (s[3] - s[2])) < 0.5 * (s[3] - s[2]), f"{r['ci_hi'] - r['ci_lo']:.4f} vs {s[3] - s[2]:.4f}")


def test_mk_null_rate():
    rng = np.random.default_rng(4)
    ps = [uu.mk_sen(np.arange(30.0), rng.normal(size=30))["p"] for _ in range(400)]
    rate = float(np.mean(np.array(ps) < 0.05))
    check("Mann-Kendall: tỉ lệ dương tính giả ở chuỗi ngẫu nhiên ≈ 5%", 0.02 <= rate <= 0.09, f"{rate:.1%}")


if __name__ == "__main__":
    test_gi_vs_esda()
    test_planted_hotspot()
    test_fdr()
    test_mk_vs_pymk()
    test_sen_vs_scipy()
    test_mk_null_rate()
    print("\n" + ("TẤT CẢ ĐẠT" if not FAILS else f"CÓ {len(FAILS)} MỤC KHÔNG ĐẠT: {FAILS}"))
    sys.exit(1 if FAILS else 0)
