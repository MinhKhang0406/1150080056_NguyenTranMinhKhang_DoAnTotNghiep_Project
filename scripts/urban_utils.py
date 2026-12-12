"""
urban_utils.py — MODULE DÙNG CHUNG cho nhóm 2 "Phân tích đô thị" (17 → 21)
===========================================================================
Không chạy trực tiếp. Gồm:

  * Nạp 03/07 của đồ án (kể cả khi `import ee` bị chặn — thay bằng module giả chỉ để các hàm KHÔNG dùng GEE chạy được).
  * Getis-Ord Gi* giải tích (Ord & Getis 1995; công thức giống ArcGIS 'Hot Spot Analysis') trên trọng số khoảng cách nhị phân
    có tự thân (star), hiệu chỉnh FDR Benjamini-Hochberg, lớp hotspot 90/95/99%.
  * Mann-Kendall (thường và theo mùa — Hirsch & Slack 1984), độ dốc Theil-Sen có khoảng tin cậy (Gilbert 1987).
  * Nạp lưới dự báo (forecast_grid_*.csv của 10, ưu tiên bản v2 của 10b) và quan sát LST (qua 07).
  * Vẽ bản đồ điểm dùng chung.

Quy ước giữ nguyên: mùa mưa = tháng 5-11, mùa khô = tháng 12-4 (classify_season của 03). Mùa khô của 'năm mùa' Y gồm
tháng 12 của năm Y-1 đến tháng 4 của năm Y.
"""

import glob
import importlib.util
import os
import re
import sys
import types

import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
from scipy.spatial import cKDTree
from scipy.stats import norm

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))


# ---------------------------------------------------------------------
# NẠP 03 / 07 CỦA ĐỒ ÁN (chịu được `import ee` bị chặn)
# ---------------------------------------------------------------------

