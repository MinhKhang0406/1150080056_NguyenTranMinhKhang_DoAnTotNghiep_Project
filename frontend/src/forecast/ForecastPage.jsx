// Trang /du-bao — DỰ BÁO THEO THỜI GIAN + TỰ KIỂM CHỨNG (Nhóm 3).
//   * Thanh thời gian trên bản đồ: kéo qua các lần dự báo (t), chọn δt, phát tự động.
//   * Lưới ô vuông vẽ bằng một canvas; dải bất định; vùng “không có dữ liệu”; bấm ô -> SHAP “vì sao nóng”.
//   * Tab “Tự kiểm chứng”: dự báo vs LST Landsat thật, RMSE chạy theo thời gian, cảnh báo xuống cấp.
// Địa chỉ chia sẻ được: /du-bao?tab=forecast|verify&date_t=YYYY-MM-DD&delta_t=8
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { MapContainer, TileLayer } from 'react-leaflet';
import 'leaflet/dist/leaflet.css';
import '../urban/urban.css';
import './forecast.css';
import { ErrorBox, Loading, Note } from '../urban/UrbanShared';
import { useBoundary } from '../urban/urbanUtils';
import ForecastTab from './ForecastTab';
import VerifyTab from './VerifyTab';
import TimeBar from './TimeBar';
import DataBadge from './DataBadge';
import ErrorBoundary from './ErrorBoundary';
import { nearestDelta, runIndex } from './forecastLogic';
import { prefetchForecast, useForecast } from './forecastApi';

const TABS = [
  { id: 'forecast', label: 'Dự báo & giải thích', Component: ForecastTab },
  { id: 'verify', label: 'Tự kiểm chứng', Component: VerifyTab },
];

const headerLinkStyle = {
  color: 'white', textDecoration: 'none', padding: '6px 14px', border: '1px solid #475569', borderRadius: '6px', fontSize: '14px',
};

const PLAY_MS = 1100;

// Bọc ErrorBoundary: nếu một component con lỗi khi render, hiện nội dung lỗi thay vì trắng cả trang
export default function ForecastPage() {
  return (
    <ErrorBoundary>
      <ForecastPageInner />
    </ErrorBoundary>
  );
}

