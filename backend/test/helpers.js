'use strict';

const http = require('http');
const { createApp } = require('../server');

// Chạy app trên cổng ngẫu nhiên với `pool` cho trước; trả về { base, get(path), close }.
async function startServer(pool) {
    const app = createApp(pool);
    const server = http.createServer(app);
    await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
    const base = `http://127.0.0.1:${server.address().port}`;
    return {
        base,
        // GET trả về { status, headers, text, json (nếu là JSON), buf }
        async get(p, headers = {}) {
            const r = await fetch(base + p, { headers });
            const buf = Buffer.from(await r.arrayBuffer());
            const text = buf.toString('utf8');
            const ct = r.headers.get('content-type') || '';
            let json = null;
            if (ct.includes('json')) { try { json = JSON.parse(text); } catch { /* để null */ } }
            return { status: r.status, headers: r.headers, text, json, buf };
        },
        close: () => new Promise((resolve) => { server.close(resolve); server.closeAllConnections && server.closeAllConnections(); }),
    };
}

// Pool giả: mọi truy vấn đều lỗi (mô phỏng CSDL sập) — để test /api/health và /api/openapi.json không cần DB
const deadPool = { query: async () => { throw new Error('db down'); } };

module.exports = { startServer, deadPool };
