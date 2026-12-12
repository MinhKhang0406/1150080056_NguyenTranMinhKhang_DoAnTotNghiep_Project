// Đăng ký các thành phần Chart.js dùng cho trang phân tích đô thị (đăng ký lặp lại với App.jsx là vô hại).
import {
  Chart as ChartJS,
  CategoryScale,
  LinearScale,
  BarElement,
  LineElement,
  PointElement,
  Title,
  Tooltip,
  Legend,
  Filler,
} from 'chart.js';

ChartJS.register(CategoryScale, LinearScale, BarElement, LineElement, PointElement, Title, Tooltip, Legend, Filler);
ChartJS.defaults.font.family = 'Arial, sans-serif';
ChartJS.defaults.font.size = 11;
ChartJS.defaults.color = '#475569';

export default ChartJS;
