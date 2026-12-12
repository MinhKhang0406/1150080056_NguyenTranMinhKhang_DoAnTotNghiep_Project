// Tab "Dự báo": lưới ô vuông theo (t, δt) + dải bất định + ô không có dữ liệu + giải thích từng ô (SHAP).
// Render bên trong <MapContainer> (vẽ lớp bản đồ) và đẩy panel/chú thích sang hai vùng của trang qua portal (giống các tab Nhóm 2).
import { useCallback, useEffect, useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import L from 'leaflet';
import { useMap } from 'react-leaflet';
import {
  Card, DistrictOutline, ErrorBox, Loading, Note, PointsLayer, Seg, Stat, TabFrame, Field,
} from '../urban/UrbanShared';
import { esc } from '../urban/urbanUtils';
// Phải ghi rõ đuôi .jsx: trên Windows/macOS (không phân biệt hoa thường) './SquareGrid' bị Vite hiểu nhầm thành squareGrid.js (lớp Leaflet), không phải component.
import SquareGrid from './SquareGrid.jsx';
import ShapPanel from './ShapPanel';
import { forecastColors, FIXED_DOMAIN, gradientCss, LAYERS, MASKED } from './forecastColors';
import { columnar, fmtDate, gridStats, headlineVerification, num, reasonList, reasonText } from './forecastLogic';
import { useForecast } from './forecastApi';

function Legend({ legend, masked, maskAt, showNoData, nOor }) {
  return (
    <div>
      <div className="uh-legend-t">{legend.title}</div>
      <div className="uh-grad" style={{ background: `linear-gradient(to right, ${gradientCss(legend.stops)})` }} />
      <div className="uh-grad-l"><span>{num(legend.lo, legend.lo % 1 ? 1 : 0)}</span><span>{num(legend.hi, legend.hi % 1 ? 1 : 0)}</span></div>
      {legend.fixed ? <div className="uh-legend-n">Thang cố định {FIXED_DOMAIN[0]}–{FIXED_DOMAIN[1]} °C — so sánh được giữa các lần dự báo</div> : null}
      {showNoData ? <div className="uh-legend-i"><i className="fc-sw-hatch" />Không có dữ liệu đầu vào (không dự báo)</div> : null}
      {maskAt !== null ? <div className="uh-legend-i"><i style={{ background: MASKED, borderRadius: 2 }} />Khoảng tin cậy &gt; {num(maskAt, 1)} °C ({masked} ô) — quá bất định</div> : null}
      {nOor ? <div className="uh-legend-i"><i className="fc-sw-oor" />δt ngoài miền mô hình đã học ({nOor} ô)</div> : null}
    </div>
  );
}

// Nội dung popup (HTML — mọi giá trị chữ đều qua esc())
function popupHtml(cells, i, used) {
  const name = esc(cells.ADM2_NAME[i] || '—');
  if (!cells.has_data[i]) {
    return `<div style="font-size:13px;line-height:1.5"><b>${name}</b><br/><b>Không có dữ liệu</b><br/>${esc(reasonText(cells.reason[i]))}</div>`;
  }
  const lines = [
    `<b>${name}</b> · ô #${esc(cells.point_id[i])}`,
    `LST dự báo (${esc(fmtDate(used.date_forecast))}): <b>${num(cells.pred[i])} °C</b>`,
    `Khoảng tin cậy: ${num(cells.lo[i])} – ${num(cells.hi[i])} °C (rộng ${num(cells.hi[i] - cells.lo[i])})`,
    `LST hiện tại (t): ${num(cells.LST_t[i])} °C`,
  ];
  if (cells.oor[i]) lines.push('<span style="color:#92400e">⚠ δt nằm ngoài miền mô hình đã học — kém tin cậy</span>');
  return `<div style="font-size:13px;line-height:1.5">${lines.join('<br/>')}</div>`;
}

export default function ForecastTab({ ui, ctl }) {
  const { dateT, delta, runs, cellSize, onDateT } = ctl;
  const map = useMap();
  useEffect(() => () => { map.closePopup(); }, [map]); // đổi tab thì đóng popup của tab cũ
  const [layer, setLayer] = useState('pred');
  const [scaleMode, setScaleMode] = useState('fixed');
  const [renderMode, setRenderMode] = useState('squares');
  const [showNoData, setShowNoData] = useState(true);
  const [markOor, setMarkOor] = useState(true);
  const [maskOn, setMaskOn] = useState(false);
  const [maskVal, setMaskVal] = useState(null);
  const [hover, setHover] = useState(-1);

  const pts = useForecast('/points', { date_t: dateT, delta_t: delta }, Boolean(dateT && delta !== null), { keepPrevious: true });
  const cells = useMemo(() => (pts.data ? columnar(pts.data) : null), [pts.data]);
  const used = pts.data ? pts.data.used : null;
  const stats = useMemo(() => (cells ? gridStats(cells) : null), [cells]);

  // Ngưỡng ẩn mặc định = phân vị 75% độ rộng hiện tại (làm tròn 0,5); người dùng kéo để đổi
  const defaultMask = stats && Number.isFinite(stats.medianWidth) ? Math.max(1, Math.round(stats.medianWidth * 2) / 2) : 4;
  const maskAt = maskOn ? (maskVal ?? defaultMask) : null;
  const widthMax = stats && Number.isFinite(stats.p95Width) ? Math.max(2, Math.ceil(stats.p95Width)) : 10;

  const paint = useMemo(() => (cells ? forecastColors(cells, { layer, scaleMode, maxWidth: maskAt, showNoData }) : null), [cells, layer, scaleMode, maskAt, showNoData]);
  const outline = useMemo(() => {
    if (!cells || !markOor) return null;
    const out = [];
    for (let i = 0; i < cells.n; i += 1) if (cells.oor[i] && cells.has_data[i]) out.push(i);
    return out;
  }, [cells, markOor]);

  // Chọn theo point_id (bền qua các lần dự báo); chỉ số ô được suy ra từ lưới hiện tại
  const [pickedId, setPickedId] = useState(null);
  const selected = useMemo(() => (cells && pickedId !== null ? cells.point_id.indexOf(pickedId) : -1), [cells, pickedId]);
  const selectedId = pickedId;

  const onPick = useCallback((i, e) => {
    if (!cells) return;
    setPickedId(cells.point_id[i]);
    if (used) L.popup({ maxWidth: 300 }).setLatLng(e ? e.latlng : [cells.lat[i], cells.lon[i]]).setContent(popupHtml(cells, i, used)).openOn(map);
  }, [cells, used, map]);

  const rowsForPoints = useMemo(() => {
    if (!cells || renderMode !== 'points') return [];
    const out = [];
    for (let i = 0; i < cells.n; i += 1) out.push({ i, lat: cells.lat[i], lon: cells.lon[i] });
    return out;
  }, [cells, renderMode]);
  const pointStyle = useCallback((r) => {
    const c = paint ? paint.colors[r.i] : null;
    return { fill: c && c !== '__hatch' ? c : '#e2e8f0', color: c === '__hatch' ? '#94a3b8' : c || '#e2e8f0', opacity: c === '__hatch' ? 0.5 : 0.9 };
  }, [paint]);
  const pointPopup = useCallback((r) => (cells && used ? popupHtml(cells, r.i, used) : ''), [cells, used]);

  const run = runs.find((r) => r.date_t === dateT) || null;
  const hv = run ? headlineVerification(run) : null;
  const latestShap = useMemo(() => [...runs].reverse().find((r) => r.has_shap)?.date_t || null, [runs]);
  const noDataReasons = pts.data ? reasonList(pts.data.reasons) : [];
  const hoverText = cells && hover >= 0
    ? (cells.has_data[hover] ? `${cells.ADM2_NAME[hover]}: ${num(cells.pred[hover])} °C (${num(cells.lo[hover])}–${num(cells.hi[hover])})` : `${cells.ADM2_NAME[hover]}: không có dữ liệu`)
    : null;

  const panel = (
    <>
      {pts.error ? <ErrorBox message={pts.error} /> : null}
      {!cells && !pts.error ? <Loading /> : null}

      <Card title="Lớp hiển thị" subtitle="Bấm vào một ô trên bản đồ để xem vì sao nó nóng. Kéo thanh thời gian ở dưới bản đồ để đổi lần dự báo và δt.">
        <Seg value={layer} onChange={setLayer} options={LAYERS} />
        <div className="uh-row wrap">
          <Seg value={scaleMode} onChange={setScaleMode} options={[
            { value: 'fixed', label: `Thang cố định ${FIXED_DOMAIN[0]}–${FIXED_DOMAIN[1]}`, title: 'Cùng một thang màu cho mọi lần dự báo — so sánh giữa các ngày', disabled: layer === 'width' },
            { value: 'auto', label: 'Tự co giãn', title: 'Thang theo phân vị 2–98% của lưới đang xem — rõ chênh lệch trong một lần', disabled: layer === 'width' },
          ]} />
          <Seg value={renderMode} onChange={setRenderMode} options={[
            { value: 'squares', label: 'Ô vuông', title: 'Một canvas, mỗi ô là hình vuông 1 km (nhanh, liền mạch)' },
            { value: 'points', label: 'Chấm', title: 'Cách vẽ cũ bằng circleMarker (chậm khi nhiều ô, trông thô)' },
          ]} />
        </div>
        <div className="fc-opts">
          <label><input type="checkbox" checked={showNoData} onChange={(e) => setShowNoData(e.target.checked)} /> Hiện vùng “không có dữ liệu” (gạch chéo)</label>
          <label><input type="checkbox" checked={markOor} onChange={(e) => setMarkOor(e.target.checked)} /> Viền ô có δt ngoài miền đã học</label>
          <label><input type="checkbox" checked={maskOn} onChange={(e) => setMaskOn(e.target.checked)} /> Mờ các ô quá bất định</label>
        </div>
        {maskOn ? (
          <Field label={`Ẩn ô có khoảng tin cậy rộng hơn ${num(maskAt, 1)} °C`}>
            <input type="range" min={0.5} max={widthMax} step={0.1} value={maskAt} onChange={(e) => setMaskVal(Number(e.target.value))} aria-label="Ngưỡng độ rộng khoảng tin cậy" />
          </Field>
        ) : null}
      </Card>

      {stats && used ? (
        <Card
          title={`Lưới dự báo t = ${fmtDate(used.date_t)}, δt = ${used.delta_t} ngày`}
          subtitle={`Dự báo cho ngày ${fmtDate(used.date_forecast)} · mô hình ${pts.data.model || '—'} · khoảng tin cậy ${pts.data.interval_coverage ? `${Math.round(pts.data.interval_coverage * 100)}%` : ''} (${pts.data.interval_method || '—'})`}
        >
          <div className="uh-stats">
            <Stat label="Ô có dự báo" value={`${stats.nWith}/${stats.n}`} hint={`${num((stats.nWith / Math.max(1, stats.n)) * 100, 0)}% lưới`} />
            <Stat label="LST dự báo TB" value={`${num(stats.meanPred)} °C`} hint={`P5–P95: ${num(stats.p05)} … ${num(stats.p95)}`} />
            <Stat label="Độ rộng khoảng TB" value={`${num(stats.meanWidth)} °C`} hint={`trung vị ${num(stats.medianWidth)}`} />
          </div>
          {used.delta_t !== ctl.delta ? <Note tone="warn">Lần này không có δt = {ctl.delta}; đang hiện δt gần nhất ({used.delta_t}).</Note> : null}
          {stats.nNoData ? (
            <>
              <p className="uh-sub"><b>{stats.nNoData} ô không có dữ liệu</b> nên <b>không được dự báo</b> (thay vì đoán bừa):</p>
              <ul className="fc-reasons">{noDataReasons.map((r) => <li key={r.reason}><b>{r.n}</b> ô — {r.text}</li>)}</ul>
            </>
          ) : null}
          {stats.nOor ? <p className="uh-note-inline">⚠ {stats.nOor} ô có δt ngoài miền mô hình đã học — kém tin cậy.</p> : null}
          {hv ? (
            <Note tone="info">
              Lần dự báo này đã được đối chiếu với ảnh Landsat thật ngày {fmtDate(hv.date_obs)} (δt thực {hv.delta_actual} ngày): RMSE {num(hv.rmse, 2)} °C trên {hv.n} ô.{' '}
              <button type="button" className="fc-link" onClick={() => ctl.onTab('verify')}>Xem tự kiểm chứng →</button>
            </Note>
          ) : null}
        </Card>
      ) : null}

      {selectedId !== null ? (
        <ShapPanel
          pointId={selectedId}
          dateT={dateT}
          delta={used ? used.delta_t : delta}
          hasShap={Boolean(run && run.has_shap)}
          latestShapDate={latestShap}
          onJump={onDateT}
        />
      ) : (
        <Note>Chưa chọn ô nào — bấm vào một ô màu trên bản đồ để xem SHAP (“vì sao nóng”) và khoảng tin cậy của ô đó.</Note>
      )}
    </>
  );

  const legend = paint && stats ? (
    <Legend legend={paint.legend} masked={paint.masked} maskAt={maskAt} showNoData={showNoData && stats.nNoData > 0} nOor={markOor ? stats.nOor : 0} />
  ) : null;

  return (
    <>
      <DistrictOutline boundary={ui.boundary} />
      {cells && paint && renderMode === 'squares' ? (
        <SquareGrid cells={cells} sizeM={cellSize} colors={paint.colors} outline={outline} selected={selected} onPick={onPick} onHover={setHover} />
      ) : null}
      {cells && paint && renderMode === 'points' ? <PointsLayer rows={rowsForPoints} styleFn={pointStyle} popupFn={pointPopup} /> : null}
      {hoverText && ui.chip ? createPortal(<div className="fc-hover">{hoverText}</div>, ui.chip) : null}
      <TabFrame ui={ui} panel={panel} legend={legend} />
    </>
  );
}
