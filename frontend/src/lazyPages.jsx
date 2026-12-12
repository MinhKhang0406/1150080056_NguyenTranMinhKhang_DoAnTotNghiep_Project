// Hai trang nặng (Leaflet + Chart.js + canvas lưới ô vuông) chỉ tải khi người dùng vào đúng đường dẫn —
// trang chủ / đăng nhập không phải gánh chúng (bundle chính 783 kB -> 695 kB; phần còn lại là Leaflet + Chart.js dùng chung với trang chủ).
import { lazy } from 'react'

export const UrbanPage = lazy(() => import('./urban/UrbanPage.jsx'))
export const ForecastPage = lazy(() => import('./forecast/ForecastPage.jsx'))

export function PageLoading() {
  return (
    <div role="status" style={{ display: 'grid', placeItems: 'center', height: '100vh', color: '#64748b', font: '14px system-ui, sans-serif' }}>
      Đang tải trang…
    </div>
  )
}
