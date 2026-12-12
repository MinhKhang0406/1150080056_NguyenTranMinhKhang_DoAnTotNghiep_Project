// Thành phần dùng chung cho trang phân tích đô thị (Nhóm 2): lớp bản đồ, khung tab, thẻ, chú thích...
// File này CHỈ export component (quy tắc react-refresh); hằng số/hàm/hook nằm ở urbanUtils.js.
import { useEffect, useRef } from 'react';
import { createPortal } from 'react-dom';
import L from 'leaflet';
import { GeoJSON, useMap } from 'react-leaflet';
import './chartSetup';

// ---------------------------------------------------------------- lớp bản đồ
const radiusFor = (zoom) => Math.max(2.5, Math.min(9, zoom - 5.5));

// Vẽ hàng chục nghìn điểm bằng L.circleMarker tạo thẳng (không tạo một component React cho mỗi điểm) trên canvas của bản đồ.
//   rows    : mảng {lat, lon, ...}  (nhớ useMemo để không vẽ lại mỗi lần render)
//   styleFn : row -> { fill, color?, weight?, opacity? }   (nhớ useCallback)
//   popupFn : row -> chuỗi HTML (nhớ esc() mọi giá trị chữ)  (nhớ useCallback)
export function PointsLayer({ rows, styleFn, popupFn }) {
  const map = useMap();
  const fitted = useRef(false);
  useEffect(() => {
    const group = L.layerGroup();
    const radius = radiusFor(map.getZoom());
    const markers = rows.map((row) => {
      const st = styleFn(row);
      const m = L.circleMarker([row.lat, row.lon], {
        radius,
        weight: st.weight ?? 0.6,
        color: st.color ?? st.fill,
        fillColor: st.fill,
        fillOpacity: st.opacity ?? 0.85,
      });
      if (popupFn) {
        m.on('click', () => L.popup({ maxWidth: 300 }).setLatLng(m.getLatLng()).setContent(popupFn(row)).openOn(map));
      }
      return m.addTo(group);
    });
    group.addTo(map);
    const onZoom = () => {
      const r = radiusFor(map.getZoom());
      markers.forEach((m) => m.setRadius(r));
    };
    map.on('zoomend', onZoom);
    if (!fitted.current && rows.length) {
      fitted.current = true;
      map.fitBounds(L.latLngBounds(rows.map((r) => [r.lat, r.lon])).pad(0.08));
    }
    return () => {
      map.off('zoomend', onZoom);
      group.remove();
    };
  }, [map, rows, styleFn, popupFn]);
  return null;
}

// Viền quận/huyện mỏng làm nền cho các tab điểm (không bắt chuột để vẫn bấm được vào điểm)
export function DistrictOutline({ boundary }) {
  if (!boundary) return null;
  return (
    <GeoJSON
      data={boundary}
      interactive={false}
      style={() => ({ color: '#475569', weight: 1, fillOpacity: 0, opacity: 0.7 })}
    />
  );
}

// Tô màu quận theo giá trị. `version` đổi => vẽ lại (gắn lại tooltip/sự kiện).
export function DistrictChoropleth({ boundary, version, styleOf, tipOf, onPick }) {
  if (!boundary) return null;
  return (
    <GeoJSON
      key={version}
      data={boundary}
      style={(f) => styleOf((f.properties && f.properties.ADM2_NAME) || '')}
      onEachFeature={(f, layer) => {
        const name = (f.properties && f.properties.ADM2_NAME) || '';
        layer.bindTooltip(tipOf(name), { sticky: true });
        if (onPick) layer.on('click', () => onPick(name));
      }}
    />
  );
}

// ---------------------------------------------------------------- khung tab: bản đồ ở trong MapContainer, panel/chú thích ở ngoài
// Mỗi tab render các lớp bản đồ trực tiếp + đẩy panel và chú thích sang hai vùng của trang qua portal.
export function TabFrame({ ui, panel, legend }) {
  return (
    <>
      {ui.body ? createPortal(panel, ui.body) : null}
      {ui.legend && legend ? createPortal(legend, ui.legend) : null}
    </>
  );
}

// ---------------------------------------------------------------- thẻ, số liệu, cảnh báo
export function Card({ title, subtitle, children, className = '' }) {
  return (
    <section className={`uh-card ${className}`}>
      {title ? <h3>{title}</h3> : null}
      {subtitle ? <p className="uh-sub">{subtitle}</p> : null}
      {children}
    </section>
  );
}

export function Stat({ label, value, hint, tone }) {
  return (
    <div className={`uh-stat ${tone ? `tone-${tone}` : ''}`}>
      <div className="uh-stat-v">{value}</div>
      <div className="uh-stat-l">{label}</div>
      {hint ? <div className="uh-stat-h">{hint}</div> : null}
    </div>
  );
}

export function Note({ children, tone = 'info' }) {
  return <div className={`uh-note ${tone}`}>{children}</div>;
}

