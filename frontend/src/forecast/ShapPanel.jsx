// Giải thích một ô: "vì sao nóng" (SHAP). Thác nước + câu tiếng Việt + gộp theo nhóm. Chỉ export component.
import { useMemo, useState } from 'react';
import { Card, ErrorBox, Loading, Note, Seg } from '../urban/UrbanShared';
import { fmtDate, num, reasonSentences, shapBars, shapGroups } from './forecastLogic';
import { useForecast } from './forecastApi';

const HOT = '#d6604d';
const COOL = '#4393c3';

// Biểu đồ thác nước vẽ bằng SVG: dòng đầu = điểm xuất phát (hoặc ô trung bình), mỗi đặc trưng là một bậc, dòng cuối = dự báo
function Waterfall({ wf }) {
  const rows = wf.bars;
  const W = 480; const labelW = 168; const padL = 34; const padR = 40; const rowH = 25; const top = 26;
  const H = top + (rows.length + 2) * rowH + 8;
  const span = (wf.max - wf.min) || 1;
  const x0 = labelW + padL; const x1 = W - padR; // padL chừa chỗ cho số của thanh âm nằm bên trái thanh
  const lim0 = wf.min - span * 0.06;
  const lim1 = wf.max + span * 0.06;
  const x = (v) => x0 + ((v - lim0) / (lim1 - lim0)) * (x1 - x0);
  const cut = (s, k) => (s.length > k ? `${s.slice(0, k - 1)}…` : s);
  const baseLabel = wf.mode === 'relative' ? 'Ô trung bình của vùng' : 'Điểm xuất phát của mô hình';
  const yOf = (k) => top + k * rowH;
  return (
    <svg className="fc-wf" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Biểu đồ thác nước SHAP: đóng góp của từng đặc trưng vào dự báo">
      <text x={x0} y={14} textAnchor="start" className="fc-wf-ax">{num(lim0, 1)} °C</text>
      <text x={x1} y={14} textAnchor="end" className="fc-wf-ax">{num(lim1, 1)} °C</text>
      {/* đường dóng từ điểm xuất phát đến dự báo */}
      <line x1={x(wf.base)} x2={x(wf.base)} y1={top - 4} y2={yOf(rows.length + 1) - 2} className="fc-wf-guide" />
      <line x1={x(wf.pred)} x2={x(wf.pred)} y1={top - 4} y2={yOf(rows.length + 1) + 18} className="fc-wf-guide pred" />
      {/* dòng đầu */}
      <text x={labelW - 8} y={yOf(0) + 16} textAnchor="end" className="fc-wf-lb strong">{baseLabel}</text>
      <circle cx={x(wf.base)} cy={yOf(0) + 12} r={4.5} fill="#475569" />
      <text x={x(wf.base) + 9} y={yOf(0) + 16} className="fc-wf-v">{num(wf.base, 2)}</text>
      {rows.map((b, k) => {
        const y = yOf(k + 1);
        const a = x(Math.min(b.start, b.end));
        const w = Math.max(1.5, Math.abs(x(b.end) - x(b.start)));
        const col = b.phi >= 0 ? HOT : COOL;
        const tip = b.other ? b.label : `${b.label}${b.value !== null && b.value !== undefined ? ` — giá trị ${num(b.value, 3)}${b.unit ? ` ${b.unit}` : ''}` : ''}${Number.isFinite(b.mean) ? `, TB vùng ${num(b.mean, 3)}` : ''}`;
        return (
          <g key={b.key}>
            <title>{tip}</title>
            <text x={labelW - 8} y={y + 16} textAnchor="end" className="fc-wf-lb">{cut(b.label, 28)}</text>
            <rect x={a} y={y + 4} width={w} height={rowH - 9} rx={2} fill={col} opacity={b.other ? 0.55 : 0.92} />
            <line x1={x(b.start)} x2={x(b.start)} y1={y - 2} y2={y + 4} className="fc-wf-link" />
            <text x={(b.phi >= 0 ? a + w : a) + (b.phi >= 0 ? 5 : -5)} y={y + 16} textAnchor={b.phi >= 0 ? 'start' : 'end'} className="fc-wf-v" fill={col}>{num(b.phi, 2, { sign: true })}</text>
          </g>
        );
      })}
      {/* dòng cuối: dự báo (khoảng tin cậy ghi ở câu đầu; thang °C của nó rộng hơn nhiều so với thang SHAP nên không vẽ chung) */}
      {(() => {
        const y = yOf(rows.length + 1);
        return (
          <g>
            <text x={labelW - 8} y={y + 16} textAnchor="end" className="fc-wf-lb strong">Dự báo của ô này</text>
            <circle cx={x(wf.pred)} cy={y + 12} r={5} fill="#0f172a" />
            <text x={x(wf.pred)} y={y + 31} textAnchor="middle" className="fc-wf-v strong">{num(wf.pred, 2)} °C</text>
          </g>
        );
      })()}
    </svg>
  );
}

