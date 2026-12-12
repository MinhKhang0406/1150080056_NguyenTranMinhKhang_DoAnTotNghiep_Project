"""
BƯỚC 24 — ĐẨY KẾT QUẢ NHÓM 3 VÀO CSDL (kiểm chứng dự báo, SHAP, lưới ô vuông, trạng thái dữ liệu) — bổ sung cho 09 / 16 / 21
============================================================================================================================
Dùng lại hàm của 09 (chuỗi LST_DB_URL, chọn driver, ép DATE) nên cách chạy giống hệt. KHÔNG đụng vào bảng của 09/16/21.

  --tables       bảng tạo ra                                                            file nguồn
  cells          forecast_cells        lưới dự báo v2 mỏng cho slider/ô vuông (N lưới mới nhất)   forecast_grid_v2_*.csv (10b)
  verification   forecast_verification (+ _rolling, _district, _cells, _meta)             verification_*.csv/json, verification_cells/ (22)
  shap           forecast_shap (N lưới mới nhất), forecast_shap_summary, forecast_shap_features, forecast_shap_meta     shap/, shap_*.csv/json (23)
  status         pipeline_status (1 dòng — huy hiệu "dữ liệu cập nhật tới ngày…") + pipeline_runs (nhật ký, thêm dòng mỗi lần chạy)

Bảng theo lưới (forecast_cells, forecast_shap) được đồng bộ THEO LẦN CHẠY: chỉ đẩy lưới t chưa có trong CSDL, xoá lưới cũ ngoài cửa sổ
--grid_runs / --shap_runs (giữ CSDL gọn, gói miễn phí của Supabase chỉ 500 MB). --force_runs đẩy lại tất cả lưới trong cửa sổ.
forecast_cells có cột hình học (EPSG:4326, GiST) nếu PostgreSQL có PostGIS (tự dò; --no_postgis để tắt) — cần cho vector tiles (xem README_NHOM3).
Mọi bảng có chỉ mục theo (date_t, delta_t) — truy vấn của time slider chạy theo chỉ mục.

Cách chạy:
    set LST_DB_URL=postgresql://postgres:MATKHAU@localhost:5432/postgres        (Windows cmd)
    python 24_export_to_postgis_nhom3.py
    python 24_export_to_postgis_nhom3.py --tables status
    python 24_export_to_postgis_nhom3.py --dry_run          # không cần DB
"""

import argparse
import csv
import glob
import importlib.util
import io
import json
import os
import subprocess
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _THIS_DIR)
import verify_utils as vu  # noqa: E402


def _load(name: str, fname: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(_THIS_DIR, fname))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


export09 = _load("export09", "09_export_to_postgis.py")

ALL_TABLES = ["cells", "verification", "shap", "status"]
CELL_COLS = ["point_id", "lon", "lat", "ADM1_NAME", "ADM2_NAME", "LST_t", "NDVI", "NDBI", "NDWI", "Temp_2m", "Precip", "Humidity", "Wind", "Solar",
             "reason", "has_data", "surface_type", "date_t", "delta_t", "date_forecast", "LST_pred", "LST_pred_v2", "LST_lo", "LST_hi",
             "delta_t_out_of_range", "interval_method", "interval_coverage", "model_v2"]
DATE_EXTRA = ("date_obs", "observed_until", "forecast_t", "latest_forecast_t", "latest_obs_date")


def _csv(data_dir: str, rel: str, label: str):
    d = export09._read(os.path.join(data_dir, rel))
    if d is None:
        print(f"⚠️  Chưa có {rel} — bỏ qua {label}.")
    return d


def _json(data_dir: str, fname: str):
    p = os.path.join(data_dir, fname)
    if not os.path.exists(p):
        return None
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def _run_date(path: str, prefix: str) -> str:
    return os.path.basename(path)[len(prefix):].split(".")[0]


# ---------------------------------------------------------------------
# DỰNG DỮ LIỆU
# ---------------------------------------------------------------------

