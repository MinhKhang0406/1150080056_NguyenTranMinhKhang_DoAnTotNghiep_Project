// Tab 2 — Xu hướng SUHII 2019–2026 (script 18): Mann-Kendall / Theil-Sen + xếp hạng quận. Dữ liệu: /api/urban/suhii/*
import { useCallback, useMemo, useState } from 'react';
import { Bar, Line } from 'react-chartjs-2';
import {
  Card, ChartBox, DistrictChoropleth, DistrictOutline, ErrorBox, GradientBar, Loading, Note, PointsLayer, Seg, Stat, TabFrame, Whisker,
} from './UrbanShared';
import {
  ACCENT, BLUE, SEASON_LABEL, divergingScale, esc, fmt, pstr, senIntercept, sequentialScale, toObjects, useUrban,
} from './urbanUtils';

const norm = (s) => String(s || '').trim().toLowerCase();

const METRIC_LABEL = {
  suhii: 'SUHII (đô thị − nông thôn)',
  lst_urban_mean: 'LST trung bình vùng đô thị',
  lst_rural_mean: 'LST trung bình vùng nông thôn',
};
const METHOD_LABEL = { seasonal_mk_monthly: 'MK theo mùa (chuỗi tháng)', annual_anomaly_mk: 'MK dị thường theo năm' };
const VARIANT_LABEL = { all_data: 'Toàn bộ', excl_last_year: 'Bỏ năm cuối' };

// short: dùng trong bảng hẹp ("chưa rõ" = không có xu hướng có ý nghĩa, tức chưa đủ bằng chứng)
function TrendChip({ trend, short }) {
  const t = trend || 'không có xu hướng';
  const cls = t === 'tăng' ? 'up' : t === 'giảm' ? 'down' : 'none';
  const none = short ? 'chưa rõ' : 'không có xu hướng';
  return <span className={`uh-trend ${cls}`} title={t}>{t === 'tăng' ? '↑ tăng' : t === 'giảm' ? '↓ giảm' : none}</span>;
}

const monthLabel = (y, m) => `${y}-${String(m).padStart(2, '0')}`;

function monthlyChart(points, slope, color, label) {
  if (!points.length) return null;
  const ts = points.map((p) => p.year + (p.month - 0.5) / 12);
  const ys = points.map((p) => p.v);
  const valid = ys.map((y, i) => ({ y, t: ts[i] })).filter((o) => Number.isFinite(o.y));
  const c = Number.isFinite(slope) && valid.length ? senIntercept(valid.map((o) => o.t), valid.map((o) => o.y), slope) : NaN;
  const sen = Number.isFinite(c) ? ts.map((t) => c + slope * t) : null;
  return {
    labels: points.map((p) => monthLabel(p.year, p.month)),
    datasets: [
      { label, data: ys, borderColor: color, backgroundColor: color, borderWidth: 1.2, pointRadius: 1.6, tension: 0.1 },
      ...(sen ? [{ label: 'Đường Theil-Sen', data: sen, borderColor: '#0f172a', borderDash: [6, 4], borderWidth: 1.6, pointRadius: 0 }] : []),
    ],
  };
}

const lineOpts = (yTitle) => ({
  responsive: true,
  maintainAspectRatio: false,
  interaction: { mode: 'index', intersect: false },
  plugins: { legend: { position: 'bottom', labels: { boxWidth: 10 } } },
  scales: { x: { ticks: { maxTicksLimit: 8, maxRotation: 0 } }, y: { title: { display: true, text: yTitle } } },
});