class _EEStub(types.ModuleType):
    """Module `ee` giả: mọi thuộc tính/lời gọi trả về chính nó. CHỈ để 03/07 import được; nhóm 2 không bao giờ gọi GEE."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return self

    def __call__(self, *a, **k):
        return self


def ensure_ee() -> bool:
    """True nếu `import ee` thật chạy được; ngược lại cài module giả vào sys.modules và trả False (in cảnh báo một lần)."""
    try:
        import ee  # noqa: F401

        return not isinstance(sys.modules.get("ee"), _EEStub)
    except Exception as e:  # noqa: BLE001  (vd Windows Application Control chặn DLL -> ImportError)
        if not isinstance(sys.modules.get("ee"), _EEStub):
            print(f"⚠️  Không import được earthengine-api ({type(e).__name__}: {str(e)[:80]}) — dùng module giả; nhóm 2 không cần GEE.")
            sys.modules["ee"] = _EEStub("ee")
        return False


_cache = {}


def load_script(fname: str, alias: str):
    """Nạp một script của đồ án (ngang hàng thư mục này) thành module; kết quả được nhớ lại."""
    if alias in _cache:
        return _cache[alias]
    ensure_ee()
    path = os.path.join(_THIS_DIR, fname)
    if not os.path.exists(path):
        raise SystemExit(f"❌ Không thấy {fname} trong {_THIS_DIR} — chép các script nhóm 2 vào CÙNG thư mục scripts/ của đồ án.")
    spec = importlib.util.spec_from_file_location(alias, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _cache[alias] = mod
    return mod


def p03():
    return load_script("03_prepare_features.py", "prepare_features")


def m07():
    return load_script("07_compute_suhii.py", "compute_suhii")


# ---------------------------------------------------------------------
# LƯỚI DỰ BÁO + QUAN SÁT
# ---------------------------------------------------------------------

def _as_bool(s: pd.Series) -> np.ndarray:
    return s.astype(str).str.lower().isin(["true", "1"]).to_numpy()


def list_grids(data_dir: str, prefer_v2: bool = True) -> dict:
    """{ngày t: đường dẫn}. Mỗi ngày dùng forecast_grid_v2_<t>.csv nếu có (và prefer_v2), ngược lại forecast_grid_<t>.csv."""
    out = {}
    for f in sorted(glob.glob(os.path.join(data_dir, "forecast_grid_*.csv"))):
        b = os.path.basename(f)
        m = re.match(r"forecast_grid_(v2_)?(\d{4}-\d{2}-\d{2})\.csv$", b)
        if not m:
            continue
        t, is_v2 = m.group(2), bool(m.group(1))
        if t not in out or (is_v2 and prefer_v2):
            out[t] = f
        elif not is_v2 and not prefer_v2:
            out[t] = f
    return out


def read_grid(path: str) -> pd.DataFrame:
    g = pd.read_csv(path)
    if "has_data" in g.columns:
        g["has_data"] = _as_bool(g["has_data"])
    else:
        g["has_data"] = True
    return g


def load_obs(data_dir: str, source: str = "auto") -> pd.DataFrame:
    """Quan sát (date_t, point_id, LST, NDVI, NDBI, NDWI, district_idx, ADM2_NAME, district_area_km2) — đúng hàm của 07,
    cộng thêm lon, lat (07 không trả toạ độ nên ghép từ sampling_frame.csv, hoặc từ raw_dataset/train.csv nếu khung điểm không có),
    ADM1_NAME, surface_type (classify_surface của 03) và season (classify_season của 03). Thêm cột year, month."""
    obs = m07().load_observations(data_dir, source)
    if "lon" not in obs.columns or "lat" not in obs.columns:
        coords = None
        for fn in ("sampling_frame.csv", "raw_dataset.csv", "train.csv"):
            path = os.path.join(data_dir, fn)
            if os.path.exists(path) and os.path.getsize(path) > 0:
                head = pd.read_csv(path, nrows=1)
                if {"point_id", "lon", "lat"} <= set(head.columns):
                    use = [c for c in ("point_id", "lon", "lat", "ADM1_NAME") if c in head.columns]
                    coords = pd.read_csv(path, usecols=use).drop_duplicates("point_id")
                    break
        if coords is None:
            raise SystemExit("❌ Không tìm được toạ độ điểm (lon/lat) — cần sampling_frame.csv của 04 trong --data_dir.")
        obs = obs.merge(coords, on="point_id", how="left")
    obs = obs.dropna(subset=["lon", "lat"]).reset_index(drop=True)
    obs["surface_type"] = p03().classify_surface(obs)
    obs["season"] = p03().classify_season(obs["date_t"])
    d = pd.to_datetime(obs["date_t"])
    obs["year"], obs["month"] = d.dt.year, d.dt.month
    return obs


def area_weights(df: pd.DataFrame, date_col: str = "date_t", lst_col: str = "LST") -> np.ndarray:
    """Trọng số diện tích kiểu 07: diện tích quận / số điểm hợp lệ của quận đó TRONG NGÀY (hậu phân tầng)."""
    cnt = df.groupby([date_col, "district_idx"])[lst_col].transform("count")
    return (df["district_area_km2"] / cnt).to_numpy(float)


def weighted_mean(x, w) -> float:
    x, w = np.asarray(x, float), np.asarray(w, float)
    ok = np.isfinite(x) & np.isfinite(w) & (w > 0)
    return float(np.sum(x[ok] * w[ok]) / np.sum(w[ok])) if ok.any() else float("nan")


# ---------------------------------------------------------------------
# GETIS-ORD Gi*
# ---------------------------------------------------------------------

def xy_km(lon, lat) -> np.ndarray:
    """Toạ độ phẳng (km) xấp xỉ equirectangular quanh vĩ độ trung bình — đủ chính xác cho vùng ~100 km."""
    lon, lat = np.asarray(lon, float), np.asarray(lat, float)
    lat0 = float(np.nanmean(lat))
    return np.column_stack([lon * 111.32 * np.cos(np.radians(lat0)), lat * 110.57])


def radius_weights(xy: np.ndarray, radius_km: float) -> csr_matrix:
    """Ma trận trọng số NHỊ PHÂN thưa: w_ij = 1 nếu khoảng cách <= radius_km, KÈM tự thân w_ii = 1 (dạng star)."""
    n = len(xy)
    pairs = cKDTree(xy).query_pairs(radius_km, output_type="ndarray")
    rows = np.concatenate([pairs[:, 0], pairs[:, 1], np.arange(n)])
    cols = np.concatenate([pairs[:, 1], pairs[:, 0], np.arange(n)])
    return csr_matrix((np.ones(len(rows)), (rows, cols)), shape=(n, n))


def knn_weights(xy: np.ndarray, k: int) -> csr_matrix:
    """Trọng số nhị phân k láng giềng gần nhất KÈM tự thân (star). Thích hợp khi mật độ điểm không đều (khung điểm 04 lấy số điểm
    bằng nhau mỗi quận nên quận nhỏ dày, quận lớn thưa): mỗi điểm luôn có đúng k+1 ô trong cửa sổ nên z-score so sánh được giữa các vùng."""
    n = len(xy)
    k = int(min(max(k, 1), n - 1))
    _, idx = cKDTree(xy).query(xy, k=k + 1)  # cột 0 là chính nó
    rows = np.repeat(np.arange(n), k + 1)
    return csr_matrix((np.ones(n * (k + 1)), (rows, idx.ravel())), shape=(n, n))


def make_weights(xy: np.ndarray, kind: str, k: int = 12, radius_km: float = 3.0) -> csr_matrix:
    return knn_weights(xy, k) if kind == "knn" else radius_weights(xy, radius_km)


def gi_star(x: np.ndarray, W: csr_matrix):
    """(z, p hai phía) của Gi* cho mọi ô. z = (Σ_j w_ij x_j − X̄ Σ_j w_ij) / (S · sqrt[(n Σ w_ij² − (Σ w_ij)²)/(n−1)]),
    X̄, S tính trên TOÀN BỘ n giá trị (S theo phương sai tổng thể). Trả NaN nếu phương sai = 0 hoặc ô không có láng giềng nào khác."""
    x = np.asarray(x, float)
    n = len(x)
    xbar = x.mean()
    s = np.sqrt(max((x ** 2).mean() - xbar ** 2, 0.0))
    lag = W @ x
    sw = np.asarray(W.sum(axis=1)).ravel()
    sw2 = np.asarray(W.multiply(W).sum(axis=1)).ravel()
    var_term = (n * sw2 - sw ** 2) / (n - 1)
    with np.errstate(divide="ignore", invalid="ignore"):
        z = (lag - xbar * sw) / (s * np.sqrt(var_term))
    z = np.where((s > 0) & (var_term > 0), z, np.nan)
    return z, 2 * norm.sf(np.abs(z))


def fdr_bh(p: np.ndarray, q: float = 0.05) -> np.ndarray:
    """p đã hiệu chỉnh Benjamini-Hochberg (NaN giữ NaN). Quyết định có ý nghĩa: p_adj < q."""
    p = np.asarray(p, float)
    out = np.full(len(p), np.nan)
    ok = np.isfinite(p)
    pv = p[ok]
    m = len(pv)
    if m == 0:
        return out
    order = np.argsort(pv)
    ranked = pv[order] * m / (np.arange(m) + 1)
    adj = np.minimum.accumulate(ranked[::-1])[::-1]
    res = np.empty(m)
    res[order] = np.minimum(adj, 1.0)
    out[ok] = res
    return out


HOT_LABELS = {3: "Nóng 99%", 2: "Nóng 95%", 1: "Nóng 90%", 0: "Không ý nghĩa", -1: "Lạnh 90%", -2: "Lạnh 95%", -3: "Lạnh 99%"}
# ColorBrewer RdBu (phân kỳ, giữa là xám trung tính)
HOT_COLORS = {3: "#b2182b", 2: "#ef8a62", 1: "#fddbc7", 0: "#e1e0d9", -1: "#d1e5f0", -2: "#67a9cf", -3: "#2166ac"}


def class_from_p(z: np.ndarray, p: np.ndarray, levels=(0.10, 0.05, 0.01)) -> np.ndarray:
    """Mã lớp −3..+3: dấu của z × số mức ý nghĩa đạt được (p < 0.10 → 1, < 0.05 → 2, < 0.01 → 3). Truyền p đã hiệu chỉnh FDR
    để có lớp theo kiểu ArcGIS ('độ tin cậy 90/95/99% sau hiệu chỉnh FDR'); truyền p thô để có lớp không hiệu chỉnh. NaN -> 0."""
    z = np.nan_to_num(np.asarray(z, float), nan=0.0)
    p = np.asarray(p, float)
    lvl = np.zeros(len(z), dtype=int)
    for L in levels:
        lvl += (np.isfinite(p) & (p < L)).astype(int)
    return (np.sign(z) * lvl).astype(int)


def label_of(cls) -> pd.Series:
    return pd.Series(np.asarray(cls)).map(HOT_LABELS)


def persistence_label(freq: np.ndarray) -> np.ndarray:
    """Nhóm theo tần suất ô là điểm nóng (đã hiệu chỉnh FDR) trên các ngày quan sát."""
    f = np.asarray(freq, float)
    return np.where(~np.isfinite(f), "Không đủ dữ liệu",
                    np.where(f >= 0.5, "Thường trực (>=50% số ngày)",
                    np.where(f >= 0.25, "Thường xuyên (25-50%)",
                    np.where(f >= 0.10, "Thỉnh thoảng (10-25%)", "Hiếm/không (<10%)"))))


def verify_with_esda(x: np.ndarray, W: csr_matrix, max_n: int = 20000):
    """Sai khác lớn nhất |z_mình − Zs của esda.G_Local(star=True)| trên cùng trọng số; None nếu không có esda hoặc n quá lớn."""
    if len(x) > max_n:
        return None
    try:
        from esda import G_Local
        from libpysal.weights import WSP
    except Exception:  # noqa: BLE001
        return None
    W_off = W.tolil(copy=True)
    W_off.setdiag(0)
    W_off = W_off.tocsr()
    W_off.eliminate_zeros()
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        w = WSP(W_off).to_W(silence_warnings=True)
        g = G_Local(np.asarray(x, float), w, transform="B", star=True, permutations=0)
    z, _ = gi_star(x, W)
    return float(np.nanmax(np.abs(z - g.Zs)))


# ---------------------------------------------------------------------
# MANN-KENDALL / THEIL-SEN
# ---------------------------------------------------------------------

def _tie_term(vals: np.ndarray) -> float:
    _, c = np.unique(vals, return_counts=True)
    c = c[c > 1].astype(float)
    return float(np.sum(c * (c - 1) * (2 * c + 5)))


def _mk_s_var(y: np.ndarray):
    n = len(y)
    s = 0.0
    for i in range(n - 1):
        s += np.sign(y[i + 1:] - y[i]).sum()
    var = (n * (n - 1) * (2 * n + 5) - _tie_term(y)) / 18.0
    return float(s), float(var)


def _z_from_s(s: float, var: float) -> float:
    if var <= 0:
        return 0.0
    if s > 0:
        return (s - 1) / np.sqrt(var)
    if s < 0:
        return (s + 1) / np.sqrt(var)
    return 0.0


def _sen_ci(slopes: np.ndarray, var_s: float, alpha: float):
    """Khoảng tin cậy (1−alpha) của độ dốc Sen theo Gilbert (1987), nội suy tuyến tính giữa các hạng."""
    sl = np.sort(slopes)
    N = len(sl)
    if N == 0:
        return np.nan, np.nan
    c = norm.ppf(1 - alpha / 2) * np.sqrt(max(var_s, 0.0))
    m1, m2 = (N - c) / 2.0, (N + c) / 2.0 + 1.0  # hạng 1-indexed

    def at(rank):
        rank = min(max(rank, 1.0), float(N))
        lo = int(np.floor(rank))
        hi = min(lo + 1, N)
        return float(sl[lo - 1] + (rank - lo) * (sl[hi - 1] - sl[lo - 1]))

    return at(m1), at(m2)


def _result(n, s, var, z, slope, ci, tau_den, alpha):
    p = float(2 * norm.sf(abs(z)))
    trend = "không có xu hướng"
    if p < alpha:
        trend = "tăng" if z > 0 else "giảm"
    return {"n": int(n), "S": s, "var_S": var, "z": float(z), "p": p, "tau": (s / tau_den if tau_den > 0 else np.nan),
            "sen_slope": slope, "ci_lo": ci[0], "ci_hi": ci[1], "trend": trend}


def mk_sen(t: np.ndarray, y: np.ndarray, alpha: float = 0.05, min_n: int = 5) -> dict:
    """Mann-Kendall + độ dốc Theil-Sen cho một chuỗi (t = thời điểm theo NĂM, y = giá trị). Không đủ min_n điểm -> NaN."""
    t, y = np.asarray(t, float), np.asarray(y, float)
    ok = np.isfinite(t) & np.isfinite(y)
    t, y = t[ok], y[ok]
    o = np.argsort(t, kind="stable")
    t, y = t[o], y[o]
    n = len(y)
    if n < min_n:
        return {"n": n, "S": np.nan, "var_S": np.nan, "z": np.nan, "p": np.nan, "tau": np.nan, "sen_slope": np.nan,
                "ci_lo": np.nan, "ci_hi": np.nan, "trend": "không đủ dữ liệu"}
    s, var = _mk_s_var(y)
    i, j = np.triu_indices(n, k=1)
    dt = t[j] - t[i]
    keep = dt != 0
    slopes = (y[j] - y[i])[keep] / dt[keep]
    return _result(n, s, var, _z_from_s(s, var), float(np.median(slopes)), _sen_ci(slopes, var, alpha), n * (n - 1) / 2.0, alpha)


def seasonal_mk_sen(season: np.ndarray, t: np.ndarray, y: np.ndarray, alpha: float = 0.05, min_per_season: int = 3, min_seasons: int = 3) -> dict:
    """Mann-Kendall theo mùa (Hirsch & Slack): S và Var(S) cộng qua các 'mùa' (ở đây tháng 1-12), mỗi mùa cần >= min_per_season năm;
    độ dốc Sen theo mùa = trung vị mọi độ dốc cặp trong cùng mùa. Cần >= min_seasons mùa đủ dữ liệu."""
    season, t, y = np.asarray(season), np.asarray(t, float), np.asarray(y, float)
    S, V, den, used, slopes_all = 0.0, 0.0, 0.0, 0, []
    for m in np.unique(season):
        k = (season == m) & np.isfinite(y) & np.isfinite(t)
        if k.sum() < min_per_season:
            continue
        tt, yy = t[k], y[k]
        o = np.argsort(tt, kind="stable")
        tt, yy = tt[o], yy[o]
        s, v = _mk_s_var(yy)
        S, V, den, used = S + s, V + v, den + len(yy) * (len(yy) - 1) / 2.0, used + 1
        i, j = np.triu_indices(len(yy), k=1)
        dt = tt[j] - tt[i]
        kp = dt != 0
        slopes_all.append((yy[j] - yy[i])[kp] / dt[kp])
    if used < min_seasons:
        return {"n": int(np.isfinite(y).sum()), "S": np.nan, "var_S": np.nan, "z": np.nan, "p": np.nan, "tau": np.nan, "sen_slope": np.nan,
                "ci_lo": np.nan, "ci_hi": np.nan, "trend": "không đủ dữ liệu", "n_seasons": used}
    slopes = np.concatenate(slopes_all)
    r = _result(int(np.isfinite(y).sum()), S, V, _z_from_s(S, V), float(np.median(slopes)), _sen_ci(slopes, V, alpha), den, alpha)
    r["n_seasons"] = used
    return r


def lag1_autocorr(x: np.ndarray) -> float:
    x = np.asarray(x, float)
    x = x[np.isfinite(x)]
    if len(x) < 6 or np.std(x) == 0:
        return float("nan")
    return float(np.corrcoef(x[:-1], x[1:])[0, 1])


def season_year(dates) -> pd.DataFrame:
    """DataFrame (year, month, season, season_year). Mùa khô tháng 12 thuộc 'năm mùa' kế tiếp."""
    d = pd.to_datetime(pd.Series(dates).reset_index(drop=True))
    month = d.dt.month
    season = np.where(month.isin(range(5, 12)), "Mùa mưa", "Mùa khô")
    sy = d.dt.year + np.where(month == 12, 1, 0)
    return pd.DataFrame({"year": d.dt.year, "month": month, "season": season, "season_year": sy})


# ---------------------------------------------------------------------
# BẢN ĐỒ ĐIỂM DÙNG CHUNG
# ---------------------------------------------------------------------

def scatter_map(ax, lon, lat, c, *, cmap=None, color=None, s=6, vmin=None, vmax=None, title=None, marker="s"):
    lon, lat = np.asarray(lon, float), np.asarray(lat, float)
    kw = dict(s=s, marker=marker, linewidths=0)
    if color is not None:
        sc = ax.scatter(lon, lat, c=color, **kw)
    else:
        sc = ax.scatter(lon, lat, c=c, cmap=cmap, vmin=vmin, vmax=vmax, **kw)
    ax.set_aspect(1.0 / np.cos(np.radians(np.nanmean(lat))))
    ax.set_xticks([])
    ax.set_yticks([])
    for sp in ax.spines.values():
        sp.set_visible(False)
    if title:
        ax.set_title(title, loc="left", fontsize=10.5)
    return sc


def import_eval_utils():
    """eval_utils (nhóm 1) — chỉ nạp khi cần mô hình v2 (19, 20)."""
    sys.path.insert(0, _THIS_DIR)
    ensure_ee()
    import eval_utils as eu

    return eu
