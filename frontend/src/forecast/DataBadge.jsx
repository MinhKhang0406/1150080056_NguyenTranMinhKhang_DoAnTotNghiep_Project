// Huy hiệu "dữ liệu cập nhật tới …" (đọc /api/meta). Màu theo độ tươi: xanh ≤ 10 ngày, vàng ≤ 21 ngày, đỏ cũ hơn.
// Bấm vào -> trang tự kiểm chứng. Chỉ export component.
import { Link } from 'react-router-dom';
import './forecast.css'; // huy hiệu cũng hiện ở /phan-tich, nơi forecast.css chưa được nạp -> không có dòng này thì link bị xanh + gạch chân
import { fmtDate, num } from './forecastLogic';
import { useMeta } from './forecastApi';

const TONE = {
  fresh: { dot: '#22c55e', label: 'mới' },
  stale: { dot: '#eab308', label: 'hơi cũ' },
  old: { dot: '#ef4444', label: 'đã cũ' },
  unknown: { dot: '#94a3b8', label: '' },
};

export default function DataBadge({ compact = false }) {
  const { done, data } = useMeta();
  if (!done) return null;
  if (!data) {
    return <span className="fc-badge" title="Chưa có bảng pipeline_status — chạy scripts/24_export_to_postgis_nhom3.py"><i style={{ background: TONE.unknown.dot }} />Chưa có thông tin cập nhật</span>;
  }
  const tone = TONE[data.freshness] || TONE.unknown;
  const tip = [
    `Ảnh Landsat hợp lệ mới nhất: ${fmtDate(data.observed_until)}${Number.isFinite(data.data_age_days) ? ` (${data.data_age_days} ngày trước)` : ''}`,
    `Lần dự báo gần nhất: t = ${fmtDate(data.latest_forecast_t)} (${data.n_forecast_runs ?? '?'} lần chạy)`,
    Number.isFinite(data.rolling_rmse) ? `RMSE đối chiếu thực đo (cuộn): ${num(data.rolling_rmse, 2)} °C` : null,
    data.run_at ? `Pipeline chạy lúc: ${String(data.run_at).replace('T', ' ').replace('Z', ' UTC')}` : null,
  ].filter(Boolean).join('\n');
  return (
    <Link className={`fc-badge ${data.freshness || ''}`} to="/du-bao?tab=verify" title={tip}>
      <i style={{ background: tone.dot }} />
      {compact ? fmtDate(data.observed_until) : <>Dữ liệu cập nhật tới <b>{fmtDate(data.observed_until)}</b></>}
      {!compact && data.retrain_recommended ? <em className="fc-badge-warn">nên huấn luyện lại</em> : null}
    </Link>
  );
}