export default function SuhiiTab({ ui }) {
  const [metric, setMetric] = useState('dT_all');
  const [sortBy, setSortBy] = useState('trend');
  const [colorBy, setColorBy] = useState('slope');
  const [annualScope, setAnnualScope] = useState('all');
  const [compMetric, setCompMetric] = useState('suhii');
  const [selected, setSelected] = useState(null);

  const trend = useUrban('/suhii/trend', {});
  const dist = useUrban('/suhii/districts', { metric });
  const distSeries = useUrban('/suhii/district-series', { metric, district: selected }, Boolean(selected));
  const needFallback = ui.boundaryDone && !ui.boundary;
  const fallbackPts = useUrban('/hotspot/points', { layer: 'mean', scope: 'all' }, needFallback);

  const summary = useMemo(() => (trend.data ? trend.data.summary : []), [trend.data]);
  const hero = summary.find((r) => r.metric === 'suhii' && r.method === 'seasonal_mk_monthly' && r.scope === 'all' && r.variant === 'all_data');
  const heroNoLast = summary.find((r) => r.metric === 'suhii' && r.method === 'seasonal_mk_monthly' && r.scope === 'all' && r.variant === 'excl_last_year');

  const monthly = useMemo(() => {
    if (!trend.data) return null;
    const pts = trend.data.series.map((s) => ({ year: s.year, month: s.month, v: s.suhii }));
    return monthlyChart(pts, hero ? hero.sen_slope_c_per_year : NaN, ACCENT, 'SUHII tháng (°C)');
  }, [trend.data, hero]);

  const annual = useMemo(() => {
    if (!trend.data) return null;
    const rows = trend.data.annual.filter((a) => a.metric === 'suhii' && a.scope === annualScope);
    if (!rows.length) return null;
    return {
      labels: rows.map((r) => String(r.year)),
      datasets: [{
        label: 'Dị thường SUHII năm (°C)',
        data: rows.map((r) => r.anomaly_c),
        backgroundColor: rows.map((r) => (r.anomaly_c >= 0 ? '#ef8a62' : '#67a9cf')),
        borderWidth: 0,
      }],
    };
  }, [trend.data, annualScope]);

  const compRows = summary.filter((r) => r.metric === compMetric);

  // ----- bảng quận
  const rows = useMemo(() => {
    const d = dist.data ? [...dist.data.data] : [];
    const key = sortBy === 'trend' ? 'rank_trend' : 'rank_level';
    return d.sort((a, b) => (a[key] ?? 1e9) - (b[key] ?? 1e9) || a.ADM2_NAME.localeCompare(b.ADM2_NAME));
  }, [dist.data, sortBy]);

  const byName = useMemo(() => Object.fromEntries(rows.map((r) => [norm(r.ADM2_NAME), r])), [rows]);
  const ciMin = Math.min(0, ...rows.map((r) => r.ci95_lo).filter(Number.isFinite));
  const ciMax = Math.max(0, ...rows.map((r) => r.ci95_hi).filter(Number.isFinite));

  const scale = useMemo(() => {
    if (colorBy === 'slope') {
      const lim = Math.max(0.001, ...rows.map((r) => Math.abs(r.sen_slope_c_per_year)).filter(Number.isFinite));
      return { fn: divergingScale(lim), lo: -lim, hi: lim, stops: ['#2166ac', '#67a9cf', '#f7f7f7', '#ef8a62', '#b2182b'], unit: '°C/năm' };
    }
    const vals = rows.map((r) => r.mean_dT).filter(Number.isFinite);
    const lo = Math.min(...vals); const hi = Math.max(...vals);
    return { fn: sequentialScale(lo, hi), lo, hi, stops: ['#ffffcc', '#fd8d3c', '#800026'], unit: '°C' };
  }, [rows, colorBy]);

  const valueOf = useCallback((name) => {
    const r = byName[norm(name)];
    if (!r) return null;
    return colorBy === 'slope' ? r.sen_slope_c_per_year : r.mean_dT;
  }, [byName, colorBy]);

  const styleOf = useCallback((name) => {
    const v = valueOf(name);
    const r = byName[norm(name)];
    const isSel = selected && norm(selected) === norm(name);
    if (v === null || v === undefined || !Number.isFinite(v)) {
      return { color: '#94a3b8', weight: 1, fillColor: '#e2e8f0', fillOpacity: 0.5, dashArray: '4' };
    }
    const sig = colorBy === 'level' || (r && r.trend_fdr && r.trend_fdr !== 'không có xu hướng');
    return { color: isSel ? '#0f172a' : '#475569', weight: isSel ? 3 : 1, fillColor: scale.fn(v).hex(), fillOpacity: sig ? 0.85 : 0.5 };
  }, [valueOf, byName, selected, colorBy, scale]);

  const tipOf = useCallback((name) => {
    const r = byName[norm(name)];
    if (!r) return `<b>${esc(name)}</b><br/>Chưa đủ dữ liệu để xếp hạng`;
    return `<b>${esc(name)}</b><br/>SUHII TB ${fmt(r.mean_dT, 2)} °C<br/>Độ dốc ${fmt(r.sen_slope_c_per_year, 3, { sign: true })} °C/năm (${esc(r.trend_fdr || '—')})`;
  }, [byName]);

  const version = `${metric}|${colorBy}|${selected || ''}|${rows.length}`;

  // Khi chưa có lớp ranh giới: tô từng ô lưới theo quận chứa nó
  const fbRows = useMemo(() => {
    if (!fallbackPts.data) return [];
    return toObjects(fallbackPts.data).filter((r) => byName[norm(r.ADM2_NAME)]);
  }, [fallbackPts.data, byName]);
  const fbStyle = useCallback((r) => {
    const v = valueOf(r.ADM2_NAME);
    return { fill: Number.isFinite(v) ? scale.fn(v).hex() : '#cbd5e1', opacity: 0.9, weight: 0.3 };
  }, [valueOf, scale]);
  const fbPopup = useCallback((r) => `<div style="font-size:13px">${tipOf(r.ADM2_NAME)}</div>`, [tipOf]);

  const selRow = selected ? byName[norm(selected)] : null;
  const selChart = useMemo(() => {
    if (!distSeries.data || !selRow) return null;
    const pts = distSeries.data.data.map((s) => ({ year: s.year, month: s.month, v: s.dT }));
    return monthlyChart(pts, selRow.sen_slope_c_per_year, BLUE, `ΔT ${selected} (°C)`);
  }, [distSeries.data, selRow, selected]);

  const panel = (
    <>
      <Card
        title="Xu hướng SUHII toàn vùng, 2019–2026"
        subtitle="SUHII = LST trung bình vùng đô thị (Xây dựng) − vùng nông thôn (Thực vật), tính theo diện tích, loại mặt nước."
      >
        {trend.error ? <ErrorBox message={trend.error} /> : null}
        {trend.loading ? <Loading /> : null}
        {hero ? (
          <>
            <div className="uh-stats">
              <Stat
                label="Độ dốc Theil-Sen"
                value={`${fmt(hero.sen_slope_c_per_year, 3, { sign: true })} °C/năm`}
                hint={`KTC 95%: ${fmt(hero.ci95_lo, 3)} … ${fmt(hero.ci95_hi, 3)}`}
              />
              <Stat
                label="Thay đổi cả giai đoạn"
                value={`${fmt(hero.change_over_period_c, 2, { sign: true })} °C`}
                hint={`${hero.n_obs} tháng, ${hero.n_seasons_used} mùa`}
              />
              <Stat
                label="Kết luận"
                value={<TrendChip trend={hero.trend_autocorr} />}
                hint={`p = ${pstr(hero.p)}; sau hiệu chỉnh tự tương quan p = ${pstr(hero.p_autocorr)}`}
              />
            </div>
            {heroNoLast ? (
              <p className="uh-sub">
                Kiểm tra độ nhạy — bỏ năm cuối (có thể chưa đủ mùa): độ dốc {fmt(heroNoLast.sen_slope_c_per_year, 3, { sign: true })} °C/năm,
                p (hiệu chỉnh tự tương quan) = {pstr(heroNoLast.p_autocorr)} → {heroNoLast.trend_autocorr}.
              </p>
            ) : null}
          </>
        ) : null}
        {monthly ? (
          <ChartBox height={210}><Line data={monthly} options={lineOpts('°C')} /></ChartBox>
        ) : null}
      </Card>

      <Card title="Dị thường SUHII theo năm" subtitle="So với trung bình nhiều năm của chính chuỗi.">
        <Seg
          value={annualScope}
          onChange={setAnnualScope}
          options={Object.entries(SEASON_LABEL).map(([value, label]) => ({ value, label }))}
        />
        {annual ? (
          <ChartBox height={170}>
            <Bar
              data={annual}
              options={{ responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { y: { title: { display: true, text: '°C' } } } }}
            />
          </ChartBox>
        ) : null}
      </Card>

      <Card
        title="Xếp hạng quận/huyện"
        subtitle="ΔT = LST trung bình quận − nền nông thôn toàn vùng. Độ dốc có khoảng tin cậy 95%; p đã hiệu chỉnh FDR giữa các quận."
      >
        <div className="uh-row wrap">
          <Seg
            value={metric}
            onChange={(v) => { setMetric(v); setSelected(null); }}
            options={[
              { value: 'dT_all', label: 'Cả quận', title: 'Mọi ô trong quận (trừ mặt nước)' },
              { value: 'dT_urban', label: 'Chỉ ô xây dựng', title: 'Chỉ các ô phân loại Xây dựng trong quận' },
            ]}
          />
          <Seg
            value={sortBy}
            onChange={setSortBy}
            options={[{ value: 'trend', label: 'Xếp theo xu hướng' }, { value: 'level', label: 'Xếp theo mức' }]}
          />
        </div>
        {dist.error ? <ErrorBox message={dist.error} /> : null}
        {dist.loading ? <Loading /> : null}
        <table className="uh-table clickable">
          <thead>
            <tr>
              <th>#</th><th>Quận/huyện</th><th>ΔT TB</th><th>Độ dốc (°C/năm) ± KTC 95%</th><th>p<sub>FDR</sub></th><th>Kết luận</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr
                key={r.ADM2_NAME}
                className={selected === r.ADM2_NAME ? 'sel' : ''}
                onClick={() => setSelected(selected === r.ADM2_NAME ? null : r.ADM2_NAME)}
              >
                <td>{(sortBy === 'trend' ? r.rank_trend : r.rank_level) ?? '—'}</td>
                <td>{r.ADM2_NAME}</td>
                <td>{fmt(r.mean_dT, 2)}</td>
                <td className="whisk">
                  <Whisker est={r.sen_slope_c_per_year} lo={r.ci95_lo} hi={r.ci95_hi} min={ciMin} max={ciMax} width={104} />
                  <span>{fmt(r.sen_slope_c_per_year, 3, { sign: true })}</span>
                </td>
                <td>{pstr(r.p_fdr)}</td>
                <td><TrendChip trend={r.trend_fdr} short /></td>
              </tr>
            ))}
          </tbody>
        </table>
        {!dist.loading && rows.length === 0 ? <p className="uh-sub">Chưa có quận nào đủ số tháng/ô để xếp hạng.</p> : null}
        <p className="uh-sub">Bấm vào một dòng để xem chuỗi ΔT theo tháng của quận đó.</p>
        {selected ? (
          <div>
            {distSeries.error ? <ErrorBox message={distSeries.error} /> : null}
            {distSeries.loading ? <Loading /> : null}
            {selChart ? (
              <ChartBox height={190}><Line data={selChart} options={lineOpts('°C')} /></ChartBox>
            ) : null}
          </div>
        ) : null}
      </Card>

      <Card title="SUHII tăng là do đâu?" subtitle="Nếu đô thị và nông thôn cùng ấm lên thì xu hướng nền (khí hậu) chiếm phần lớn.">
        <Seg
          value={compMetric}
          onChange={setCompMetric}
          options={Object.entries(METRIC_LABEL).map(([value, label]) => ({ value, label: label.split(' (')[0].replace('LST trung bình vùng ', 'LST ') }))}
        />
        <table className="uh-table small">
          <thead><tr><th>Kiểm định</th><th>Phạm vi</th><th>Biến thể</th><th>Độ dốc</th><th>p<sub>tc</sub></th><th>Kết luận</th></tr></thead>
          <tbody>
            {compRows.map((r) => (
              <tr key={`${r.method}|${r.scope}|${r.variant}`}>
                <td>{METHOD_LABEL[r.method] || r.method}</td>
                <td>{SEASON_LABEL[r.scope] || r.scope}</td>
                <td>{VARIANT_LABEL[r.variant] || r.variant}</td>
                <td>{fmt(r.sen_slope_c_per_year, 3, { sign: true })}</td>
                <td>{pstr(r.p_autocorr)}</td>
                <td><TrendChip trend={r.trend_autocorr} short /></td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="uh-sub">p<sub>tc</sub> = p của Mann-Kendall sau khi hiệu chỉnh tự tương quan bậc 1 (phương sai nhân (1+r₁)/(1−r₁)).</p>
      </Card>

      <Note>
        <b>Cách đọc.</b> Chuỗi chỉ có ~7–8 năm và các ngày Landsat không đều, nên “không có xu hướng” nghĩa là <u>chưa đủ bằng chứng</u>, không phải “chắc chắn không đổi”.
        Xu hướng ở một quận không suy ra được nguyên nhân (đô thị hoá, khí hậu, hay thay đổi độ phủ mây/ảnh).
      </Note>
    </>
  );

  const legend = (
    <div>
      <div className="uh-legend-t">{colorBy === 'slope' ? 'Độ dốc SUHII (°C/năm)' : 'ΔT trung bình (°C)'}</div>
      <GradientBar stops={scale.stops} left={fmt(scale.lo, colorBy === 'slope' ? 3 : 1)} right={fmt(scale.hi, colorBy === 'slope' ? 3 : 1)} />
      {colorBy === 'slope' ? <div className="uh-legend-n">Màu nhạt = chưa có ý nghĩa sau FDR</div> : null}
      <div style={{ marginTop: 6 }}>
        <Seg
          value={colorBy}
          onChange={setColorBy}
          options={[{ value: 'slope', label: 'Tô theo xu hướng' }, { value: 'level', label: 'Tô theo mức' }]}
        />
      </div>
      {needFallback ? <div className="uh-legend-n">Chưa có lớp ranh giới: tô từng ô lưới theo quận.</div> : null}
    </div>
  );

  return (
    <>
      {ui.boundary ? (
        <DistrictChoropleth
          boundary={ui.boundary}
          version={version}
          styleOf={styleOf}
          tipOf={tipOf}
          onPick={(name) => setSelected((cur) => (cur === name ? null : name))}
        />
      ) : (
        <>
          <DistrictOutline boundary={null} />
          <PointsLayer rows={fbRows} styleFn={fbStyle} popupFn={fbPopup} />
        </>
      )}
      <TabFrame ui={ui} panel={panel} legend={legend} />
    </>
  );
}
