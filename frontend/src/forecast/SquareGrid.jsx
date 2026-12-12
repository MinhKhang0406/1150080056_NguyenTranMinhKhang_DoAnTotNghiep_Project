// Bọc lớp canvas ô vuông (squareGrid.js) thành component react-leaflet. Chỉ export component.
//   cells    : kết quả columnar() có lon/lat (Float64Array) — đổi tham chiếu = dựng lại chỉ mục
//   sizeM    : cạnh ô (m), lấy từ /api/forecast/runs (cell_size_m)
//   colors   : mảng màu theo chỉ số ô (null = không vẽ, HATCH = gạch chéo)
//   outline  : mảng chỉ số ô cần viền (tuỳ chọn)
//   selected : chỉ số ô đang chọn (-1 = không)
//   onPick(i, event) / onHover(i)
//   fitOnce  : true -> lần đầu có dữ liệu thì zoom vừa vặn lưới
import { useEffect, useRef } from 'react';
import { useMap } from 'react-leaflet';
import SquareGridLayer from './squareGrid';

export default function SquareGrid({ cells, sizeM, colors, outline, selected = -1, onPick, onHover, fitOnce = true, opacity = 0.9 }) {
  const map = useMap();
  const ref = useRef(null);
  const fitted = useRef(false);
  const cb = useRef({ onPick, onHover });
  useEffect(() => { cb.current = { onPick, onHover }; });

  useEffect(() => {
    const layer = new SquareGridLayer({
      onClick: (i, e) => cb.current.onPick && cb.current.onPick(i, e),
      onHover: (i) => cb.current.onHover && cb.current.onHover(i),
    });
    layer.addTo(map);
    ref.current = layer;
    return () => { layer.remove(); ref.current = null; };
  }, [map]);

  useEffect(() => {
    const layer = ref.current;
    if (!layer || !cells || !cells.lon) return;
    layer.setCells(cells.lon, cells.lat, sizeM);
    if (fitOnce && !fitted.current && cells.n) {
      const b = layer.getBoundsLatLng();
      if (b) { fitted.current = true; map.fitBounds(b.pad(0.08)); }
    }
  }, [map, cells, sizeM, fitOnce]);

  // colors/outline đổi sau khi cells đổi (React chạy effect theo thứ tự khai báo) nên không bị lệch chỉ số
  useEffect(() => {
    const layer = ref.current;
    if (!layer || !cells || !colors || colors.length !== cells.n) return;
    layer.setOutline(outline || null);
    layer.setColors(colors);
  }, [cells, colors, outline]);

  useEffect(() => { if (ref.current) ref.current.setSelected(selected); }, [selected, cells]);
  useEffect(() => { if (ref.current) ref.current.setOpacity(opacity); }, [opacity]);
  return null;
}
