// Kiểm thử đăng ký / đăng nhập / hồ sơ / đổi mật khẩu trên CSDL thật.
// Cần LST_DB_URL tới một CSDL PostgreSQL dùng để thử (bảng users, user_activity được tự tạo). Không có thì bỏ qua.
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { Pool } = require('pg');
const { createApp } = require('../server');

const URL = process.env.LST_DB_URL;
const skip = URL ? false : 'cần LST_DB_URL';
process.env.JWT_SECRET = process.env.JWT_SECRET || 'khoa-thu-nghiem-0123456789abcdef';
process.env.AUTH_REGISTER_LIMIT = '1000';   // nới hạn mức để các ca thử không tự chặn nhau
process.env.AUTH_LOGIN_LIMIT = '1000';

const sfx = Math.random().toString(36).slice(2, 6);
const U = { username: `tst${sfx}`, email: `tst_${sfx}@example.com`, password: 'Matkhau123' };

let pool; let server; let base;
test.before(async () => {
    if (skip) return;
    pool = new Pool({ connectionString: URL });
    server = createApp(pool).listen(0);
    base = `http://127.0.0.1:${server.address().port}`;
});
test.after(async () => {
    if (skip) return;
    await pool.query('DELETE FROM users WHERE username LIKE $1', ['tst%']).catch(() => {});
    server.close(); await pool.end();
});

const call = async (path, { method = 'GET', body, token } = {}) => {
    const res = await fetch(base + path, {
        method,
        headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) },
        body: body === undefined ? undefined : (typeof body === 'string' ? body : JSON.stringify(body)),
    });
    let data = null; try { data = await res.json(); } catch { /* không có body */ }
    return { status: res.status, data };
};

test('đăng ký: kiểm tra dữ liệu đầu vào', { skip }, async () => {
    const bad = [
        [{ ...U, username: 'ab' }, /3–12/], [{ ...U, username: 'ten co dau' }, /3–12/], [{ ...U, username: 'abcdefghijklm' }, /3–12/],
        [{ ...U, email: 'khong-phai-email' }, /email/i], [{ ...U, password: 'matkhau123' }, /Mật khẩu/], [{ ...U, password: 'Ngan1' }, /Mật khẩu/],
        [{ ...U, birthdate: '2999-01-01' }, /Ngày sinh/], [{ ...U, birthdate: '2020-02-31' }, /Ngày sinh/],
    ];
    for (const [body, re] of bad) {
        const r = await call('/api/auth/register', { method: 'POST', body });
        assert.equal(r.status, 400, JSON.stringify(body));
        assert.match(r.data.message, re);
    }
    const r = await call('/api/auth/register', { method: 'POST', body: '{hong' });
    assert.equal(r.status, 400);
});

