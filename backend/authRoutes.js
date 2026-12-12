// ĐĂNG KÝ / ĐĂNG NHẬP / HỒ SƠ / ĐỔI MẬT KHẨU / LỊCH SỬ HOẠT ĐỘNG
// Gắn vào server.js:   app.use('/api/auth', authRoutes(pool));     (đặt TRƯỚC apiLimiter chung, giống các router khác)
//
// Khớp đúng hợp đồng mà frontend/src/auth/authApi.js đang gọi:
//   POST /api/auth/register   { username, email, password, birthdate|null }   -> 201 { status, message, user }
//   POST /api/auth/login      { identifier, password, remember }              -> 200 { status, token, expiresIn, user }
//   GET  /api/auth/me         (Bearer)                                        -> 200 { id, username, email, role, birthdate, created_at }
//   POST /api/auth/change-password { currentPassword, newPassword } (Bearer)  -> 200 { status, message }
//   GET  /api/auth/activity   (Bearer)                                        -> 200 [ { label, at } ]
// Lỗi luôn có dạng { status:'error', message } (frontend đọc data.message).
//
// Bảo mật: mật khẩu băm bcrypt (12 vòng), token JWT HS256 ký bằng JWT_SECRET, hết hạn 7 ngày (nếu "ghi nhớ") hoặc 12 giờ,
// đổi mật khẩu thì token cũ mất hiệu lực, giới hạn tần suất riêng cho đăng ký/đăng nhập, truy vấn SQL tham số hóa,
// không bao giờ trả password_hash. Bảng tự tạo khi có yêu cầu đầu tiên (CREATE TABLE IF NOT EXISTS).
'use strict';

const crypto = require('crypto');
const express = require('express');
const bcrypt = require('bcryptjs');
const jwt = require('jsonwebtoken');
const rateLimit = require('express-rate-limit');

const USERNAME_RE = /^[A-Za-z0-9]{3,12}$/;
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const BCRYPT_ROUNDS = 12;
const TOKEN_REMEMBER_S = 7 * 24 * 3600;
const TOKEN_SESSION_S = 12 * 3600;

// Cùng quy tắc với frontend (AuthShared.jsx): 8–64 ký tự, có chữ hoa, chữ thường, chữ số. bcrypt chỉ dùng 72 byte đầu nên chặn quá 72 byte.
const passwordOk = (p) =>
    typeof p === 'string' && p.length >= 8 && p.length <= 64 && /[A-Z]/.test(p) && /[a-z]/.test(p) && /\d/.test(p) &&
    Buffer.byteLength(p, 'utf8') <= 72;
const PASSWORD_MSG = 'Mật khẩu 8–64 ký tự, gồm chữ hoa, chữ thường và chữ số.';

function validBirthdate(v) {
    if (v === null || v === undefined || v === '') return true;
    if (typeof v !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(v)) return false;
    const d = new Date(`${v}T00:00:00Z`);
    return !Number.isNaN(d.getTime()) && d.toISOString().slice(0, 10) === v && d.getUTCFullYear() >= 1900 && d.getTime() <= Date.now();
}

function getSecret() {
    const s = process.env.JWT_SECRET;
    if (s && s.length >= 16) return s;
    if (process.env.NODE_ENV === 'production') return null;           // sản phẩm thật bắt buộc đặt JWT_SECRET
    if (!getSecret.dev) {
        getSecret.dev = crypto.randomBytes(32).toString('hex');
        console.warn('[auth] JWT_SECRET chưa đặt: dùng khóa tạm (token mất hiệu lực khi khởi động lại). Đặt JWT_SECRET trong .env khi triển khai.');
    }
    return getSecret.dev;
}

const SCHEMA = [
    `CREATE TABLE IF NOT EXISTS users (
        id            BIGSERIAL PRIMARY KEY,
        username      VARCHAR(12)  NOT NULL,
        email         VARCHAR(254) NOT NULL,
        password_hash TEXT         NOT NULL,
        birthdate     DATE,
        role          VARCHAR(10)  NOT NULL DEFAULT 'user' CHECK (role IN ('user','admin')),
        created_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
        last_login_at TIMESTAMPTZ,
        pw_changed_at TIMESTAMPTZ  NOT NULL DEFAULT now()
    )`,
    'CREATE UNIQUE INDEX IF NOT EXISTS users_username_lower_uq ON users (lower(username))',
    'CREATE UNIQUE INDEX IF NOT EXISTS users_email_lower_uq ON users (lower(email))',
    `CREATE TABLE IF NOT EXISTS user_activity (
        id      BIGSERIAL PRIMARY KEY,
        user_id BIGINT      NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        label   TEXT        NOT NULL,
        ip      TEXT,
        at      TIMESTAMPTZ NOT NULL DEFAULT now()
    )`,
    'CREATE INDEX IF NOT EXISTS user_activity_user_at ON user_activity (user_id, at DESC)',
];

