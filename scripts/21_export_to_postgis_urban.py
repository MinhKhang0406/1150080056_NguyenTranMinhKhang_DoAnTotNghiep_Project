"""
BƯỚC 21 — ĐẨY KẾT QUẢ NHÓM 2 (17–20) VÀO POSTGIS — bổ sung cho 09 và 16, KHÔNG đụng vào bảng cũ
=================================================================================================
Dùng lại hàm của 09_export_to_postgis.py (chuỗi kết nối LST_DB_URL, chọn driver, ép kiểu DATE, tạo chỉ mục) nên cách chạy giống 09/16.
Mọi bảng có tên riêng (tiền tố hotspot_ / suhii_trend_ / green_scenario_ / heatwave_) để không ghi đè bảng cũ (suhii_by_date, suhii_monthly...).

  --tables    bảng tạo ra                                                              file nguồn
  hotspot     hotspot_gi_mean* (điểm × scope: z, p_fdr, lớp, tần suất nóng)           hotspot_gi_mean.csv (17)
              hotspot_by_district, hotspot_dates_summary, hotspot_meta               hotspot_by_district.csv, hotspot_dates_summary.csv, hotspot_meta.json
              hotspot_gi_dates_points* (điểm × ngày gần nhất)                          hotspot_gi_dates_points.csv
              hotspot_forecast_grid* (Gi* trên LST DỰ BÁO)                             hotspot_forecast_grid.csv
  suhii       suhii_trend_series, suhii_trend_annual, suhii_trend_summary,            suhii_trend_*.csv (18)
              suhii_trend_district (xếp hạng quận), suhii_trend_district_series
  scenario    green_scenario_points* (ô bị thay đổi × kịch bản A/B), green_scenario_summary, green_scenario_dose_response, green_scenario_meta (1 dòng)   (19)
  heatwave    heatwave_points* , heatwave_by_date, heatwave_metrics, heatwave_hotspot_overlap, heatwave_district, heatwave_misses, heatwave_episode (1 dòng), heatwave_findings (1 dòng, markdown)   (20)
  (* = bảng điểm: cột hình học EPSG:4326 + chỉ mục GiST; cột ngày kiểu DATE + chỉ mục B-tree)

Mọi bảng kịch bản (green_scenario_*) có cột `note`/`disclaimer` ghi rõ đây là kịch bản dựa trên mô hình thống kê, không phải quan hệ nhân quả —
frontend nên hiển thị dòng này cạnh bất kỳ con số nào lấy từ các bảng này.

Chuỗi kết nối KHÔNG phải PostgreSQL (vd sqlite:///thu.db — chỉ để thử nhanh): bảng điểm ghi thành bảng thường (lon/lat, không hình học).

Cách chạy:
    set LST_DB_URL=postgresql://postgres:MATKHAU@localhost:5432/postgres      (Windows cmd)
    python 21_export_to_postgis_urban.py --dry_run                 # không cần DB, chỉ kiểm tra dữ liệu sẽ đẩy
    python 21_export_to_postgis_urban.py --tables suhii,heatwave    # bảng không hình học trước
    python 21_export_to_postgis_urban.py                            # tất cả
"""

import argparse
import importlib.util
import json
import os
import sys

import geopandas as gpd
import pandas as pd

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))


def _load(name: str, fname: str):
    spec = importlib.util.spec_from_file_location(name, os.path.join(_THIS_DIR, fname))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


export09 = _load("export09", "09_export_to_postgis.py")

ALL_TABLES = ["hotspot", "suhii", "scenario", "heatwave"]
DATE_INDEX = {"hotspot_forecast_grid": ("date_forecast", "date_t"), "hotspot_gi_dates_points": ("date_t",),
              "green_scenario_points": ("date_forecast", "date_t"), "heatwave_points": ("date_target", "date_t")}


def _csv(data_dir: str, fname: str, label: str):
    d = export09._read(os.path.join(data_dir, fname))
    if d is None:
        print(f"⚠️  Chưa có {fname} — bỏ qua {label}.")
    return d