test('toàn bộ luồng: đăng ký -> trùng -> đăng nhập -> me -> hoạt động -> đổi mật khẩu', { skip }, async () => {
    let r = await call('/api/auth/register', { method: 'POST', body: { ...U, birthdate: '2000-05-09' } });
    assert.equal(r.status, 201);
    assert.equal(r.data.user.username, U.username);
    assert.equal(r.data.user.password_hash, undefined);

    r = await call('/api/auth/register', { method: 'POST', body: { ...U, email: `khac_${sfx}@example.com` } });
    assert.equal(r.status, 409); assert.match(r.data.message, /Tên đăng nhập/);
    r = await call('/api/auth/register', { method: 'POST', body: { ...U, username: `tsx${sfx}`, email: U.email.toUpperCase() } });
    assert.equal(r.status, 409); assert.match(r.data.message, /Email/);
    r = await call('/api/auth/register', { method: 'POST', body: { ...U, username: U.username.toUpperCase(), email: `k2_${sfx}@example.com` } });
    assert.equal(r.status, 409);                        // tên đăng nhập không phân biệt hoa thường

    r = await call('/api/auth/login', { method: 'POST', body: { identifier: U.username, password: 'SaiMatKhau1' } });
    assert.equal(r.status, 401);
    r = await call('/api/auth/login', { method: 'POST', body: { identifier: 'khongtontai', password: U.password } });
    assert.equal(r.status, 401);

    r = await call('/api/auth/login', { method: 'POST', body: { identifier: U.email.toUpperCase(), password: U.password, remember: true } });
    assert.equal(r.status, 200);
    assert.equal(r.data.expiresIn, 7 * 24 * 3600);
    const token = r.data.token;
    r = await call('/api/auth/login', { method: 'POST', body: { identifier: U.username, password: U.password } });
    assert.equal(r.data.expiresIn, 12 * 3600);

    r = await call('/api/auth/me');
    assert.equal(r.status, 401);
    r = await call('/api/auth/me', { token: 'abc.def.ghi' });
    assert.equal(r.status, 401);
    r = await call('/api/auth/me', { token });
    assert.equal(r.status, 200);
    assert.equal(r.data.username, U.username); assert.equal(r.data.email, U.email); assert.equal(r.data.birthdate, '2000-05-09');
    assert.ok(r.data.created_at); assert.equal(r.data.password_hash, undefined);

    r = await call('/api/auth/activity', { token });
    assert.equal(r.status, 200);
    assert.ok(Array.isArray(r.data) && r.data.length >= 3);
    assert.ok(r.data.some((a) => a.label === 'Đăng nhập trên web') && r.data.some((a) => a.label === 'Tạo tài khoản'));

    // đổi mật khẩu
    r = await call('/api/auth/change-password', { method: 'POST', token, body: { currentPassword: 'SaiMatKhau1', newPassword: 'MatkhauMoi456' } });
    assert.equal(r.status, 400); assert.match(r.data.message, /hiện tại/);
    r = await call('/api/auth/change-password', { method: 'POST', token, body: { currentPassword: U.password, newPassword: U.password } });
    assert.equal(r.status, 400);
    r = await call('/api/auth/change-password', { method: 'POST', token, body: { currentPassword: U.password, newPassword: 'yeu' } });
    assert.equal(r.status, 400);
    await new Promise((ok) => setTimeout(ok, 1100));    // iat tính theo giây
    r = await call('/api/auth/change-password', { method: 'POST', token, body: { currentPassword: U.password, newPassword: 'MatkhauMoi456' } });
    assert.equal(r.status, 200);
    r = await call('/api/auth/me', { token });
    assert.equal(r.status, 401);                        // token cũ mất hiệu lực sau khi đổi mật khẩu
    r = await call('/api/auth/login', { method: 'POST', body: { identifier: U.username, password: U.password } });
    assert.equal(r.status, 401);
    r = await call('/api/auth/login', { method: 'POST', body: { identifier: U.username, password: 'MatkhauMoi456' } });
    assert.equal(r.status, 200);
});

test('chống tấn công: SQL injection và token giả', { skip }, async () => {
    let r = await call('/api/auth/login', { method: 'POST', body: { identifier: "' OR 1=1 --", password: 'x' } });
    assert.equal(r.status, 401);
    r = await call('/api/auth/login', { method: 'POST', body: { identifier: { $ne: 1 }, password: { $ne: 1 } } });
    assert.equal(r.status, 400);
    // token ký bằng khóa khác / thuật toán none
    const jwt = require('jsonwebtoken');
    const forged = jwt.sign({ sub: '1', role: 'admin' }, 'khoa-gia-mao-0123456789abcdef');
    r = await call('/api/auth/me', { token: forged });
    assert.equal(r.status, 401);
    const none = `${Buffer.from('{"alg":"none","typ":"JWT"}').toString('base64url')}.${Buffer.from('{"sub":"1"}').toString('base64url')}.`;
    r = await call('/api/auth/me', { token: none });
    assert.equal(r.status, 401);
});

test('giới hạn tần suất: đăng nhập sai nhiều lần bị chặn 429', { skip }, async () => {
    const keep = process.env.AUTH_LOGIN_LIMIT; process.env.AUTH_LOGIN_LIMIT = '3';
    const srv = createApp(pool).listen(0); process.env.AUTH_LOGIN_LIMIT = keep;
    const url = `http://127.0.0.1:${srv.address().port}/api/auth/login`;
    const codes = [];
    for (let i = 0; i < 5; i++) {
        const res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ identifier: 'nobody', password: 'SaiMatKhau1' }) });
        codes.push(res.status);
    }
    srv.close();
    assert.deepEqual(codes, [401, 401, 401, 429, 429]);
});
