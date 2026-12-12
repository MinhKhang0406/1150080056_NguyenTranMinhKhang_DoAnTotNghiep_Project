"""
diag_tables.py — CHỈ ĐỌC (không sửa gì trong CSDL): liệt kê các bảng forecast_* / heatwave_* / pipeline_* trong PostGIS
với số dòng và kiểu dữ liệu từng cột, để biết vì sao /du-bao (Tự kiểm chứng) và /phan-tich (Đợt nóng) báo lỗi.

Chạy (trong Anaconda Prompt, env lst-thesis, đã `set LST_DB_URL=postgresql://postgres:MATKHAU@localhost:5432/postgres`):
    cd scripts
    python diag_tables.py
"""

import os
import re
import sys

from sqlalchemy import create_engine, text

NEED_HEATWAVE = ["heatwave_hotspot_overlap", "heatwave_district", "heatwave_misses"]
SHORT = {"double precision": "float", "character varying": "text", "timestamp without time zone": "timestamp", "timestamp with time zone": "timestamptz"}


def main() -> None:
    url = os.environ.get("LST_DB_URL")
    if not url or "%" in url:
        raise SystemExit("❌ Chưa đặt LST_DB_URL. Gõ: set LST_DB_URL=postgresql://postgres:MATKHAU@localhost:5432/postgres")
    engine = create_engine(url)
    with engine.connect() as c:
        names = [r[0] for r in c.execute(text(
            "SELECT table_name FROM information_schema.tables WHERE table_schema='public' AND table_name ~ '^(forecast|heatwave|pipeline)_' ORDER BY table_name"))]
        print(f"Tìm thấy {len(names)} bảng forecast_* / heatwave_* / pipeline_*\n")
        for t in names:
            cols = c.execute(text("SELECT column_name, data_type FROM information_schema.columns WHERE table_schema='public' AND table_name=:t ORDER BY ordinal_position"),
                             {"t": t}).fetchall()
            n = c.execute(text('SELECT count(*) FROM public."' + t.replace('"', '""') + '"')).scalar()
            print(f"{t}  | {n} dòng")
            print("    " + ", ".join(f"{a}:{SHORT.get(b, b)}" for a, b in cols))
        print()
        for need in NEED_HEATWAVE:
            print(f"{'CÓ   ' if need in names else 'THIẾU'}  {need}")
        if not any(re.match(r"forecast_verification", n) for n in names):
            print("THIẾU  forecast_verification*")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        print(f"❌ Lỗi ({type(e).__name__}): {str(e)[:500]}")
        sys.exit(1)