function ForecastPageInner() {
  const [params, setParams] = useSearchParams();
  const [bodyEl, setBodyEl] = useState(null);
  const [legendEl, setLegendEl] = useState(null);
  const [chipEl, setChipEl] = useState(null);
  const [playing, setPlaying] = useState(false);
  const sideRef = useRef(null);

  const runsQ = useForecast('/runs', {});
  const runs = useMemo(() => (runsQ.data ? runsQ.data.runs : []), [runsQ.data]);
  const cellSize = runsQ.data && runsQ.data.cell_size_m ? runsQ.data.cell_size_m : 1000;
  const { boundary, done: boundaryDone } = useBoundary();

  const active = TABS.find((t) => t.id === params.get('tab')) || TABS[0];
  const run = runs.length ? runs[runIndex(runs, params.get('date_t'))] : null;
  const dateT = run ? run.date_t : null;
  const wantDelta = Number(params.get('delta_t'));
  const delta = run ? nearestDelta(run.deltas, Number.isFinite(wantDelta) && params.get('delta_t') ? wantDelta : null) : null;

  const patch = useCallback((changes) => {
    const next = new URLSearchParams(params);
    Object.entries(changes).forEach(([k, v]) => { if (v === null || v === undefined) next.delete(k); else next.set(k, String(v)); });
    setParams(next, { replace: true });
  }, [params, setParams]);

  const onDateT = useCallback((d) => patch({ date_t: d }), [patch]);
  const onDelta = useCallback((d) => patch({ delta_t: d }), [patch]);
  const onTab = useCallback((id) => {
    setPlaying(false);
    patch({ tab: id });
    if (sideRef.current) sideRef.current.scrollTop = 0;
  }, [patch]);

  // Phát tự động: tải trước khung kế tiếp rồi mới chuyển (tối thiểu PLAY_MS) để bản đồ không giật; hết lần cuối thì dừng
  useEffect(() => {
    if (!playing || !runs.length || active.id !== 'forecast') return undefined;
    const i = runIndex(runs, dateT);
    const next = runs[i + 1] || null;
    let alive = true;
    const wait = new Promise((r) => { setTimeout(r, next ? PLAY_MS : 0); });
    const pre = next ? prefetchForecast('/points', { date_t: next.date_t, delta_t: nearestDelta(next.deltas, delta) }) : null;
    Promise.all([wait, pre]).then(() => {
      if (!alive) return;
      if (next) onDateT(next.date_t); else setPlaying(false);
    });
    return () => { alive = false; };
  }, [playing, runs, dateT, delta, active.id, onDateT]);

  const togglePlay = () => {
    if (!playing && runs.length && runIndex(runs, dateT) >= runs.length - 1) onDateT(runs[0].date_t); // đang ở cuối -> phát lại từ đầu
    setPlaying((p) => !p);
  };

  const ui = useMemo(() => ({ body: bodyEl, legend: legendEl, chip: chipEl, boundary, boundaryDone }), [bodyEl, legendEl, chipEl, boundary, boundaryDone]);
  const ctl = useMemo(() => ({ dateT, delta, runs, cellSize, onDateT, onTab }), [dateT, delta, runs, cellSize, onDateT, onTab]);
  const Tab = active.Component;
  const showMap = active.id === 'verify' || Boolean(run);

  return (
    <div className="uh-page fc-page">
      <header className="uh-header">
        <div>
          <h2>Dự báo LST theo thời gian &amp; tự kiểm chứng</h2>
          <span>Time slider · δt · dải bất định · SHAP “vì sao nóng” · đối chiếu với ảnh Landsat thật</span>
        </div>
        <div className="fc-hdr-right">
          <DataBadge />
          <Link to="/" style={headerLinkStyle}>← Bản đồ chính</Link>
          <Link to="/phan-tich" style={headerLinkStyle}>Phân tích đô thị</Link>
        </div>
      </header>

      <div className="uh-main">
        <div className="uh-map">
          <MapContainer center={[10.9, 106.8]} zoom={9} zoomSnap={0.25} preferCanvas style={{ height: '100%', width: '100%' }}>
            <TileLayer
              url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
              attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
            />
            {showMap ? <Tab key={active.id} ui={ui} ctl={ctl} /> : null}
          </MapContainer>
          <div className="uh-legend fc-legend" ref={setLegendEl} />
          <div className="fc-chip-slot" ref={setChipEl} />
          {active.id === 'forecast' && run ? (
            <TimeBar runs={runs} dateT={dateT} delta={delta} onDateT={onDateT} onDelta={onDelta} playing={playing} onTogglePlay={togglePlay} />
          ) : null}
          {boundaryDone && !boundary ? (
            <div className="uh-warnchip fc-warnchip">Chưa tải được lớp ranh giới (cần PostGIS + bảng admin_boundaries) — bản đồ chỉ hiện ô lưới.</div>
          ) : null}
        </div>

        <aside className="uh-side" ref={sideRef}>
          <nav className="uh-tabs" role="tablist" aria-label="Chức năng">
            {TABS.map((t) => (
              <button key={t.id} type="button" role="tab" aria-selected={t.id === active.id} className={t.id === active.id ? 'on' : ''} onClick={() => onTab(t.id)}>
                {t.label}
              </button>
            ))}
          </nav>
          <div className="uh-body">
            {runsQ.error ? <ErrorBox message={runsQ.error} /> : null}
            {runsQ.loading ? <Loading /> : null}
            {runsQ.data && !runs.length ? (
              <Note tone="warn"><b>Chưa có lần dự báo nào trong CSDL.</b> Chạy <code>scripts/10_build_inference_grid.py</code> → <code>10b_add_intervals_to_grid.py</code> rồi <code>scripts/24_export_to_postgis_nhom3.py --tables cells</code>.</Note>
            ) : null}
            <div className="uh-slot" ref={setBodyEl} />
          </div>
        </aside>
      </div>
    </div>
  );
}