def cell_size_m(df: pd.DataFrame) -> float | None:
    """Ước lượng cạnh ô lưới (m) = trung vị khoảng cách láng giềng gần nhất giữa các điểm (xấp xỉ phẳng quanh vĩ độ trung bình)."""
    pts = df.drop_duplicates("point_id")[["lon", "lat"]].to_numpy(float)
    if len(pts) < 4:
        return None
    from scipy.spatial import cKDTree

    lat0 = np.deg2rad(pts[:, 1].mean())
    xy = np.c_[pts[:, 0] * 111320.0 * np.cos(lat0), pts[:, 1] * 110574.0]
    d, _ = cKDTree(xy).query(xy, k=2)
    return float(np.median(d[:, 1]))


def grid_runs(data_dir: str, n: int) -> dict:
    """date_t -> DataFrame (cột mỏng) của n lưới v2 mới nhất."""
    files = sorted(glob.glob(os.path.join(data_dir, "forecast_grid_v2_*.csv")))
    files = files[-n:] if n and n > 0 else files
    out = {}
    for f in files:
        d = pd.read_csv(f)
        t = _run_date(f, "forecast_grid_v2_")
        keep = [c for c in CELL_COLS if c in d.columns]
        d = d[keep].copy()
        d["has_data"] = d["has_data"].astype(str).str.lower().isin(["true", "1"])
        if "delta_t_out_of_range" in d.columns:
            d["delta_t_out_of_range"] = d["delta_t_out_of_range"].astype(str).str.lower().isin(["true", "1"])
        for c in ("LST_t", "NDVI", "NDBI", "NDWI", "Temp_2m", "Precip", "Humidity", "Wind", "Solar", "LST_pred", "LST_pred_v2", "LST_lo", "LST_hi"):
            if c in d.columns:
                d[c] = d[c].round(3)
        out[t] = d
    return out


def shap_runs(data_dir: str, n: int) -> dict:
    files = sorted(glob.glob(os.path.join(data_dir, "shap", "forecast_shap_*.csv.gz")))
    files = files[-n:] if n and n > 0 else files
    return {_run_date(f, "forecast_shap_"): pd.read_csv(f) for f in files}