// Cảnh báo bắt buộc của kịch bản phủ xanh: hiển thị cố định ở đầu tab và trên chú thích bản đồ
export function Disclaimer({ text, compact }) {
  return (
    <div className={`uh-disclaimer ${compact ? 'compact' : ''}`} role="note">
      <strong>KỊCH BẢN THỐNG KÊ — KHÔNG PHẢI QUAN HỆ NHÂN QUẢ</strong>
      {compact ? null : <span>{text}</span>}
    </div>
  );
}

export function Loading({ children = 'Đang tải dữ liệu...' }) {
  return <div className="uh-loading">{children}</div>;
}

export function ErrorBox({ message }) {
  return <div className="uh-error">⚠️ {message}</div>;
}

// Điều khiển dạng nút chọn một trong nhiều
export function Seg({ options, value, onChange }) {
  return (
    <div className="uh-seg" role="group">
      {options.map((o) => (
        <button
          key={String(o.value)}
          type="button"
          className={o.value === value ? 'on' : ''}
          onClick={() => onChange(o.value)}
          title={o.title}
          disabled={o.disabled}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Field({ label, children }) {
  return (
    <label className="uh-field">
      <span>{label}</span>
      {children}
    </label>
  );
}

// Thanh ngang nhỏ (0..max) dùng trong bảng
export function MiniBar({ value, max = 1, color = '#f46d43' }) {
  const w = Number.isFinite(value) && max > 0 ? Math.max(0, Math.min(1, value / max)) * 100 : 0;
  return (
    <div className="uh-minibar" aria-hidden="true">
      <div style={{ width: `${w}%`, background: color }} />
    </div>
  );
}

// Ước lượng + khoảng tin cậy trên một trục chung (dạng forest plot thu nhỏ); đường dọc là mốc 0
export function Whisker({ est, lo, hi, min, max, width = 132, color = '#1e293b' }) {
  const span = max - min > 0 ? max - min : 1;
  const x = (v) => 4 + ((Math.max(min, Math.min(max, v)) - min) / span) * (width - 8);
  const ok = [est, lo, hi].every((v) => Number.isFinite(v));
  return (
    <svg width={width} height={18} role="img" aria-label="Độ dốc Theil-Sen và khoảng tin cậy 95%">
      {min < 0 && max > 0 ? <line x1={x(0)} x2={x(0)} y1={1} y2={17} stroke="#94a3b8" strokeDasharray="2 2" /> : null}
      {ok ? (
        <>
          <line x1={x(lo)} x2={x(hi)} y1={9} y2={9} stroke={color} strokeWidth={2} />
          <line x1={x(lo)} x2={x(lo)} y1={5} y2={13} stroke={color} />
          <line x1={x(hi)} x2={x(hi)} y1={5} y2={13} stroke={color} />
          <circle cx={x(est)} cy={9} r={3.6} fill={color} />
        </>
      ) : null}
    </svg>
  );
}

// Thang màu liên tục cho chú thích
export function GradientBar({ stops, left, right, mid }) {
  return (
    <div>
      <div className="uh-grad" style={{ background: `linear-gradient(to right, ${stops.join(', ')})` }} />
      <div className="uh-grad-l">
        <span>{left}</span>
        {mid !== undefined ? <span>{mid}</span> : null}
        <span>{right}</span>
      </div>
    </div>
  );
}

export function ChartBox({ height = 220, children }) {
  return <div className="uh-chart" style={{ height }}>{children}</div>;
}

// ---------------------------------------------------------------- markdown tối giản (chỉ cho heatwave_findings do script tự sinh)
function Inline({ text }) {
  const parts = text.split(/(\*\*[^*]+\*\*)/g).filter((s) => s !== '');
  return parts.map((p, i) => (p.startsWith('**') && p.endsWith('**')
    ? <strong key={i}>{p.slice(2, -2)}</strong> : <span key={i}>{p}</span>));
}

export function Markdown({ text }) {
  const blocks = [];
  let list = null;
  String(text || '').split('\n').forEach((raw) => {
    const line = raw.trimEnd();
    if (/^\s*-\s+/.test(line)) {
      if (!list) { list = { type: 'ul', items: [] }; blocks.push(list); }
      list.items.push(line.replace(/^\s*-\s+/, ''));
      return;
    }
    list = null;
    if (!line.trim()) return;
    const h = /^(#{1,4})\s+(.*)$/.exec(line);
    if (h) { if (h[1].length > 1) blocks.push({ type: 'h', level: h[1].length, text: h[2] }); }
    else blocks.push({ type: 'p', text: line });
  });
  return (
    <div className="uh-md">
      {blocks.map((b, i) => {
        if (b.type === 'ul') {
                return <ul key={i}>{b.items.map((it, j) => <li key={j}><Inline text={it} /></li>)}</ul>;
        }
        if (b.type === 'h') {
                return <h4 key={i} className={`lv${b.level}`}>{b.text}</h4>;
        }
            return <p key={i}><Inline text={b.text} /></p>;
      })}
    </div>
  );
}

// Nút gập/mở chi tiết
export function Details({ summary, children }) {
  return (
    <details className="uh-details">
      <summary>{summary}</summary>
      <div>{children}</div>
    </details>
  );
}
