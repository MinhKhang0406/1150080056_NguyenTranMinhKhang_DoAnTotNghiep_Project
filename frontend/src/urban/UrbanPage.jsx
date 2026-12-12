// Trang /phan-tich — PHÂN TÍCH ĐÔ THỊ (Nhóm 2): điểm nóng Gi*, xu hướng SUHII, kịch bản phủ xanh, case study đợt nóng.
// Một bản đồ dùng chung; mỗi tab vẽ lớp của nó lên bản đồ và đẩy panel/chú thích sang hai vùng bên cạnh (portal).
import { useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { MapContainer, TileLayer } from 'react-leaflet';
import 'leaflet/dist/leaflet.css';
import './urban.css';
import HotspotTab from './HotspotTab';
import SuhiiTab from './SuhiiTab';
import ScenarioTab from './ScenarioTab';
import HeatwaveTab from './HeatwaveTab';
import { ErrorBox, Loading, Note } from './UrbanShared';
import { useBoundary, useUrban } from './urbanUtils';
import DataBadge from '../forecast/DataBadge';

const TABS = [
  { id: 'hotspot', label: 'Điểm nóng Gi*', Component: HotspotTab, script: '17_hotspot_gi.py' },
  { id: 'suhii', label: 'Xu hướng SUHII', Component: SuhiiTab, script: '18_suhii_trend.py' },
  { id: 'scenario', label: 'Kịch bản phủ xanh', Component: ScenarioTab, script: '19_green_scenario.py' },
  { id: 'heatwave', label: 'Đợt nóng', Component: HeatwaveTab, script: '20_heatwave_case_study.py' },
];

const headerLinkStyle = {
  color: 'white',
  textDecoration: 'none',
  padding: '6px 14px',
  border: '1px solid #475569',
  borderRadius: '6px',
  fontSize: '14px',
};

export default function UrbanPage() {
  const [params, setParams] = useSearchParams();
  const active = TABS.find((t) => t.id === params.get('tab')) || TABS[0];
  const [bodyEl, setBodyEl] = useState(null);
  const [legendEl, setLegendEl] = useState(null);
  const sideRef = useRef(null);

  const status = useUrban('/status', {});
  const { boundary, done: boundaryDone } = useBoundary();
  const ui = useMemo(() => ({ body: bodyEl, legend: legendEl, boundary, boundaryDone }), [bodyEl, legendEl, boundary, boundaryDone]);

  const groups = status.data ? status.data.groups : null;
  const ready = Boolean(groups && groups[active.id]);
  const missing = status.data && status.data.missing ? status.data.missing[active.id] : null;
  const Tab = active.Component;

  const pick = (id) => {
    setParams({ tab: id }, { replace: true });
    if (sideRef.current) sideRef.current.scrollTop = 0;
  };

  return (
    <div className="uh-page">
      <header className="uh-header">
        <div>
          <h2>Phân tích đô thị — đảo nhiệt TP.HCM</h2>
          <span>Điểm nóng Gi* · Xu hướng SUHII · Kịch bản phủ xanh · Đợt nóng mùa khô</span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap', justifyContent: 'flex-end' }}>
          <DataBadge />
          <Link to="/du-bao" style={headerLinkStyle}>Dự báo &amp; kiểm chứng</Link>
          <Link to="/" style={headerLinkStyle}>← Bản đồ dự báo</Link>
        </div>
      </header>

      <div className="uh-main">
        <div className="uh-map">
          <MapContainer center={[10.9, 106.8]} zoom={9} preferCanvas style={{ height: '100%', width: '100%' }}>
            <TileLayer
              url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
              attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
            />
            {ready ? <Tab key={active.id} ui={ui} /> : null}
          </MapContainer>
          <div className="uh-legend" ref={setLegendEl} />
          {boundaryDone && !boundary ? (
            <div className="uh-warnchip">Chưa tải được lớp ranh giới (cần PostGIS + bảng admin_boundaries) — bản đồ chỉ hiện điểm.</div>
          ) : null}
        </div>

        <aside className="uh-side" ref={sideRef}>
          <nav className="uh-tabs" role="tablist" aria-label="Nhóm phân tích">
            {TABS.map((t) => (
              <button
                key={t.id}
                type="button"
                role="tab"
                aria-selected={t.id === active.id}
                className={t.id === active.id ? 'on' : ''}
                onClick={() => pick(t.id)}
              >
                {t.label}
              </button>
            ))}
          </nav>
          <div className="uh-body">
            {status.error ? <ErrorBox message={status.error} /> : null}
            {status.loading ? <Loading /> : null}
            {status.data && !ready ? (
              <Note tone="warn">
                <b>Chưa có dữ liệu cho tab này.</b>
                {missing ? <> Thiếu bảng: <code>{missing.join(', ')}</code>.</> : null}
                {' '}Chạy <code>scripts/{active.script}</code> rồi <code>scripts/21_export_to_postgis_urban.py --tables {active.id}</code>.
              </Note>
            ) : null}
            <div className="uh-slot" ref={setBodyEl} />
          </div>
        </aside>
      </div>
    </div>
  );
}
