-- =====================================================================================================================
-- sql/postgis_square_grid.sql — ô vuông 1 km bằng PostGIS (ST_SquareGrid / ST_MakeEnvelope) + nguồn vector tiles cho Martin
-- =====================================================================================================================
-- KHI NÀO CẦN: trang /du-bao hiện vẽ ô vuông bằng canvas phía trình duyệt (frontend/src/forecast/squareGrid.js) — KHÔNG cần file này.
-- File này dành cho hai trường hợp: (1) bạn muốn đa giác ô vuông thật trong CSDL (mở bằng QGIS, xuất GeoJSON, thống kê theo ô);
-- (2) lưới lên tới hàng trăm nghìn ô và muốn phát vector tiles (Martin / pg_tileserv) thay vì tải cả lưới về trình duyệt.
--
-- Yêu cầu: PostGIS >= 3.1 và bảng forecast_cells có cột `geometry` (24_export_to_postgis_nhom3.py tự thêm khi dò thấy PostGIS).
-- Chạy:    psql "$LST_DB_URL" -f sql/postgis_square_grid.sql          (chạy lại bao nhiêu lần cũng được: CREATE OR REPLACE)
--
-- Lưới thật là lưới đều 1000 m trong UTM 48N (EPSG:32648; 10_build_inference_grid.py) nên ô vuông dựng quanh tâm trong EPSG:32648 rồi
-- đổi sang 4326 là ô vuông THẬT, kề sát nhau, không chồng lấn. Đổi 32648 nếu bạn đổi CRS_UTM trong 03_prepare_features.py.
--
-- Đã chạy thử trên PostgreSQL 16 + PostGIS 3.4 với dữ liệu giả (311 040 dòng): xem README_NHOM3.md mục "Ô vuông bằng PostGIS".
-- Martin (phần 4) CHƯA chạy thử — hàm SQL đã thử bằng ST_AsMVT, còn cấu hình Martin thì chưa.
-- =====================================================================================================================

-- ---- 1. Hàm dựng một ô vuông cạnh size_m quanh tâm (lon, lat) --------------------------------------------------------
CREATE OR REPLACE FUNCTION public.cell_square(lon double precision, lat double precision, size_m double precision DEFAULT 1000, srid integer DEFAULT 4326)
RETURNS geometry LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT ST_Transform(
               ST_MakeEnvelope(ST_X(p) - size_m / 2, ST_Y(p) - size_m / 2, ST_X(p) + size_m / 2, ST_Y(p) + size_m / 2, 32648),
               srid)
    FROM (SELECT ST_Transform(ST_SetSRID(ST_MakePoint(lon, lat), 4326), 32648) AS p) q
$$;
COMMENT ON FUNCTION public.cell_square IS 'Ô vuông cạnh size_m (m) quanh tâm lon/lat, dựng trong UTM 48N rồi đổi sang srid (mặc định 4326).';

-- ---- 2. View: forecast_cells + đa giác ô vuông (dùng được trong QGIS: chọn cột geom_sq làm hình học) ------------------
CREATE OR REPLACE VIEW public.forecast_cells_sq AS
SELECT c.*, public.cell_square(c.lon, c.lat, 1000) AS geom_sq
FROM public.forecast_cells c;
COMMENT ON VIEW public.forecast_cells_sq IS 'forecast_cells kèm geom_sq = ô vuông 1 km (EPSG:4326). Lọc theo date_t, delta_t trước khi vẽ.';

-- ---- 3. Cách khác: ST_SquareGrid (lưới phủ kín vùng, rồi nối với điểm dự báo) ------------------------------------------
-- ST_SquareGrid neo lưới ở gốc toạ độ (bội số của 1000 m) nên ô sinh ra có thể lệch tối đa nửa ô so với tâm lưới thật của 10;
-- mỗi ô 1 km vẫn chứa đúng MỘT điểm của lưới 1 km nên phép nối không nhân đôi/mất dòng. Dùng khi bạn cần ô phủ kín cả vùng
-- (kể cả ô không có điểm). Ví dụ — chọn lưới mới nhất, δt nhỏ nhất:
--
--   WITH run AS (SELECT max(date_t) d FROM forecast_cells),
--        dt  AS (SELECT min(delta_t) v FROM forecast_cells, run WHERE date_t = run.d),
--        ext AS (SELECT ST_Transform(ST_SetSRID(ST_Extent(geometry)::geometry, 4326), 32648) g FROM forecast_cells, run WHERE date_t = run.d)
--   SELECT ST_Transform(sq.geom, 4326) AS geom, c.point_id, c."LST_pred_v2", c."LST_lo", c."LST_hi", c.has_data
--   FROM ext, ST_SquareGrid(1000, ext.g) AS sq
--   JOIN forecast_cells c
--     ON c.date_t = (SELECT d FROM run) AND c.delta_t = (SELECT v FROM dt)
--    AND ST_Contains(sq.geom, ST_Transform(c.geometry, 32648));

-- ---- 4. Nguồn vector tiles cho Martin (hoặc pg_tileserv): hàm trả về bytea MVT -------------------------------------------
-- URL (Martin):  /forecast_cells_tile/{z}/{x}/{y}?date_t=2026-11-19&delta_t=8      (bỏ tham số = lưới mới nhất, δt nhỏ nhất)
-- Thuộc tính trong tile (layer 'cells'): point_id, district, has_data, pred, lo, hi, width.  Ô không có dữ liệu: has_data=false, pred rỗng.
CREATE OR REPLACE FUNCTION public.forecast_cells_tile(z integer, x integer, y integer, query_params json DEFAULT '{}'::json)
RETURNS bytea LANGUAGE plpgsql STABLE PARALLEL SAFE AS $$
DECLARE
    d   date;
    dt  double precision;
    env geometry := ST_TileEnvelope(z, x, y);
    mvt bytea;
BEGIN
    d  := COALESCE(NULLIF(query_params ->> 'date_t', '')::date, (SELECT max(date_t) FROM public.forecast_cells));
    dt := COALESCE(NULLIF(query_params ->> 'delta_t', '')::double precision,
                   (SELECT min(delta_t) FROM public.forecast_cells WHERE date_t = d));
    SELECT ST_AsMVT(t, 'cells', 4096, 'geom') INTO mvt
    FROM (
        SELECT c.point_id,
               c."ADM2_NAME" AS district,
               c.has_data,
               -- ép về double precision: kiểu numeric bị ST_AsMVT ghi thành CHUỖI ("31.67") trong tile
               round(c."LST_pred_v2"::numeric, 2)::double precision AS pred,
               round(c."LST_lo"::numeric, 2)::double precision AS lo,
               round(c."LST_hi"::numeric, 2)::double precision AS hi,
               round((c."LST_hi" - c."LST_lo")::numeric, 2)::double precision AS width,
               ST_AsMVTGeom(public.cell_square(c.lon, c.lat, 1000, 3857), env, 4096, 64, true) AS geom
        FROM public.forecast_cells c
        -- chỉ lấy điểm trong tile mở rộng 1 km (để ô có tâm nằm ngoài tile nhưng chồng vào tile vẫn được vẽ); dùng chỉ mục GiST
        WHERE c.date_t = d AND c.delta_t = dt
          AND c.geometry && ST_Transform(ST_Expand(env, 1000), 4326)
    ) t
    WHERE t.geom IS NOT NULL;
    RETURN COALESCE(mvt, ''::bytea);
END
$$;
COMMENT ON FUNCTION public.forecast_cells_tile IS 'Vector tile (MVT) ô vuông 1 km của một lưới dự báo: query_params date_t, delta_t. Dùng cho Martin/pg_tileserv.';
