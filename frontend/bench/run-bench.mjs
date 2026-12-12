// Chạy: node bench/run-bench.mjs [http://127.0.0.1:5173] [3000,7000,27000,100000]
// Cần: `npm run dev` đang chạy + Playwright (npm i -D playwright). Kết quả in dạng bảng Markdown + JSON.
import { chromium } from 'playwright';

const base = process.argv[2] || 'http://127.0.0.1:5173';
const sizes = (process.argv[3] || '3000,7000,27000,100000').split(',').map(Number);
const TIMEOUT = 120000;
const browser = await chromium.launch({ args: ['--enable-precise-memory-info', '--js-flags=--expose-gc'] });
const rows = [];
for (const n of sizes) {
  for (const mode of ['none', 'circle', 'square']) {
    const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    try {
      await page.goto(`${base}/bench/render-bench.html?mode=${mode}&n=${n}`);
      await page.waitForFunction(() => document.title === 'done', null, { timeout: TIMEOUT });
      rows.push(await page.evaluate(() => window.__result));
    } catch (e) {
      rows.push({ mode, n, error: `quá ${TIMEOUT / 1000}s` });
    }
    await page.close();
  }
}
await browser.close();
const f = (x) => (x === undefined || x === null ? '–' : x);
const name = (m) => (m === 'circle' ? 'chấm tròn' : m === 'square' ? 'ô vuông' : 'không lưới (cơ sở)');
console.log('Số đo = trung vị; vẽ lại = thời gian đồng bộ của setView/panBy (đã gồm phần nền OSM của "không lưới").');
console.log('| số ô | cách vẽ | dựng (ms) | heap (MB) | vẽ lại: toàn vùng (ms) | zoom giữa (ms) | zoom sát (ms) | kéo bản đồ (ms) | riêng lớp lưới, toàn vùng (ms) | đổi ô trỏ/chọn (ms) |');
console.log('|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|');
for (const r of rows) {
  if (r.error) { console.log(`| ${r.n} | ${name(r.mode)} | ${r.error} | | | | | | | |`); continue; }
  console.log(`| ${r.n} | ${name(r.mode)} | ${r.build_ms} | ${f(r.heap_mb)} | ${r.views.toan_vung.sync_ms} | ${r.views.zoom_giua.sync_ms} | ${r.views.zoom_sat.sync_ms} | ${r.pan_sync_ms} | ${r.views.toan_vung.own_ms ?? '–'} | ${r.hover_ms ?? '–'} |`);
}
console.log('\n' + JSON.stringify(rows));
