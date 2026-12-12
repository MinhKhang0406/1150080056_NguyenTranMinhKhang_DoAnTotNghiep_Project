// Tab 4 — Case study đợt nắng nóng mùa khô (script 20): mô hình bắt được gì, hụt gì. Dữ liệu: /api/urban/heatwave*
import { useCallback, useMemo, useState } from 'react';
import { Line } from 'react-chartjs-2';
import {
  Card, ChartBox, DistrictOutline, ErrorBox, Field, GradientBar, Loading, Markdown, MiniBar, Note, PointsLayer, Seg, Stat, TabFrame,
} from './UrbanShared';
import {
  ACCENT, divergingScale, esc, fmt, pct, toObjects, useUrban,
} from './urbanUtils';

const BLOCK_LABEL = {
  episode_target: 'Ngày trong đợt',
  onset: 'Onset (t trước đợt)',
  recovery: 'Recovery (sau đợt)',
  dry_other: 'Mùa khô khác',
  test_all: 'Toàn Test',
};
const BLOCK_ORDER = ['episode_target', 'onset', 'recovery', 'dry_other', 'test_all'];

const MODE_LABEL = {
  obs: 'Dị thường quan sát',
  pred: 'Dị thường dự báo',
  err: 'Sai số (dự báo − thực)',
  cover: 'Khoảng tin cậy',
};

// capture_ratio chỉ có nghĩa khi dị thường quan sát đủ lớn; giá trị quá lớn là do mẫu số nhỏ
const capture = (v) => (v === null || v === undefined ? '—' : Math.abs(v) > 3 ? (v > 0 ? '>300%' : '<−300%') : pct(v));

const LINES = [
  { key: 'obs_mean', label: 'Quan sát (TB)', color: '#0f172a', width: 2.4, dash: [] },
  { key: 'pred_model', label: 'Mô hình', color: ACCENT, width: 2.2, dash: [] },
  { key: 'pred_persistence', label: 'Persistence', color: '#64748b', width: 1.4, dash: [6, 4] },
  { key: 'pred_climatology', label: 'Climatology', color: '#16a34a', width: 1.4, dash: [2, 3] },
  { key: 'pred_damped_anomaly', label: 'Damped anomaly', color: '#7c3aed', width: 1.4, dash: [8, 3, 2, 3] },
];

