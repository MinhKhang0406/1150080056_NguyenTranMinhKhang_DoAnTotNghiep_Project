// Tab "Tự kiểm chứng": mỗi khi ảnh Landsat mới về, hệ thống đối chiếu dự báo đã lập với LST thật tại cùng ô,
// lưu sai số (script 22) và vẽ RMSE chạy theo thời gian. Render trong <MapContainer> (bản đồ sai số theo ô) + panel qua portal.
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Line } from 'react-chartjs-2';
import L from 'leaflet';
import { useMap } from 'react-leaflet';
import {
  Card, ChartBox, Details, DistrictOutline, ErrorBox, Loading, MiniBar, Note, Stat, TabFrame,
} from '../urban/UrbanShared';
import { esc } from '../urban/urbanUtils';
// Phải ghi rõ đuôi .jsx: trên Windows/macOS (không phân biệt hoa thường) './SquareGrid' bị Vite hiểu nhầm thành squareGrid.js (lớp Leaflet), không phải component.
import SquareGrid from './SquareGrid.jsx';
import { errorColors, gradientCss } from './forecastColors';
import {
  columnar, defaultPair, driftBanner, fmtDate, num, pairKey, parsePairKey, rollingChart,
} from './forecastLogic';
import { useForecast } from './forecastApi';

const SRC = { stored: 'Đã công bố', rematched: 'Chạy lại' };
const SRC_TIP = {
  stored: 'Chính file dự báo đã công bố hôm đó (δt trùng khoảng cách thực tế tới ảnh mới)',
  rematched: 'Chạy lại CÙNG mô hình và cùng hiệu chỉnh khoảng tin cậy với δt = khoảng cách thực tế; chỉ dùng đặc trưng tại ngày t nên không rò rỉ dữ liệu tương lai',
};
const STATUS_TEXT = {
  skipped_low_obs: 'Bỏ qua: ảnh mới phủ quá ít ô (mây)', no_obs: 'Chưa có ảnh hợp lệ', grid_mismatch: 'Lưới không khớp', no_forecast: 'Không có file dự báo',
};

const LINE = { tension: 0.25, borderWidth: 2, pointRadius: 3, pointHoverRadius: 5 };

function RmseChart({ chart }) {
  const data = {
    labels: chart.labels,
    datasets: [
      { label: 'Mô hình (RMSE cuộn)', data: chart.rolling, borderColor: '#f46d43', backgroundColor: '#f46d43', ...LINE, borderWidth: 3 },
      { label: 'RMSE từng lần', data: chart.rmse, borderColor: '#fdae61', backgroundColor: '#fdae61', showLine: false, pointRadius: 4, pointStyle: 'rectRot' },
      { label: 'Giữ nguyên LST_t', data: chart.persistence, borderColor: '#94a3b8', backgroundColor: '#94a3b8', borderDash: [6, 4], ...LINE, pointRadius: 0 },
      { label: 'Khí hậu theo tháng', data: chart.climatology, borderColor: '#2166ac', backgroundColor: '#2166ac', borderDash: [2, 3], ...LINE, pointRadius: 0 },
      ...(chart.reference ? [{ label: 'RMSE lúc kiểm thử', data: chart.reference, borderColor: '#16a34a', backgroundColor: '#16a34a', borderDash: [10, 4], ...LINE, pointRadius: 0, borderWidth: 1.5 }] : []),
    ],
  };
  const options = {
    responsive: true,
    maintainAspectRatio: false,
    spanGaps: true,
    interaction: { mode: 'index', intersect: false },
    plugins: { legend: { position: 'bottom', labels: { boxWidth: 14, usePointStyle: true } }, tooltip: { callbacks: { label: (c) => ` ${c.dataset.label}: ${num(c.parsed.y, 2)} °C` } } },
    scales: {
      x: { title: { display: true, text: 'Ngày ảnh Landsat dùng để đối chiếu (dd/mm)' } },
      y: { beginAtZero: true, title: { display: true, text: 'RMSE (°C) — thấp hơn là tốt hơn' } },
    },
  };
  return <ChartBox height={250}><Line data={data} options={options} /></ChartBox>;
}