const publicUser = (u) => ({ id: Number(u.id), username: u.username, email: u.email, role: u.role });

module.exports = function authRoutes(pool) {
    const router = express.Router();
    let ready = null;
    const ensureSchema = () => {
        if (!ready) {
            ready = (async () => {
                // advisory lock: nhiều request đầu tiên cùng lúc không tranh nhau tạo bảng
                const c = await pool.connect();
                try {
                    await c.query('SELECT pg_advisory_lock(727001)');
                    for (const q of SCHEMA) await c.query(q);
                } finally {
                    try { await c.query('SELECT pg_advisory_unlock(727001)'); } catch { /* bỏ qua */ }
                    c.release();
                }
            })().catch((e) => { ready = null; throw e; });
        }
        return ready;
    };

    const wrap = (fn) => async (req, res, next) => {
        try {
            if (!getSecret()) return res.status(503).json({ status: 'error', message: 'Máy chủ chưa cấu hình JWT_SECRET.' });
            await ensureSchema();
            await fn(req, res, next);
        } catch (err) {
            console.error('Lỗi auth:', err);
            res.status(500).json({ status: 'error', message: 'Lỗi máy chủ' });
        }
    };
    const fail = (res, code, message) => res.status(code).json({ status: 'error', message });

    const mk = (windowMs, limit, message, extra = {}) => rateLimit({
        windowMs, limit, standardHeaders: true, legacyHeaders: false, message: { status: 'error', message }, ...extra,
    });
    const envInt = (k, d) => (Number.isInteger(Number(process.env[k])) && Number(process.env[k]) > 0 ? Number(process.env[k]) : d);
    const registerLimiter = mk(60 * 60 * 1000, envInt('AUTH_REGISTER_LIMIT', 10), 'Tạo tài khoản quá nhiều lần từ địa chỉ này. Vui lòng thử lại sau 1 giờ.');
    const loginLimiter = mk(15 * 60 * 1000, envInt('AUTH_LOGIN_LIMIT', 10), 'Đăng nhập sai quá nhiều lần. Vui lòng thử lại sau 15 phút.', { skipSuccessfulRequests: true });
    const generalLimiter = mk(15 * 60 * 1000, 300, 'Quá nhiều yêu cầu, vui lòng thử lại sau ít phút.');

    router.use(generalLimiter);
    router.use(express.json({ limit: '10kb' }));
    router.use((req, res, next) => { res.set('Cache-Control', 'no-store'); next(); });

    // Băm giả để thời gian phản hồi khi tài khoản không tồn tại gần bằng khi tồn tại (chống dò tên đăng nhập qua thời gian)
    let dummyHash = null;
    const getDummy = async () => dummyHash || (dummyHash = await bcrypt.hash('khong-ton-tai', BCRYPT_ROUNDS));

    const note = (userId, label, ip) =>
        pool.query('INSERT INTO user_activity (user_id, label, ip) VALUES ($1, $2, $3)', [userId, label, ip || null]);

    // ---------------------------------------------------------------- đăng ký
    router.post('/register', registerLimiter, wrap(async (req, res) => {
        const b = req.body || {};
        const username = typeof b.username === 'string' ? b.username : '';
        const email = typeof b.email === 'string' ? b.email.trim() : '';
        const { password } = b;
        if (!USERNAME_RE.test(username)) return fail(res, 400, 'Tên đăng nhập gồm 3–12 chữ cái và số, không dấu, không khoảng trắng.');
        if (email.length > 254 || !EMAIL_RE.test(email)) return fail(res, 400, 'Địa chỉ email không hợp lệ.');
        if (!passwordOk(password)) return fail(res, 400, PASSWORD_MSG);
        if (!validBirthdate(b.birthdate)) return fail(res, 400, 'Ngày sinh không hợp lệ.');

        const hash = await bcrypt.hash(password, BCRYPT_ROUNDS);
        try {
            const r = await pool.query(
                'INSERT INTO users (username, email, password_hash, birthdate) VALUES ($1, $2, $3, $4) RETURNING id, username, email, role',
                [username, email, hash, b.birthdate || null],
            );
            await note(r.rows[0].id, 'Tạo tài khoản', req.ip);
            return res.status(201).json({ status: 'success', message: 'Tạo tài khoản thành công.', user: publicUser(r.rows[0]) });
        } catch (e) {
            if (e.code === '23505') {
                const which = /email/.test(e.constraint || '') ? 'Email này đã được đăng ký.' : 'Tên đăng nhập đã được sử dụng.';
                return fail(res, 409, which);
            }
            throw e;
        }
    }));

    // ---------------------------------------------------------------- đăng nhập
    router.post('/login', loginLimiter, wrap(async (req, res) => {
        const b = req.body || {};
        const identifier = typeof b.identifier === 'string' ? b.identifier.trim() : '';
        const { password } = b;
        if (!identifier || typeof password !== 'string' || !password || password.length > 200 || identifier.length > 254) {
            return fail(res, 400, 'Vui lòng nhập email/tên đăng nhập và mật khẩu.');
        }
        const r = await pool.query(
            'SELECT id, username, email, role, password_hash FROM users WHERE lower(username) = lower($1) OR lower(email) = lower($1) LIMIT 1',
            [identifier],
        );
        const u = r.rows[0];
        const tooLong = Buffer.byteLength(password, 'utf8') > 72;   // bcrypt chỉ xét 72 byte đầu; mật khẩu hợp lệ không bao giờ dài hơn
        const ok = await bcrypt.compare(tooLong ? 'x' : password, u ? u.password_hash : await getDummy());
        if (!u || !ok || tooLong) return fail(res, 401, 'Sai tên đăng nhập/email hoặc mật khẩu.');

        const expiresIn = b.remember === true ? TOKEN_REMEMBER_S : TOKEN_SESSION_S;
        const token = jwt.sign({ sub: String(u.id), role: u.role }, getSecret(), { algorithm: 'HS256', expiresIn });
        await pool.query('UPDATE users SET last_login_at = now() WHERE id = $1', [u.id]);
        await note(u.id, 'Đăng nhập trên web', req.ip);
        return res.json({ status: 'success', token, expiresIn, user: publicUser(u) });
    }));

    // ---------------------------------------------------------------- xác thực token
    const requireAuth = wrap(async (req, res, next) => {
        const m = /^Bearer (.+)$/.exec(req.get('Authorization') || '');
        if (!m) return fail(res, 401, 'Cần đăng nhập.');
        let payload;
        try { payload = jwt.verify(m[1], getSecret(), { algorithms: ['HS256'] }); } catch { return fail(res, 401, 'Phiên đăng nhập đã hết hạn hoặc không hợp lệ.'); }
        const r = await pool.query(
            'SELECT id, username, email, role, birthdate::text AS birthdate, created_at, floor(extract(epoch FROM pw_changed_at))::bigint AS pw_ts FROM users WHERE id = $1',
            [payload.sub],
        );
        const u = r.rows[0];
        if (!u) return fail(res, 401, 'Tài khoản không còn tồn tại.');
        if (Number(payload.iat) < Number(u.pw_ts)) return fail(res, 401, 'Mật khẩu đã thay đổi, vui lòng đăng nhập lại.');
        req.user = u;
        return next();
    });

    router.get('/me', requireAuth, (req, res) => {
        const u = req.user;
        res.json({ ...publicUser(u), birthdate: u.birthdate, created_at: u.created_at });
    });

    // ---------------------------------------------------------------- đổi mật khẩu (nhận vài tên đường dẫn để khớp EP.changePassword trong authApi.js)
    router.post(['/change-password', '/password', '/changePassword'], requireAuth, wrap(async (req, res) => {
        const { currentPassword, newPassword } = req.body || {};
        if (typeof currentPassword !== 'string' || !currentPassword) return fail(res, 400, 'Vui lòng nhập mật khẩu hiện tại.');
        if (!passwordOk(newPassword)) return fail(res, 400, PASSWORD_MSG);
        if (newPassword === currentPassword) return fail(res, 400, 'Mật khẩu mới phải khác mật khẩu hiện tại.');
        const r = await pool.query('SELECT password_hash FROM users WHERE id = $1', [req.user.id]);
        const curLong = Buffer.byteLength(currentPassword, 'utf8') > 72;
        if (!r.rows[0] || curLong || !(await bcrypt.compare(currentPassword, r.rows[0].password_hash))) return fail(res, 400, 'Mật khẩu hiện tại không đúng.');
        const hash = await bcrypt.hash(newPassword, BCRYPT_ROUNDS);
        await pool.query('UPDATE users SET password_hash = $1, pw_changed_at = now() WHERE id = $2', [hash, req.user.id]);
        await note(req.user.id, 'Đổi mật khẩu', req.ip);
        res.json({ status: 'success', message: 'Đã đổi mật khẩu thành công. Vui lòng đăng nhập lại.' });
    }));

    // ---------------------------------------------------------------- lịch sử hoạt động
    router.get('/activity', requireAuth, wrap(async (req, res) => {
        const r = await pool.query('SELECT label, at FROM user_activity WHERE user_id = $1 ORDER BY at DESC, id DESC LIMIT 20', [req.user.id]);
        res.json(r.rows);
    }));

    // Body JSON hỏng -> 400 dạng JSON (mặc định Express trả HTML)
    router.use((err, req, res, next) => {
        if (err && (err.type === 'entity.parse.failed' || err.type === 'entity.too.large')) {
            return fail(res, err.type === 'entity.too.large' ? 413 : 400, 'Dữ liệu gửi lên không hợp lệ.');
        }
        return next(err);
    });

    return router;
};
module.exports.passwordOk = passwordOk;
