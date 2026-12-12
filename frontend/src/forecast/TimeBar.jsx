// Thanh thời gian nổi trên bản đồ: kéo qua các lần phát hành dự báo (t), chọn δt, phát tự động.
// Chấm dưới thanh trượt: xanh = đã đối chiếu với ảnh thật, xám = chưa. Chỉ export component.
import { addDays, fmtDate, headlineVerification, num, runIndex } from './forecastLogic';

export default function TimeBar({ runs, dateT, delta, onDateT, onDelta, playing, onTogglePlay }) {
  if (!runs || !runs.length) return null;
  const n = runs.length;
  const i = runIndex(runs, dateT);
  const run = runs[i];
  const deltas = run.deltas || [];
  const hv = headlineVerification(run);
  const forecastDate = addDays(run.date_t, Math.round(delta ?? deltas[0] ?? 0));
  const pos = (k) => (n > 1 ? (k / (n - 1)) * 100 : 50);
  return (
    <div className="fc-timebar" role="group" aria-label="Chọn lần dự báo và δt">
      <div className="fc-tb-top">
        <button type="button" className="fc-play" onClick={onTogglePlay} disabled={n < 2} aria-label={playing ? 'Tạm dừng' : 'Phát tự động'} title={playing ? 'Tạm dừng' : 'Phát các lần dự báo theo thời gian'}>
          {playing ? '⏸' : '▶'}
        </button>
        <div className="fc-tb-date">
          <span>Dự báo lập ngày <b>t = {fmtDate(run.date_t)}</b></span>
          <span className="fc-tb-arrow">→</span>
          <span>cho ngày <b>{fmtDate(forecastDate)}</b></span>
        </div>
        <div className="fc-tb-delta" role="group" aria-label="Khoảng dự báo δt">
          <span>δt</span>
          {deltas.map((d) => (
            <button key={d} type="button" className={d === delta ? 'on' : ''} onClick={() => onDelta(d)} aria-pressed={d === delta} title={`Dự báo trước ${d} ngày`}>{d}</button>
          ))}
          <span>ngày</span>
        </div>
      </div>
      <div className="fc-tb-slider">
        <input
          type="range" min={0} max={Math.max(0, n - 1)} step={1} value={i}
          onChange={(e) => onDateT(runs[Number(e.target.value)].date_t)}
          aria-label="Ngày lập dự báo (t)" aria-valuetext={`t = ${fmtDate(run.date_t)}`} disabled={n < 2}
        />
        <div className="fc-ticks" aria-hidden="true">
          {runs.map((r, k) => (
            <span key={r.date_t} className={r.verified.length ? 'ver' : ''} style={{ left: `${pos(k)}%` }} title={`${fmtDate(r.date_t)}${r.verified.length ? ' — đã đối chiếu thực đo' : ''}`} />
          ))}
        </div>
        <div className="fc-tb-ends"><span>{fmtDate(runs[0].date_t)}</span><span>{n} lần dự báo</span><span>{fmtDate(runs[n - 1].date_t)}</span></div>
      </div>
      <div className="fc-tb-foot">
        {hv ? (
          <span className="ok">✓ Đã đối chiếu ảnh Landsat {fmtDate(hv.date_obs)} (δt thực {hv.delta_actual} ngày): RMSE <b>{num(hv.rmse, 2)} °C</b> trên {hv.n} ô</span>
        ) : (
          <span className="wait">Chưa có ảnh Landsat mới để đối chiếu lần dự báo này</span>
        )}
        <span>{run.n_with_data}/{run.n_cells} ô có dữ liệu</span>
      </div>
    </div>
  );
}