export default function HeatwaveTab({ ui }) {
  const info = useUrban('/heatwave', {});
  const [dateSel, setDateSel] = useState(null);
  const [mode, setMode] = useState('err');
  const [block, setBlock] = useState('onset');

  const data = info.data;
  const pointDates = useMemo(() => (data ? data.point_dates : []), [data]);
  const date = dateSel || (pointDates[0] && pointDates[0].date_target) || null;
  const pts = useUrban('/heatwave/points', { date }, Boolean(data && date));
  const rows = useMemo(() => (pts.data ? toObjects(pts.data) : []), [pts.data]);

  const ep = data ? data.episode : null;
  const byDate = useMemo(() => (data ? data.by_date : []), [data]);

  const lim = useMemo(() => {
    if (mode === 'err') return Math.max(0.5, ...rows.map((r) => Math.abs(r.error)).filter(Number.isFinite));
    return Math.max(0.5, ...rows.flatMap((r) => [Math.abs(r.anom_obs), Math.abs(r.anom_pred)]).filter(Number.isFinite));
  }, [rows, mode]);
  const scale = useMemo(() => divergingScale(lim), [lim]);

  const styleFn = useCallback((r) => {
    if (mode === 'cover') {
      const known = r.covered === true || r.covered === false;
      return { fill: !known ? '#cbd5e1' : r.covered ? '#4ade80' : '#dc2626', opacity: 0.9 };
    }
    const v = mode === 'obs' ? r.anom_obs : mode === 'pred' ? r.anom_pred : r.error;
    return { fill: Number.isFinite(v) ? scale(v).hex() : '#cbd5e1', opacity: 0.92 };
  }, [mode, scale]);

  const popupFn = useCallback((r) => `<div style="font-size:13px;line-height:1.5">
      <b>${esc(r.ADM2_NAME)}</b> · ${esc(r.category)}<br/>
      t = ${esc(r.date_t)} → nhãn ${esc(r.date_target)} (δt = ${fmt(r.delta_t, 0)} ngày)<br/>
      LST thực: <b>${fmt(r.LST_target, 1)} °C</b> · dự báo: <b>${fmt(r.LST_pred, 1)} °C</b><br/>
      Khoảng tin cậy: ${fmt(r.LST_lo, 1)} … ${fmt(r.LST_hi, 1)} °C (${r.covered ? 'chứa giá trị thực' : 'KHÔNG chứa giá trị thực'})<br/>
      Climatology: ${fmt(r.clim_target, 1)} °C<br/>
      Dị thường thực ${fmt(r.anom_obs, 2, { sign: true })} · dự báo ${fmt(r.anom_pred, 2, { sign: true })} · sai số ${fmt(r.error, 2, { sign: true })} °C</div>`, []);

  const chart = useMemo(() => {
    if (!byDate.length) return null;
    return {
      labels: byDate.map((d) => d.date_target),
      datasets: LINES.map((l) => ({
        label: l.label,
        data: byDate.map((d) => d[l.key]),
        borderColor: l.color,
        backgroundColor: l.color,
        borderWidth: l.width,
        borderDash: l.dash,
        pointRadius: byDate.map((d) => (d.in_episode ? 5.5 : 2)),
        pointStyle: byDate.map((d) => (d.in_episode ? 'rectRot' : 'circle')),
        spanGaps: true,
        tension: 0.1,
      })),
    };
  }, [byDate]);

  const blocks = useMemo(() => {
    const present = data ? [...new Set(data.metrics.map((m) => m.block))] : [];
    return BLOCK_ORDER.filter((b) => present.includes(b));
  }, [data]);
  const blockRows = useMemo(() => (data ? data.metrics.filter((m) => m.block === block) : []), [data, block]);
  const bestRmse = Math.min(...blockRows.map((m) => m.rmse).filter(Number.isFinite));

  const overlap = useMemo(() => {
    if (!data) return [];
    const dates = [...new Set(data.hotspot_overlap.map((o) => o.date_target))];
    return dates.map((d) => ({ date: d, items: data.hotspot_overlap.filter((o) => o.date_target === d) }));
  }, [data]);

  const iv = ep && ep.interval && typeof ep.interval === 'object' ? ep.interval : null;
  const lowCover = iv && iv.nominal !== undefined && iv.episode !== null && iv.episode < iv.nominal - 0.05;

  const panel = (
    <>
      {info.error ? <ErrorBox message={info.error} /> : null}
      {info.loading ? <Loading /> : null}
      {data && ep ? (
        <>
          <Card
            title={`Đợt nóng mùa khô ${ep.season_year}`}
            subtitle={ep.manual ? 'Đợt do người phân tích chọn tay.' : 'Phát hiện tự động từ dị thường LST trên ngày Landsat.'}
          >
            <div className="uh-stats">
              <Stat
                label="Thời gian"
                value={ep.ep_start === ep.ep_end ? String(ep.ep_start) : `${ep.ep_start} → ${ep.ep_end}`}
                hint={`${Array.isArray(ep.ep_dates) ? ep.ep_dates.length : '—'} ngày quan sát Landsat`}
              />
              <Stat
                label="Đỉnh dị thường vùng"
                value={`${fmt(ep.peak_anom_c, 2, { sign: true })} °C`}
                hint={`Hạng ${ep.peak_rank_among_dry_dates}/${ep.n_dry_dates_all_years} ngày mùa khô đủ phủ`}
              />
              <Stat
                label="ERA5 (khí tượng)"
                value={`${fmt(ep.temp2m_anom_mean, 2, { sign: true })} °C`}
                hint="Dị thường nhiệt độ không khí 2 m"
              />
            </div>
            <p className="uh-sub">
              Ngưỡng phát hiện: dị thường ≥ {fmt(ep.threshold_anom_c, 2)} °C (μ + {fmt(ep.z_thr, 1)}σ trên {ep.reference}).
              {' '}{ep.definition_note}
            </p>
          </Card>

          {data.findings ? (
            <Card title="Bắt được gì, hụt gì" subtitle="Văn bản do script 20 tự sinh từ số liệu theo ngưỡng quy ước; mọi con số truy được về các bảng bên dưới.">
              <Markdown text={data.findings} />
            </Card>
          ) : null}

          {chart ? (
            <Card title="Dự báo so với thực tế theo ngày nhãn" subtitle="Trung bình vùng; ô thoi (◆) là các ngày thuộc đợt nóng.">
              <ChartBox height={230}>
                <Line
                  data={chart}
                  options={{
                    responsive: true,
                    maintainAspectRatio: false,
                    interaction: { mode: 'index', intersect: false },
                    plugins: { legend: { position: 'bottom', labels: { boxWidth: 10, usePointStyle: false } } },
                    scales: { x: { ticks: { maxTicksLimit: 8, maxRotation: 0 } }, y: { title: { display: true, text: 'LST (°C)' } } },
                  }}
                />
              </ChartBox>
            </Card>
          ) : null}

          <Card title="Chỉ số theo giai đoạn" subtitle="Mô hình so với các đường cơ sở trên cùng tập dòng.">
            <Seg value={block} onChange={setBlock} options={blocks.map((b) => ({ value: b, label: BLOCK_LABEL[b] || b }))} />
            <table className="uh-table small">
              <thead>
                <tr>
                  <th>Mô hình</th><th>n</th><th>RMSE</th><th>Bias</th>
                  <th title="Dị thường dự báo / dị thường quan sát (chỉ tính khi |dị thường quan sát| ≥ 0.5 °C)">Bắt</th>
                  <th title="Sai số TB trên 10% ô nóng nhất mỗi ngày">Đỉnh</th>
                  <th title="Độ dốc hồi quy dự báo ~ quan sát (<1 = ép cực trị về trung bình)">Dốc</th>
                  <th title="Spearman TB theo ngày: dự báo có xếp đúng thứ tự nóng–mát giữa các ô không">ρ</th>
                </tr>
              </thead>
              <tbody>
                {blockRows.map((m) => (
                  <tr key={m.model} className={m.model === ep.model ? 'sel' : ''}>
                    <td>{m.model === ep.model ? `${m.model} ★` : m.model}</td>
                    <td>{m.n}</td>
                    <td className={m.rmse === bestRmse ? 'best' : ''}>{fmt(m.rmse, 2)}</td>
                    <td>{fmt(m.bias, 2, { sign: true })}</td>
                    <td>{capture(m.capture_ratio)}</td>
                    <td>{fmt(m.hot10_bias, 2, { sign: true })}</td>
                    <td>{fmt(m.slope_pred_on_obs, 2)}</td>
                    <td>{fmt(m.spearman_mean_by_date, 2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="uh-sub">★ = mô hình đồ án; in đậm = RMSE nhỏ nhất. Số ngày nhãn càng ít thì càng chỉ là minh hoạ.</p>
          </Card>

          {overlap.length ? (
            <Card title="Có chỉ đúng nơi nóng không?" subtitle="Tỷ lệ 10% ô dự báo nóng nhất trùng với 10% ô thực sự nóng nhất (ngẫu nhiên = 10%).">
              {overlap.map((o) => (
                <div key={o.date} className="uh-ov">
                  <div className="uh-ov-d">{o.date}</div>
                  {o.items.map((it) => (
                    <div key={it.method} className="uh-ov-r">
                      <span>{it.method}</span>
                      <MiniBar value={it.hit_rate} max={1} color={it.method === ep.model ? ACCENT : '#94a3b8'} />
                      <b>{pct(it.hit_rate)}</b>
                    </div>
                  ))}
                  <div className="uh-ov-c">ngẫu nhiên {pct(o.items[0] && o.items[0].chance)}</div>
                </div>
              ))}
            </Card>
          ) : null}

          {iv ? (
            <Card title="Khoảng tin cậy có phủ được đợt nóng không?" subtitle={`Khoảng dự báo đặt ${pct(iv.nominal)} (${ep.method}).`}>
              <div className="uh-stats">
                <Stat label="Trong đợt" value={pct(iv.episode)} tone={lowCover ? 'bad' : 'ok'} hint={lowCover ? 'Thấp hơn mức đặt' : 'Đạt mức đặt'} />
                <Stat label="10% ô nóng nhất" value={pct(iv.episode_hot10)} hint="Trong đợt" />
                <Stat label="Mùa khô ngoài đợt" value={pct(iv.dry_other)} hint={`Độ rộng TB ${fmt(iv.episode_width, 1)} °C`} />
              </div>
              <p className="uh-sub">Thực tế vượt cận trên ở {pct(iv.share_obs_above_hi_episode)} số dòng trong đợt; thấp hơn cận dưới ở {pct(iv.share_obs_below_lo_episode)}.</p>
            </Card>
          ) : null}

          {data.district.length ? (
            <Card title="Quận/huyện bị dự báo thấp nhất" subtitle="Bias âm = dự báo thấp hơn thực tế trong đợt.">
              <table className="uh-table small">
                <thead><tr><th>#</th><th>Quận/huyện</th><th>n</th><th>Bias</th><th>Bắt</th><th>Phủ KTC</th></tr></thead>
                <tbody>
                  {data.district.slice(0, 8).map((d) => (
                    <tr key={d.ADM2_NAME}>
                      <td>{d.rank_underforecast}</td><td>{d.ADM2_NAME}</td><td>{d.n}</td>
                      <td>{fmt(d.bias, 2, { sign: true })}</td><td>{capture(d.capture_ratio)}</td><td>{pct(d.coverage)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>
          ) : null}

          <Note>
            <b>Cách đọc.</b> Đây là <u>một ca minh hoạ</u> (vài ngày nhãn), không thay cho kiểm định thống kê trên toàn tập Test.
            Dự báo dùng ERA5 chỉ tại ngày t nên pha “onset” (nóng đột ngột sau t) khó về nguyên tắc — hụt ở đó không nhất thiết là lỗi mã.
          </Note>
        </>
      ) : null}
    </>
  );

  const legend = (
    <div>
      <div className="uh-legend-t">{MODE_LABEL[mode]} — nhãn {date || '…'}</div>
      {mode === 'cover' ? (
        <>
          <div className="uh-legend-i"><i style={{ background: '#4ade80' }} />Khoảng tin cậy chứa giá trị thực</div>
          <div className="uh-legend-i"><i style={{ background: '#dc2626' }} />Không chứa giá trị thực</div>
        </>
      ) : (
        <GradientBar
          stops={['#2166ac', '#67a9cf', '#f7f7f7', '#ef8a62', '#b2182b']}
          left={fmt(-lim, 1)}
          mid="0 °C"
          right={fmt(lim, 1, { sign: true })}
        />
      )}
      {mode === 'err' ? <div className="uh-legend-n">Xanh = dự báo thấp hơn thực tế</div> : null}
      <div style={{ marginTop: 6 }}>
        <Seg value={mode} onChange={setMode} options={Object.entries(MODE_LABEL).map(([value, label]) => ({ value, label }))} />
      </div>
      {data && pointDates.length > 1 ? (
        <div style={{ marginTop: 6 }}>
          <Field label="Ngày nhãn">
            <select value={date || ''} onChange={(e) => setDateSel(e.target.value)}>
              {pointDates.map((p) => <option key={`${p.date_target}|${p.category}`} value={p.date_target}>{p.date_target} · {BLOCK_LABEL[p.category] || p.category} ({p.n})</option>)}
            </select>
          </Field>
        </div>
      ) : null}
      {pts.error ? <div className="uh-legend-n">{pts.error}</div> : null}
    </div>
  );

  return (
    <>
      <DistrictOutline boundary={ui.boundary} />
      <PointsLayer rows={rows} styleFn={styleFn} popupFn={popupFn} />
      <TabFrame ui={ui} panel={panel} legend={legend} />
    </>
  );
}
