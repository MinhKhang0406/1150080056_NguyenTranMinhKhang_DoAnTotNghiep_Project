// Bắt lỗi render của trang /du-bao: thay vì trắng trang, hiện nội dung lỗi để đọc/chụp lại. Chỉ export component.
import { Component } from 'react';

export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error, info) {
    // eslint-disable-next-line no-console
    console.error('[/du-bao] lỗi khi render:', error, info && info.componentStack);
  }

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    const text = error && error.stack ? error.stack : String(error);
    return (
      <div style={{ maxWidth: 900, margin: '40px auto', padding: '0 20px', fontFamily: 'system-ui, sans-serif', color: '#1e293b' }}>
        <h2 style={{ margin: '0 0 8px' }}>Trang dự báo gặp lỗi khi hiển thị</h2>
        <p style={{ margin: '0 0 12px', color: '#475569' }}>
          Chụp màn hình khung bên dưới (hoặc mở F12 → Console) rồi gửi lại để sửa tiếp.
        </p>
        <pre style={{ whiteSpace: 'pre-wrap', wordBreak: 'break-word', background: '#fef2f2', border: '1px solid #fecaca', color: '#7f1d1d', padding: 12, borderRadius: 8, fontSize: 12.5, maxHeight: '55vh', overflow: 'auto' }}>
          {text}
        </pre>
        <div style={{ display: 'flex', gap: 10, marginTop: 12 }}>
          <button type="button" onClick={() => this.setState({ error: null })} style={{ padding: '6px 14px', borderRadius: 6, border: '1px solid #94a3b8', background: '#fff', cursor: 'pointer' }}>
            Thử lại
          </button>
          <a href="/" style={{ padding: '6px 14px', borderRadius: 6, border: '1px solid #94a3b8', color: '#1e293b', textDecoration: 'none' }}>← Bản đồ chính</a>
        </div>
      </div>
    );
  }
}
