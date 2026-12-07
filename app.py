"""Elegance By Saba - Flask backend.

Public storefront API + customer account/loyalty/wishlist/returns API +
a role-protected admin API (/api/admin/...) with editable GST invoices,
audit logs, error monitoring, and full JSON backup/restore.
"""
import csv
import hashlib
import hmac
import io
import json
import os
import random
import re
import secrets
import string
import time
import traceback
import urllib.parse
import urllib.request
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from functools import wraps
from xml.sax.saxutils import escape as xml_escape

from flask import (Flask, Response, abort, g, jsonify, redirect, request,
                   send_from_directory, session)
from werkzeug.security import check_password_hash, generate_password_hash

import database as db

BASE_DIR = db.BASE_DIR

app = Flask(__name__, static_folder=None)


def _load_secret_key():
    env = os.environ.get('SECRET_KEY')
    if env:
        return env
    if db.USE_PG:
        return hashlib.sha256(('mushoo|' + db.DATABASE_URL).encode()).hexdigest()
    path = os.path.join(BASE_DIR, '.secret_key')
    if os.path.exists(path):
        with open(path) as f:
            return f.read().strip()
    key = secrets.token_hex(32)
    with open(path, 'w') as f:
        f.write(key)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return key


app.config.update(
    SECRET_KEY=_load_secret_key(),
    MAX_CONTENT_LENGTH=4 * 1024 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    SESSION_COOKIE_SECURE=bool(os.environ.get('VERCEL')) or os.environ.get('HTTPS') == '1',
    PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
)

PUBLIC_DIR = os.path.join(BASE_DIR, 'public')
PAGES_DIR = os.path.join(BASE_DIR, 'pages')
db.init_db()

UPLOAD_FOLDERS = ('product_images', 'category_images', 'site_images', 'proof_images')
PUBLIC_EXT = {'.webmanifest', '.html', '.css', '.js', '.png', '.jpg', '.jpeg', '.gif', '.webp', '.svg', '.ico'}
BLOCKED_FILES = set()
REVENUE_STATUSES = ('Confirmed', 'Processing', 'Packed', 'Shipped', 'Out for Delivery', 'Delivered')
BOOL_SETTINGS = {
    'announcement_enabled', 'orders_enabled', 'cod_enabled', 'upi_enabled',
    'glass_ui', 'popup_enabled', 'loyalty_enabled', 'enable_3d_effects',
}
URL_SETTINGS = {'instagram_url', 'facebook_url'}


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def get_conn():
    if 'conn' not in g:
        g.conn = db.connect()
    return g.conn


@app.teardown_appcontext
def close_conn(_exc):
    conn = g.pop('conn', None)
    if conn is not None:
        conn.close()


def err(message, code=400, **extra):
    return jsonify({'error': message, **extra}), code


def get_data():
    if request.is_json:
        return request.get_json(silent=True) or {}
    return request.form.to_dict()


def to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def to_int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def truthy(v):
    return str(v).strip().lower() in ('1', 'true', 'on', 'yes')


def clean(v, maxlen):
    return str(v if v is not None else '').strip()[:maxlen]


def fmt_money(n):
    n = float(n)
    return f'{int(n):,}' if n == int(n) else f'{n:,.2f}'


def safe_json(raw, default):
    if not raw:
        return default
    if isinstance(raw, (list, dict)):
        return raw
    try:
        val = json.loads(raw)
        return val if isinstance(val, type(default)) else default
    except Exception:
        return default


def client_ip():
    fwd = request.headers.get('X-Forwarded-For', '')
    return (fwd.split(',')[0].strip() if fwd else request.remote_addr) or 'unknown'


# ---- audit + error logging ----
def log_audit(conn, actor, action, target_type='', target_id='', details=''):
    try:
        conn.execute(
            'INSERT INTO audit_logs (actor, action, target_type, target_id, details, ip, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)',
            (clean(actor, 60), clean(action, 80), clean(target_type, 40), clean(str(target_id), 60),
             clean(details, 500), clean(client_ip(), 64), db.now_utc()))
    except Exception:
        pass


def log_error(path, method, error_msg, tb_text=''):
    try:
        c = db.connect()
        c.execute(
            'INSERT INTO error_logs (path, method, error, traceback_text, created_at) VALUES (?, ?, ?, ?, ?)',
            (clean(path, 200), clean(method, 16), clean(error_msg, 500), clean(tb_text, 4000), db.now_utc()))
        c.commit()
        c.close()
    except Exception:
        pass


def push_notification(conn, username, title, message, ntype='info', link=''):
    if not username:
        return
    conn.execute(
        'INSERT INTO notifications (username, title, message, type, link, is_read, created_at) VALUES (?, ?, ?, ?, ?, 0, ?)',
        (username, clean(title, 120), clean(message, 500), clean(ntype, 30), clean(link, 200), db.now_utc()))


# ---- login throttling ----
def rate_limited(key, limit=8, window=600):
    conn = get_conn()
    cutoff = time.time() - window
    conn.execute('DELETE FROM throttle WHERE ts < ?', (cutoff - 3600,))
    n = conn.execute('SELECT COUNT(*) FROM throttle WHERE key = ? AND ts >= ?', (key, cutoff)).fetchone()[0]
    conn.commit()
    return n >= limit


def record_failure(key):
    conn = get_conn()
    conn.execute('INSERT INTO throttle (key, ts) VALUES (?, ?)', (key, time.time()))
    conn.commit()


# ---- images ----
def _sniff_ext(head):
    if head.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'png'
    if head[:3] == b'\xff\xd8\xff':
        return 'jpg'
    if head[:6] in (b'GIF87a', b'GIF89a'):
        return 'gif'
    if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
        return 'webp'
    return None


MIMES = {'png': 'image/png', 'jpg': 'image/jpeg', 'gif': 'image/gif', 'webp': 'image/webp'}


def save_image(file, folder):
    data = file.stream.read(4 * 1024 * 1024 + 1)
    ext = _sniff_ext(data[:16])
    if not ext:
        raise ValueError('Unsupported image. Please upload a PNG, JPG, GIF or WEBP file.')
    if len(data) > 4 * 1024 * 1024:
        raise ValueError('Image too large (max 4 MB).')
    name = f'{uuid.uuid4().hex}.{ext}'
    path = f'/{folder}/{name}'
    get_conn().execute('INSERT INTO images (path, mime, data, created_at) VALUES (?, ?, ?, ?)',
                       (path, MIMES[ext], data, db.now_utc()))
    return path


def image_in_use(conn, path):
    if conn.execute('SELECT 1 FROM products WHERE image = ? OR images_json LIKE ?', (path, '%' + path + '%')).fetchone():
        return True
    if conn.execute('SELECT 1 FROM categories WHERE image = ?', (path,)).fetchone():
        return True
    if conn.execute('SELECT 1 FROM settings WHERE value = ?', (path,)).fetchone():
        return True
    if conn.execute('SELECT 1 FROM invoices WHERE store_logo = ?', (path,)).fetchone():
        return True
    return bool(conn.execute('SELECT 1 FROM settings_backups WHERE data LIKE ?', ('%' + path + '%',)).fetchone())


def remove_image(conn, path):
    if not path or image_in_use(conn, path):
        return
    if any(path.startswith(f'/{f}/') for f in UPLOAD_FOLDERS):
        conn.execute('DELETE FROM images WHERE path = ?', (path,))
        conn.commit()


def uploaded_file(field='image'):
    f = request.files.get(field)
    return f if f and f.filename else None


# ---- auth ----
def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        aid = session.get('admin_id')
        row = None
        if aid:
            row = get_conn().execute(
                'SELECT id, username, role FROM users WHERE id = ? AND is_admin = 1', (aid,)).fetchone()
        if not row:
            return err('Admin login required', 401)
        r = dict(row)
        if not r.get('role') or r['role'] == 'customer':
            r['role'] = 'super_admin'
        g.admin = r
        return fn(*args, **kwargs)
    return wrapper


def role_required(*roles):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not getattr(g, 'admin', None):
                return err('Admin login required', 401)
            if g.admin.get('role') not in roles:
                return err(f'Insufficient permission (requires {", ".join(roles)})', 403)
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def customer_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        uid = session.get('uid')
        row = None
        if uid:
            row = get_conn().execute('SELECT id, username, email, full_name, phone, birthday, loyalty_points, referral_code FROM users WHERE id = ?', (uid,)).fetchone()
        if not row:
            return err('Please log in first', 401)
        g.user = row
        return fn(*args, **kwargs)
    return wrapper


@app.after_request
def security_headers(resp):
    resp.headers.setdefault('X-Content-Type-Options', 'nosniff')
    resp.headers.setdefault('X-Frame-Options', 'SAMEORIGIN')
    resp.headers.setdefault('Referrer-Policy', 'same-origin')
    if request.path.startswith('/api/'):
        resp.headers['Cache-Control'] = 'no-store'
    return resp


@app.errorhandler(404)
def not_found(e):
    if request.path.startswith('/api/'):
        return err('Not found', 404)
    return e


@app.errorhandler(405)
def bad_method(e):
    return err('Method not allowed', 405) if request.path.startswith('/api/') else e


@app.errorhandler(413)
def too_large(_e):
    return err('File too large (max 4 MB). Please upload a smaller picture.', 413)


@app.errorhandler(Exception)
def unhandled_error(e):
    from werkzeug.exceptions import HTTPException
    if isinstance(e, HTTPException):
        return e
    log_error(request.path, request.method, str(e), traceback.format_exc())
    if request.path.startswith('/api/'):
        return err('Something went wrong on the server', 500)
    return Response('Something went wrong on the server.', status=500, mimetype='text/plain')


# --------------------------------------------------------------------------
# static files
# --------------------------------------------------------------------------
@app.route('/')
def index():
    return render_page('index.html')


@app.route('/<path:filename>')
def serve_static(filename):
    if filename.startswith('api/'):
        return err('Not found', 404)
    parts = filename.split('/')
    if any(p == '' or p.startswith('.') for p in parts):
        abort(404)
    base = parts[-1]
    if base.startswith('admin_') and base.endswith('.html'):
        return redirect('/admin.html')
    if len(parts) == 2 and parts[0] in UPLOAD_FOLDERS:
        return serve_uploaded('/' + filename)
    if len(parts) == 1 and base.endswith('.html') and os.path.isfile(os.path.join(PAGES_DIR, base)):
        return render_page(base)
    if os.path.splitext(base)[1].lower() not in PUBLIC_EXT or base in BLOCKED_FILES:
        abort(404)
    return send_from_directory(PUBLIC_DIR, filename)


def serve_uploaded(path):
    row = get_conn().execute('SELECT mime, data FROM images WHERE path = ?', (path,)).fetchone()
    if not row:
        abort(404)
    resp = Response(bytes(row['data']), mimetype=row['mime'])
    resp.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
    if path.startswith('/proof_images/'):
        if not session.get('admin_id'):
            abort(404)
        resp.headers['Cache-Control'] = 'private, no-store'
    return resp


# --------------------------------------------------------------------------
# public: settings, auth, catalogue
# --------------------------------------------------------------------------
def load_settings(conn):
    rows = conn.execute('SELECT key, value FROM settings').fetchall()
    out = dict(db.DEFAULT_SETTINGS)
    out.update({r['key']: r['value'] for r in rows})
    return out


def serialize_product(row, ratings_map=None):
    d = dict(row)
    images = safe_json(d.get('images_json'), [])
    if d.get('image') and d['image'] not in images:
        images = [d['image']] + images
    d['images'] = images
    d['sizes'] = safe_json(d.get('sizes_json'), [])
    d['colors'] = safe_json(d.get('colors_json'), [])
    d['size_stock'] = safe_json(d.get('size_stock_json'), {})
    if ratings_map and d['id'] in ratings_map:
        d['avg_rating'], d['review_count'] = ratings_map[d['id']]
    else:
        d.setdefault('avg_rating', 0)
        d.setdefault('review_count', 0)
    return d


def _ratings_map(conn):
    rows = conn.execute('SELECT product_id, ROUND(AVG(rating), 1) AS avg_r, COUNT(*) AS cnt FROM reviews GROUP BY product_id').fetchall()
    return {r['product_id']: (float(r['avg_r'] or 0), int(r['cnt'] or 0)) for r in rows}


@app.route('/api/settings', methods=['GET'])
def public_settings():
    s = load_settings(get_conn())
    return jsonify({k: v for k, v in s.items() if not k.startswith('_')})


def _ensure_referral_code(conn, uid, username):
    code = re.sub(r'[^A-Z0-9]', '', username.upper())[:6] or 'LOVE'
    ref = f'{code}{uid}{random.randint(10, 99)}'
    conn.execute('UPDATE users SET referral_code = ? WHERE id = ? AND (referral_code IS NULL OR referral_code = \'\')', (ref, uid))
    return ref


@app.route('/api/register', methods=['POST'])
def register():
    data = get_data()
    username = clean(data.get('username'), 40)
    password = str(data.get('password') or '')
    email = clean(data.get('email'), 120).lower()
    full_name = clean(data.get('full_name'), 100)
    phone = clean(data.get('phone'), 20)
    birthday = clean(data.get('birthday'), 10)
    ref_used = clean(data.get('referral_code'), 30).upper()
    if len(username) < 3:
        return err('Username must be at least 3 characters')
    if len(password) < 6:
        return err('Password must be at least 6 characters')
    conn = get_conn()
    if conn.execute('SELECT 1 FROM users WHERE lower(trim(username)) = lower(?)', (username,)).fetchone():
        return err('Username already exists', 409)
    settings = load_settings(conn)
    bonus = to_int(settings.get('referral_bonus_points')) or 100
    referrer = None
    if ref_used:
        referrer = conn.execute('SELECT id, username FROM users WHERE upper(referral_code) = ?', (ref_used,)).fetchone()
    try:
        cur = conn.execute(
            '''INSERT INTO users (username, password, is_admin, role, created_at, email, full_name, phone, birthday, loyalty_points, referred_by)
               VALUES (?, ?, 0, 'customer', ?, ?, ?, ?, ?, ?, ?)''',
            (username, generate_password_hash(password), db.now_utc(), email, full_name, phone, birthday,
             bonus if referrer else 0, referrer['username'] if referrer else ''))
        uid = cur.lastrowid
        _ensure_referral_code(conn, uid, username)
        if referrer:
            conn.execute('UPDATE users SET loyalty_points = loyalty_points + ? WHERE id = ?', (bonus, referrer['id']))
            conn.execute('INSERT INTO loyalty_ledger (username, points, reason, created_at) VALUES (?, ?, ?, ?)',
                         (referrer['username'], bonus, f'Referral reward: {username} joined ♡', db.now_utc()))
            conn.execute('INSERT INTO loyalty_ledger (username, points, reason, created_at) VALUES (?, ?, ?, ?)',
                         (username, bonus, f'Welcome referral bonus from {referrer["username"]} ♡', db.now_utc()))
            push_notification(conn, referrer['username'], 'Referral Bonus Earned! ♡',
                              f'Your friend {username} joined! You earned {bonus} Love Points.', 'loyalty', '/account.html')
        push_notification(conn, username, f'Welcome to {settings.get("store_name", "Elegance By Saba")} ♡',
                          'Explore our romantic collection and earn Love Points on every order.', 'welcome', '/products.html')
        conn.commit()
    except db.IntegrityError:
        return err('Username already exists', 409)
    return jsonify({'message': 'User created successfully', 'username': username}), 201


@app.route('/api/login', methods=['POST'])
def login():
    data = get_data()
    username = clean(data.get('username'), 40)
    password = str(data.get('password') or '')
    key = f'c:{client_ip()}:{username.lower()}'
    if rate_limited(key):
        return err('Too many attempts. Please try again in a few minutes.', 429)
    conn = get_conn()
    user = conn.execute(
        'SELECT * FROM users WHERE username = ? OR trim(username) = ?', (username, username)).fetchone()
    if user and check_password_hash(user['password'], password):
        session['uid'] = user['id']
        session.permanent = True
        if not user['referral_code']:
            _ensure_referral_code(conn, user['id'], user['username'].strip())
            conn.commit()
        return jsonify({'message': 'Login successful', 'username': user['username'].strip()})
    record_failure(key)
    return err('Invalid username or password', 401)


@app.route('/api/logout', methods=['POST'])
def logout():
    session.pop('uid', None)
    return jsonify({'message': 'Logged out'})


@app.route('/api/me', methods=['GET'])
def me():
    uid = session.get('uid')
    conn = get_conn()
    row = conn.execute(
        'SELECT id, username, email, full_name, phone, birthday, loyalty_points, referral_code FROM users WHERE id = ?',
        (uid,)).fetchone() if uid else None
    if not row:
        return jsonify({'user': None, 'profile': None})
    d = dict(row)
    d['username'] = d['username'].strip()
    if not d.get('referral_code'):
        d['referral_code'] = _ensure_referral_code(conn, d['id'], d['username'])
        conn.commit()
    return jsonify({'user': d['username'], 'profile': d})


@app.route('/api/products', methods=['GET'])
def get_products():
    conn = get_conn()
    rmap = _ratings_map(conn)
    rows = conn.execute('SELECT * FROM products WHERE active = 1 ORDER BY id DESC').fetchall()
    return jsonify([serialize_product(r, rmap) for r in rows])


@app.route('/api/products/<int:product_id>', methods=['GET'])
def get_product(product_id):
    conn = get_conn()
    row = conn.execute('SELECT * FROM products WHERE id = ? AND active = 1', (product_id,)).fetchone()
    if row is None:
        return err('Not found', 404)
    rmap = _ratings_map(conn)
    return jsonify(serialize_product(row, rmap))


