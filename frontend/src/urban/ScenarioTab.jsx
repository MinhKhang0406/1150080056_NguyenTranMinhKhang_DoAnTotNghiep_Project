// Tab 3 — Kịch bản phủ xanh (script 19). Dữ liệu: /api/urban/scenario*
// BẮT BUỘC: luôn hiển thị cảnh báo "kịch bản thống kê, không phải quan hệ nhân quả" (đầu tab + chú thích bản đồ + dưới số liệu).
import { useCallback, useMemo, useState } from 'react';
import { Line } from 'react-chartjs-2';
import {
  Card, ChartBox, Details, Disclaimer, DistrictOutline, ErrorBox, Field, GradientBar, Loading, Note, PointsLayer, Seg, Stat, TabFrame,
} from './UrbanShared';
import {
  ACCENT, BLUE, divergingScale, esc, fmt, pct, toObjects, useUrban,
} from './urbanUtils';

const FALLBACK_DISCLAIMER = 'Kết quả đến từ mô hình thống kê học tương quan, không phải quan hệ nhân quả và không phải dự báo tác động của một chính sách cụ thể.';

export default function ScenarioTab({ ui }) {
  const info = useUrban('/scenario', {});
  const [scenarioSel, setScenarioSel] = useState(null);
  const [assumption, setAssumption] = useState('A');
  const [modelSel, setModelSel] = useState(null);
  const [deltaSel, setDeltaSel] = useState(null);

  const data = info.data;
  const scenarios = useMemo(() => (data ? data.scenarios : []), [data]);
  const scenario = scenarioSel || (scenarios.find((s) => s.scenario === 'vua') || scenarios[0] || {}).scenario || null;
  const model = modelSel || (data && data.models[0]) || null;
  const deltaT = deltaSel ?? (data && data.delta_ts[0]) ?? null;
  const disclaimer = (data && data.disclaimer) || FALLBACK_DISCLAIMER;
  const ready = Boolean(data && scenario && model && deltaT !== null);

  const pts = useUrban('/scenario/points', { scenario, model, delta_t: deltaT }, ready);
  const rows = useMemo(() => (pts.data ? toObjects(pts.data) : []), [pts.data]);

  const sumRows = useMemo(() => (data ? data.summary.filter((r) => r.scenario === scenario && r.model === model && r.delta_t === deltaT) : []), [data, scenario, model, deltaT]);
  const city = sumRows.find((r) => r.level === 'city');
  const districts = sumRows.filter((r) => r.level === 'district');
  const dkey = assumption === 'A' ? 'd_A' : 'd_B';

  const lim = useMemo(() => Math.max(0.1, ...rows.map((r) => Math.abs(r[dkey])).filter(Number.isFinite)), [rows, dkey]);
  const scale = useMemo(() => divergingScale(lim), [lim]);

  const styleFn = useCallback((r) => {
    const v = r[dkey];
    const out = r.extrapolated;
    return {
      fill: Number.isFinite(v) ? scale(v).hex() : '#cbd5e1',
      color: out ? '#0f172a' : undefined,
      weight: out ? 2.2 : 0.4,
      opacity: 0.92,
    };
  }, [dkey, scale]);

  const popupFn = useCallback((r) => {
    const outs = [];
    if (r.base_out_of_range) outs.push('giá trị ban đầu ngoài miền Train');
    if (r.scenario_out_of_range) outs.push('giá trị sau kịch bản ngoài miền Train');
    return `<div style="font-size:13px;line-height:1.5">
      <b>${esc(r.ADM2_NAME)}</b><br/>
      NDVI ${fmt(r.ndvi_base, 2)} → ${fmt(r.ndvi_scen, 2)} · NDBI ${fmt(r.ndbi_base, 2)} → ${fmt(r.ndbi_scen, 2)}<br/>
      LST dự báo gốc: ${fmt(r.pred_base, 1)} °C<br/>
      Giả định A: ${fmt(r.pred_A, 1)} °C (<b>${fmt(r.d_A, 2, { sign: true })}</b>)<br/>
      Giả định B: ${fmt(r.pred_B, 1)} °C (<b>${fmt(r.d_B, 2, { sign: true })}</b>)
      ${outs.length ? `<br/><span style="color:#b45309">⚠ Ngoại suy: ${esc(outs.join('; '))}</span>` : ''}
      <br/><i style="color:#92400e">Kịch bản thống kê, không nhân quả.</i></div>`;
  }, []);

  const dose = useMemo(() => (data ? data.dose.filter((d) => d.model === model && d.delta_t === deltaT) : []), [data, model, deltaT]);
  const doseChart = useMemo(() => {
    if (!dose.length) return null;
    return {
      labels: dose.map((d) => fmt(d.d_ndvi, 3, { sign: true })),
      datasets: [
        { label: 'Giả định A (giữ LST_t)', data: dose.map((d) => d.mean_d_A), borderColor: ACCENT, backgroundColor: ACCENT, borderWidth: 2, pointRadius: 3 },
        { label: 'Giả định B (đổi cả LST_t)', data: dose.map((d) => d.mean_d_B), borderColor: BLUE, backgroundColor: BLUE, borderWidth: 2, pointRadius: 3 },
      ],
    };
  }, [dose]);

  const meta = data ? data.meta : null;
  const rel = meta && meta.relations_json && typeof meta.relations_json === 'object' ? meta.relations_json : null;
  const range = meta && meta.train_ranges_005_995 && typeof meta.train_ranges_005_995 === 'object' ? meta.train_ranges_005_995 : null;
  const modelInfo = meta && meta.models && typeof meta.models === 'object' ? meta.models[model] : null;
  const anySignBad = city && (city.sign_ok_A === false || city.sign_ok_B === false);

  const panel = (
    <>
      <div className="uh-sticky"><Disclaimer text={disclaimer} /></div>

      {info.error ? <ErrorBox message={info.error} /> : null}
      {info.loading ? <Loading /> : null}

      {data ? (
        <>
          <Card title="Chọn kịch bản" subtitle="Tăng độ phủ xanh (NDVI) ở các ô được chọn rồi cho mô hình dự báo lại.">
            <div className="uh-row wrap">
              <Seg
                value={scenario}
                onChange={setScenarioSel}
                options={scenarios.map((s) => ({ value: s.scenario, label: s.label || s.scenario }))}
              />
            </div>
            <div className="uh-row wrap">
              <Seg
                value={assumption}
                onChange={setAssumption}
                options={[
                  { value: 'A', label: 'Giả định A', title: 'Chỉ đổi NDVI/NDBI/NDWI, giữ nguyên LST_t' },
                  { value: 'B', label: 'Giả định B', title: 'Đổi thêm LST_t theo quan hệ cắt ngang trong quận-ngày' },
                ]}
              />
            </div>
            {data.models.length > 1 ? (
              <Field label="Mô hình">
                <select value={model || ''} onChange={(e) => setModelSel(e.target.value)}>
                  {data.models.map((m) => <option key={m} value={m}>{m}</option>)}
                </select>
              </Field>
            ) : <p className="uh-sub">Mô hình: <b>{model}</b></p>}
            {data.delta_ts.length > 1 ? (
              <Field label="Khoảng cách δt (ngày)">
                <select value={String(deltaT)} onChange={(e) => setDeltaSel(Number(e.target.value))}>
                  {data.delta_ts.map((d) => <option key={d} value={d}>{d}</option>)}
                </select>
              </Field>
            ) : <p className="uh-sub">δt giả định: <b>{fmt(deltaT, 0)} ngày</b>; ngày t = {meta ? String(meta.date_t) : '—'}</p>}
          </Card>

          {city ? (
            <Card
              title={`Thay đổi LST dự báo — ${city.scenario_label}`}
              subtitle={`Trung bình trên ${city.n_affected} ô bị thay đổi (${meta && meta.scope === 'urban' ? 'ô xây dựng' : meta ? String(meta.scope) : ''}).`}
            >
              <div className="uh-stats">
                <Stat label="Giả định A" value={`${fmt(city.mean_d_A, 2, { sign: true })} °C`} hint={`P10–P90: ${fmt(city.p10_d_A, 2)} … ${fmt(city.p90_d_A, 2)}`} />
                <Stat label="Giả định B" value={`${fmt(city.mean_d_B, 2, { sign: true })} °C`} hint={`P10–P90: ${fmt(city.p10_d_B, 2)} … ${fmt(city.p90_d_B, 2)}`} />
                <Stat label="Ô mát đi (A / B)" value={`${pct(city.share_cooling_A)} / ${pct(city.share_cooling_B)}`} hint="Tỷ lệ ô có LST dự báo giảm" />
              </div>
              <p className="uh-sub">
                ΔNDVI {fmt(city.d_ndvi, 2, { sign: true })} · ΔNDBI {fmt(city.d_ndbi, 3, { sign: true })} · ΔNDWI {fmt(city.d_ndwi, 3, { sign: true })}
                (ΔNDBI/ΔNDWI đi kèm ΔNDVI theo quan hệ hồi quy trong quận-ngày, không tự chọn).
                Khoảng giữa A và B <b>không phải</b> khoảng tin cậy; chỉ là hai giả định khác nhau.
              </p>
              <p className="uh-note-inline">⚠ {city.note || 'kịch bản thống kê, không nhân quả'} — đừng đọc đây là “trồng cây giảm bao nhiêu độ”.</p>
              {city.share_extrapolated > 0 ? (
                <Note tone="warn">
                  {pct(city.share_extrapolated, 1)} số ô có giá trị đầu vào ngoài miền mô hình đã học (Train, 0.5–99.5%) — viền đen trên bản đồ;
                  kết quả ở các ô này kém tin cậy.
                </Note>
              ) : null}
              {anySignBad ? (
                <Note tone="warn">Kiểm tra dấu thất bại: mô hình dự báo ngược chiều kỳ vọng ở ít nhất một giả định. Đừng trích dẫn con số này.</Note>
              ) : null}
            </Card>
          ) : null}

          {doseChart ? (
            <Card
              title="Đáp ứng theo liều ΔNDVI"
              subtitle={`Cùng một tập ô, nhân liều ΔNDVI từ 0 đến 3× (gốc: kịch bản “${meta && meta.dose_scenario}”).`}
            >
              <ChartBox height={210}>
                <Line
                  data={doseChart}
                  options={{
                    responsive: true,
                    maintainAspectRatio: false,
                    interaction: { mode: 'index', intersect: false },
                    plugins: { legend: { position: 'bottom', labels: { boxWidth: 10 } } },
                    scales: {
                      x: { title: { display: true, text: 'ΔNDVI' } },
                      y: { title: { display: true, text: 'Thay đổi LST dự báo TB (°C)' } },
                    },
                  }}
                />
              </ChartBox>
              <p className="uh-sub">
                Đường gần thẳng chỉ cho thấy mô hình phản ứng gần tuyến tính với NDVI trong dải đã học; không có nghĩa thực tế như vậy.
              </p>
            </Card>
          ) : null}

          {districts.length ? (
            <Card title="Theo quận/huyện" subtitle="Thay đổi trung bình ở các ô bị thay đổi trong từng quận.">
              <table className="uh-table small">
                <thead><tr><th>Quận/huyện</th><th>Số ô</th><th>A (°C)</th><th>B (°C)</th><th title="Tỷ lệ ô ngoại suy">Ngoại suy</th></tr></thead>
                <tbody>
                  {districts.map((d) => (
                    <tr key={d.ADM2_NAME}>
                      <td>{d.ADM2_NAME}</td>
                      <td>{d.n_affected}</td>
                      <td>{fmt(d.mean_d_A, 2, { sign: true })}</td>
                      <td>{fmt(d.mean_d_B, 2, { sign: true })}</td>
                      <td>{pct(d.share_extrapolated, 0)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>
          ) : null}

          {meta && meta.warning ? (
            <Note tone="warn"><b>Giới hạn quan trọng.</b> {meta.warning}</Note>
          ) : null}

          <Details summary="Giả định và miền áp dụng của kịch bản">
            {rel ? (
              <p>
                Quan hệ trong quận-ngày dùng để gắn ΔNDBI, ΔNDWI với ΔNDVI: γ<sub>NDBI</sub> = {fmt(rel.gamma_b, 3)}
                {rel.gamma_b_ci ? ` (KTC ${fmt(rel.gamma_b_ci[0], 3)} … ${fmt(rel.gamma_b_ci[1], 3)})` : ''},
                γ<sub>NDWI</sub> = {fmt(rel.gamma_w, 3)}; ước lượng từ {rel.n_obs ? rel.n_obs.toLocaleString('vi-VN') : '—'} quan sát, {rel.n_dates} ngày.
                Giả định B dịch LST_t theo hồi quy LST ~ NDVI + NDBI + NDWI cùng quận-ngày (hệ số NDVI = {fmt(rel.beta && rel.beta[0], 2)}).
              </p>
            ) : null}
            {range ? (
              <table className="uh-table small">
                <thead><tr><th>Biến</th><th>Miền Train (0.5% … 99.5%)</th></tr></thead>
                <tbody>
                  {Object.entries(range).map(([k, v]) => <tr key={k}><td>{k}</td><td>{fmt(v[0], 2)} … {fmt(v[1], 2)}</td></tr>)}
                </tbody>
              </table>
            ) : null}
            {modelInfo ? <p>Mô hình: {model} — RMSE Validation {fmt(modelInfo.val_rmse, 2)} °C.</p> : null}
          </Details>
        </>
      ) : null}
    </>
  );

  const legend = (
    <div>
      <Disclaimer text={disclaimer} compact />
      <div className="uh-legend-t" style={{ marginTop: 6 }}>Thay đổi LST dự báo — giả định {assumption} (°C)</div>
      <GradientBar
        stops={['#2166ac', '#67a9cf', '#f7f7f7', '#ef8a62', '#b2182b']}
        left={fmt(-lim, 2)}
        mid="0"
        right={fmt(lim, 2, { sign: true })}
      />
      <div className="uh-legend-i"><i style={{ background: '#f7f7f7', border: '2px solid #0f172a' }} />Viền đen = ngoại suy (ngoài miền Train)</div>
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