export default function ShapPanel({ pointId, dateT, delta, hasShap, latestShapDate, onJump }) {
  const [relative, setRelative] = useState(true);
  const [showAll, setShowAll] = useState(false);
  const enabled = pointId !== null && pointId !== undefined && hasShap;
  const q = useForecast('/shap', { point_id: pointId, date_t: dateT, delta_t: delta }, enabled);
  const shap = q.data;

  const wf = useMemo(() => (shap ? shapBars(shap, { relative, maxBars: showAll ? 99 : 8 }) : null), [shap, relative, showAll]);
  const words = useMemo(() => (shap ? reasonSentences(shap, { relative }) : null), [shap, relative]);
  const groups = useMemo(() => (shap ? shapGroups(shap, { relative }) : []), [shap, relative]);

  if (pointId === null || pointId === undefined) return null;
  if (!hasShap) {
    return (
      <Card title="Vì sao ô này nóng? (SHAP)">
        <Note tone="warn">
          SHAP chỉ được tính cho các lần dự báo mới nhất (để bảng nhẹ). Lần dự báo t = {fmtDate(dateT)} chưa có.
          {latestShapDate ? <> <button type="button" className="fc-link" onClick={() => onJump(latestShapDate)}>Chuyển tới lần {fmtDate(latestShapDate)}</button></> : null}
        </Note>
      </Card>
    );
  }
  if (q.loading && !shap) return <Card title="Vì sao ô này nóng? (SHAP)"><Loading>Đang tính đóng góp từng đặc trưng...</Loading></Card>;
  if (q.error) {
    return (
      <Card title="Vì sao ô này nóng? (SHAP)">
        <ErrorBox message={q.error} />
      </Card>
    );
  }
  if (!shap || !wf) return null;
  const maxGroup = Math.max(0.001, ...groups.map((g) => Math.abs(g.phi)));
  return (
    <Card
      title="Vì sao ô này nóng? (SHAP)"
      subtitle={`${shap.point.ADM2_NAME || ''} · ô #${shap.point.point_id} · t = ${fmtDate(shap.point.date_t)} · δt = ${shap.point.delta_t} ngày`}
    >
      <div className="uh-row wrap">
        <Seg
          value={relative}
          onChange={setRelative}
          options={[
            { value: true, label: 'So với ô trung bình', title: 'Vì sao ô này nóng/mát hơn ô điển hình của vùng (φ − φ trung bình)', disabled: !wf.canRelative },
            { value: false, label: 'So với điểm xuất phát', title: 'Phân rã đầy đủ: dự báo = điểm xuất phát + Σ φ' },
          ]}
        />
      </div>
      <p className="fc-why">{words.headline}</p>
      <ul className="fc-why-list">
        {words.lines.map((l) => (
          <li key={l.name} className={l.dir}><i />{l.text}</li>
        ))}
      </ul>
      {words.groupLine ? <p className="uh-sub">{words.groupLine}</p> : null}
      <Waterfall wf={wf} />
      <div className="uh-row wrap">
        <button type="button" className="fc-link" onClick={() => setShowAll((v) => !v)}>{showAll ? 'Chỉ hiện 8 đặc trưng chính' : 'Hiện tất cả đặc trưng'}</button>
      </div>
      <h4 className="fc-h4">Theo nhóm đặc trưng</h4>
      <div className="fc-groups">
        {groups.map((g) => (
          <div key={g.name} className="fc-group">
            <span>{g.name}</span>
            <div className="fc-gbar"><div style={{ width: `${(Math.abs(g.phi) / maxGroup) * 100}%`, background: g.phi >= 0 ? HOT : COOL, [g.phi >= 0 ? 'left' : 'right']: 0 }} /></div>
            <b style={{ color: g.phi >= 0 ? HOT : COOL }}>{num(g.phi, 2, { sign: true })}</b>
          </div>
        ))}
      </div>
      <p className="uh-sub">{shap.meta.base_kind_text}</p>
      <Note tone="warn">
        {words.caveat} Khí tượng ERA5 có độ phân giải thô hơn nhiều so với lưới 1 km nên các ô liền kề dùng gần như cùng một giá trị; khi so với ô trung bình, phần đóng góp của khí tượng vì thế phần lớn bị triệt tiêu và khác biệt giữa các ô chủ yếu đến từ NDVI/NDBI/NDWI và LST hiện tại.
      </Note>
    </Card>
  );
}