def _json(data_dir: str, fname: str):
    p = os.path.join(data_dir, fname)
    if not os.path.exists(p):
        print(f"⚠️  Chưa có {fname} — bỏ qua.")
        return None
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def _geo(df: pd.DataFrame) -> gpd.GeoDataFrame:
    df = df.dropna(subset=["lon", "lat"])
    return gpd.GeoDataFrame(df, geometry=gpd.points_from_xy(df["lon"], df["lat"]), crs="EPSG:4326")


def _flat(d: dict, skip=()) -> dict:
    """Làm phẳng một cấp: giá trị là dict/list -> chuỗi JSON (1 dòng/bảng, truy vấn bằng ->> của PostgreSQL)."""
    out = {}
    for k, v in d.items():
        if k in skip:
            continue
        out[k] = json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v
    return out


def build_payload(data_dir: str, want: list) -> dict:
    """tên bảng -> (DataFrame/GeoDataFrame, là_không_gian)"""
    out = {}

    def add_csv(name, fname, step, geo=False):
        d = _csv(data_dir, fname, f"{name} (chạy {step})")
        if d is not None and len(d):
            out[name] = (_geo(d) if geo else d, geo)

    if "hotspot" in want:
        add_csv("hotspot_gi_mean", "hotspot_gi_mean.csv", "17", geo=True)
        add_csv("hotspot_by_district", "hotspot_by_district.csv", "17")
        add_csv("hotspot_dates_summary", "hotspot_dates_summary.csv", "17")
        add_csv("hotspot_gi_dates_points", "hotspot_gi_dates_points.csv", "17", geo=True)
        add_csv("hotspot_forecast_grid", "hotspot_forecast_grid.csv", "17 (cần lưới dự báo 10/10b)", geo=True)
        j = _json(data_dir, "hotspot_meta.json")
        if j is not None:
            out["hotspot_meta"] = (pd.DataFrame([_flat(j)]), False)
    if "suhii" in want:
        for name in ("series", "annual", "summary", "district", "district_series"):
            add_csv(f"suhii_trend_{name}", f"suhii_trend_{name}.csv", "18")
    if "scenario" in want:
        add_csv("green_scenario_points", "green_scenario_points.csv", "19", geo=True)
        add_csv("green_scenario_summary", "green_scenario_summary.csv", "19")
        add_csv("green_scenario_dose_response", "green_scenario_dose_response.csv", "19")
        j = _json(data_dir, "green_scenario_meta.json")
        if j is not None:
            rel = j.get("relations", {})
            row = _flat(j, skip=("relations", "dose_multipliers"))
            row.update({"gamma_b": rel.get("gamma_b"), "gamma_w": rel.get("gamma_w"), "beta_ndvi": (rel.get("beta") or [None] * 3)[0],
                        "beta_ndbi": (rel.get("beta") or [None] * 3)[1], "beta_ndwi": (rel.get("beta") or [None] * 3)[2],
                        "relations_n_obs": rel.get("n_obs"), "relations_n_dates": rel.get("n_dates"), "relations_json": json.dumps(rel, ensure_ascii=False)})
            out["green_scenario_meta"] = (pd.DataFrame([row]), False)
    if "heatwave" in want:
        add_csv("heatwave_points", "heatwave_points.csv", "20", geo=True)
        for name, fname in (("heatwave_by_date", "heatwave_by_date.csv"), ("heatwave_metrics", "heatwave_metrics.csv"), ("heatwave_hotspot_overlap", "heatwave_hotspot_overlap.csv"),
                            ("heatwave_district", "heatwave_district.csv"), ("heatwave_misses", "heatwave_misses.csv")):
            add_csv(name, fname, "20")
        j = _json(data_dir, "heatwave_episode.json")
        if j is not None:
            j = dict(j)
            # 'start'/'end' là từ khoá SQL -> đổi tên để truy vấn không cần ngoặc kép
            j["ep_start"], j["ep_end"] = j.pop("start", None), j.pop("end", None)
            j["ep_dates"] = j.pop("dates", [])
            out["heatwave_episode"] = (pd.DataFrame([_flat(j)]), False)
        # Bản tóm tắt tự sinh (markdown) để trang web hiển thị cùng số liệu; bảng 1 dòng
        fp = os.path.join(data_dir, "heatwave_findings.md")
        if os.path.exists(fp):
            with open(fp, "r", encoding="utf-8") as f:
                out["heatwave_findings"] = (pd.DataFrame([{"markdown": f.read()}]), False)
        else:
            print("⚠️  Chưa có heatwave_findings.md — bỏ qua heatwave_findings.")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data_dir", default="../data")
    ap.add_argument("--tables", default="all", help=f"Danh sách, phân tách bởi dấu phẩy, hoặc 'all'. Gồm: {ALL_TABLES}")
    ap.add_argument("--db_url", default=None, help="Chuỗi kết nối SQLAlchemy; mặc định lấy biến môi trường LST_DB_URL")
    ap.add_argument("--mode", choices=["replace", "append"], default="replace")
    ap.add_argument("--dry_run", action="store_true", help="Không kết nối DB; chỉ dựng dữ liệu và in số dòng")
    args = ap.parse_args()

    want = ALL_TABLES if args.tables == "all" else [t.strip() for t in args.tables.split(",") if t.strip()]
    bad = [t for t in want if t not in ALL_TABLES]
    if bad:
        raise SystemExit(f"❌ Nhóm bảng không hợp lệ: {bad}. Hợp lệ: {ALL_TABLES}")

    payload = build_payload(args.data_dir, want)
    print("\nBảng sẽ đẩy:")
    for name, (df, is_geo) in payload.items():
        print(f"   {name:<30} {len(df):>9} dòng{'  (điểm, EPSG:4326)' if is_geo else ''}")
    if args.dry_run:
        print("\n(--dry_run: không kết nối CSDL.)")
        return
    if not payload:
        raise SystemExit("Không có gì để đẩy — chạy 17–20 trước.")

    db_url = args.db_url or os.environ.get("LST_DB_URL")
    if not db_url:
        raise SystemExit("❌ Chưa có chuỗi kết nối CSDL. Đặt biến môi trường LST_DB_URL hoặc dùng --db_url, ví dụ:\n"
                         "   postgresql://postgres:MATKHAU@localhost:5432/postgres")

    from sqlalchemy import create_engine

    print("\nĐang kết nối Database và đẩy dữ liệu...")
    try:
        engine = create_engine(export09._resolve_db_url(db_url))
        is_pg = engine.dialect.name == "postgresql"
        if not is_pg:
            print(f"   ℹ️  Dialect '{engine.dialect.name}' không phải PostgreSQL: bảng điểm được ghi thành bảng thường (không hình học, không chỉ mục).")
        geo_tables = []
        for name, (df, is_geo) in payload.items():
            df = export09._typed_dates(df)
            if is_geo and is_pg:
                df.to_postgis(name=name, con=engine, if_exists=args.mode, index=False)
                geo_tables.append(name)
            else:
                pd.DataFrame(df.drop(columns="geometry", errors="ignore")).to_sql(name=name, con=engine, if_exists=args.mode, index=False)
            print(f"✅ Đã đẩy {len(df)} dòng vào bảng '{name}'.")
        if is_pg and geo_tables:
            date_cols = {t: list(c) for t, c in DATE_INDEX.items() if t in geo_tables}
            export09.create_indexes(engine, geo_tables, date_cols)
            print("✅ Đã tạo chỉ mục (GiST hình học + ngày).")
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        print(f"❌ LỖI KẾT NỐI/GHI DATABASE ({type(e).__name__}):", str(e)[:600])
        print("Kiểm tra lại LST_DB_URL (hoặc --db_url), PostGIS đã bật chưa (CREATE EXTENSION postgis;), "
              "và user có quyền tạo bảng trong schema public.")
        raise SystemExit(1)


if __name__ == "__main__":
    sys.exit(main())