@app.route('/api/categories', methods=['GET'])
def get_categories():
    rows = get_conn().execute('SELECT * FROM categories ORDER BY id').fetchall()
    return jsonify([dict(r) for r in rows])


# --------------------------------------------------------------------------
# customer account: profile, addresses, wishlist, cart sync, loyalty, notifications
# --------------------------------------------------------------------------
@app.route('/api/account', methods=['GET', 'PUT'])
@customer_required
def customer_account():
    conn = get_conn()
    if request.method == 'GET':
        u = dict(g.user)
        u['username'] = u['username'].strip()
        return jsonify(u)
    data = get_data()
    full_name = clean(data.get('full_name'), 100)
    email = clean(data.get('email'), 120).lower()
    phone = clean(data.get('phone'), 20)
    birthday = clean(data.get('birthday'), 10)
    if email and not re.match(r'^[^@\s]+@[^@\s]+\.[^@\s]+$', email):
        return err('Enter a valid email address')
    if birthday:
        try:
            datetime.strptime(birthday, '%Y-%m-%d')
        except ValueError:
            return err('Birthday must be YYYY-MM-DD')
    conn.execute(
        'UPDATE users SET full_name = ?, email = ?, phone = ?, birthday = ? WHERE id = ?',
        (full_name, email, phone, birthday, g.user['id']))
    if data.get('new_password'):
        pw = str(data['new_password'])
        cur_pw = str(data.get('current_password') or '')
        row = conn.execute('SELECT password FROM users WHERE id = ?', (g.user['id'],)).fetchone()
        if not check_password_hash(row['password'], cur_pw):
            return err('Current password is incorrect', 403)
        if len(pw) < 6:
            return err('New password must be at least 6 characters')
        conn.execute('UPDATE users SET password = ? WHERE id = ?', (generate_password_hash(pw), g.user['id']))
    conn.commit()
    return jsonify({'message': 'Profile updated ♡'})