function CoverageChart({ chart }) {
  const data = {
    labels: chart.labels,
    datasets: [
      { label: 'Quan sát thật nằm trong khoảng (cuộn)', data: chart.coverage, borderColor: '#7b3294', backgroundColor: '#7b3294', ...LINE },
      { label: 'Mục tiêu danh nghĩa', data: chart.nominal, borderColor: '#16a34a', backgroundColor: '#16a34a', borderDash: [8, 4], ...LINE, pointRadius: 0, borderWidth: 1.5 },
    ],
  };
  const options = {
    responsive: true,
    maintainAspectRatio: false,
    spanGaps: true,
    plugins: { legend: { position: 'bottom', labels: { boxWidth: 14, usePointStyle: true } }, tooltip: { callbacks: { label: (c) => ` ${c.dataset.label}: ${num(c.parsed.y, 0)}%` } } },
    scales: { x: { title: { display: true, text: 'Ngày ảnh đối chiếu' } }, y: { min: 0, max: 100, title: { display: true, text: 'Độ phủ (%)' } } },
  };
  return <ChartBox height={190}><Line data={data} options={options} /></ChartBox>;
}

export default function VerifyTab({ ui, ctl }) {
  const map = useMap();
  useEffect(() => () => { map.closePopup(); }, [map]); // đổi tab thì đóng popup của tab cũ
  const summary = useForecast('/verification/summary', {});
  const pairsQ = useForecast('/verification/pairs', {});
  const [sel, setSel] = useState(null);
  const pairs = useMemo(() => (pairsQ.data && pairsQ.data.pairs) || [], [pairsQ.data]);
  const pair = useMemo(() => parsePairKey(sel) || defaultPair(pairs), [sel, pairs]);
  const q = pair ? { date_t: pair.date_t, date_obs: pair.date_obs, source: pair.source } : {};
  const cellsQ = useForecast('/verification/cells', q, Boolean(pair), { keepPrevious: true });
  const distQ = useForecast('/verification/districts', q, Boolean(pair));

  const cells = useMemo(() => (cellsQ.data ? columnar(cellsQ.data) : null), [cellsQ.data]);
  const paint = useMemo(() => (cells ? errorColors(cells) : null), [cells]);
  const meta = summary.data ? summary.data.meta : null;
  const rolling = useMemo(() => (summary.data && summary.data.rolling) || [], [summary.data]);
  const runList = useMemo(() => (summary.data && summary.data.runs) || [], [summary.data]);
  const chart = useMemo(() => rollingChart(rolling, meta ? meta.reference_rmse : null), [rolling, meta]);
  const banner = meta ? driftBanner(meta) : null;
  const last = rolling.length ? rolling[rolling.length - 1] : null;
  const runRow = pair ? runList.find((r) => r.date_t === pair.date_t && r.date_obs === pair.date_obs && r.source === pair.source) : null;
  const skipped = runList.filter((r) => r.status !== 'verified');

  const onPick = useCallback((i, e) => {
    if (!cells) return;
    const html = `<div style="font-size:13px;line-height:1.5"><b>${esc(cells.ADM2_NAME[i] || '—')}</b> · ô #${esc(cells.point_id[i])}<br/>`
      + `LST dự báo: <b>${num(cells.LST_pred[i])} °C</b> (khoảng ${num(cells.LST_lo[i])} – ${num(cells.LST_hi[i])})<br/>`
      + `LST thật (Landsat): <b>${num(cells.LST_obs[i])} °C</b><br/>`
      + `Sai số: <b>${num(cells.error[i], 2, { sign: true })} °C</b> · ${cells.in_interval[i] ? 'trong khoảng tin cậy' : '<span style="color:#b91c1c">ngoài khoảng tin cậy</span>'}</div>`;
    L.popup({ maxWidth: 300 }).setLatLng(e.latlng).setContent(html).openOn(map);
  }, [cells, map]);

  const maxRmse = Math.max(0.01, ...(distQ.data ? distQ.data.data.map((d) => d.rmse || 0) : [0]));

  const panel = (
    <>
      {summary.error ? <ErrorBox message={summary.error} /> : null}
      {summary.loading ? <Loading /> : null}
      {summary.data && !rolling.length ? (
        <Note tone="warn"><b>Chưa có lần đối chiếu nào.</b> Cần ít nhất một lần dự báo và một ảnh Landsat mới hơn ngày dự báo. Chạy <code>scripts/22_verify_forecasts.py</code> rồi <code>24_export_to_postgis_nhom3.py --tables verification</code>.</Note>
      ) : null}

      {banner ? (
        <div className={`fc-banner ${banner.tone}`} role="status">
          <b>{banner.title}</b>
          <span>{banner.text}</span>
        </div>
      ) : null}

      {meta && rolling.length ? (
        <Card title="Hệ thống tự kiểm chứng" subtitle="Khi ảnh Landsat của ngày t′ về, hệ thống lấy dự báo đã lập trước đó cho ngày này, so với LST thật tại từng ô, rồi lưu sai số. Không dùng ảnh thật để sửa dự báo — chỉ để chấm điểm.">
          <div className="uh-stats">
            <Stat label={`RMSE cuộn (${meta.window ?? 4} lần gần nhất)`} value={`${num(meta.drift.rolling_rmse, 2)} °C`} hint={meta.drift.ratio_vs_reference ? `${num((meta.drift.ratio_vs_reference - 1) * 100, 0, { sign: true })}% so với lúc kiểm thử` : null} tone={meta.drift.status === 'ok' ? 'ok' : meta.drift.status === 'retrain' ? 'bad' : undefined} />
            <Stat label="RMSE lúc kiểm thử" value={`${num(meta.reference_rmse, 2)} °C`} hint="Mốc để so sánh (kịch bản theo thời gian)" />
            <Stat label="Cặp đã đối chiếu" value={meta.n_verified_pairs ?? '—'} hint={`ảnh mới nhất ${fmtDate(meta.latest_obs_date)}`} />
          </div>
          {last ? (
            <p className="uh-sub">
              Cuộn {last.n_runs_in_window} lần: mô hình <b>{num(last.rolling_rmse, 2)}</b> °C · giữ nguyên LST<sub>t</sub> <b>{num(last.rolling_rmse_persistence, 2)}</b> · khí hậu theo tháng <b>{num(last.rolling_rmse_climatology, 2)}</b>.
              Độ phủ khoảng tin cậy thực tế <b>{num((last.rolling_coverage ?? NaN) * 100, 0)}%</b> (mục tiêu {num((last.nominal_coverage ?? NaN) * 100, 0)}%).
            </p>
          ) : null}
          <RmseChart chart={chart} />
          <h4 className="fc-h4">Khoảng tin cậy có “đúng cam kết” không?</h4>
          <CoverageChart chart={chart} />
          <p className="uh-sub">Chuỗi chính chỉ dùng ảnh hợp lệ <b>kế tiếp</b> sau ngày t (đúng định nghĩa nhãn lúc huấn luyện). Ngưỡng cảnh báo “theo dõi” ≥ 1,15× và “huấn luyện lại” ≥ 1,30× RMSE kiểm thử là quy ước của tác giả, không phải chuẩn thống kê.</p>
        </Card>
      ) : null}

      {pairs.length ? (
        <Card title="Các cặp (dự báo, ảnh thật)" subtitle="Bấm một dòng để xem sai số từng ô trên bản đồ.">
          <table className="uh-table small clickable">
            <thead><tr><th>Lập dự báo</th><th>Ảnh thật</th><th>δt thực</th><th>Nguồn</th><th>n ô</th><th>RMSE</th><th>Phủ</th></tr></thead>
            <tbody>
              {pairs.map((p) => {
                const k = pairKey(p);
                const on = pair && pairKey(pair) === k;
                return (
                  <tr key={k} className={on ? 'sel' : ''} onClick={() => setSel(k)} tabIndex={0} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setSel(k); } }} aria-selected={on}>
                    <td>{fmtDate(p.date_t)}</td>
                    <td>{fmtDate(p.date_obs)}{p.obs_rank === 1 ? <span className="fc-tag" title="Ảnh hợp lệ đầu tiên sau ngày t">kế tiếp</span> : null}</td>
                    <td>{p.delta_actual}</td>
                    <td title={SRC_TIP[p.source]}>{SRC[p.source] || p.source}</td>
                    <td>{p.n}</td>
                    <td><b>{num(p.rmse, 2)}</b></td>
                    <td>{p.coverage === null || p.coverage === undefined ? '—' : `${num(p.coverage * 100, 0)}%`}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </Card>
      ) : null}

      {pair ? (
        <Card title={`Sai số theo ô: dự báo ${fmtDate(pair.date_t)} vs ảnh ${fmtDate(pair.date_obs)}`} subtitle={`${SRC[pair.source] || pair.source} — ${SRC_TIP[pair.source] || ''}`}>
          {runRow ? (
            <div className="uh-stats">
              <Stat label="RMSE" value={`${num(runRow.rmse, 2)} °C`} hint={`MAE ${num(runRow.mae, 2)} · R² ${num(runRow.r2, 2)}`} />
              <Stat label="Thiên lệch" value={`${num(runRow.bias, 2, { sign: true })} °C`} hint="dự báo − quan sát; dương = dự báo cao hơn thật" />
              <Stat label="Kỹ năng" value={`${num((runRow.skill_vs_persistence ?? NaN) * 100, 0)}% / ${num((runRow.skill_vs_climatology ?? NaN) * 100, 0)}%`} hint="so với giữ nguyên LST_t / khí hậu" />
            </div>
          ) : null}
          {cellsQ.error ? <ErrorBox message={cellsQ.error} /> : null}
          {distQ.data && distQ.data.data.length ? (
            <>
              <h4 className="fc-h4">Quận/huyện khó nhất (RMSE cao nhất)</h4>
              <table className="uh-table small">
                <thead><tr><th>Quận/huyện</th><th>n</th><th>RMSE</th><th>Thiên lệch</th></tr></thead>
                <tbody>
                  {distQ.data.data.slice(0, 8).map((d) => (
                    <tr key={`${d.ADM1_NAME}|${d.ADM2_NAME}`}>
                      <td>{d.ADM2_NAME}</td><td>{d.n}</td>
                      <td className="bar"><MiniBar value={d.rmse} max={maxRmse} color="#f46d43" />{num(d.rmse, 2)}</td>
                      <td>{num(d.bias, 2, { sign: true })}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          ) : null}
        </Card>
      ) : null}

      {skipped.length ? (
        <Details summary={`Các lần đối chiếu bị bỏ qua / chưa làm được (${skipped.length})`}>
          <table className="uh-table small">
            <thead><tr><th>Lập dự báo</th><th>Ảnh</th><th>Trạng thái</th></tr></thead>
            <tbody>{skipped.map((r) => (
              <tr key={`${r.date_t}|${r.date_obs}|${r.source}`}><td>{fmtDate(r.date_t)}</td><td>{fmtDate(r.date_obs)}</td><td>{STATUS_TEXT[r.status] || r.status}{r.msg ? <span className="fc-muted"> — {r.msg}</span> : null}</td></tr>
            ))}</tbody>
          </table>
        </Details>
      ) : null}

      <Details summary="Cách đọc & giới hạn">
        <p>RMSE là sai số bình phương trung bình căn trên các ô có cả dự báo lẫn LST thật hợp lệ (ô bị mây ở ảnh mới tự động bị loại). Hai đường tham chiếu: <i>giữ nguyên LST<sub>t</sub></i> (không học gì) và <i>khí hậu theo tháng</i>; mô hình chỉ đáng tin khi thấp hơn cả hai.</p>
        <p>“Đã công bố” và “Chạy lại” có thể cho cùng một cặp ngày nhưng khác δt nên khác kết quả; chuỗi chính ưu tiên ảnh hợp lệ kế tiếp (đúng cách tạo nhãn khi huấn luyện).</p>
        <p>Mẫu còn nhỏ khi mới chạy vài tuần: đừng đọc một điểm RMSE tăng/giảm là xu hướng — nhìn đường cuộn và số lần chạy.</p>
      </Details>
    </>
  );

  const legend = paint ? (
    <div>
      <div className="uh-legend-t">{paint.legend.title}</div>
      <div className="uh-grad" style={{ background: `linear-gradient(to right, ${gradientCss(paint.legend.stops)})` }} />
      <div className="uh-grad-l"><span>{num(paint.legend.lo, 1)}</span><span>0</span><span>{num(paint.legend.hi, 1, { sign: true })}</span></div>
      <div className="uh-legend-n">xanh: dự báo thấp hơn thật · đỏ: cao hơn thật</div>
    </div>
  ) : null;

  return (
    <>
      <DistrictOutline boundary={ui.boundary} />
      {cells && paint ? <SquareGrid cells={cells} sizeM={ctl.cellSize} colors={paint.colors} onPick={onPick} /> : null}
      <TabFrame ui={ui} panel={panel} legend={legend} />
    </>
  );
}