def build_status(data_dir: str, run_dates: list, latest_df) -> dict:
    """Một dòng trạng thái dữ liệu — nguồn của huy hiệu 'dữ liệu cập nhật tới ngày…'.
    run_dates: mọi ngày t có lưới v2 trên đĩa; latest_df: bảng của lưới mới nhất (hoặc None)."""
    dates = export09._read(os.path.join(data_dir, "cache_lst_dates.csv"))
    lst = export09._read(os.path.join(data_dir, "cache_lst.csv"))
    frame = export09._read(os.path.join(data_dir, "sampling_frame.csv"))
    observed = None
    if dates is not None and lst is not None and frame is not None:
        v = vu.valid_observation_dates(dates, lst, frame, 0.10)
        observed = v[-1] if v else None
    if observed is None:
        obs = sorted(_run_date(p, "obs_grid_") for p in glob.glob(os.path.join(data_dir, "obs_grid_*.csv")))
        observed = obs[-1] if obs else None
    ts = sorted(run_dates)
    latest = ts[-1] if ts else None
    row = {"observed_until": observed, "latest_forecast_t": latest, "n_forecast_runs": len(ts)}
    if latest and latest_df is not None:
        d = latest_df
        row["n_cells"] = int(d["point_id"].nunique())
        row["n_cells_with_data"] = int(d.loc[d["has_data"], "point_id"].nunique())
        row["deltas"] = ",".join(f"{x:g}" for x in sorted(d["delta_t"].unique()))
        row["cell_size_m"] = cell_size_m(d)
        row["model_v2"] = str(d["model_v2"].iloc[0]) if "model_v2" in d.columns and len(d) else None
    ver = _json(data_dir, "verification_meta.json") or {}
    drift = ver.get("drift") or {}
    row.update({
        "latest_obs_date": ver.get("latest_obs_date"), "n_verified_pairs": ver.get("n_verified_pairs"),
        "rolling_rmse": drift.get("rolling_rmse"), "reference_rmse": ver.get("reference_rmse"),
        "drift_status": drift.get("status"), "retrain_recommended": bool(drift.get("retrain_recommended", False)),
        "n_pending_runs": len(ver.get("pending") or []),
    })
    sha = os.environ.get("GITHUB_SHA")
    if not sha:
        try:
            sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=5,
                                 cwd=_THIS_DIR).stdout.strip() or None
        except Exception:  # noqa: BLE001
            sha = None
    row["git_sha"] = sha[:12] if sha else None
    row["run_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    row["run_source"] = "github-actions" if os.environ.get("GITHUB_ACTIONS") else "manual"
    return row


def build_payload(data_dir: str, want: list, args) -> dict:
    """tên bảng -> (DataFrame, kiểu: 'replace' | 'runs:<cột_ngày>' | 'append', có_hình_học)"""
    out = {}
    runs_win = grid_runs(data_dir, args.grid_runs) if ({"cells"} & set(want)) else {}
    if "cells" in want:
        if not runs_win:
            print("⚠️  Chưa có forecast_grid_v2_*.csv — bỏ qua forecast_cells (chạy 10 rồi 10b).")
        else:
            out["forecast_cells"] = (runs_win, "runs:date_t", True)
    if "verification" in want:
        for name, rel in (("forecast_verification", "verification_summary.csv"), ("forecast_verification_rolling", "verification_rolling.csv"),
                          ("forecast_verification_district", "verification_district.csv")):
            d = _csv(data_dir, rel, f"{name} (chạy 22)")
            if d is not None:
                out[name] = (d, "replace", False)
        files = sorted(glob.glob(os.path.join(data_dir, "verification_cells", "cells_*.csv.gz")), key=lambda p: os.path.basename(p).split("_")[2])
        files = files[-args.cells_runs:] if args.cells_runs else files
        if files:
            out["forecast_verification_cells"] = (pd.concat([pd.read_csv(f) for f in files], ignore_index=True), "replace", False)
        meta = _json(data_dir, "verification_meta.json")
        if meta:
            m = {k: v for k, v in meta.items() if k not in ("drift", "pending")}
            m.update({f"drift_{k}": v for k, v in (meta.get("drift") or {}).items()})
            m["pending_json"] = json.dumps(meta.get("pending") or [], ensure_ascii=False)
            out["forecast_verification_meta"] = (pd.DataFrame([m]), "replace", False)
    if "shap" in want:
        sr = shap_runs(data_dir, args.shap_runs)
        if sr:
            out["forecast_shap"] = (sr, "runs:date_t", False)
        d = _csv(data_dir, "shap_summary.csv", "forecast_shap_summary (chạy 23)")
        if d is not None:
            out["forecast_shap_summary"] = (d, "replace", False)
        meta = _json(data_dir, "shap_meta.json")
        if meta:
            feats = []
            for i, f in enumerate(meta["features"]):
                grp = next((g for g, fs in meta["groups"].items() if f["name"] in fs), None)
                feats.append({"ord": i, "name": f["name"], "label": f["label"], "unit": f["unit"], "grp": grp})
            out["forecast_shap_features"] = (pd.DataFrame(feats), "replace", False)
            m = {k: v for k, v in meta.items() if k not in ("features", "groups")}
            out["forecast_shap_meta"] = (pd.DataFrame([m]), "replace", False)
    if "status" in want:
        files = sorted(glob.glob(os.path.join(data_dir, "forecast_grid_v2_*.csv")))
        run_dates = [_run_date(f, "forecast_grid_v2_") for f in files]
        latest_df = (runs_win.get(run_dates[-1]) if run_dates else None)
        if run_dates and latest_df is None:
            latest_df = grid_runs(data_dir, 1).get(run_dates[-1])
        st = build_status(data_dir, run_dates, latest_df)
        out["pipeline_status"] = (pd.DataFrame([st]), "replace", False)
        out["pipeline_runs"] = (pd.DataFrame([{k: st.get(k) for k in ("run_at", "git_sha", "run_source", "observed_until", "latest_forecast_t", "n_forecast_runs", "drift_status")}]), "append", False)
    return out


# ---------------------------------------------------------------------
# GHI VÀO CSDL
# ---------------------------------------------------------------------

def _typed(df: pd.DataFrame) -> pd.DataFrame:
    df = export09._typed_dates(df)
    for c in DATE_EXTRA:
        if c in df.columns:
            df[c] = pd.to_datetime(df[c], errors="coerce").dt.date
    return df


def _copy_method(table, conn, keys, data_iter):
    """Chèn nhanh bằng COPY (PostgreSQL) cho pandas.to_sql — nhanh hơn method='multi' khoảng 10-20 lần khi đẩy hàng trăm nghìn dòng.
    Ô rỗng/NaN -> NULL (CSV: chuỗi rỗng không ngoặc kép)."""
    cols = ", ".join(f'"{k}"' for k in keys)
    buf = io.StringIO()
    w = csv.writer(buf)
    for row in data_iter:
        w.writerow([None if (v is None or (isinstance(v, float) and v != v)) else v for v in row])
    buf.seek(0)
    schema = f'"{table.schema}".' if getattr(table, "schema", None) else ""
    sql = f'COPY {schema}"{table.name}" ({cols}) FROM STDIN WITH (FORMAT csv)'
    with conn.connection.cursor() as cur:
        if hasattr(cur, "copy_expert"):  # psycopg2
            cur.copy_expert(sql, buf)
        else:  # psycopg 3
            with cur.copy(sql) as cp:
                cp.write(buf.read())


def _insert_method(engine):
    return _copy_method if engine.dialect.name == "postgresql" else "multi"


def _has_postgis(engine) -> bool:
    from sqlalchemy import text

    if engine.dialect.name != "postgresql":
        return False
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT PostGIS_Version()"))
        return True
    except Exception:  # noqa: BLE001
        return False


def sync_runs(engine, table: str, frames: dict, date_col: str, force: bool, geo: bool) -> tuple:
    """Đồng bộ bảng theo lần chạy: xoá lưới ngoài cửa sổ, chỉ thêm lưới chưa có. Trả (số lưới thêm, số lưới xoá)."""
    from sqlalchemy import bindparam, inspect, text

    insp = inspect(engine)
    present = set()
    if insp.has_table(table):
        with engine.connect() as conn:
            present = {str(r[0])[:10] for r in conn.execute(text(f'SELECT DISTINCT "{date_col}" FROM "{table}"'))}
    keep = set(frames)
    stale = sorted(present - keep)
    redo = sorted(present & keep) if force else []
    if stale or redo:
        with engine.begin() as conn:
            q = text(f'DELETE FROM "{table}" WHERE "{date_col}" IN :ds').bindparams(bindparam("ds", expanding=True))
            conn.execute(q, {"ds": [datetime.strptime(d, "%Y-%m-%d").date() for d in stale + redo]})
    new = sorted(d for d in keep if d not in present or d in redo)
    for d in new:
        df = _typed(frames[d])
        if geo:
            import geopandas as gpd

            g = gpd.GeoDataFrame(df, geometry=gpd.points_from_xy(df["lon"], df["lat"]), crs="EPSG:4326")
            g.to_postgis(name=table, con=engine, if_exists="append", index=False, chunksize=5000)
        else:
            df.to_sql(name=table, con=engine, if_exists="append", index=False, chunksize=20000, method=_insert_method(engine))
    return len(new), len(stale)


def create_indexes(engine, table_cols: dict) -> None:
    from sqlalchemy import inspect, text

    insp = inspect(engine)
    with engine.begin() as conn:
        for t, idx in table_cols.items():
            if not insp.has_table(t):
                continue
            have = {c["name"] for c in insp.get_columns(t)}
            for name, cols in idx.items():
                if all(c in have for c in cols):
                    conn.execute(text(f'CREATE INDEX IF NOT EXISTS {name} ON "{t}" ({", ".join(chr(34) + c + chr(34) for c in cols)})'))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data_dir", default="../data")
    ap.add_argument("--tables", default="all", help=f"Danh sách, phân tách bởi dấu phẩy, hoặc 'all'. Gồm: {ALL_TABLES}")
    ap.add_argument("--db_url", default=None, help="Chuỗi kết nối SQLAlchemy; mặc định lấy biến môi trường LST_DB_URL")
    ap.add_argument("--grid_runs", type=int, default=26, help="Giữ N lưới dự báo mới nhất trong forecast_cells (≈ nửa năm nếu chạy hàng tuần)")
    ap.add_argument("--shap_runs", type=int, default=2, help="Giữ N lưới mới nhất trong forecast_shap")
    ap.add_argument("--cells_runs", type=int, default=16, help="Giữ N lần kiểm chứng mới nhất trong forecast_verification_cells")
    ap.add_argument("--force_runs", action="store_true", help="Đẩy lại mọi lưới trong cửa sổ kể cả khi CSDL đã có")
    ap.add_argument("--no_postgis", action="store_true", help="Không tạo cột hình học cho forecast_cells (mặc định tự dò PostGIS)")
    ap.add_argument("--dry_run", action="store_true", help="Không kết nối DB; chỉ dựng dữ liệu và in số dòng")
    args = ap.parse_args()

    want = ALL_TABLES if args.tables == "all" else [t.strip() for t in args.tables.split(",") if t.strip()]
    bad = [t for t in want if t not in ALL_TABLES]
    if bad:
        raise SystemExit(f"❌ Tên nhóm bảng không hợp lệ: {bad}. Hợp lệ: {ALL_TABLES}")
    payload = build_payload(args.data_dir, want, args)
    print("\nBảng sẽ đẩy:")
    for name, (obj, kind, _geo) in payload.items():
        n = sum(len(v) for v in obj.values()) if isinstance(obj, dict) else len(obj)
        extra = f"  ({len(obj)} lưới, đồng bộ theo lần chạy)" if isinstance(obj, dict) else ""
        print(f"   {name:<32} {n:>9} dòng{extra}")
    if args.dry_run:
        st = payload.get("pipeline_status")
        if st is not None:
            print("\npipeline_status:", json.dumps({k: (None if (isinstance(v, float) and not np.isfinite(v)) else v) for k, v in st[0].iloc[0].to_dict().items()},
                                                    ensure_ascii=False, default=str))
        print("\n(--dry_run: không kết nối CSDL.)")
        return
    if not payload:
        raise SystemExit("Không có gì để đẩy — chạy 10b, 22, 23 trước.")

    db_url = args.db_url or os.environ.get("LST_DB_URL")
    if not db_url:
        raise SystemExit("❌ Chưa có chuỗi kết nối CSDL. Đặt biến môi trường LST_DB_URL hoặc dùng --db_url, ví dụ:\n"
                         "   postgresql://postgres:MATKHAU@localhost:5432/postgres")
    from sqlalchemy import create_engine

    print("\nĐang kết nối Database và đẩy dữ liệu...")
    try:
        engine = create_engine(export09._resolve_db_url(db_url))
        postgis = (not args.no_postgis) and _has_postgis(engine)
        if engine.dialect.name == "postgresql" and not postgis and not args.no_postgis:
            print("   ℹ️  PostgreSQL không có PostGIS -> forecast_cells ghi thành bảng thường (lon/lat), vector tiles sẽ không dùng được.")
        for name, (obj, kind, geo) in payload.items():
            if kind.startswith("runs:"):
                added, removed = sync_runs(engine, name, obj, kind.split(":", 1)[1], args.force_runs, geo and postgis)
                print(f"✅ {name}: thêm {added} lưới, xoá {removed} lưới ngoài cửa sổ.")
            else:
                df = _typed(obj)
                df.to_sql(name=name, con=engine, if_exists="append" if kind == "append" else "replace", index=False, chunksize=20000, method=_insert_method(engine))
                print(f"✅ Đã đẩy {len(df)} dòng vào bảng '{name}'.")
        create_indexes(engine, {
            "forecast_cells": {"idx_forecast_cells_run": ["date_t", "delta_t"], "idx_forecast_cells_run_pt": ["date_t", "delta_t", "point_id"]},
            "forecast_shap": {"idx_forecast_shap_run": ["date_t", "delta_t"], "idx_forecast_shap_pt": ["date_t", "delta_t", "point_id"]},
            "forecast_verification": {"idx_forecast_verif_obs": ["date_obs"]},
            "forecast_verification_cells": {"idx_forecast_verif_cells_pair": ["date_t", "date_obs", "source"]},
            "forecast_verification_district": {"idx_forecast_verif_dist_pair": ["date_t", "date_obs", "source"]},
        })
        if postgis and "forecast_cells" in payload:
            from sqlalchemy import text

            with engine.begin() as conn:
                conn.execute(text('CREATE INDEX IF NOT EXISTS idx_forecast_cells_geometry ON "forecast_cells" USING GIST (geometry)'))
        print("✅ Đã tạo chỉ mục.")
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        print(f"❌ LỖI KẾT NỐI/GHI DATABASE ({type(e).__name__}):", str(e)[:600])
        print("Kiểm tra lại LST_DB_URL (hoặc --db_url) và quyền tạo bảng trong schema public.")
        raise SystemExit(1)


if __name__ == "__main__":
    sys.exit(main())