@app.route('/api/addresses', methods=['GET', 'POST'])
@customer_required
def customer_addresses():
    conn = get_conn()
    uname = g.user['username'].strip()
    if request.method == 'GET':
        rows = conn.execute('SELECT * FROM addresses WHERE username = ? ORDER BY is_default DESC, id DESC', (uname,)).fetchall()
        return jsonify([dict(r) for r in rows])
    d = get_data()
    label = clean(d.get('label') or 'Home', 40)
    full_name = clean(d.get('full_name'), 100)
    phone = clean(d.get('phone'), 20)
    line1 = clean(d.get('line1'), 200)
    line2 = clean(d.get('line2'), 200)
    city = clean(d.get('city'), 80)
    state = clean(d.get('state'), 80)
    pincode = clean(d.get('pincode'), 20)
    is_default = 1 if truthy(d.get('is_default')) else 0
    if not full_name or not line1 or not city or not pincode or len(re.sub(r'\D', '', phone)) < 7:
        return err('Please fill name, valid phone, address line, city, and pincode')
    if is_default or conn.execute('SELECT COUNT(*) FROM addresses WHERE username = ?', (uname,)).fetchone()[0] == 0:
        conn.execute('UPDATE addresses SET is_default = 0 WHERE username = ?', (uname,))
        is_default = 1
    cur = conn.execute(
        '''INSERT INTO addresses (username, label, full_name, phone, line1, line2, city, state, pincode, is_default, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
        (uname, label, full_name, phone, line1, line2, city, state, pincode, is_default, db.now_utc()))
    conn.commit()
    return jsonify({'message': 'Address saved', 'id': cur.lastrowid}), 201


@app.route('/api/addresses/<int:aid>', methods=['PUT', 'DELETE'])
@customer_required
def customer_address_item(aid):
    conn = get_conn()
    uname = g.user['username'].strip()
    old = conn.execute('SELECT * FROM addresses WHERE id = ? AND username = ?', (aid, uname)).fetchone()
    if not old:
        return err('Address not found', 404)
    if request.method == 'DELETE':
        conn.execute('DELETE FROM addresses WHERE id = ?', (aid,))
        conn.commit()
        return jsonify({'message': 'Address deleted'})
    d = get_data()
    is_default = 1 if truthy(d.get('is_default')) else old['is_default']
    if is_default:
        conn.execute('UPDATE addresses SET is_default = 0 WHERE username = ?', (uname,))
    conn.execute(
        '''UPDATE addresses SET label = ?, full_name = ?, phone = ?, line1 = ?, line2 = ?, city = ?, state = ?, pincode = ?, is_default = ?
           WHERE id = ?''',
        (clean(d.get('label') or old['label'], 40),
         clean(d.get('full_name') or old['full_name'], 100),
         clean(d.get('phone') or old['phone'], 20),
         clean(d.get('line1') or old['line1'], 200),
         clean(d.get('line2') if 'line2' in d else old['line2'], 200),
         clean(d.get('city') or old['city'], 80),
         clean(d.get('state') if 'state' in d else old['state'], 80),
         clean(d.get('pincode') or old['pincode'], 20),
         is_default, aid))
    conn.commit()
    return jsonify({'message': 'Address updated'})


@app.route('/api/wishlist', methods=['GET', 'POST'])
@customer_required
def customer_wishlist():
    conn = get_conn()
    uname = g.user['username'].strip()
    if request.method == 'GET':
        rows = conn.execute('SELECT product_id FROM wishlists WHERE username = ? ORDER BY id DESC', (uname,)).fetchall()
        return jsonify({'ids': [r['product_id'] for r in rows]})
    d = get_data()
    ids = d.get('ids')
    if isinstance(ids, list):
        for pid in ids[:50]:
            p = to_int(pid)
            if p:
                conn.execute('INSERT OR IGNORE INTO wishlists (username, product_id, created_at) VALUES (?, ?, ?)',
                             (uname, p, db.now_utc()))
        conn.commit()
        rows = conn.execute('SELECT product_id FROM wishlists WHERE username = ? ORDER BY id DESC', (uname,)).fetchall()
        return jsonify({'ids': [r['product_id'] for r in rows]})
    pid = to_int(d.get('product_id'))
    if not pid:
        return err('Invalid product')
    exists = conn.execute('SELECT 1 FROM wishlists WHERE username = ? AND product_id = ?', (uname, pid)).fetchone()
    if exists:
        conn.execute('DELETE FROM wishlists WHERE username = ? AND product_id = ?', (uname, pid))
        saved = False
    else:
        conn.execute('INSERT OR IGNORE INTO wishlists (username, product_id, created_at) VALUES (?, ?, ?)',
                     (uname, pid, db.now_utc()))
        saved = True
    conn.commit()
    rows = conn.execute('SELECT product_id FROM wishlists WHERE username = ? ORDER BY id DESC', (uname,)).fetchall()
    return jsonify({'saved': saved, 'ids': [r['product_id'] for r in rows]})


@app.route('/api/cart', methods=['GET', 'POST'])
@customer_required
def sync_cart():
    conn = get_conn()
    uname = g.user['username'].strip()
    if request.method == 'GET':
        row = conn.execute('SELECT cart_json FROM user_carts WHERE username = ?', (uname,)).fetchone()
        return jsonify({'cart': safe_json(row['cart_json'], []) if row else []})
    cart = get_data().get('cart')
    if not isinstance(cart, list):
        cart = []
    if not cart:
        conn.execute('DELETE FROM user_carts WHERE username = ?', (uname,))
    else:
        conn.execute(
            '''INSERT INTO user_carts (username, email, cart_json, updated_at) VALUES (?, ?, ?, ?)
               ON CONFLICT(username) DO UPDATE SET email = excluded.email, cart_json = excluded.cart_json, updated_at = excluded.updated_at''',
            (uname, g.user['email'] or '', json.dumps(cart[:50], ensure_ascii=False), db.now_utc()))
    conn.commit()
    return jsonify({'ok': True})


@app.route('/api/loyalty', methods=['GET'])
@customer_required
def customer_loyalty():
    conn = get_conn()
    uname = g.user['username'].strip()
    s = load_settings(conn)
    ledger = conn.execute('SELECT * FROM loyalty_ledger WHERE username = ? ORDER BY id DESC LIMIT 40', (uname,)).fetchall()
    return jsonify({
        'points': int(g.user['loyalty_points'] or 0),
        'point_value_inr': to_float(s.get('point_value_inr')) or 1,
        'points_per_100': to_int(s.get('points_per_100')) or 5,
        'referral_code': g.user['referral_code'] or '',
        'referral_bonus': to_int(s.get('referral_bonus_points')) or 100,
        'ledger': [dict(r) for r in ledger],
    })


@app.route('/api/notifications', methods=['GET'])
@customer_required
def customer_notifications():
    conn = get_conn()
    uname = g.user['username'].strip()
    rows = conn.execute('SELECT * FROM notifications WHERE username = ? ORDER BY id DESC LIMIT 30', (uname,)).fetchall()
    unread = conn.execute('SELECT COUNT(*) FROM notifications WHERE username = ? AND is_read = 0', (uname,)).fetchone()[0]
    return jsonify({'unread': unread, 'notifications': [dict(r) for r in rows]})


@app.route('/api/notifications/read', methods=['POST'])
@customer_required
def read_notifications():
    conn = get_conn()
    conn.execute('UPDATE notifications SET is_read = 1 WHERE username = ?', (g.user['username'].strip(),))
    conn.commit()
    return jsonify({'ok': True})


@app.route('/api/recommendations', methods=['GET'])
def recommendations():
    conn = get_conn()
    rmap = _ratings_map(conn)
    pid = to_int(request.args.get('product_id'))
    if pid:
        p = conn.execute('SELECT category FROM products WHERE id = ?', (pid,)).fetchone()
        if p:
            rows = conn.execute('SELECT * FROM products WHERE active = 1 AND id != ? AND category = ? ORDER BY bestseller DESC, featured DESC, id DESC LIMIT 8',
                                (pid, p['category'])).fetchall()
            if len(rows) < 4:
                more = conn.execute('SELECT * FROM products WHERE active = 1 AND id != ? ORDER BY featured DESC, id DESC LIMIT 8', (pid,)).fetchall()
                seen = {r['id'] for r in rows}
                rows = list(rows) + [r for r in more if r['id'] not in seen]
            return jsonify([serialize_product(r, rmap) for r in rows[:8]])
    rows = conn.execute('SELECT * FROM products WHERE active = 1 ORDER BY bestseller DESC, featured DESC, id DESC LIMIT 8').fetchall()
    return jsonify([serialize_product(r, rmap) for r in rows])


# --------------------------------------------------------------------------
# coupons + orders (customer side)
# --------------------------------------------------------------------------
def check_coupon(conn, code, subtotal, username=None):
    code = clean(code, 30).upper()
    if not code:
        return None, 0, 'Enter a coupon code'
    row = conn.execute('SELECT * FROM coupons WHERE code = ?', (code,)).fetchone()
    if not row or not row['active']:
        return None, 0, 'Invalid or inactive coupon code'
    if row['expires_at']:
        today = datetime.now(timezone.utc).strftime('%Y-%m-%d')
        if row['expires_at'] < today:
            return None, 0, 'This coupon has expired'
    if row['max_uses'] is not None and row['uses'] >= row['max_uses']:
        return None, 0, 'This coupon has reached its usage limit'
    if row['first_order_only'] and username:
        prior = conn.execute("SELECT COUNT(*) FROM orders WHERE username = ? AND status != 'Cancelled'", (username,)).fetchone()[0]
        if prior > 0:
            return None, 0, 'This coupon is valid on first orders only'
    if subtotal < row['min_order']:
        return None, 0, f"This coupon needs a minimum order of ₹{fmt_money(row['min_order'])}"
    if row['type'] == 'percent':
        discount = subtotal * row['value'] / 100.0
    else:
        discount = row['value']
    discount = round(min(discount, subtotal), 2)
    return row, discount, None


@app.route('/api/coupons/validate', methods=['POST'])
def validate_coupon():
    data = get_data()
    subtotal = to_float(data.get('subtotal')) or 0
    uid = session.get('uid')
    uname = None
    if uid:
        u = get_conn().execute('SELECT username FROM users WHERE id = ?', (uid,)).fetchone()
        uname = u['username'].strip() if u else None
    row, discount, message = check_coupon(get_conn(), data.get('code'), subtotal, uname)
    if message:
        return jsonify({'valid': False, 'message': message}), 200
    return jsonify({'valid': True, 'code': row['code'], 'discount': discount,
                    'message': f"Coupon {row['code']} applied (−₹{fmt_money(discount)})"})


def order_items(conn, order_id):
    rows = conn.execute('''
        SELECT oi.product_id,
               COALESCE(oi.name, p.name, 'Deleted product') AS name,
               oi.quantity,
               COALESCE(oi.price, p.price, 0) AS price,
               COALESCE(oi.image, p.image, '') AS image,
               oi.size, oi.color
        FROM order_items oi LEFT JOIN products p ON p.id = oi.product_id
        WHERE oi.order_id = ?''', (order_id,)).fetchall()
    return [dict(r) for r in rows]


def order_dict(conn, row):
    o = dict(row)
    o['items'] = order_items(conn, o['id'])
    return o


def adjust_stock(conn, order_id, direction):
    """direction = +1 returns stock, -1 deducts stock (including size-wise stock)."""
    for it in conn.execute('SELECT product_id, quantity, size FROM order_items WHERE order_id = ?', (order_id,)).fetchall():
        if direction > 0:
            conn.execute('UPDATE products SET stock = stock + ? WHERE id = ?', (it['quantity'], it['product_id']))
        else:
            conn.execute(f'UPDATE products SET stock = {db.SCALAR_MAX}(stock - ?, 0) WHERE id = ?',
                         (it['quantity'], it['product_id']))
        if it['size']:
            p = conn.execute('SELECT size_stock_json FROM products WHERE id = ?', (it['product_id'],)).fetchone()
            if p and p['size_stock_json']:
                ss = safe_json(p['size_stock_json'], {})
                if it['size'] in ss:
                    cur_sz = int(ss.get(it['size']) or 0)
                    ss[it['size']] = max(0, cur_sz + (it['quantity'] * direction))
                    conn.execute('UPDATE products SET size_stock_json = ? WHERE id = ?',
                                 (json.dumps(ss), it['product_id']))


def _award_order_points(conn, order_id):
    o = conn.execute('SELECT id, username, total_price, points_earned FROM orders WHERE id = ?', (order_id,)).fetchone()
    if not o or not o['username'] or (o['points_earned'] or 0) > 0:
        return
    s = load_settings(conn)
    if s.get('loyalty_enabled') != '1':
        return
    rate = to_int(s.get('points_per_100')) or 5
    pts = int((float(o['total_price'] or 0) / 100.0) * rate)
    if pts <= 0:
        return
    conn.execute('UPDATE orders SET points_earned = ? WHERE id = ?', (pts, order_id))
    conn.execute('UPDATE users SET loyalty_points = loyalty_points + ? WHERE username = ?', (pts, o['username']))
    conn.execute('INSERT INTO loyalty_ledger (username, points, reason, order_id, created_at) VALUES (?, ?, ?, ?, ?)',
                 (o['username'], pts, f'Earned from Order #{order_id} ♡', order_id, db.now_utc()))
    push_notification(conn, o['username'], f'Earned {pts} Love Points! ♡',
                      f'You earned {pts} loyalty points from Order #{order_id}.', 'loyalty', '/account.html')


@app.route('/api/orders', methods=['POST'])
@customer_required
def create_order():
    conn = get_conn()
    settings = load_settings(conn)
    if settings.get('orders_enabled') != '1':
        return err('The store is not accepting new orders right now. Please check back soon.', 503)

    data = get_data()
    name = clean(data.get('name'), 100)
    email = clean(data.get('email'), 120)
    phone = clean(data.get('phone'), 20)
    address = clean(data.get('address'), 400)
    payment = 'UPI' if clean(data.get('payment_method'), 10).upper() == 'UPI' else 'COD'
    if payment == 'UPI' and not (settings.get('upi_enabled') == '1' and (settings.get('upi_id') or settings.get('upi_qr_image'))):
        return err('Online payment is not available right now. Please choose Cash on Delivery.')
    if payment == 'COD' and settings.get('cod_enabled') != '1':
        return err('Cash on Delivery is not available right now. Please pay online.')
    pay_status = 'Awaiting payment' if payment == 'UPI' else 'COD'

    if not name or not address:
        return err('Please enter your name and shipping address')
    if not re.match(r'^[^@\s]+@[^@\s]+\.[^@\s]+$', email):
        return err('Please enter a valid email address')
    if len(re.sub(r'\D', '', phone)) < 7:
        return err('Please enter a valid phone number')

    wanted = defaultdict(int)
    cart = data.get('cart') if isinstance(data.get('cart'), list) else []
    for line in cart:
        if not isinstance(line, dict):
            continue
        pid, qty = to_int(line.get('id')), to_int(line.get('qty'))
        sz = clean(line.get('size'), 30)
        clr = clean(line.get('color'), 40)
        if pid is None or qty is None or qty < 1:
            continue
        wanted[(pid, sz, clr)] += min(qty, 99)
    if not wanted:
        return err('Your cart is empty')

    uname = g.user['username'].strip()
    try:
        conn.execute('BEGIN IMMEDIATE')
        lines, subtotal = [], 0.0
        by_pid_qty = defaultdict(int)
        for (pid, _sz, _clr), qty in wanted.items():
            by_pid_qty[pid] += qty

        prod_cache = {}
        for pid, total_qty in by_pid_qty.items():
            p = conn.execute('SELECT * FROM products WHERE id = ? AND active = 1' + db.FOR_UPDATE, (pid,)).fetchone()
            if not p:
                conn.rollback()
                return err('Some items in your cart are no longer available. Please refresh your cart.', 409)
            if p['stock'] < total_qty:
                conn.rollback()
                left = f"only {p['stock']} left" if p['stock'] > 0 else 'sold out'
                return err(f"Sorry, {p['name']} is {left}.", 409)
            prod_cache[pid] = dict(p)

        for (pid, sz, clr), qty in wanted.items():
            p = prod_cache[pid]
            ss = safe_json(p.get('size_stock_json'), {})
            if sz and ss and sz in ss:
                avail_sz = int(ss.get(sz) or 0)
                if avail_sz < qty:
                    conn.rollback()
                    left = f'only {avail_sz} left in size {sz}' if avail_sz > 0 else f'size {sz} is sold out'
                    return err(f"Sorry, {p['name']} ({left}).", 409)
            lines.append((p, qty, sz, clr))
            subtotal += p['price'] * qty
        subtotal = round(subtotal, 2)

        discount, coupon_code = 0.0, None
        if clean(data.get('coupon'), 30):
            row, discount, message = check_coupon(conn, data.get('coupon'), subtotal, uname)
            if message:
                conn.rollback()
                return err(message, 400)
            coupon_code = row['code']
            conn.execute('UPDATE coupons SET uses = uses + 1 WHERE id = ?', (row['id'],))

        # loyalty points redemption
        points_used, points_discount = 0, 0.0
        req_pts = to_int(data.get('redeem_points')) or 0
        if req_pts > 0 and settings.get('loyalty_enabled') == '1':
            u_row = conn.execute('SELECT loyalty_points FROM users WHERE id = ?' + db.FOR_UPDATE, (g.user['id'],)).fetchone()
            avail_pts = int(u_row['loyalty_points'] or 0)
            pt_val = to_float(settings.get('point_value_inr')) or 1.0
            max_pts_worth = max(0.0, subtotal - discount)
            max_pts_allowed = int(max_pts_worth / pt_val) if pt_val > 0 else 0
            points_used = min(req_pts, avail_pts, max_pts_allowed)
            if points_used > 0:
                points_discount = round(points_used * pt_val, 2)
                conn.execute('UPDATE users SET loyalty_points = loyalty_points - ? WHERE id = ?', (points_used, g.user['id']))
                conn.execute('INSERT INTO loyalty_ledger (username, points, reason, created_at) VALUES (?, ?, ?, ?)',
                             (uname, -points_used, 'Redeemed at checkout ♡', db.now_utc()))

        ship_fee = to_float(settings.get('shipping_fee')) or 0.0
        free_min = to_float(settings.get('free_shipping_min')) or 0.0
        shipping_cost = 0.0 if (free_min > 0 and subtotal >= free_min) else round(ship_fee, 2)

        total = round(max(0.0, subtotal - discount - points_discount) + shipping_cost, 2)
        tracking = 'TRK-' + ''.join(random.choices(string.ascii_uppercase + string.digits, k=8))
        cur = conn.execute(
            '''INSERT INTO orders (total_price, subtotal, discount, coupon_code, shipping_cost,
                                   points_used, points_discount, username, name, email, phone,
                                   address, payment_method, payment_status, tracking_number, status, timestamp)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pending', ?)''',
            (total, subtotal, discount, coupon_code, shipping_cost, points_used, points_discount,
             uname, name, email, phone, address, payment, pay_status, tracking, db.now_utc()))
        order_id = cur.lastrowid

        for p, qty, sz, clr in lines:
            conn.execute(
                'INSERT INTO order_items (order_id, product_id, quantity, name, price, image, size, color) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                (order_id, p['id'], qty, p['name'], p['price'], p['image'], sz, clr))
            conn.execute('UPDATE products SET stock = stock - ? WHERE id = ?', (qty, p['id']))
            if sz:
                ss = safe_json(p.get('size_stock_json'), {})
                if sz in ss:
                    ss[sz] = max(0, int(ss.get(sz) or 0) - qty)
                    p['size_stock_json'] = json.dumps(ss)
                    conn.execute('UPDATE products SET size_stock_json = ? WHERE id = ?', (p['size_stock_json'], p['id']))

        conn.execute('DELETE FROM user_carts WHERE username = ?', (uname,))
        push_notification(conn, uname, f'Order #{order_id} Placed ♡',
                          f'Thank you {name}! Tracking #{tracking}. Total ₹{fmt_money(total)}.', 'order', '/orders.html')
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return jsonify({'message': 'Order placed successfully', 'order_id': order_id,
                    'tracking_number': tracking, 'total': total,
                    'payment_method': payment, 'payment_status': pay_status})


@app.route('/api/orders', methods=['GET'])
@customer_required
def my_orders():
    conn = get_conn()
    rows = conn.execute('SELECT * FROM orders WHERE username = ? ORDER BY id DESC', (g.user['username'].strip(),)).fetchall()
    return jsonify([order_dict(conn, r) for r in rows])


@app.route('/api/orders/<int:order_id>/cancel', methods=['POST'])
@customer_required
def cancel_my_order(order_id):
    conn = get_conn()
    uname = g.user['username'].strip()
    o = conn.execute('SELECT * FROM orders WHERE id = ? AND username = ?', (order_id, uname)).fetchone()
    if not o:
        return err('Order not found', 404)
    if o['status'] not in ('Pending', 'Confirmed'):
        return err('Only pending or confirmed orders can be cancelled. Please request a return or contact the store.', 409)
    conn.execute("UPDATE orders SET status = 'Cancelled' WHERE id = ?", (order_id,))
    adjust_stock(conn, order_id, +1)
    if (o['points_used'] or 0) > 0:
        conn.execute('UPDATE users SET loyalty_points = loyalty_points + ? WHERE username = ?', (o['points_used'], uname))
        conn.execute('INSERT INTO loyalty_ledger (username, points, reason, order_id, created_at) VALUES (?, ?, ?, ?, ?)',
                     (uname, o['points_used'], f'Refunded points for cancelled Order #{order_id}', order_id, db.now_utc()))
    push_notification(conn, uname, f'Order #{order_id} Cancelled',
                      'Your order has been cancelled and items returned to stock.', 'order', '/orders.html')
    conn.commit()
    return jsonify({'message': 'Order cancelled'})


@app.route('/api/orders/<int:order_id>/return', methods=['POST'])
@customer_required
def request_return(order_id):
    conn = get_conn()
    uname = g.user['username'].strip()
    o = conn.execute('SELECT * FROM orders WHERE id = ? AND username = ?', (order_id, uname)).fetchone()
    if not o:
        return err('Order not found', 404)
    if o['status'] != 'Delivered':
        return err('Returns & exchanges are available after delivery', 409)
    if conn.execute("SELECT 1 FROM returns WHERE order_id = ? AND status != 'Rejected'", (order_id,)).fetchone():
        return err('A return/exchange request is already open for this order', 409)
    d = get_data()
    rtype = 'Exchange' if clean(d.get('request_type'), 20).lower() == 'exchange' else 'Return'
    reason = clean(d.get('reason'), 500)
    items_summary = clean(d.get('items_summary'), 300)
    if len(reason) < 4:
        return err('Please share a brief reason for your request')
    now = db.now_utc()
    cur = conn.execute(
        '''INSERT INTO returns (order_id, username, request_type, reason, items_summary, status, refund_amount, refund_status, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, 'Requested', ?, 'Pending', ?, ?)''',
        (order_id, uname, rtype, reason, items_summary, o['total_price'], now, now))
    push_notification(conn, uname, f'{rtype} Requested (Order #{order_id})',
                      'We received your request and our team will review it shortly ♡', 'return', '/orders.html')
    conn.commit()
    return jsonify({'message': f'{rtype} request submitted', 'id': cur.lastrowid}), 201


@app.route('/api/returns', methods=['GET'])
@customer_required
def my_returns():
    rows = get_conn().execute('SELECT * FROM returns WHERE username = ? ORDER BY id DESC', (g.user['username'].strip(),)).fetchall()
    return jsonify([dict(r) for r in rows])


@app.route('/api/orders/<int:order_id>/invoice', methods=['GET'])
@customer_required
def customer_order_invoice(order_id):
    conn = get_conn()
    uname = g.user['username'].strip()
    o = conn.execute('SELECT * FROM orders WHERE id = ? AND username = ?', (order_id, uname)).fetchone()
    if not o:
        return err('Order not found', 404)
    inv = conn.execute('SELECT * FROM invoices WHERE order_id = ? ORDER BY id DESC LIMIT 1', (order_id,)).fetchone()
    if inv:
        out = dict(inv)
        out['items'] = safe_json(inv['items_json'], [])
        return jsonify(out)
    return jsonify(_build_invoice_payload_from_order(conn, o))


@app.route('/api/orders/<int:order_id>/payment', methods=['POST'])
@customer_required
def submit_payment(order_id):
    conn = get_conn()
    o = conn.execute('SELECT * FROM orders WHERE id = ? AND username = ?', (order_id, g.user['username'].strip())).fetchone()
    if not o:
        return err('Order not found', 404)
    if o['payment_method'] != 'UPI' or o['status'] == 'Cancelled':
        return err('This order does not need an online payment', 409)
    if o['payment_status'] == 'Paid':
        return err('This order is already marked as paid', 409)
    data = get_data()
    utr = re.sub(r'\s', '', clean(data.get('utr'), 40)).upper()
    if not re.match(r'^[A-Z0-9]{8,30}$', utr):
        return err('Enter the UPI reference / UTR number from your payment app (usually 12 digits)')
    proof = o['payment_proof']
    f = uploaded_file('screenshot')
    if f:
        try:
            new = save_image(f, 'proof_images')
        except ValueError as e:
            return err(str(e))
        proof = new
    conn.execute("UPDATE orders SET payment_ref = ?, payment_proof = ?, payment_status = 'Verification pending' WHERE id = ?",
                 (utr, proof, order_id))
    conn.commit()
    return jsonify({'message': 'Payment details sent. We will confirm shortly.', 'payment_status': 'Verification pending'})


@app.route('/api/orders/<int:order_id>/payment-info', methods=['GET'])
@customer_required
def payment_info(order_id):
    conn = get_conn()
    o = conn.execute('SELECT * FROM orders WHERE id = ? AND username = ?', (order_id, g.user['username'].strip())).fetchone()
    if not o:
        return err('Order not found', 404)
    s = load_settings(conn)
    return jsonify({'order_id': o['id'], 'total': o['total_price'], 'payment_status': o['payment_status'],
                    'payment_method': o['payment_method'], 'payment_ref': o['payment_ref'],
                    'upi_id': s.get('upi_id'), 'upi_name': s.get('upi_name') or s.get('store_name'),
                    'upi_qr_image': s.get('upi_qr_image'), 'upi_note': s.get('upi_note')})


@app.route('/api/track', methods=['POST'])
def track_order():
    data = get_data()
    oid = to_int(data.get('order_id'))
    digits = re.sub(r'\D', '', str(data.get('phone') or ''))
    key = f't:{client_ip()}'
    if rate_limited(key, limit=15, window=600):
        return err('Too many tries. Please wait a few minutes.', 429)
    conn = get_conn()
    row = conn.execute('SELECT * FROM orders WHERE id = ?', (oid,)).fetchone() if oid else None
    if not row or len(digits) < 6 or re.sub(r'\D', '', row['phone'] or '')[-6:] != digits[-6:]:
        record_failure(key)
        return err('No order found. Check the order number and phone number.', 404)
    o = order_dict(conn, row)
    for k in ('email', 'address', 'username', 'payment_proof', 'admin_notes'):
        o.pop(k, None)
    return jsonify(o)


# ---- reviews ----
@app.route('/api/products/<int:pid>/reviews', methods=['GET'])
def list_reviews(pid):
    conn = get_conn()
    rows = conn.execute('SELECT username, rating, comment, created_at FROM reviews WHERE product_id = ? '
                        'ORDER BY id DESC LIMIT 50', (pid,)).fetchall()
    avg = conn.execute('SELECT COALESCE(AVG(rating), 0), COUNT(*) FROM reviews WHERE product_id = ?', (pid,)).fetchone()
    return jsonify({'average': round(float(avg[0]), 1), 'count': avg[1], 'reviews': [dict(r) for r in rows]})


@app.route('/api/products/<int:pid>/reviews', methods=['POST'])
@customer_required
def add_review(pid):
    data = get_data()
    rating = to_int(data.get('rating'))
    if rating is None or not 1 <= rating <= 5:
        return err('Choose a rating from 1 to 5 stars')
    conn = get_conn()
    if not conn.execute('SELECT 1 FROM products WHERE id = ?', (pid,)).fetchone():
        return err('Product not found', 404)
    comment = clean(data.get('comment'), 600)
    uname = g.user['username'].strip()
    conn.execute('DELETE FROM reviews WHERE product_id = ? AND username = ?', (pid, uname))
    conn.execute('INSERT INTO reviews (product_id, username, rating, comment, created_at) VALUES (?, ?, ?, ?, ?)',
                 (pid, uname, rating, comment, db.now_utc()))
    conn.commit()
    return jsonify({'message': 'Thanks for your review ♡'})


# --------------------------------------------------------------------------
# admin: session
# --------------------------------------------------------------------------
@app.route('/api/admin/login', methods=['POST'])
def admin_login():
    data = get_data()
    username = clean(data.get('username'), 40)
    password = str(data.get('password') or '')
    key = f'a:{client_ip()}'
    if rate_limited(key, limit=6, window=900):
        return err('Too many failed attempts. Please wait 15 minutes and try again.', 429)
    conn = get_conn()
    user = conn.execute('SELECT * FROM users WHERE username = ? AND is_admin = 1', (username,)).fetchone()
    if user and check_password_hash(user['password'], password):
        session['admin_id'] = user['id']
        session.permanent = True
        role = user['role'] if user['role'] in db.ADMIN_ROLES else 'super_admin'
        log_audit(conn, user['username'], 'admin_login', 'user', user['id'], f'Role: {role}')
        conn.commit()
        return jsonify({'message': 'Admin login successful', 'username': user['username'], 'role': role})
    record_failure(key)
    return err('Invalid admin credentials', 401)


@app.route('/api/admin/recover', methods=['POST'])
def admin_recover():
    key_env = os.environ.get('ADMIN_RECOVERY_KEY', '')
    if len(key_env) < 12:
        return err('Recovery is switched off. Set ADMIN_RECOVERY_KEY (12+ characters) in your Vercel environment variables.', 403)
    ip_key = f'r:{client_ip()}'
    if rate_limited(ip_key, limit=5, window=900):
        return err('Too many attempts. Please wait 15 minutes.', 429)
    data = get_data()
    given = str(data.get('recovery_key') or '')
    if not hmac.compare_digest(given.encode(), key_env.encode()):
        record_failure(ip_key)
        return err('Wrong recovery key', 403)
    new_password = str(data.get('new_password') or '')
    if len(new_password) < 8:
        return err('New password must be at least 8 characters')
    conn = get_conn()
    username = clean(data.get('username'), 40)
    user = (conn.execute('SELECT id, username FROM users WHERE username = ? AND is_admin = 1', (username,)).fetchone()
            if username else conn.execute('SELECT id, username FROM users WHERE is_admin = 1 ORDER BY id LIMIT 1').fetchone())
    if not user:
        uname = username or db.ADMIN_USERNAME
        conn.execute("INSERT INTO users (username, password, is_admin, role, created_at) VALUES (?, ?, 1, 'super_admin', ?)",
                     (uname, generate_password_hash(new_password), db.now_utc()))
    else:
        conn.execute("UPDATE users SET password = ?, is_admin = 1, role = 'super_admin' WHERE id = ?",
                     (generate_password_hash(new_password), user['id']))
    log_audit(conn, username or 'recovery', 'admin_password_recover', 'user', '', 'Password reset via recovery key')
    conn.commit()
    return jsonify({'message': 'Admin password reset. You can sign in now.'})


@app.route('/api/admin/logout', methods=['POST'])
def admin_logout():
    session.pop('admin_id', None)
    return jsonify({'message': 'Logged out'})


@app.route('/api/admin/me', methods=['GET'])
@admin_required
def admin_me():
    return jsonify({'username': g.admin['username'], 'role': g.admin['role']})


@app.route('/api/admin/credentials', methods=['POST'])
@admin_required
def admin_credentials():
    data = get_data()
    conn = get_conn()
    me_row = conn.execute('SELECT * FROM users WHERE id = ?', (g.admin['id'],)).fetchone()
    if not check_password_hash(me_row['password'], str(data.get('current_password') or '')):
        return err('Current password is incorrect', 403)
    new_username = clean(data.get('new_username'), 40)
    new_password = str(data.get('new_password') or '')
    if not new_username and not new_password:
        return err('Enter a new username and/or a new password')
    if new_password and len(new_password) < 8:
        return err('New password must be at least 8 characters')
    if new_username and len(new_username) < 3:
        return err('Username must be at least 3 characters')
    try:
        if new_username:
            conn.execute('UPDATE users SET username = ? WHERE id = ?', (new_username, me_row['id']))
        if new_password:
            conn.execute('UPDATE users SET password = ? WHERE id = ?',
                         (generate_password_hash(new_password), me_row['id']))
        log_audit(conn, g.admin['username'], 'admin_credentials_update', 'user', me_row['id'], 'Updated own login details')
        conn.commit()
    except db.IntegrityError:
        return err('That username is already taken', 409)
    return jsonify({'message': 'Credentials updated'})


# --------------------------------------------------------------------------
# admin: dashboard & analytics
# --------------------------------------------------------------------------
@app.route('/api/admin/stats', methods=['GET'])
@admin_required
def admin_stats():
    conn = get_conn()
    marks = ','.join('?' * len(REVENUE_STATUSES))

    def one(sql, *args):
        return conn.execute(sql, args).fetchone()[0]

    revenue = float(one(f'SELECT COALESCE(SUM(total_price), 0) FROM orders WHERE status IN ({marks})', *REVENUE_STATUSES) or 0)
    rev_orders = int(one(f'SELECT COUNT(*) FROM orders WHERE status IN ({marks})', *REVENUE_STATUSES) or 0)
    aov = round(revenue / rev_orders, 2) if rev_orders else 0.0

    # Repeat customer percentage
    cust_orders = conn.execute("SELECT username, COUNT(*) AS c FROM orders WHERE status != 'Cancelled' AND username IS NOT NULL AND username != '' GROUP BY username").fetchall()
    total_buyers = len(cust_orders)
    repeat_buyers = sum(1 for r in cust_orders if r['c'] >= 2)
    repeat_pct = round((repeat_buyers / total_buyers) * 100, 1) if total_buyers else 0.0

    inventory_val = float(one('SELECT COALESCE(SUM(price * stock), 0) FROM products WHERE active = 1') or 0)

    today = datetime.now(timezone.utc).date()
    days14 = [(today - timedelta(days=i)).isoformat() for i in range(13, -1, -1)]
    daily_rows = conn.execute(
        f'''SELECT substr(timestamp, 1, 10) AS d, COUNT(*) AS n,
                   COALESCE(SUM(CASE WHEN status IN ({marks}) THEN total_price END), 0) AS rev
            FROM orders WHERE substr(timestamp, 1, 10) >= ? GROUP BY d''', (*REVENUE_STATUSES, days14[0])).fetchall()
    by_day = {r['d']: r for r in daily_rows}
    daily = [{'date': d, 'orders': by_day[d]['n'] if d in by_day else 0,
              'revenue': float(by_day[d]['rev'] if d in by_day else 0)} for d in days14]

    # Weekly (last 8 weeks)
    all_rev_orders = conn.execute(f"SELECT timestamp, total_price, status FROM orders WHERE status IN ({marks})", REVENUE_STATUSES).fetchall()
    wk_map = defaultdict(lambda: {'revenue': 0.0, 'orders': 0})
    mo_map = defaultdict(lambda: {'revenue': 0.0, 'orders': 0})
    for r in all_rev_orders:
        ts = (r['timestamp'] or '')[:10]
        if len(ts) == 10:
            try:
                dt = datetime.strptime(ts, '%Y-%m-%d').date()
                iso = dt.isocalendar()
                wk_key = f'{iso[0]}-W{iso[1]:02d}'
                wk_map[wk_key]['revenue'] += float(r['total_price'] or 0)
                wk_map[wk_key]['orders'] += 1
                mo_key = ts[:7]
                mo_map[mo_key]['revenue'] += float(r['total_price'] or 0)
                mo_map[mo_key]['orders'] += 1
            except ValueError:
                pass
    weekly = []
    for i in range(7, -1, -1):
        d = today - timedelta(days=i * 7)
        iso = d.isocalendar()
        k = f'{iso[0]}-W{iso[1]:02d}'
        weekly.append({'label': k, 'revenue': round(wk_map[k]['revenue'], 2), 'orders': wk_map[k]['orders']})
    monthly = []
    y, m = today.year, today.month
    for i in range(5, -1, -1):
        mm = m - i
        yy = y
        while mm <= 0:
            mm += 12
            yy -= 1
        k = f'{yy}-{mm:02d}'
        monthly.append({'label': k, 'revenue': round(mo_map[k]['revenue'], 2), 'orders': mo_map[k]['orders']})

    # Revenue by category
    cat_rows = conn.execute(f'''
        SELECT COALESCE(NULLIF(p.category, ''), 'Uncategorized') AS category,
               COALESCE(SUM(oi.quantity * COALESCE(oi.price, p.price, 0)), 0) AS revenue,
               COALESCE(SUM(oi.quantity), 0) AS qty
        FROM order_items oi
        JOIN orders o ON o.id = oi.order_id
        LEFT JOIN products p ON p.id = oi.product_id
        WHERE o.status IN ({marks})
        GROUP BY category ORDER BY revenue DESC''', REVENUE_STATUSES).fetchall()

    top = conn.execute('''
        SELECT COALESCE(oi.name, p.name, 'Deleted product') AS pname, SUM(oi.quantity) AS qty,
               COALESCE(SUM(oi.quantity * COALESCE(oi.price, p.price, 0)), 0) AS rev
        FROM order_items oi JOIN orders o ON o.id = oi.order_id
        LEFT JOIN products p ON p.id = oi.product_id
        WHERE o.status != 'Cancelled' GROUP BY pname ORDER BY qty DESC LIMIT 6''').fetchall()

    # Low stock (overall or size-wise)
    all_prods = conn.execute('SELECT id, name, stock, low_stock_threshold, size_stock_json, image FROM products WHERE active = 1').fetchall()
    low_list = []
    for p in all_prods:
        thr = int(p['low_stock_threshold'] or 5)
        ss = safe_json(p['size_stock_json'], {})
        low_sizes = [sz for sz, q in ss.items() if int(q or 0) <= thr]
        if p['stock'] <= thr or low_sizes:
            low_list.append({
                'id': p['id'], 'name': p['name'], 'stock': p['stock'],
                'image': p['image'], 'low_sizes': low_sizes,
            })
    low_list.sort(key=lambda x: x['stock'])

    recent = conn.execute('SELECT * FROM orders ORDER BY id DESC LIMIT 6').fetchall()
    coupon_perf = conn.execute('SELECT code, uses, type, value, active FROM coupons ORDER BY uses DESC LIMIT 6').fetchall()

    return jsonify({
        'revenue': round(revenue, 2),
        'orders': one('SELECT COUNT(*) FROM orders'),
        'pending': one("SELECT COUNT(*) FROM orders WHERE status = 'Pending'"),
        'products': one('SELECT COUNT(*) FROM products'),
        'categories': one('SELECT COUNT(*) FROM categories'),
        'customers': one('SELECT COUNT(*) FROM users WHERE is_admin = 0'),
        'low_stock_count': len(low_list),
        'aov': aov,
        'repeat_customer_pct': repeat_pct,
        'inventory_valuation': round(inventory_val, 2),
        'daily': daily,
        'weekly': weekly,
        'monthly': monthly,
        'revenue_by_category': [dict(r) for r in cat_rows],
        'top_products': [{'name': r['pname'], 'qty': r['qty'], 'revenue': round(float(r['rev'] or 0), 2)} for r in top],
        'low_stock': low_list[:10],
        'recent_orders': [dict(r) for r in recent],
        'coupon_perf': [dict(r) for r in coupon_perf],
        'payments_to_verify': one("SELECT COUNT(*) FROM orders WHERE payment_status = 'Verification pending' AND status != 'Cancelled'"),
        'open_returns': one("SELECT COUNT(*) FROM returns WHERE status IN ('Requested', 'Approved', 'Picked Up')"),
        'abandoned_carts_count': one('SELECT COUNT(*) FROM user_carts'),
        'invoices_count': one('SELECT COUNT(*) FROM invoices'),
    })


# --------------------------------------------------------------------------
# admin: products
# --------------------------------------------------------------------------
def parse_product(conn, data, partial):
    f = {}
    if 'name' in data or not partial:
        name = clean(data.get('name'), 120)
        if not name:
            return None, 'Product name is required'
        f['name'] = name
    if 'price' in data or not partial:
        price = to_float(data.get('price'))
        if price is None or price < 0 or price > 10_000_000:
            return None, 'Enter a valid price'
        f['price'] = round(price, 2)
    if 'mrp' in data:
        raw = data.get('mrp')
        if raw in (None, ''):
            f['mrp'] = None
        else:
            mrp = to_float(raw)
            if mrp is None or mrp < 0:
                return None, 'Enter a valid original price (or leave it blank)'
            f['mrp'] = round(mrp, 2)
    if 'stock' in data:
        stock = to_int(data.get('stock'))
        if stock is None or stock < 0 or stock > 1_000_000:
            return None, 'Stock must be a whole number, 0 or more'
        f['stock'] = stock
    if 'low_stock_threshold' in data:
        thr = to_int(data.get('low_stock_threshold'))
        f['low_stock_threshold'] = max(0, thr if thr is not None else 5)
    if 'sku' in data:
        f['sku'] = clean(data.get('sku'), 50)
    if 'category' in data or not partial:
        cat = clean(data.get('category'), 60)
        if not conn.execute('SELECT 1 FROM categories WHERE name = ?', (cat,)).fetchone():
            return None, 'Please choose a valid category'
        f['category'] = cat
    if 'description' in data:
        f['description'] = clean(data.get('description'), 2000)
    if 'sizes_json' in data:
        sz = safe_json(data.get('sizes_json'), [])
        f['sizes_json'] = json.dumps([clean(x, 20) for x in sz if clean(x, 20)][:20])
    if 'size_stock_json' in data:
        ss = safe_json(data.get('size_stock_json'), {})
        clean_ss = {clean(k, 20): max(0, to_int(v) or 0) for k, v in ss.items() if clean(k, 20)}
        f['size_stock_json'] = json.dumps(clean_ss)
        if clean_ss:
            f['stock'] = sum(clean_ss.values())
    if 'colors_json' in data:
        clrs = safe_json(data.get('colors_json'), [])
        clean_clrs = []
        for c in clrs[:12]:
            if isinstance(c, dict) and c.get('name'):
                hx = c.get('hex') if re.match(r'^#[0-9a-fA-F]{6}$', str(c.get('hex') or '')) else '#e8b4c4'
                clean_clrs.append({'name': clean(c['name'], 30), 'hex': hx})
        f['colors_json'] = json.dumps(clean_clrs)
    if 'images_json' in data:
        imgs = safe_json(data.get('images_json'), [])
        f['images_json'] = json.dumps([clean(u, 300) for u in imgs if clean(u, 300)][:10])
    for flag in ('featured', 'bestseller', 'active'):
        if flag in data:
            f[flag] = 1 if truthy(data.get(flag)) else 0
    return f, None


@app.route('/api/admin/products', methods=['GET'])
@admin_required
def admin_list_products():
    rows = get_conn().execute('SELECT * FROM products ORDER BY id DESC').fetchall()
    return jsonify([serialize_product(r) for r in rows])


@app.route('/api/admin/products/<int:pid>', methods=['GET'])
@admin_required
def admin_get_product(pid):
    row = get_conn().execute('SELECT * FROM products WHERE id = ?', (pid,)).fetchone()
    return jsonify(serialize_product(row)) if row else err('Not found', 404)


@app.route('/api/admin/products', methods=['POST'])
@admin_required
def admin_add_product():
    conn = get_conn()
    data = get_data()
    fields, problem = parse_product(conn, data, partial=False)
    if problem:
        return err(problem)
    try:
        f = uploaded_file()
        fields['image'] = save_image(f, 'product_images') if f else ''
        gallery = safe_json(fields.get('images_json'), [])
        if fields['image'] and fields['image'] not in gallery:
            gallery.insert(0, fields['image'])
        for gf in request.files.getlist('gallery_images'):
            if gf and gf.filename:
                gallery.append(save_image(gf, 'product_images'))
        if gallery:
            fields['images_json'] = json.dumps(gallery[:10])
            if not fields['image']:
                fields['image'] = gallery[0]
    except ValueError as e:
        return err(str(e))
    cols = ', '.join(fields)
    marks = ', '.join('?' * len(fields))
    cur = conn.execute(f'INSERT INTO products ({cols}) VALUES ({marks})', list(fields.values()))
    log_audit(conn, g.admin['username'], 'product_add', 'product', cur.lastrowid, fields.get('name', ''))
    conn.commit()
    return jsonify({'message': 'Product added', 'id': cur.lastrowid, 'image': fields['image']}), 201


@app.route('/api/admin/products/<int:pid>', methods=['PUT', 'POST'])
@admin_required
def admin_update_product(pid):
    conn = get_conn()
    old = conn.execute('SELECT * FROM products WHERE id = ?', (pid,)).fetchone()
    if not old:
        return err('Product not found', 404)
    data = get_data()
    fields, problem = parse_product(conn, data, partial=True)
    if problem:
        return err(problem)
    try:
        f = uploaded_file()
        if f:
            fields['image'] = save_image(f, 'product_images')
        elif truthy(data.get('remove_image')):
            fields['image'] = ''
        gallery = safe_json(fields.get('images_json') if 'images_json' in fields else old['images_json'], [])
        if fields.get('image') and fields['image'] not in gallery:
            gallery.insert(0, fields['image'])
        new_gf = request.files.getlist('gallery_images')
        for gf in new_gf:
            if gf and gf.filename:
                gallery.append(save_image(gf, 'product_images'))
        if new_gf or 'images_json' in fields or 'image' in fields:
            fields['images_json'] = json.dumps(gallery[:10])
    except ValueError as e:
        return err(str(e))
    if fields:
        sets = ', '.join(f'{k} = ?' for k in fields)
        conn.execute(f'UPDATE products SET {sets} WHERE id = ?', [*fields.values(), pid])
        log_audit(conn, g.admin['username'], 'product_update', 'product', pid, ', '.join(fields.keys()))
        conn.commit()
    if 'image' in fields and fields['image'] != old['image']:
        remove_image(conn, old['image'])
    return jsonify({'message': 'Product updated', 'id': pid})


@app.route('/api/admin/products/<int:pid>', methods=['DELETE'])
@admin_required
@role_required('super_admin', 'manager')
def admin_delete_product(pid):
    conn = get_conn()
    old = conn.execute('SELECT name, image FROM products WHERE id = ?', (pid,)).fetchone()
    if not old:
        return err('Product not found', 404)
    conn.execute('DELETE FROM products WHERE id = ?', (pid,))
    log_audit(conn, g.admin['username'], 'product_delete', 'product', pid, old['name'])
    conn.commit()
    remove_image(conn, old['image'])
    return jsonify({'message': 'Product deleted'})


# --------------------------------------------------------------------------
# admin: categories
# --------------------------------------------------------------------------
@app.route('/api/admin/categories', methods=['GET'])
@admin_required
def admin_list_categories():
    rows = get_conn().execute('''SELECT c.*, (SELECT COUNT(*) FROM products p WHERE p.category = c.name) AS product_count
                                 FROM categories c ORDER BY c.id''').fetchall()
    return jsonify([dict(r) for r in rows])


@app.route('/api/admin/categories', methods=['POST'])
@admin_required
def admin_add_category():
    conn = get_conn()
    name = clean(get_data().get('name'), 60)
    if not name:
        return err('Category name is required')
    if conn.execute('SELECT 1 FROM categories WHERE lower(name) = lower(?)', (name,)).fetchone():
        return err('Category already exists', 409)
    image = ''
    try:
        f = uploaded_file()
        if f:
            image = save_image(f, 'category_images')
    except ValueError as e:
        return err(str(e))
    cur = conn.execute('INSERT INTO categories (name, image) VALUES (?, ?)', (name, image))
    log_audit(conn, g.admin['username'], 'category_add', 'category', cur.lastrowid, name)
    conn.commit()
    return jsonify({'message': 'Category added', 'id': cur.lastrowid, 'image': image}), 201


@app.route('/api/admin/categories/<int:cid>', methods=['PUT', 'POST'])
@admin_required
def admin_update_category(cid):
    conn = get_conn()
    old = conn.execute('SELECT * FROM categories WHERE id = ?', (cid,)).fetchone()
    if not old:
        return err('Category not found', 404)
    data = get_data()
    name = clean(data.get('name'), 60) or old['name']
    if conn.execute('SELECT 1 FROM categories WHERE lower(name) = lower(?) AND id != ?', (name, cid)).fetchone():
        return err('Another category already uses that name', 409)
    image = old['image']
    try:
        f = uploaded_file()
        if f:
            image = save_image(f, 'category_images')
        elif truthy(data.get('remove_image')):
            image = ''
    except ValueError as e:
        return err(str(e))
    conn.execute('UPDATE categories SET name = ?, image = ? WHERE id = ?', (name, image, cid))
    if name != old['name']:
        conn.execute('UPDATE products SET category = ? WHERE category = ?', (name, old['name']))
    log_audit(conn, g.admin['username'], 'category_update', 'category', cid, name)
    conn.commit()
    if image != old['image']:
        remove_image(conn, old['image'])
    return jsonify({'message': 'Category updated', 'id': cid})


@app.route('/api/admin/categories/<int:cid>', methods=['DELETE'])
@admin_required
@role_required('super_admin', 'manager')
def admin_delete_category(cid):
    conn = get_conn()
    old = conn.execute('SELECT * FROM categories WHERE id = ?', (cid,)).fetchone()
    if not old:
        return err('Category not found', 404)
    count = conn.execute('SELECT COUNT(*) FROM products WHERE category = ?', (old['name'],)).fetchone()[0]
    if count and not truthy(request.args.get('force')):
        return err(f'This category has {count} product(s).', 409, products=count)
    if count:
        conn.execute("UPDATE products SET category = '' WHERE category = ?", (old['name'],))
    conn.execute('DELETE FROM categories WHERE id = ?', (cid,))
    log_audit(conn, g.admin['username'], 'category_delete', 'category', cid, old['name'])
    conn.commit()
    remove_image(conn, old['image'])
    return jsonify({'message': 'Category deleted'})


# --------------------------------------------------------------------------
# admin: orders & shipping partners & returns
# --------------------------------------------------------------------------
def _build_tracking_url(conn, partner_name, tracking_number):
    if not partner_name or not tracking_number:
        return ''
    p = conn.execute('SELECT tracking_url_template FROM shipping_partners WHERE name = ?', (partner_name,)).fetchone()
    if p and p['tracking_url_template']:
        return p['tracking_url_template'].replace('{tracking}', urllib.parse.quote(tracking_number))
    return ''


@app.route('/api/admin/orders', methods=['GET'])
@admin_required
def admin_list_orders():
    status = clean(request.args.get('status'), 30)
    q = clean(request.args.get('q'), 60)
    sql = '''SELECT o.*, (SELECT COALESCE(SUM(quantity), 0) FROM order_items WHERE order_id = o.id) AS item_count
             FROM orders o WHERE 1 = 1'''
    args = []
    if status in db.ORDER_STATUSES:
        sql += ' AND o.status = ?'
        args.append(status)
    if q:
        like = f'%{q}%'
        sql += ' AND (o.name LIKE ? OR o.username LIKE ? OR o.email LIKE ? OR o.phone LIKE ? OR o.tracking_number LIKE ? OR CAST(o.id AS TEXT) = ?)'
        args += [like, like, like, like, like, q.lstrip('#')]
    sql += ' ORDER BY o.id DESC LIMIT 500'
    rows = get_conn().execute(sql, args).fetchall()
    return jsonify([dict(r) for r in rows])


@app.route('/api/admin/orders/<int:oid>', methods=['GET'])
@admin_required
def admin_get_order(oid):
    conn = get_conn()
    row = conn.execute('SELECT * FROM orders WHERE id = ?', (oid,)).fetchone()
    return jsonify(order_dict(conn, row)) if row else err('Order not found', 404)


@app.route('/api/admin/orders/<int:oid>', methods=['PUT'])
@admin_required
def admin_update_order(oid):
    data = get_data()
    conn = get_conn()
    row = conn.execute('SELECT * FROM orders WHERE id = ?', (oid,)).fetchone()
    if not row:
        return err('Order not found', 404)
    status = clean(data.get('status'), 30) or row['status']
    pay = clean(data.get('payment_status'), 30)
    if status not in db.ORDER_STATUSES:
        return err('Invalid status')
    if pay and pay not in db.PAYMENT_STATUSES:
        return err('Invalid payment status')
    was_cancelled, now_cancelled = row['status'] == 'Cancelled', status == 'Cancelled'

    partner = clean(data['shipping_partner'], 80) if 'shipping_partner' in data else row['shipping_partner']
    trk = clean(data['tracking_number'], 80) if 'tracking_number' in data else row['tracking_number']
    trk_url = clean(data['tracking_url'], 300) if 'tracking_url' in data else row['tracking_url']
    if partner and trk and ('shipping_partner' in data or 'tracking_number' in data) and not data.get('tracking_url'):
        auto_url = _build_tracking_url(conn, partner, trk)
        if auto_url:
            trk_url = auto_url
    admin_notes = clean(data['admin_notes'], 1000) if 'admin_notes' in data else row['admin_notes']
    est = clean(data['estimated_delivery'], 40) if 'estimated_delivery' in data else row['estimated_delivery']

    conn.execute(
        '''UPDATE orders SET status = ?, shipping_partner = ?, tracking_number = ?, tracking_url = ?,
                             admin_notes = ?, estimated_delivery = ? WHERE id = ?''',
        (status, partner, trk, trk_url, admin_notes, est, oid))

    if pay:
        conn.execute('UPDATE orders SET payment_status = ?, paid_at = ? WHERE id = ?',
                     (pay, db.now_utc() if pay == 'Paid' else None, oid))
        if pay == 'Paid' and status == 'Pending':
            status = 'Processing'
            conn.execute("UPDATE orders SET status = 'Processing' WHERE id = ?", (oid,))

    if now_cancelled and not was_cancelled:
        adjust_stock(conn, oid, +1)
    elif was_cancelled and not now_cancelled:
        adjust_stock(conn, oid, -1)

    if status == 'Delivered' or pay == 'Paid':
        _award_order_points(conn, oid)

    if status != row['status'] and row['username']:
        push_notification(conn, row['username'], f'Order #{oid} is now {status} ♡',
                          f'Tracking: {trk or "Updating"}' + (f' via {partner}' if partner else ''),
                          'order', '/orders.html')

    log_audit(conn, g.admin['username'], 'order_update', 'order', oid,
              f'status={status}' + (f', pay={pay}' if pay else ''))
    conn.commit()
    return jsonify({'message': 'Order updated'})


@app.route('/api/admin/orders/bulk', methods=['POST'])
@admin_required
def admin_bulk_orders():
    data = get_data()
    ids = [to_int(x) for x in (data.get('ids') or []) if to_int(x)]
    status = clean(data.get('status'), 30)
    if not ids:
        return err('Select at least one order')
    if status not in db.ORDER_STATUSES:
        return err('Choose a valid order status')
    conn = get_conn()
    updated = 0
    for oid in ids[:100]:
        row = conn.execute('SELECT status, username, tracking_number FROM orders WHERE id = ?', (oid,)).fetchone()
        if not row:
            continue
        was_c, now_c = row['status'] == 'Cancelled', status == 'Cancelled'
        conn.execute('UPDATE orders SET status = ? WHERE id = ?', (status, oid))
        if now_c and not was_c:
            adjust_stock(conn, oid, +1)
        elif was_c and not now_c:
            adjust_stock(conn, oid, -1)
        if status == 'Delivered':
            _award_order_points(conn, oid)
        if status != row['status'] and row['username']:
            push_notification(conn, row['username'], f'Order #{oid} updated: {status}',
                              f'Tracking: {row["tracking_number"] or "N/A"}', 'order', '/orders.html')
        updated += 1
    log_audit(conn, g.admin['username'], 'order_bulk_update', 'order', ','.join(map(str, ids[:10])), f'status={status}, count={updated}')
    conn.commit()
    return jsonify({'message': f'{updated} order(s) updated to {status}'})


@app.route('/api/admin/orders/<int:oid>', methods=['DELETE'])
@admin_required
@role_required('super_admin', 'manager')
def admin_delete_order(oid):
    conn = get_conn()
    row = conn.execute('SELECT status FROM orders WHERE id = ?', (oid,)).fetchone()
    if not row:
        return err('Order not found', 404)
    if row['status'] != 'Cancelled':
        adjust_stock(conn, oid, +1)
    conn.execute('DELETE FROM order_items WHERE order_id = ?', (oid,))
    conn.execute('DELETE FROM orders WHERE id = ?', (oid,))
    log_audit(conn, g.admin['username'], 'order_delete', 'order', oid, '')
    conn.commit()
    return jsonify({'message': 'Order deleted'})


def _csv_safe(v):
    v = '' if v is None else str(v)
    return "'" + v if v[:1] in ('=', '+', '-', '@') else v


@app.route('/api/admin/export/orders.csv', methods=['GET'])
@admin_required
def admin_export_orders():
    conn = get_conn()
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(['Order ID', 'Date (UTC)', 'Customer', 'Username', 'Email', 'Phone', 'Address', 'Payment',
                'Pay Status', 'Status', 'Courier', 'Tracking', 'Subtotal', 'Discount', 'Shipping', 'Total', 'Items'])
    for o in conn.execute('SELECT * FROM orders ORDER BY id DESC').fetchall():
        items = '; '.join(f"{i['name']}" + (f" ({i['size']})" if i.get('size') else '') + f" x{i['quantity']}" for i in order_items(conn, o['id']))
        w.writerow([o['id'], o['timestamp'], _csv_safe(o['name']), _csv_safe(o['username']), _csv_safe(o['email']),
                    _csv_safe(o['phone']), _csv_safe(o['address']), o['payment_method'], o['payment_status'],
                    o['status'], _csv_safe(o['shipping_partner'] or ''), o['tracking_number'] or '',
                    o['subtotal'], o['discount'], o['shipping_cost'] or 0, o['total_price'], _csv_safe(items)])
    return Response(out.getvalue(), mimetype='text/csv',
                    headers={'Content-Disposition': 'attachment; filename=mushoo-orders.csv'})


@app.route('/api/admin/export/report.csv', methods=['GET'])
@admin_required
def admin_export_report():
    conn = get_conn()
    marks = ','.join('?' * len(REVENUE_STATUSES))
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(['Date', 'Orders', 'Revenue (INR)', 'Discounts (INR)', 'Shipping (INR)'])
    rows = conn.execute(
        f'''SELECT substr(timestamp, 1, 10) AS dt, COUNT(*) AS cnt,
                   COALESCE(SUM(CASE WHEN status IN ({marks}) THEN total_price ELSE 0 END), 0) AS rev,
                   COALESCE(SUM(discount), 0) AS disc,
                   COALESCE(SUM(shipping_cost), 0) AS ship
            FROM orders GROUP BY dt ORDER BY dt DESC LIMIT 365''', REVENUE_STATUSES).fetchall()
    for r in rows:
        w.writerow([r['dt'], r['cnt'], round(float(r['rev'] or 0), 2), round(float(r['disc'] or 0), 2), round(float(r['ship'] or 0), 2)])
    return Response(out.getvalue(), mimetype='text/csv',
                    headers={'Content-Disposition': 'attachment; filename=mushoo-sales-report.csv'})


# ---- shipping partners ----
@app.route('/api/admin/shipping-partners', methods=['GET', 'POST'])
@admin_required
def admin_shipping_partners():
    conn = get_conn()
    if request.method == 'GET':
        rows = conn.execute('SELECT * FROM shipping_partners ORDER BY id').fetchall()
        return jsonify([dict(r) for r in rows])
    d = get_data()
    name = clean(d.get('name'), 80)
    tpl = clean(d.get('tracking_url_template'), 300)
    phone = clean(d.get('contact_phone'), 30)
    if not name:
        return err('Partner name is required')
    try:
        cur = conn.execute(
            'INSERT INTO shipping_partners (name, tracking_url_template, contact_phone, active, created_at) VALUES (?, ?, ?, 1, ?)',
            (name, tpl, phone, db.now_utc()))
        conn.commit()
    except db.IntegrityError:
        return err('Shipping partner already exists', 409)
    return jsonify({'message': 'Partner added', 'id': cur.lastrowid}), 201


@app.route('/api/admin/shipping-partners/<int:spid>', methods=['PUT', 'DELETE'])
@admin_required
def admin_shipping_partner_item(spid):
    conn = get_conn()
    if request.method == 'DELETE':
        conn.execute('DELETE FROM shipping_partners WHERE id = ?', (spid,))
        conn.commit()
        return jsonify({'message': 'Partner removed'})
    d = get_data()
    old = conn.execute('SELECT * FROM shipping_partners WHERE id = ?', (spid,)).fetchone()
    if not old:
        return err('Not found', 404)
    conn.execute('UPDATE shipping_partners SET name = ?, tracking_url_template = ?, contact_phone = ?, active = ? WHERE id = ?',
                 (clean(d.get('name') or old['name'], 80),
                  clean(d.get('tracking_url_template') if 'tracking_url_template' in d else old['tracking_url_template'], 300),
                  clean(d.get('contact_phone') if 'contact_phone' in d else old['contact_phone'], 30),
                  1 if truthy(d.get('active', old['active'])) else 0, spid))
    conn.commit()
    return jsonify({'message': 'Partner updated'})


# ---- returns & refunds ----
@app.route('/api/admin/returns', methods=['GET'])
@admin_required
def admin_list_returns():
    rows = get_conn().execute('''
        SELECT r.*, o.name AS customer_name, o.phone AS customer_phone, o.total_price AS order_total
        FROM returns r LEFT JOIN orders o ON o.id = r.order_id
        ORDER BY r.id DESC LIMIT 200''').fetchall()
    return jsonify([dict(r) for r in rows])


@app.route('/api/admin/returns/<int:rid>', methods=['PUT'])
@admin_required
def admin_update_return(rid):
    conn = get_conn()
    old = conn.execute('SELECT * FROM returns WHERE id = ?', (rid,)).fetchone()
    if not old:
        return err('Return request not found', 404)
    d = get_data()
    status = clean(d.get('status') or old['status'], 30)
    if status not in db.RETURN_STATUSES:
        return err('Invalid return status')
    ref_amt = to_float(d.get('refund_amount')) if 'refund_amount' in d else old['refund_amount']
    ref_status = clean(d.get('refund_status') if 'refund_status' in d else old['refund_status'], 30)
    ref_ref = clean(d.get('refund_ref') if 'refund_ref' in d else old['refund_ref'], 80)
    notes = clean(d.get('admin_notes') if 'admin_notes' in d else old['admin_notes'], 500)
    conn.execute(
        '''UPDATE returns SET status = ?, refund_amount = ?, refund_status = ?, refund_ref = ?, admin_notes = ?, updated_at = ?
           WHERE id = ?''',
        (status, max(0.0, ref_amt or 0.0), ref_status, ref_ref, notes, db.now_utc(), rid))
    if status == 'Refunded':
        conn.execute("UPDATE orders SET status = 'Returned', payment_status = 'Refunded' WHERE id = ?", (old['order_id'],))
        if old['status'] != 'Refunded':
            adjust_stock(conn, old['order_id'], +1)
    if old['username'] and (status != old['status'] or ref_status != old['refund_status']):
        push_notification(conn, old['username'], f'Return #{rid} Update: {status}',
                          f'Refund status: {ref_status}' + (f' (Ref: {ref_ref})' if ref_ref else ''),
                          'return', '/orders.html')
    log_audit(conn, g.admin['username'], 'return_update', 'return', rid, f'status={status}, refund={ref_status}')
    conn.commit()
    return jsonify({'message': 'Return request updated'})


# --------------------------------------------------------------------------
# admin: editable pastel invoices
# --------------------------------------------------------------------------
def _next_invoice_number(conn, prefix='INV'):
    yr = datetime.now(timezone.utc).strftime('%Y')
    cnt = conn.execute('SELECT COUNT(*) FROM invoices').fetchone()[0] + 1
    while True:
        cand = f'{prefix}-{yr}-{cnt:04d}'
        if not conn.execute('SELECT 1 FROM invoices WHERE invoice_number = ?', (cand,)).fetchone():
            return cand
        cnt += 1


def _compute_invoice_totals(items, discount, shipping, gst_rate, tax_inclusive):
    sub = round(sum(max(0.0, float(i.get('qty') or 0)) * max(0.0, float(i.get('price') or 0)) for i in items), 2)
    disc = round(max(0.0, min(sub, float(discount or 0))), 2)
    ship = round(max(0.0, float(shipping or 0)), 2)
    taxable = max(0.0, sub - disc)
    rate = max(0.0, float(gst_rate or 0))
    if tax_inclusive:
        tax = round(taxable - (taxable / (1.0 + rate / 100.0)), 2) if rate > 0 else 0.0
        grand = round(taxable + ship, 2)
    else:
        tax = round(taxable * rate / 100.0, 2)
        grand = round(taxable + tax + ship, 2)
    return sub, disc, ship, tax, grand


def _build_invoice_payload_from_order(conn, o):
    s = load_settings(conn)
    items = [
        {
            'name': it['name'] + (f" ({it['size']})" if it.get('size') else '') + (f" · {it['color']}" if it.get('color') else ''),
            'qty': it['quantity'],
            'price': float(it['price'] or 0),
        }
        for it in order_items(conn, o['id'])
    ]
    gst_rate = to_float(s.get('invoice_default_gst')) or 0.0
    sub, disc, ship, tax, grand = _compute_invoice_totals(items, o['discount'] or 0, o['shipping_cost'] or 0, gst_rate, True)
    return {
        'invoice_number': f"{s.get('invoice_prefix', 'INV')}-{o['id']:04d}",
        'order_id': o['id'],
        'store_name': s.get('store_name', 'Elegance By Saba'),
        'store_logo': s.get('store_logo', ''),
        'store_address': s.get('contact_address', ''),
        'store_phone': s.get('contact_phone', ''),
        'store_email': s.get('contact_email', ''),
        'store_gstin': s.get('store_gstin', ''),
        'customer_name': o['name'] or o['username'] or 'Customer',
        'customer_email': o['email'] or '',
        'customer_phone': o['phone'] or '',
        'customer_address': o['address'] or '',
        'invoice_date': (o['timestamp'] or db.now_utc())[:10],
        'due_date': (o['timestamp'] or db.now_utc())[:10],
        'items': items,
        'discount': disc,
        'shipping': ship,
        'gst_rate': gst_rate,
        'tax_inclusive': 1,
        'tax_amount': tax,
        'subtotal': sub,
        'grand_total': float(o['total_price'] or grand),
        'payment_status': o['payment_status'] or 'COD',
        'payment_method': o['payment_method'] or 'COD',
        'notes': s.get('invoice_default_notes', ''),
        'terms': s.get('invoice_default_terms', ''),
    }


def _clean_invoice_items(raw_items):
    out = []
    for it in (raw_items if isinstance(raw_items, list) else []):
        if not isinstance(it, dict):
            continue
        nm = clean(it.get('name'), 200)
        if not nm:
            continue
        qty = max(0.01, min(9999.0, float(to_float(it.get('qty')) or 1)))
        price = max(0.0, min(10_000_000.0, float(to_float(it.get('price')) or 0)))
        out.append({'name': nm, 'qty': qty, 'price': round(price, 2)})
    return out


@app.route('/api/admin/invoices', methods=['GET', 'POST'])
@admin_required
def admin_invoices():
    conn = get_conn()
    if request.method == 'GET':
        q = clean(request.args.get('q'), 60)
        sql = 'SELECT * FROM invoices WHERE 1=1'
        args = []
        if q:
            like = f'%{q}%'
            sql += ' AND (invoice_number LIKE ? OR customer_name LIKE ? OR customer_phone LIKE ? OR customer_email LIKE ?)'
            args += [like, like, like, like]
        sql += ' ORDER BY id DESC LIMIT 200'
        rows = conn.execute(sql, args).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d['items'] = safe_json(d['items_json'], [])
            out.append(d)
        return jsonify(out)

    data = get_data()
    s = load_settings(conn)
    inv_no = clean(data.get('invoice_number'), 40) or _next_invoice_number(conn, s.get('invoice_prefix', 'INV'))
    if conn.execute('SELECT 1 FROM invoices WHERE invoice_number = ?', (inv_no,)).fetchone():
        return err(f'Invoice number {inv_no} already exists', 409)
    items = _clean_invoice_items(data.get('items'))
    if not items:
        return err('Add at least one invoice line item')
    tax_inc = 1 if truthy(data.get('tax_inclusive', '0')) else 0
    gst_rate = max(0.0, min(50.0, to_float(data.get('gst_rate')) or 0.0))
    sub, disc, ship, tax, grand = _compute_invoice_totals(
        items, to_float(data.get('discount')) or 0, to_float(data.get('shipping')) or 0, gst_rate, tax_inc)
    now = db.now_utc()
    cur = conn.execute(
        '''INSERT INTO invoices (
             invoice_number, order_id, store_name, store_logo, store_address, store_phone, store_email, store_gstin,
             customer_name, customer_email, customer_phone, customer_address, invoice_date, due_date, items_json,
             discount, shipping, gst_rate, tax_inclusive, tax_amount, subtotal, grand_total,
             payment_status, payment_method, notes, terms, created_by, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
        (inv_no, to_int(data.get('order_id')),
         clean(data.get('store_name') or s.get('store_name', 'Elegance By Saba'), 120),
         clean(data.get('store_logo') if 'store_logo' in data else s.get('store_logo', ''), 300),
         clean(data.get('store_address') if 'store_address' in data else s.get('contact_address', ''), 400),
         clean(data.get('store_phone') if 'store_phone' in data else s.get('contact_phone', ''), 40),
         clean(data.get('store_email') if 'store_email' in data else s.get('contact_email', ''), 120),
         clean(data.get('store_gstin') if 'store_gstin' in data else s.get('store_gstin', ''), 40),
         clean(data.get('customer_name'), 120), clean(data.get('customer_email'), 120),
         clean(data.get('customer_phone'), 40), clean(data.get('customer_address'), 400),
         clean(data.get('invoice_date') or now[:10], 20), clean(data.get('due_date') or now[:10], 20),
         json.dumps(items, ensure_ascii=False),
         disc, ship, gst_rate, tax_inc, tax, sub, grand,
         clean(data.get('payment_status') or 'Paid', 30), clean(data.get('payment_method') or 'UPI', 30),
         clean(data.get('notes') if 'notes' in data else s.get('invoice_default_notes', ''), 1000),
         clean(data.get('terms') if 'terms' in data else s.get('invoice_default_terms', ''), 1000),
         g.admin['username'], now, now))
    log_audit(conn, g.admin['username'], 'invoice_create', 'invoice', cur.lastrowid, inv_no)
    conn.commit()
    row = conn.execute('SELECT * FROM invoices WHERE id = ?', (cur.lastrowid,)).fetchone()
    d = dict(row)
    d['items'] = items
    return jsonify(d), 201


@app.route('/api/admin/invoices/<int:iid>', methods=['GET', 'PUT', 'DELETE'])
@admin_required
def admin_invoice_detail(iid):
    conn = get_conn()
    old = conn.execute('SELECT * FROM invoices WHERE id = ?', (iid,)).fetchone()
    if not old:
        return err('Invoice not found', 404)
    if request.method == 'GET':
        d = dict(old)
        d['items'] = safe_json(old['items_json'], [])
        return jsonify(d)
    if request.method == 'DELETE':
        if g.admin.get('role') not in ('super_admin', 'manager'):
            return err('Insufficient permission to delete invoices', 403)
        conn.execute('DELETE FROM invoices WHERE id = ?', (iid,))
        log_audit(conn, g.admin['username'], 'invoice_delete', 'invoice', iid, old['invoice_number'])
        conn.commit()
        return jsonify({'message': 'Invoice deleted'})

    data = get_data()
    inv_no = clean(data.get('invoice_number') or old['invoice_number'], 40)
    dup = conn.execute('SELECT id FROM invoices WHERE invoice_number = ? AND id != ?', (inv_no, iid)).fetchone()
    if dup:
        return err(f'Invoice number {inv_no} already exists', 409)
    items = _clean_invoice_items(data['items']) if 'items' in data else safe_json(old['items_json'], [])
    if not items:
        return err('Invoice must have at least one line item')
    tax_inc = 1 if truthy(data.get('tax_inclusive', old['tax_inclusive'])) else 0
    gst_rate = max(0.0, min(50.0, to_float(data['gst_rate']) if 'gst_rate' in data else float(old['gst_rate'] or 0)))
    disc_in = to_float(data['discount']) if 'discount' in data else float(old['discount'] or 0)
    ship_in = to_float(data['shipping']) if 'shipping' in data else float(old['shipping'] or 0)
    sub, disc, ship, tax, grand = _compute_invoice_totals(items, disc_in, ship_in, gst_rate, tax_inc)
    conn.execute(
        '''UPDATE invoices SET
             invoice_number = ?, store_name = ?, store_logo = ?, store_address = ?, store_phone = ?, store_email = ?, store_gstin = ?,
             customer_name = ?, customer_email = ?, customer_phone = ?, customer_address = ?, invoice_date = ?, due_date = ?, items_json = ?,
             discount = ?, shipping = ?, gst_rate = ?, tax_inclusive = ?, tax_amount = ?, subtotal = ?, grand_total = ?,
             payment_status = ?, payment_method = ?, notes = ?, terms = ?, updated_at = ?
           WHERE id = ?''',
        (inv_no,
         clean(data.get('store_name', old['store_name']), 120),
         clean(data.get('store_logo', old['store_logo']), 300),
         clean(data.get('store_address', old['store_address']), 400),
         clean(data.get('store_phone', old['store_phone']), 40),
         clean(data.get('store_email', old['store_email']), 120),
         clean(data.get('store_gstin', old['store_gstin']), 40),
         clean(data.get('customer_name', old['customer_name']), 120),
         clean(data.get('customer_email', old['customer_email']), 120),
         clean(data.get('customer_phone', old['customer_phone']), 40),
         clean(data.get('customer_address', old['customer_address']), 400),
         clean(data.get('invoice_date', old['invoice_date']), 20),
         clean(data.get('due_date', old['due_date']), 20),
         json.dumps(items, ensure_ascii=False),
         disc, ship, gst_rate, tax_inc, tax, sub, grand,
         clean(data.get('payment_status', old['payment_status']), 30),
         clean(data.get('payment_method', old['payment_method']), 30),
         clean(data.get('notes', old['notes']), 1000),
         clean(data.get('terms', old['terms']), 1000),
         db.now_utc(), iid))
    log_audit(conn, g.admin['username'], 'invoice_update', 'invoice', iid, inv_no)
    conn.commit()
    row = conn.execute('SELECT * FROM invoices WHERE id = ?', (iid,)).fetchone()
    d = dict(row)
    d['items'] = items
    return jsonify(d)


@app.route('/api/admin/invoices/<int:iid>/duplicate', methods=['POST'])
@admin_required
def admin_duplicate_invoice(iid):
    conn = get_conn()
    old = conn.execute('SELECT * FROM invoices WHERE id = ?', (iid,)).fetchone()
    if not old:
        return err('Invoice not found', 404)
    s = load_settings(conn)
    new_no = _next_invoice_number(conn, s.get('invoice_prefix', 'INV'))
    now = db.now_utc()
    cur = conn.execute(
        '''INSERT INTO invoices (
             invoice_number, order_id, store_name, store_logo, store_address, store_phone, store_email, store_gstin,
             customer_name, customer_email, customer_phone, customer_address, invoice_date, due_date, items_json,
             discount, shipping, gst_rate, tax_inclusive, tax_amount, subtotal, grand_total,
             payment_status, payment_method, notes, terms, created_by, created_at, updated_at)
           VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
        (new_no, old['store_name'], old['store_logo'], old['store_address'], old['store_phone'], old['store_email'], old['store_gstin'],
         old['customer_name'], old['customer_email'], old['customer_phone'], old['customer_address'], now[:10], now[:10], old['items_json'],
         old['discount'], old['shipping'], old['gst_rate'], old['tax_inclusive'], old['tax_amount'], old['subtotal'], old['grand_total'],
         'Unpaid', old['payment_method'], old['notes'], old['terms'], g.admin['username'], now, now))
    log_audit(conn, g.admin['username'], 'invoice_duplicate', 'invoice', cur.lastrowid, f'From {old["invoice_number"]} -> {new_no}')
    conn.commit()
    row = conn.execute('SELECT * FROM invoices WHERE id = ?', (cur.lastrowid,)).fetchone()
    d = dict(row)
    d['items'] = safe_json(d['items_json'], [])
    return jsonify(d), 201


@app.route('/api/admin/orders/<int:oid>/invoice', methods=['POST'])
@admin_required
def admin_order_to_invoice(oid):
    conn = get_conn()
    existing = conn.execute('SELECT * FROM invoices WHERE order_id = ? ORDER BY id DESC LIMIT 1', (oid,)).fetchone()
    if existing:
        d = dict(existing)
        d['items'] = safe_json(existing['items_json'], [])
        return jsonify(d)
    o = conn.execute('SELECT * FROM orders WHERE id = ?', (oid,)).fetchone()
    if not o:
        return err('Order not found', 404)
    p = _build_invoice_payload_from_order(conn, o)
    s = load_settings(conn)
    inv_no = p['invoice_number']
    if conn.execute('SELECT 1 FROM invoices WHERE invoice_number = ?', (inv_no,)).fetchone():
        inv_no = _next_invoice_number(conn, s.get('invoice_prefix', 'INV'))
    now = db.now_utc()
    cur = conn.execute(
        '''INSERT INTO invoices (
             invoice_number, order_id, store_name, store_logo, store_address, store_phone, store_email, store_gstin,
             customer_name, customer_email, customer_phone, customer_address, invoice_date, due_date, items_json,
             discount, shipping, gst_rate, tax_inclusive, tax_amount, subtotal, grand_total,
             payment_status, payment_method, notes, terms, created_by, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
        (inv_no, oid, p['store_name'], p['store_logo'], p['store_address'], p['store_phone'], p['store_email'], p['store_gstin'],
         p['customer_name'], p['customer_email'], p['customer_phone'], p['customer_address'], p['invoice_date'], p['due_date'],
         json.dumps(p['items'], ensure_ascii=False),
         p['discount'], p['shipping'], p['gst_rate'], p['tax_inclusive'], p['tax_amount'], p['subtotal'], p['grand_total'],
         p['payment_status'], p['payment_method'], p['notes'], p['terms'], g.admin['username'], now, now))
    log_audit(conn, g.admin['username'], 'invoice_from_order', 'invoice', cur.lastrowid, f'Order #{oid} -> {inv_no}')
    conn.commit()
    row = conn.execute('SELECT * FROM invoices WHERE id = ?', (cur.lastrowid,)).fetchone()
    d = dict(row)
    d['items'] = p['items']
    return jsonify(d), 201


# --------------------------------------------------------------------------
# admin: customers, segmentation, loyalty, marketing & abandoned carts
# --------------------------------------------------------------------------
@app.route('/api/admin/users', methods=['GET'])
@admin_required
def admin_list_users():
    marks = ','.join('?' * len(REVENUE_STATUSES))
    rows = get_conn().execute(f'''
        SELECT u.id, u.username, u.full_name, u.email, u.phone, u.birthday, u.is_admin, u.role,
               u.loyalty_points, u.referral_code, u.created_at,
               (SELECT COUNT(*) FROM orders o WHERE o.username = u.username) AS orders,
               (SELECT COALESCE(SUM(total_price), 0) FROM orders o
                 WHERE o.username = u.username AND o.status IN ({marks})) AS spent,
               (SELECT MAX(timestamp) FROM orders o WHERE o.username = u.username) AS last_order_at
        FROM users u ORDER BY u.id DESC''', REVENUE_STATUSES).fetchall()
    out = []
    cur_month = datetime.now(timezone.utc).strftime('-%m-')
    for r in rows:
        d = dict(r)
        if d['is_admin']:
            d['segment'] = 'Admin'
        elif (d['spent'] or 0) >= 8000 or (d['orders'] or 0) >= 4:
            d['segment'] = 'VIP'
        elif (d['orders'] or 0) >= 2:
            d['segment'] = 'Repeat'
        elif (d['orders'] or 0) == 1:
            d['segment'] = 'New Buyer'
        else:
            d['segment'] = 'Browser'
        d['birthday_soon'] = bool(d.get('birthday') and cur_month in ('-' + d['birthday'][5:8]))
        out.append(d)
    return jsonify(out)


@app.route('/api/admin/users/<int:uid>', methods=['PUT'])
@admin_required
@role_required('super_admin', 'manager')
def admin_update_user(uid):
    conn = get_conn()
    target = conn.execute('SELECT * FROM users WHERE id = ?', (uid,)).fetchone()
    if not target:
        return err('User not found', 404)
    data = get_data()
    if 'is_admin' in data or 'role' in data:
        if g.admin.get('role') != 'super_admin':
            return err('Only super_admin can change admin roles', 403)
        make_admin = truthy(data.get('is_admin', target['is_admin']))
        new_role = clean(data.get('role') or ('super_admin' if make_admin else 'customer'), 20)
        if make_admin and new_role not in db.ADMIN_ROLES:
            new_role = 'manager'
        if not make_admin:
            new_role = 'customer'
        if uid == g.admin['id'] and not make_admin:
            return err("You can't remove your own admin access", 403)
        conn.execute('UPDATE users SET is_admin = ?, role = ? WHERE id = ?', (1 if make_admin else 0, new_role, uid))
    if data.get('password'):
        pw = str(data['password'])
        if len(pw) < 6:
            return err('Password must be at least 6 characters')
        conn.execute('UPDATE users SET password = ? WHERE id = ?', (generate_password_hash(pw), uid))
    if 'loyalty_points_delta' in data:
        delta = to_int(data.get('loyalty_points_delta')) or 0
        if delta:
            conn.execute(f'UPDATE users SET loyalty_points = {db.SCALAR_MAX}(loyalty_points + ?, 0) WHERE id = ?', (delta, uid))
            conn.execute('INSERT INTO loyalty_ledger (username, points, reason, created_at) VALUES (?, ?, ?, ?)',
                         (target['username'], delta, clean(data.get('reason') or 'Admin adjustment ♡', 150), db.now_utc()))
            push_notification(conn, target['username'], 'Love Points Updated ♡',
                              f'{"+" if delta > 0 else ""}{delta} points ({clean(data.get("reason") or "Bonus", 100)}).', 'loyalty', '/account.html')
    log_audit(conn, g.admin['username'], 'user_update', 'user', uid, target['username'])
    conn.commit()
    return jsonify({'message': 'User updated'})


@app.route('/api/admin/users/<int:uid>', methods=['DELETE'])
@admin_required
@role_required('super_admin')
def admin_delete_user(uid):
    if uid == g.admin['id']:
        return err("You can't delete your own account", 403)
    conn = get_conn()
    old = conn.execute('SELECT username FROM users WHERE id = ?', (uid,)).fetchone()
    if not old:
        return err('User not found', 404)
    conn.execute('DELETE FROM users WHERE id = ?', (uid,))
    log_audit(conn, g.admin['username'], 'user_delete', 'user', uid, old['username'])
    conn.commit()
    return jsonify({'message': 'User deleted'})


@app.route('/api/admin/abandoned-carts', methods=['GET'])
@admin_required
def admin_abandoned_carts():
    conn = get_conn()
    rows = conn.execute('''
        SELECT uc.*, u.phone, u.full_name
        FROM user_carts uc LEFT JOIN users u ON u.username = uc.username
        ORDER BY uc.updated_at DESC''').fetchall()
    out = []
    for r in rows:
        d = dict(r)
        items = safe_json(d.get('cart_json'), [])
        d['items'] = items
        d['cart_value'] = round(sum((float(i.get('price') or 0)) * (int(i.get('qty') or 1)) for i in items), 2)
        out.append(d)
    return jsonify(out)


@app.route('/api/admin/abandoned-carts/<int:cid>/remind', methods=['POST'])
@admin_required
def admin_remind_abandoned_cart(cid):
    conn = get_conn()
    row = conn.execute('SELECT * FROM user_carts WHERE id = ?', (cid,)).fetchone()
    if not row:
        return err('Abandoned cart not found', 404)
    s = load_settings(conn)
    push_notification(conn, row['username'], 'Your Blush Bag is Waiting ♡',
                      f'You left lovely pieces in your cart at {s.get("store_name", "Elegance By Saba")}. Complete your order before they sell out!',
                      'cart', '/cart.html')
    conn.execute('UPDATE user_carts SET reminder_sent_at = ? WHERE id = ?', (db.now_utc(), cid))
    log_audit(conn, g.admin['username'], 'abandoned_cart_remind', 'cart', cid, row['username'])
    conn.commit()
    return jsonify({'message': f'Recovery notification sent to {row["username"]} ♡'})


@app.route('/api/admin/notifications/broadcast', methods=['POST'])
@admin_required
def admin_broadcast_notification():
    conn = get_conn()
    d = get_data()
    title = clean(d.get('title'), 120)
    message = clean(d.get('message'), 500)
    segment = clean(d.get('segment') or 'all', 30)
    link = clean(d.get('link') or '/products.html', 200)
    if not title or not message:
        return err('Title and message are required')
    users = conn.execute('SELECT username, birthday FROM users WHERE is_admin = 0').fetchall()
    cur_m = datetime.now(timezone.utc).strftime('%m')
    sent = 0
    for u in users:
        uname = u['username'].strip()
        if segment == 'birthday':
            if not (u['birthday'] and len(u['birthday']) >= 7 and u['birthday'][5:7] == cur_m):
                continue
        elif segment == 'vip':
            spent = conn.execute("SELECT COALESCE(SUM(total_price), 0) FROM orders WHERE username = ? AND status != 'Cancelled'", (uname,)).fetchone()[0]
            if float(spent or 0) < 5000:
                continue
        push_notification(conn, uname, title, message, 'promo', link)
        sent += 1
    log_audit(conn, g.admin['username'], 'broadcast_notification', 'campaign', segment, f'{title} -> {sent} customer(s)')
    conn.commit()
    return jsonify({'message': f'Sent to {sent} customer(s) ♡', 'sent': sent})


# --------------------------------------------------------------------------
# admin: coupons
# --------------------------------------------------------------------------
def parse_coupon(conn, data, cid=None):
    code = re.sub(r'[^A-Z0-9_-]', '', clean(data.get('code'), 30).upper())
    if not 3 <= len(code) <= 20:
        return None, 'Code must be 3-20 letters/numbers (A-Z, 0-9, - or _)'
    ctype = clean(data.get('type'), 10)
    if ctype not in ('percent', 'flat'):
        return None, 'Choose percent or flat discount'
    value = to_float(data.get('value'))
    if value is None or value <= 0 or (ctype == 'percent' and value > 100):
        return None, 'Enter a valid discount value (percent must be 1-100)'
    min_order = to_float(data.get('min_order')) or 0
    if min_order < 0:
        return None, 'Minimum order cannot be negative'
    max_uses = None
    if data.get('max_uses') not in (None, ''):
        max_uses = to_int(data.get('max_uses'))
        if max_uses is None or max_uses < 1:
            return None, 'Usage limit must be 1 or more (or blank for unlimited)'
    expires_at = clean(data.get('expires_at'), 10)
    if expires_at:
        try:
            datetime.strptime(expires_at, '%Y-%m-%d')
        except ValueError:
            return None, 'Expiry date must be YYYY-MM-DD'
    dup = conn.execute('SELECT id FROM coupons WHERE code = ?', (code,)).fetchone()
    if dup and dup['id'] != cid:
        return None, 'A coupon with that code already exists'
    return {
        'code': code, 'type': ctype, 'value': value, 'min_order': min_order, 'max_uses': max_uses,
        'expires_at': expires_at, 'description': clean(data.get('description'), 200),
        'first_order_only': 1 if truthy(data.get('first_order_only', '0')) else 0,
        'active': 1 if truthy(data.get('active', '1')) else 0,
    }, None


@app.route('/api/admin/coupons', methods=['GET'])
@admin_required
def admin_list_coupons():
    rows = get_conn().execute('SELECT * FROM coupons ORDER BY id DESC').fetchall()
    return jsonify([dict(r) for r in rows])


@app.route('/api/admin/coupons', methods=['POST'])
@admin_required
def admin_add_coupon():
    conn = get_conn()
    f, problem = parse_coupon(conn, get_data())
    if problem:
        return err(problem)
    cur = conn.execute('''INSERT INTO coupons (code, type, value, min_order, max_uses, expires_at, description, first_order_only, active, created_at)
                          VALUES (:code, :type, :value, :min_order, :max_uses, :expires_at, :description, :first_order_only, :active, :created)''',
                       {**f, 'created': db.now_utc()})
    log_audit(conn, g.admin['username'], 'coupon_add', 'coupon', cur.lastrowid, f['code'])
    conn.commit()
    return jsonify({'message': 'Coupon created', 'id': cur.lastrowid}), 201


@app.route('/api/admin/coupons/<int:cid>', methods=['PUT'])
@admin_required
def admin_update_coupon(cid):
    conn = get_conn()
    old = conn.execute('SELECT * FROM coupons WHERE id = ?', (cid,)).fetchone()
    if not old:
        return err('Coupon not found', 404)
    merged = {**dict(old), **get_data()}
    f, problem = parse_coupon(conn, merged, cid)
    if problem:
        return err(problem)
    conn.execute('''UPDATE coupons SET code = :code, type = :type, value = :value, min_order = :min_order,
                    max_uses = :max_uses, expires_at = :expires_at, description = :description,
                    first_order_only = :first_order_only, active = :active WHERE id = :id''', {**f, 'id': cid})
    log_audit(conn, g.admin['username'], 'coupon_update', 'coupon', cid, f['code'])
    conn.commit()
    return jsonify({'message': 'Coupon updated'})


@app.route('/api/admin/coupons/<int:cid>', methods=['DELETE'])
@admin_required
def admin_delete_coupon(cid):
    conn = get_conn()
    conn.execute('DELETE FROM coupons WHERE id = ?', (cid,))
    log_audit(conn, g.admin['username'], 'coupon_delete', 'coupon', cid, '')
    conn.commit()
    return jsonify({'message': 'Coupon deleted'})


# --------------------------------------------------------------------------
# admin: site content, theme, SEO, pages
# --------------------------------------------------------------------------
IMAGE_PATH_RE = re.compile(r'^/(product_images|category_images|site_images)/[\w.\-]+$')
IMAGE_FIELDS = ('hero_image', 'popup_image', 'bg_image', 'og_image', 'upi_qr_image', 'store_logo')
FONT_CHOICES = ('Cormorant Garamond', 'Playfair Display', 'Lora', 'Poppins', 'Montserrat', 'Inter',
                'DM Sans', 'Nunito', 'Raleway', 'Space Grotesk')
SERIF_FONTS = ('Cormorant Garamond', 'Playfair Display', 'Lora')
BG_MODES = ('color', 'gradient', 'image')
POPUP_FREQ = ('always', 'session', 'daily', 'once')
NOINDEX_PAGES = {'login.html', 'register.html', 'cart.html', 'checkout.html', 'orders.html', 'track.html', 'account.html'}
LONG_TEXT = {
    'custom_css': 4000, 'popup_text': 600, 'seo_description': 300, 'seo_keywords': 300,
    'hero_text': 1000, 'invoice_default_notes': 1000, 'invoice_default_terms': 1000,
}
BACKUP_KEEP = 30


def _int_in(v, lo, hi, default):
    try:
        n = int(float(v))
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, n))


def _hex(v, default):
    return v if re.match(r'^#[0-9a-fA-F]{6}$', str(v or '')) else default


def _shade(hex_color, amt):
    n = int(hex_color[1:], 16)
    ch = [max(0, min(255, round(c * (1 + amt)))) for c in ((n >> 16) & 255, (n >> 8) & 255, n & 255)]
    return '#%02x%02x%02x' % tuple(ch)


def _html_attr(v):
    return (str(v or '').replace('&', '&amp;').replace('"', '&quot;')
            .replace('<', '&lt;').replace('>', '&gt;'))


def base_url(s=None):
    custom = ((s or {}).get('site_url') or '').strip().rstrip('/')
    if re.match(r'^https?://[\w.\-]+(:\d+)?$', custom):
        return custom
    proto = (request.headers.get('X-Forwarded-Proto') or request.scheme).split(',')[0].strip()
    host = (request.headers.get('X-Forwarded-Host') or request.host).split(',')[0].strip()
    if proto not in ('http', 'https') or not re.match(r'^[\w.\-]+(:\d+)?$', host):
        return ''
    return f'{proto}://{host}'


def theme_css(s):
    accent = _hex(s.get('accent_color'), '#b84c6b')
    bgc = _hex(s.get('bg_color'), '#fffaf7')
    bgc2 = _hex(s.get('bg_color2'), '#fbe8ef')
    mode = s.get('bg_mode') if s.get('bg_mode') in BG_MODES else 'gradient'
    radius = _int_in(s.get('card_radius'), 0, 32, 18)
    blur = _int_in(s.get('bg_blur'), 0, 40, 0)
    overlay = _int_in(s.get('bg_overlay'), 0, 95, 30)
    heading = s.get('font_heading') if s.get('font_heading') in FONT_CHOICES else 'Cormorant Garamond'
    body = s.get('font_body') if s.get('font_body') in FONT_CHOICES else 'Inter'
    h_generic = 'serif' if heading in SERIF_FONTS else 'sans-serif'
    b_generic = 'serif' if body in SERIF_FONTS else 'sans-serif'

    css = [f':root{{--accent-color:{accent};--accent-hover:{_shade(accent, -0.18)};--bg-color:{bgc};--bg-color2:{bgc2};--radius:{radius}px}}',
           f"body{{font-family:'{body}',{b_generic}}}",
           f"h1,h2,h3,.logo,.auth-title,.fx-amount{{font-family:'{heading}',{h_generic}}}",
           '.card,.category-card,.hero,.hero-image,.hero-image img,.cart-item,.checkout-section,.order-card,'
           '.auth-container,.fx-modal,.pm-box{border-radius:var(--radius)}',
           '.btn-primary,.btn-secondary,.card button,.btn-submit{border-radius:calc(var(--radius)*2)}']
    img = s.get('bg_image') or ''
    if mode == 'image' and IMAGE_PATH_RE.match(img):
        edge = -blur * 2 if blur else 0
        css += ['html{background:var(--bg-color)}', 'body{background:transparent!important}',
                f'body::before{{content:"";position:fixed;inset:{edge}px;z-index:-2;background:url("{img}") center/cover no-repeat;'
                f'filter:blur({blur}px);pointer-events:none}}',
                f'body::after{{content:"";position:fixed;inset:0;z-index:-1;background:var(--bg-color);opacity:{overlay / 100:.2f};'
                'pointer-events:none}']
    elif mode == 'gradient':
        css.append(f'html:not([data-theme="dark"]) body{{background:radial-gradient(circle at 12% 10%, #fde7ef 0%, transparent 45%), radial-gradient(circle at 88% 18%, #efe5fb 0%, transparent 42%), linear-gradient(135deg,{bgc},{bgc2}) fixed!important;min-height:100vh}}')
    if s.get('glass_ui') == '1':
        css += ['html:root .top-nav,html:root .site-footer{background:color-mix(in srgb,var(--bg-color) 78%,transparent)!important;'
                'backdrop-filter:blur(16px) saturate(145%);-webkit-backdrop-filter:blur(16px) saturate(145%)}',
                'html:root .card,html:root .cart-item,html:root .checkout-section,html:root .order-card,'
                'html:root .auth-container{background:color-mix(in srgb,var(--card-bg) 78%,transparent)!important;'
                'backdrop-filter:blur(12px);-webkit-backdrop-filter:blur(12px);border:1px solid color-mix(in srgb,#fff 55%,var(--border-color))}',
                'html:root .hero-content{background:transparent!important}']
    extra = (s.get('custom_css') or '').replace('<', '')[:4000]
    if extra:
        css.append(extra)
    return '\n'.join(css)


def _json_for_script(obj):
    return json.dumps(obj, ensure_ascii=False).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')


def build_head(s, name, conn):
    store = s.get('store_name') or 'Store'
    base = base_url(s)
    path = '/' if name == 'index.html' else '/' + name
    parts = []
    title = None
    desc = (s.get('seo_description') or s.get('hero_text') or '').strip()[:300]
    image = s.get('og_image') or s.get('hero_image') or ''
    ld = []

    if name == 'index.html':
        title = s.get('seo_title') or store
        ld.append({'@context': 'https://schema.org', '@type': 'Organization', 'name': store,
                   'url': base + '/' if base else '/', **({'logo': base + image} if base and image else {}),
                   **({'email': s['contact_email']} if s.get('contact_email') else {}),
                   **({'telephone': s['contact_phone']} if s.get('contact_phone') else {})})
        ld.append({'@context': 'https://schema.org', '@type': 'WebSite', 'name': store, 'url': base + '/' if base else '/',
                   'potentialAction': {'@type': 'SearchAction', 'target': (base or '') + '/products.html?q={search_term_string}',
                                       'query-input': 'required name=search_term_string'}})
    elif name == 'product.html':
        pid = to_int(request.args.get('id'))
        row = conn.execute('SELECT id, name, price, image, description, stock, category FROM products '
                           'WHERE id = ? AND active = 1', (pid,)).fetchone() if pid else None
        if row:
            path = f'/product.html?id={row["id"]}'
            title = f'{row["name"]} – {store}'
            desc = (row['description'] or desc or '').strip()[:300] or desc
            image = row['image'] or image
            ld.append({'@context': 'https://schema.org', '@type': 'Product', 'name': row['name'],
                       'description': desc, 'category': row['category'] or '',
                       **({'image': [base + row['image']]} if base and row['image'] else {}),
                       'offers': {'@type': 'Offer', 'priceCurrency': 'INR', 'price': str(row['price']),
                                  'availability': 'https://schema.org/InStock' if (row['stock'] or 0) > 0 else 'https://schema.org/OutOfStock',
                                  **({'url': base + path} if base else {})}})

    if title:
        parts.append(f'<meta property="og:title" content="{_html_attr(title)}">')
    parts.append('<meta property="og:type" content="%s">' % ('product' if name == 'product.html' else 'website'))
    parts.append(f'<meta property="og:site_name" content="{_html_attr(store)}">')
    if desc:
        parts.append(f'<meta name="description" content="{_html_attr(desc)}">')
        parts.append(f'<meta property="og:description" content="{_html_attr(desc)}">')
    if s.get('seo_keywords') and name == 'index.html':
        parts.append(f'<meta name="keywords" content="{_html_attr(s["seo_keywords"])}">')
    if base and image and re.match(r'^/[\w/.\-]+$', image):
        parts.append(f'<meta property="og:image" content="{_html_attr(base + image)}">')
        parts.append('<meta name="twitter:card" content="summary_large_image">')
    if name in NOINDEX_PAGES:
        parts.append('<meta name="robots" content="noindex, follow">')
    elif base:
        parts.append(f'<link rel="canonical" href="{_html_attr(base + path)}">')
        parts.append(f'<meta property="og:url" content="{_html_attr(base + path)}">')
    tok = (s.get('google_site_verification') or '').strip()
    if re.match(r'^[\w\-]{10,100}$', tok):
        parts.append(f'<meta name="google-site-verification" content="{tok}">')
    parts.append(f'<meta name="theme-color" content="{_hex(s.get("accent_color"), "#b84c6b")}">')
    parts.append('<link rel="stylesheet" href="/mobile.css">')

    fams = [f for f in {s.get('font_heading'), s.get('font_body')} if f in FONT_CHOICES and f not in ('Playfair Display', 'Inter')]
    if fams:
        q = '&'.join('family=' + urllib.parse.quote_plus(f) + ':wght@400;500;600;700' for f in sorted(fams))
        parts.append(f'<link rel="stylesheet" href="https://fonts.googleapis.com/css2?{q}&display=swap">')

    parts.append('<style id="siteTheme">' + theme_css(s) + '</style>')
    public = {k: v for k, v in s.items() if not k.startswith('_') and k != 'custom_css'}
    parts.append('<script>window.__S=' + _json_for_script(public) + ';</script>')

    ga = (s.get('google_analytics_id') or '').strip()
    if re.match(r'^(G|GT|UA|AW)-[A-Z0-9\-]{4,20}$', ga):
        parts.append(f'<script async src="https://www.googletagmanager.com/gtag/js?id={ga}"></script>'
                     f'<script>window.dataLayer=window.dataLayer||[];function gtag(){{dataLayer.push(arguments)}}'
                     f'gtag("js",new Date());gtag("config","{ga}");</script>')
    for obj in ld:
        parts.append('<script type="application/ld+json">' + _json_for_script(obj) + '</script>')
    return title, '\n'.join(parts)


def render_page(name):
    path = os.path.join(PAGES_DIR, name)
    if not os.path.isfile(path):
        abort(404)
    with open(path, encoding='utf-8') as f:
        html = f.read()
    if name == 'admin.html':
        resp = Response(html, mimetype='text/html')
        resp.headers['X-Robots-Tag'] = 'noindex, nofollow'
        resp.headers['Cache-Control'] = 'no-store'
        return resp
    conn = get_conn()
    try:
        s = load_settings(conn)
        title, head = build_head(s, name, conn)
    except Exception:
        conn.rollback()
        s = dict(db.DEFAULT_SETTINGS)
        title, head = None, ''
    store = s.get('store_name') or 'Elegance By Saba'
    if title:
        html = re.sub(r'<title>.*?</title>', lambda _m: f'<title>{_html_attr(title)}</title>', html, count=1, flags=re.S)
    else:
        html = re.sub(r'<title>(.*?)</title>',
                      lambda m: '<title>' + m.group(1).replace('Elegance By Saba', _html_attr(store)) + '</title>',
                      html, count=1, flags=re.S)
    html = html.replace('</head>', head + '\n</head>', 1)
    resp = Response(html, mimetype='text/html')
    resp.headers['Cache-Control'] = 'public, max-age=0, must-revalidate'
    return resp


@app.route('/robots.txt')
def robots_txt():
    base = base_url(load_settings(get_conn()))
    txt = ('User-agent: *\nAllow: /\nAllow: /api/products\nAllow: /api/categories\nAllow: /api/settings\n'
           'Disallow: /admin.html\nDisallow: /api/\nDisallow: /cart.html\n'
           'Disallow: /checkout.html\nDisallow: /orders.html\nDisallow: /account.html\n\n'
           + (f'Sitemap: {base}/sitemap.xml\n' if base else ''))
    return Response(txt, mimetype='text/plain')


@app.route('/sitemap.xml')
def sitemap_xml():
    conn = get_conn()
    base = base_url(load_settings(conn))
    urls = ['/', '/products.html', '/categories.html']
    urls += [f'/products.html?cat={urllib.parse.quote(r["name"])}' for r in conn.execute('SELECT name FROM categories').fetchall()]
    urls += [f'/product.html?id={r["id"]}' for r in conn.execute('SELECT id FROM products WHERE active = 1').fetchall()]
    body = ''.join(f'<url><loc>{xml_escape(base + u)}</loc></url>' for u in urls)
    return Response('<?xml version="1.0" encoding="UTF-8"?>'
                    f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}</urlset>',
                    mimetype='application/xml')


@app.route('/api/google-login', methods=['POST'])
def google_login():
    conn = get_conn()
    client_id = (load_settings(conn).get('google_client_id') or '').strip()
    if not client_id:
        return err('Google sign-in is not enabled on this store', 400)
    key = f'g:{client_ip()}'
    if rate_limited(key, limit=15, window=600):
        return err('Too many attempts. Please try again in a few minutes.', 429)
    credential = str(get_data().get('credential') or '')
    if not credential or len(credential) > 4096:
        return err('Invalid Google sign-in')
    try:
        url = 'https://oauth2.googleapis.com/tokeninfo?' + urllib.parse.urlencode({'id_token': credential})
        with urllib.request.urlopen(url, timeout=8) as r:
            info = json.loads(r.read().decode('utf-8'))
    except Exception:
        record_failure(key)
        return err('Google could not verify this sign-in. Please try again.', 401)
    ok = (info.get('aud') == client_id
          and info.get('iss') in ('accounts.google.com', 'https://accounts.google.com')
          and str(info.get('email_verified')).lower() == 'true'
          and _int_in(info.get('exp'), 0, 10**12, 0) > time.time() and info.get('sub'))
    if not ok:
        record_failure(key)
        return err('This Google sign-in is not valid for this store', 401)

    sub, email = str(info['sub']), str(info.get('email') or '').lower()
    user = conn.execute('SELECT id, username FROM users WHERE google_sub = ? AND is_admin = 0', (sub,)).fetchone()
    if not user and email:
        user = conn.execute('SELECT id, username FROM users WHERE email = ? AND is_admin = 0', (email,)).fetchone()
        if user:
            conn.execute('UPDATE users SET google_sub = ? WHERE id = ?', (sub, user['id']))
            conn.commit()
    if not user:
        base = re.sub(r'[^\w.\-]', '', str(info.get('name') or email.split('@')[0]).replace(' ', '_'))[:28] or 'customer'
        if len(base) < 3:
            base += '_user'
        username, uid = base, None
        for attempt in range(6):
            if attempt:
                username = f'{base}{random.randint(100, 9999)}'
            if conn.execute('SELECT 1 FROM users WHERE lower(trim(username)) = lower(?)', (username,)).fetchone():
                continue
            try:
                cur = conn.execute("INSERT INTO users (username, password, is_admin, role, created_at, email, google_sub, full_name) "
                                   "VALUES (?, ?, 0, 'customer', ?, ?, ?, ?)",
                                   (username, generate_password_hash(secrets.token_urlsafe(24)), db.now_utc(), email, sub, clean(info.get('name'), 100)))
                uid = cur.lastrowid
                _ensure_referral_code(conn, uid, username)
                conn.commit()
                break
            except db.IntegrityError:
                conn.rollback()
        if not uid:
            return err('Could not create your account. Please try again.', 500)
        user = {'id': uid, 'username': username}
    session['uid'] = user['id']
    session.permanent = True
    return jsonify({'message': 'Login successful', 'username': user['username'].strip()})


# --------------------------------------------------------------------------
# admin: settings, backups, audit logs, error logs, full export/restore
# --------------------------------------------------------------------------
def upsert_setting(conn, key, val):
    conn.execute('INSERT INTO settings (key, value) VALUES (?, ?) '
                 'ON CONFLICT(key) DO UPDATE SET value = excluded.value', (key, val))


def snapshot_settings(conn, reason):
    cur = {k: v for k, v in load_settings(conn).items() if not k.startswith('_')}
    conn.execute('INSERT INTO settings_backups (created_at, reason, data) VALUES (?, ?, ?)',
                 (db.now_utc(), reason, json.dumps(cur, ensure_ascii=False)))
    conn.execute(f'DELETE FROM settings_backups WHERE id NOT IN '
                 f'(SELECT id FROM settings_backups ORDER BY id DESC LIMIT {BACKUP_KEEP})')


def validate_setting(key, raw):
    val = clean(raw, LONG_TEXT.get(key, 1000))
    if key in BOOL_SETTINGS:
        return ('1' if truthy(raw) else '0'), None
    if key in ('accent_color', 'bg_color', 'bg_color2'):
        return (val, None) if re.match(r'^#[0-9a-fA-F]{6}$', val) else (None, 'Colours must look like #b84c6b')
    if key in ('hero_button_link', 'popup_button_link'):
        return (val, None) if (not val or re.match(r'^(/|https?://)', val)) else (None, 'Button link must start with / or https://')
    if key in URL_SETTINGS:
        return (val, None) if (not val or re.match(r'^https?://', val)) else (None, 'Social links must start with https://')
    if key in IMAGE_FIELDS:
        return (val, None) if (not val or IMAGE_PATH_RE.match(val)) else (None, 'Invalid image')
    if key == 'upi_id':
        return (val, None) if (not val or re.match(r'^[\w.\-]{2,60}@[A-Za-z0-9.\-]{2,40}$', val)) else (None, 'UPI ID must look like name@bank')
    if key == 'whatsapp_number':
        return re.sub(r'\D', '', val), None
    if key == 'store_name':
        return (val, None) if val else (None, 'Store name cannot be empty')
    if key == 'bg_mode':
        return (val, None) if val in BG_MODES else (None, 'Invalid background type')
    if key == 'popup_frequency':
        return (val, None) if val in POPUP_FREQ else (None, 'Invalid popup frequency')
    if key in ('font_heading', 'font_body'):
        return (val, None) if val in FONT_CHOICES else (None, 'Choose a font from the list')
    if key == 'bg_blur':
        return str(_int_in(val, 0, 40, 0)), None
    if key == 'bg_overlay':
        return str(_int_in(val, 0, 95, 30)), None
    if key == 'card_radius':
        return str(_int_in(val, 0, 32, 18)), None
    if key == 'popup_delay':
        return str(_int_in(val, 0, 60, 4)), None
    if key in ('shipping_fee', 'free_shipping_min', 'invoice_default_gst', 'point_value_inr'):
        n = to_float(val)
        return (str(round(max(0.0, n), 2)), None) if n is not None else (None, f'Enter a valid number for {key}')
    if key in ('points_per_100', 'referral_bonus_points', 'birthday_discount_percent'):
        n = to_int(val)
        return (str(max(0, n)), None) if n is not None else (None, f'Enter a whole number for {key}')
    if key == 'popup_end_date':
        if not val:
            return '', None
        try:
            datetime.strptime(val, '%Y-%m-%d')
            return val, None
        except ValueError:
            return None, 'Offer end date must look like 2026-12-31'
    if key == 'site_url':
        val = val.rstrip('/')
        return (val, None) if (not val or re.match(r'^https?://[\w.\-]+(:\d+)?$', val)) else (None, 'Website address must look like https://yourshop.vercel.app')
    if key == 'google_client_id':
        return (val, None) if (not val or re.match(r'^[\w\-]+\.apps\.googleusercontent\.com$', val)) else (None, 'Google Client ID must end with .apps.googleusercontent.com')
    if key == 'google_analytics_id':
        return (val, None) if (not val or re.match(r'^(G|GT|UA|AW)-[A-Z0-9\-]{4,20}$', val)) else (None, 'Analytics ID must look like G-XXXXXXXXXX')
    if key == 'google_site_verification':
        m = re.search(r'content\s*=\s*["\']([\w\-]{10,100})["\']', val)
        val = m.group(1) if m else val
        return (val, None) if (not val or re.match(r'^[\w\-]{10,100}$', val)) else (None, 'Paste only the verification code (or the full meta tag)')
    return val, None


@app.route('/api/admin/settings', methods=['GET'])
@admin_required
def admin_get_settings():
    s = load_settings(get_conn())
    return jsonify({k: v for k, v in s.items() if not k.startswith('_')})


@app.route('/api/admin/settings', methods=['PUT'])
@admin_required
def admin_save_settings():
    conn = get_conn()
    data = request.get_json(silent=True) or {}
    current = load_settings(conn)
    updates = {}
    for key, raw in data.items():
        if key not in db.DEFAULT_SETTINGS or key in ('popup_version',):
            continue
        val, problem = validate_setting(key, raw)
        if problem:
            return err(problem)
        if val != current.get(key):
            updates[key] = val
    if not updates:
        return jsonify({'message': 'Nothing changed'})
    if any(k.startswith('popup_') for k in updates):
        updates['popup_version'] = str(_int_in(current.get('popup_version'), 0, 10**9, 1) + 1)
    snapshot_settings(conn, 'Edited: ' + ', '.join(sorted(k for k in updates if k != 'popup_version'))[:200])
    for key, val in updates.items():
        upsert_setting(conn, key, val)
    log_audit(conn, g.admin['username'], 'settings_update', 'settings', '', ', '.join(sorted(updates))[:200])
    conn.commit()
    for key in IMAGE_FIELDS:
        if key in updates:
            remove_image(conn, current.get(key))
    return jsonify({'message': 'Saved permanently', 'changed': sorted(updates)})


@app.route('/api/admin/settings/qr', methods=['POST'])
@admin_required
def admin_settings_qr():
    return _save_setting_image('upi_qr_image', 'Payment QR saved')


@app.route('/api/admin/settings/image', methods=['POST'])
@admin_required
def admin_settings_image():
    field = request.form.get('field') or 'hero_image'
    if field not in IMAGE_FIELDS:
        return err('Unknown image field')
    return _save_setting_image(field, 'Image saved')


def _save_setting_image(field, message):
    conn = get_conn()
    f = uploaded_file()
    if not f:
        return err('Choose an image first')
    try:
        path = save_image(f, 'site_images')
    except ValueError as e:
        return err(str(e))
    current = load_settings(conn)
    snapshot_settings(conn, f'Changed image: {field}')
    upsert_setting(conn, field, path)
    if field == 'popup_image':
        upsert_setting(conn, 'popup_version', str(_int_in(current.get('popup_version'), 0, 10**9, 1) + 1))
    log_audit(conn, g.admin['username'], 'settings_image', 'settings', field, path)
    conn.commit()
    remove_image(conn, current.get(field))
    return jsonify({'message': message, 'image': path})


@app.route('/api/admin/backups', methods=['GET'])
@admin_required
def admin_list_backups():
    rows = get_conn().execute('SELECT id, created_at, reason FROM settings_backups ORDER BY id DESC LIMIT 30').fetchall()
    return jsonify([dict(r) for r in rows])


@app.route('/api/admin/backups/<int:bid>/restore', methods=['POST'])
@admin_required
@role_required('super_admin', 'manager')
def admin_restore_backup(bid):
    conn = get_conn()
    row = conn.execute('SELECT data FROM settings_backups WHERE id = ?', (bid,)).fetchone()
    if not row:
        return err('Backup not found', 404)
    try:
        saved = json.loads(row['data'])
    except ValueError:
        return err('This backup is damaged', 500)
    current = load_settings(conn)
    snapshot_settings(conn, f'Before restoring backup #{bid}')
    for key, val in saved.items():
        if key in db.DEFAULT_SETTINGS and not key.startswith('_') and key != 'popup_version':
            upsert_setting(conn, key, str(val))
    upsert_setting(conn, 'popup_version', str(_int_in(current.get('popup_version'), 0, 10**9, 1) + 1))
    log_audit(conn, g.admin['username'], 'settings_restore', 'backup', bid, '')
    conn.commit()
    return jsonify({'message': 'Settings restored'})


@app.route('/api/admin/export/full.json', methods=['GET'])
@admin_required
def admin_export_full():
    conn = get_conn()

    def rows(sql):
        return [dict(r) for r in conn.execute(sql).fetchall()]
    dump = {
        'exported_at': db.now_utc(), 'database': 'postgresql' if db.USE_PG else 'sqlite',
        'settings': {k: v for k, v in load_settings(conn).items() if not k.startswith('_')},
        'categories': rows('SELECT * FROM categories ORDER BY id'),
        'products': rows('SELECT * FROM products ORDER BY id'),
        'coupons': rows('SELECT * FROM coupons ORDER BY id'),
        'shipping_partners': rows('SELECT * FROM shipping_partners ORDER BY id'),
        'orders': rows('SELECT * FROM orders ORDER BY id'),
        'order_items': rows('SELECT * FROM order_items ORDER BY id'),
        'invoices': rows('SELECT * FROM invoices ORDER BY id'),
        'returns': rows('SELECT * FROM returns ORDER BY id'),
        'reviews': rows('SELECT * FROM reviews ORDER BY id'),
        'users': rows('SELECT id, username, full_name, email, phone, birthday, is_admin, role, loyalty_points, referral_code, created_at FROM users ORDER BY id'),
    }
    resp = Response(json.dumps(dump, ensure_ascii=False, indent=1, default=str), mimetype='application/json')
    resp.headers['Content-Disposition'] = f'attachment; filename=store-backup-{datetime.now().strftime("%Y%m%d-%H%M")}.json'
    return resp


@app.route('/api/admin/import/full.json', methods=['POST'])
@admin_required
@role_required('super_admin')
def admin_import_full():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return err('Invalid JSON backup file')
    conn = get_conn()
    restored = []
    if isinstance(data.get('settings'), dict):
        snapshot_settings(conn, 'Before full JSON restore')
        for k, v in data['settings'].items():
            if k in db.DEFAULT_SETTINGS and not k.startswith('_'):
                upsert_setting(conn, k, str(v))
        restored.append('settings')
    if isinstance(data.get('categories'), list):
        for c in data['categories']:
            if isinstance(c, dict) and c.get('name'):
                conn.execute('INSERT OR IGNORE INTO categories (name, image) VALUES (?, ?)',
                             (clean(c['name'], 60), clean(c.get('image', ''), 300)))
        restored.append('categories')
    if isinstance(data.get('shipping_partners'), list):
        for sp in data['shipping_partners']:
            if isinstance(sp, dict) and sp.get('name'):
                conn.execute(
                    'INSERT OR IGNORE INTO shipping_partners (name, tracking_url_template, contact_phone, active, created_at) VALUES (?, ?, ?, ?, ?)',
                    (clean(sp['name'], 80), clean(sp.get('tracking_url_template', ''), 300),
                     clean(sp.get('contact_phone', ''), 30), 1 if sp.get('active', 1) else 0, db.now_utc()))
        restored.append('shipping_partners')
    log_audit(conn, g.admin['username'], 'backup_import', 'system', '', ', '.join(restored))
    conn.commit()
    return jsonify({'message': 'Restored: ' + (', '.join(restored) or 'nothing')})


@app.route('/api/admin/audit-logs', methods=['GET'])
@admin_required
def admin_audit_logs():
    rows = get_conn().execute('SELECT * FROM audit_logs ORDER BY id DESC LIMIT 150').fetchall()
    return jsonify([dict(r) for r in rows])


@app.route('/api/admin/error-logs', methods=['GET', 'DELETE'])
@admin_required
def admin_error_logs():
    conn = get_conn()
    if request.method == 'DELETE':
        if g.admin.get('role') != 'super_admin':
            return err('Only super_admin can clear error logs', 403)
        conn.execute('DELETE FROM error_logs')
        conn.commit()
        return jsonify({'message': 'Error logs cleared'})
    rows = conn.execute('SELECT * FROM error_logs ORDER BY id DESC LIMIT 100').fetchall()
    return jsonify([dict(r) for r in rows])


@app.route('/api/admin/health', methods=['GET'])
@admin_required
def admin_health():
    conn = get_conn()

    def n(sql):
        r = conn.execute(sql).fetchone()
        return int(r[0] or 0) if r else 0
    return jsonify({
        'database': 'PostgreSQL (Neon)' if db.USE_PG else 'SQLite file',
        'persistent': db.PERSISTENT,
        'products': n('SELECT COUNT(*) FROM products'), 'orders': n('SELECT COUNT(*) FROM orders'),
        'customers': n('SELECT COUNT(*) FROM users WHERE is_admin = 0'),
        'invoices': n('SELECT COUNT(*) FROM invoices'),
        'images_mb': round(n('SELECT COALESCE(SUM(LENGTH(data)), 0) FROM images') / 1048576, 1),
        'google_login': bool(load_settings(conn).get('google_client_id')),
        'site_url': base_url(load_settings(conn)),
    })


if __name__ == '__main__':
    app.run(host=os.environ.get('HOST', '127.0.0.1'),
            port=int(os.environ.get('PORT', 5000)),
            debug=os.environ.get('FLASK_DEBUG') == '1')
