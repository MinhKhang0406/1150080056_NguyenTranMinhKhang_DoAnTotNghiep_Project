// Tab 1 — Điểm nóng/lạnh Getis-Ord Gi* (script 17). Dữ liệu: /api/urban/hotspot/*
import { useCallback, useMemo, useState } from 'react';
import { Line } from 'react-chartjs-2';
import {
  Card, ChartBox, DistrictOutline, ErrorBox, Loading, MiniBar, Note, PointsLayer, Seg, TabFrame,
} from './UrbanShared';
import {
  HOT_CLASSES, HOT_COLORS, HOT_LABELS, SEASON_LABEL, ACCENT, BLUE,
  esc, fmt, pct, pstr, toObjects, useUrban,
} from './urbanUtils';

const LAYERS = [
  { value: 'mean', label: 'Trung bình quan sát', title: 'Gi* trên dị thường LST trung bình theo mùa (2019–2026)' },
  { value: 'forecast', label: 'LST dự báo', title: 'Gi* trên LST dự báo của một ngày' },
  { value: 'date', label: 'Một ngày quan sát', title: 'Gi* trên một ngày Landsat đã xuất' },
];

export default function HotspotTab({ ui }) {
  const [layer, setLayer] = useState('mean');
  const [scope, setScope] = useState('all');
  const [obsDate, setObsDate] = useState(null);
  const [fcDate, setFcDate] = useState(null);
  const [hidden, setHidden] = useState(() => new Set());

  const dates = useUrban('/hotspot/dates', {});
  const obsDates = dates.data ? dates.data.observed_dates : [];
  const fcDates = dates.data ? dates.data.forecast_dates : [];
  const hasObs = obsDates.length > 0;
  const hasFc = fcDates.length > 0;

  // Ngày đang dùng: người dùng chọn, nếu chưa chọn thì lấy ngày mới nhất có trong CSDL
  const useDate = layer === 'date' ? (obsDate || obsDates[0]) : layer === 'forecast' ? (fcDate || fcDates[0]) : null;
  const ptsParams = layer === 'mean' ? { layer, scope } : { layer, date: useDate };
  const ptsEnabled = layer === 'mean' || Boolean(useDate);
  const pts = useUrban('/hotspot/points', ptsParams, ptsEnabled);
  const rows = useMemo(() => (pts.data ? toObjects(pts.data) : []), [pts.data]);

  const counts = useMemo(() => {
    const c = Object.fromEntries(HOT_CLASSES.map((k) => [k, 0]));
    rows.forEach((r) => { if (c[r.cls] !== undefined) c[r.cls] += 1; });
    return c;
  }, [rows]);
  const total = rows.length;
  const nHot = counts[1] + counts[2] + counts[3];
  const nCold = counts[-1] + counts[-2] + counts[-3];

  const shown = useMemo(() => rows.filter((r) => !hidden.has(r.cls)), [rows, hidden]);

  const styleFn = useCallback((r) => ({
    fill: HOT_COLORS[r.cls] || '#e1e0d9',
    color: r.cls === 0 ? '#b9b7ad' : HOT_COLORS[r.cls],
    opacity: r.cls === 0 ? 0.5 : 0.92,
  }), []);

  const popupFn = useCallback((r) => {
    const lines = [
      `<b>${esc(r.ADM2_NAME)}</b>`,
      `Lớp Gi* (FDR): <b style="color:${HOT_COLORS[r.cls]}">${esc(HOT_LABELS[r.cls])}</b>`,
      `z = ${fmt(r.z, 2)} · p<sub>FDR</sub> = ${pstr(r.p_fdr)}`,
    ];
    if (layer === 'mean') {
      lines.push(`Dị thường LST TB: ${fmt(r.value, 2, { sign: true })} °C (LST TB ${fmt(r.mean_lst, 1)} °C)`);
      lines.push(`Tần suất là điểm nóng theo ngày: ${pct(r.freq_hot)} · lạnh: ${pct(r.freq_cold)}`);
      lines.push(`Số lần quan sát: ${r.n_obs}`);
    } else if (layer === 'forecast') {
      lines.push(`LST dự báo: ${fmt(r.lst_forecast, 1)} °C (t = ${esc(r.date_t)}, δt = ${fmt(r.delta_t, 0)} ngày)`);
    } else {
      lines.push(`LST quan sát: ${fmt(r.LST, 1)} °C (${esc(r.date_t)})`);
    }
    return `<div style="font-size:13px;line-height:1.5">${lines.join('<br/>')}</div>`;
  }, [layer]);

  const toggle = (k) => setHidden((prev) => {
    const next = new Set(prev);
    if (next.has(k)) next.delete(k); else next.add(k);
    return next;
  });

  // Xếp hạng quận theo tỷ lệ ô nóng (Gi* trung bình theo scope; không phụ thuộc layer đang xem)
  const dist = useUrban('/hotspot/districts', { scope: layer === 'mean' ? scope : 'all' });
  const distRows = dist.data ? dist.data.data : [];

  const series = useMemo(() => {
    const s = dates.data ? dates.data.summary : [];
    if (!s.length) return null;
    return {
      labels: s.map((x) => x.date_t),
      datasets: [
        { label: 'Tỷ lệ ô nóng (Gi*, FDR)', data: s.map((x) => (x.share_hot === null ? null : x.share_hot * 100)), borderColor: ACCENT, backgroundColor: ACCENT, borderWidth: 1.4, pointRadius: 0, tension: 0.15 },
        { label: 'Tỷ lệ ô lạnh', data: s.map((x) => (x.share_cold === null ? null : x.share_cold * 100)), borderColor: BLUE, backgroundColor: BLUE, borderWidth: 1.4, pointRadius: 0, tension: 0.15 },
      ],
    };
  }, [dates.data]);

  const meta = dates.data ? dates.data.meta : null;
  const dateOptions = layer === 'date' ? obsDates : fcDates;
  const dateValue = layer === 'date' ? (obsDate || obsDates[0] || '') : (fcDate || fcDates[0] || '');

  const panel = (
    <>
      <Card
        title="Điểm nóng / lạnh (Getis-Ord Gi*)"
        subtitle="Cụm ô có LST cao (hoặc thấp) hơn mức chung của vùng có ý nghĩa thống kê, đã hiệu chỉnh FDR."
      >
        <div className="uh-row">
          <Seg
            value={layer}
            onChange={setLayer}
            options={LAYERS.map((l) => ({
              ...l,
              disabled: (l.value === 'date' && dates.data && !hasObs) || (l.value === 'forecast' && dates.data && !hasFc),
            }))}
          />
        </div>
        {layer === 'mean' ? (
          <div className="uh-row">
            <Seg
              value={scope}
              onChange={setScope}
              options={Object.entries(SEASON_LABEL).map(([value, label]) => ({ value, label }))}
            />
          </div>
        ) : (
          <div className="uh-row">
            <label className="uh-field inline">
              <span>{layer === 'date' ? 'Ngày quan sát' : 'Ngày t của dự báo'}</span>
              <select
                value={dateValue}
                onChange={(e) => (layer === 'date' ? setObsDate(e.target.value) : setFcDate(e.target.value))}
              >
                {dateOptions.map((d) => <option key={d} value={d}>{d}</option>)}
              </select>
            </label>
          </div>
        )}

        {pts.error ? <ErrorBox message={pts.error} /> : null}
        {pts.loading ? <Loading>Đang tải điểm Gi*...</Loading> : null}
        {!pts.loading && !pts.error ? (
          <div className="uh-kpis">
            <div><b>{total.toLocaleString('vi-VN')}</b><span>ô phân tích</span></div>
            <div><b style={{ color: HOT_COLORS[3] }}>{pct(total ? nHot / total : null, 1)}</b><span>điểm nóng</span></div>
            <div><b style={{ color: HOT_COLORS['-3'] }}>{pct(total ? nCold / total : null, 1)}</b><span>điểm lạnh</span></div>
          </div>
        ) : null}
      </Card>

      <Card title="Lớp Gi* (bấm để ẩn/hiện)">
        <div className="uh-chips">
          {HOT_CLASSES.map((k) => (
            <button
              key={k}
              type="button"
              className={`uh-chip ${hidden.has(k) ? 'off' : ''}`}
              onClick={() => toggle(k)}
              aria-pressed={!hidden.has(k)}
            >
              <i style={{ background: HOT_COLORS[k] }} />
              {HOT_LABELS[k]}
              <em>{counts[k].toLocaleString('vi-VN')}</em>
            </button>
          ))}
        </div>
        <p className="uh-sub">Mức 90 / 95 / 99% ứng với p<sub>FDR</sub> &lt; 0.10 / 0.05 / 0.01 (Benjamini–Hochberg).</p>
      </Card>

      <Card
        title="Xếp hạng quận theo tỷ lệ ô nóng"
        subtitle={`Gi* trung bình — ${SEASON_LABEL[layer === 'mean' ? scope : 'all']}`}
      >
        {dist.error ? <ErrorBox message={dist.error} /> : null}
        {dist.loading ? <Loading /> : null}
        <table className="uh-table">
          <thead>
            <tr><th>#</th><th>Quận/huyện</th><th>Ô nóng</th><th title="Tỷ lệ ô nóng ở mức 99%">99%</th><th title="Tần suất trung bình là điểm nóng theo từng ngày quan sát">Tần suất ngày</th></tr>
          </thead>
          <tbody>
            {distRows.slice(0, 12).map((d) => (
              <tr key={d.ADM2_NAME}>
                <td>{d.rank_share_hot}</td>
                <td>{d.ADM2_NAME}</td>
                <td className="bar"><MiniBar value={d.share_hot} color={HOT_COLORS[3]} /><span>{pct(d.share_hot)}</span></td>
                <td>{pct(d.share_hot99)}</td>
                <td>{pct(d.mean_freq_hot)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {distRows.length > 12 ? <p className="uh-sub">Hiển thị 12/{distRows.length} quận có nhiều ô nóng nhất.</p> : null}
      </Card>

      {series ? (
        <Card title="Tỷ lệ ô nóng / lạnh theo từng ngày quan sát" subtitle="Mỗi ngày Landsat đủ độ phủ được chạy Gi* riêng.">
          <ChartBox height={200}>
            <Line
              data={series}
              options={{
                responsive: true,
                maintainAspectRatio: false,
                interaction: { mode: 'index', intersect: false },
                plugins: { legend: { position: 'bottom', labels: { boxWidth: 10 } } },
                scales: {
                  x: { ticks: { maxTicksLimit: 8, maxRotation: 0 } },
                  y: { title: { display: true, text: '% số ô' }, beginAtZero: true },
                },
              }}
            />
          </ChartBox>
        </Card>
      ) : null}

      <Note>
        <b>Cách đọc.</b> “Nóng/lạnh” là <u>tương đối so với mặt bằng chung của vùng</u> (Gi* tính trên dị thường LST = LST − trung bình vùng cùng ngày),
        đo bằng nhiệt độ bề mặt lúc ~10h30 — không phải nhiệt độ không khí và không phải mức rủi ro sức khoẻ.
        {meta ? (
          <> Cấu hình: trọng số {meta.weights === 'knn' ? `${meta.k} láng giềng gần nhất` : `bán kính ${meta.radius_km} km`}, {meta.n_dates_used} ngày
          quan sát, hiệu chỉnh {meta.fdr}.</>
        ) : null}
      </Note>
    </>
  );

  const legend = (
    <div>
      <div className="uh-legend-t">Gi* — {layer === 'mean' ? `trung bình, ${SEASON_LABEL[scope].toLowerCase()}` : layer === 'date' ? `ngày ${useDate || ''}` : `LST dự báo, t = ${useDate || ''}`}</div>
      {HOT_CLASSES.map((k) => (
        <div key={k} className="uh-legend-i"><i style={{ background: HOT_COLORS[k] }} />{HOT_LABELS[k]}</div>
      ))}
    </div>
  );

  return (
    <>
      <DistrictOutline boundary={ui.boundary} />
      <PointsLayer rows={shown} styleFn={styleFn} popupFn={popupFn} />
      <TabFrame ui={ui} panel={panel} legend={legend} />
    </>
  );
}
