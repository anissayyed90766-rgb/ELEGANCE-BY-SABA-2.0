"""Database layer for Elegance By Saba.

* On Vercel (or anywhere DATABASE_URL is set) it uses PostgreSQL - e.g. a free
  Neon database. Data is permanent, it does NOT reset when the server restarts.
* Without DATABASE_URL it falls back to a local SQLite file (store.db) so you
  can still run `python app.py` on your own computer.

The rest of the app talks to a tiny wrapper (`Conn`) that accepts the same
SQL (`?` placeholders) for both databases.

init_db() is safe to run any number of times: it only creates what is missing,
migrates older databases in place, and never deletes your data.
"""
import json
import os
import re
import sqlite3
import time
from datetime import datetime, timezone

from werkzeug.security import generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ON_VERCEL = bool(os.environ.get('VERCEL'))
DB_PATH = os.environ.get('SQLITE_PATH', '/tmp/store.db' if ON_VERCEL else os.path.join(BASE_DIR, 'store.db'))

DATABASE_URL = (os.environ.get('DATABASE_URL') or os.environ.get('POSTGRES_URL')
                or os.environ.get('POSTGRES_URL_NON_POOLING') or '')
if DATABASE_URL.startswith('postgres://'):
    DATABASE_URL = 'postgresql://' + DATABASE_URL[len('postgres://'):]
USE_PG = DATABASE_URL.startswith('postgresql://')
PERSISTENT = USE_PG or not ON_VERCEL
if not PERSISTENT:
    print('[mushoo] WARNING: DATABASE_URL is not set on Vercel - data is TEMPORARY and will be lost. '
          'Add your Neon connection string in Vercel -> Settings -> Environment Variables.')

if USE_PG:
    import psycopg
    IntegrityError = (sqlite3.IntegrityError, psycopg.errors.IntegrityError)
else:
    IntegrityError = (sqlite3.IntegrityError,)

FOR_UPDATE = ' FOR UPDATE' if USE_PG else ''
SCALAR_MAX = 'GREATEST' if USE_PG else 'MAX'

ADMIN_USERNAME = os.environ.get('ADMIN_USERNAME', 'admin')
ADMIN_PASSWORD = os.environ.get('ADMIN_PASSWORD', '')

DEFAULT_SETTINGS = {
    'store_name': 'Elegance By Saba',
    'store_logo': '',
    'store_gstin': '',
    'accent_color': '#b84c6b',
    'announcement_enabled': '1',
    'announcement_text': '✿ Spring Blush & Lavender Collection is here — Free shipping over ₹1,999 ♡',
    'hero_badge': '✿ NEW ROMANTIC SEASON ✿',
    'hero_title': 'Elegance Woven in Blush & Grace',
    'hero_text': 'Discover dreamy dresses, heirloom gowns, and soft everyday silhouettes crafted for women '
                 'and little ones. Not sure what suits your occasion? Let our smart stylist guide you ♡',
    'hero_button_text': 'Explore the Collection',
    'hero_button_link': '/products.html',
    'hero_image': '',
    'featured_title': 'Curated Arrivals ♡',
    'featured_subtitle': 'Handpicked blush, lavender & cream pieces loved by our community',
    'bestseller_title': 'Bestselling Darlings ❀',
    'bestseller_subtitle': 'Timeless silhouettes ordered again and again',
    'contact_email': 'hello@elegancebysaba.com',
    'contact_phone': '',
    'contact_address': '',
    'instagram_url': '',
    'facebook_url': '',
    'footer_text': '© Elegance By Saba. Crafted with love & grace ♡',
    'orders_enabled': '1',
    # ---- payments (admin controlled) ----
    'cod_enabled': '1',
    'upi_enabled': '0',
    'upi_id': '',
    'upi_name': '',
    'upi_qr_image': '',
    'upi_note': 'Pay the exact amount, then enter the UPI reference (UTR) number below.',
    'whatsapp_number': '',
    # ---- shipping & tax & invoice defaults ----
    'shipping_fee': '99',
    'free_shipping_min': '1999',
    'invoice_prefix': 'INV',
    'invoice_default_gst': '5',
    'invoice_default_notes': 'Thank you for shopping with Elegance By Saba! Every parcel is wrapped with love ♡',
    'invoice_default_terms': 'Returns & size exchanges accepted within 7 days of delivery with tags intact.',
    # ---- loyalty, referrals & birthday ----
    'loyalty_enabled': '1',
    'points_per_100': '5',
    'point_value_inr': '1',
    'referral_bonus_points': '100',
    'birthday_discount_percent': '15',
    'enable_3d_effects': '1',
    # ---- look & feel (admin controlled) ----
    'bg_mode': 'gradient',
    'bg_color': '#fffaf7',
    'bg_color2': '#fbe8ef',
    'bg_image': '',
    'bg_blur': '0',
    'bg_overlay': '30',
    'glass_ui': '1',
    'card_radius': '18',
    'font_heading': 'Cormorant Garamond',
    'font_body': 'Inter',
    'custom_css': '',
    # ---- offer popup (admin controlled) ----
    'popup_enabled': '0',
    'popup_title': 'A Sweet Gift for You ♡',
    'popup_text': '',
    'popup_image': '',
    'popup_code': '',
    'popup_button_text': 'Shop Now',
    'popup_button_link': '/products.html',
    'popup_delay': '4',
    'popup_frequency': 'session',
    'popup_end_date': '',
    'popup_version': '1',
    # ---- Google / SEO ----
    'site_url': '',
    'google_client_id': '',
    'google_site_verification': '',
    'google_analytics_id': '',
    'seo_title': '',
    'seo_description': '',
    'seo_keywords': '',
    'og_image': '',
}

ORDER_STATUSES = ['Pending', 'Confirmed', 'Processing', 'Packed', 'Shipped', 'Out for Delivery', 'Delivered', 'Cancelled', 'Returned']
PAYMENT_STATUSES = ['COD', 'Awaiting payment', 'Verification pending', 'Paid', 'Partially Paid', 'Refunded', 'Rejected']
RETURN_STATUSES = ['Requested', 'Approved', 'Picked Up', 'Exchanged', 'Refunded', 'Rejected']
ADMIN_ROLES = ['super_admin', 'manager', 'staff']

SCHEMA_VERSION = '6'

_ID_TABLES = {
    'products', 'users', 'categories', 'orders', 'order_items', 'coupons', 'reviews',
    'throttle', 'settings_backups', 'wishlists', 'addresses', 'user_carts',
    'loyalty_ledger', 'shipping_partners', 'returns', 'invoices', 'notifications',
    'audit_logs', 'error_logs',
}


def now_utc():
    return datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')


class Row(dict):
    """dict that also supports row[0] like sqlite3.Row."""
    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


def _row_factory(cursor):
    cols = [c.name for c in (cursor.description or [])]

    def make(values):
        return Row(zip(cols, values))
    return make


_INSERT_TABLE = re.compile(r'^\s*INSERT\s+(?:OR\s+IGNORE\s+)?INTO\s+(\w+)', re.I)


class _PgCursor:
    def __init__(self, cur, lastrowid=None):
        self._cur, self.lastrowid = cur, lastrowid

    @property
    def rowcount(self):
        return self._cur.rowcount

    def fetchone(self):
        return self._cur.fetchone()

    def fetchall(self):
        return self._cur.fetchall()

    def __iter__(self):
        return iter(self._cur.fetchall())


def translate_sql(sql, params):
    """sqlite-style SQL -> psycopg style. Returns (sql, wants_returning_id)."""
    sql = sql.replace('%', '%%')
    sql = re.sub(r'\bLIKE\b', 'ILIKE', sql)
    if isinstance(params, dict):
        sql = re.sub(r'(?<!:):(\w+)', r'%(\1)s', sql)
    else:
        sql = sql.replace('?', '%s')
    m = _INSERT_TABLE.match(sql)
    returning = False
    if m:
        if re.match(r'^\s*INSERT\s+OR\s+IGNORE', sql, re.I):
            sql = re.sub(r'INSERT\s+OR\s+IGNORE', 'INSERT', sql, count=1, flags=re.I) + ' ON CONFLICT DO NOTHING'
        elif m.group(1).lower() in _ID_TABLES and 'returning' not in sql.lower() and 'on conflict' not in sql.lower():
            sql += ' RETURNING id'
            returning = True
    return sql, returning


class Conn:
    """Same surface as the bits of sqlite3.Connection that app.py uses."""

    def __init__(self, raw, pg):
        self._raw, self._pg = raw, pg

    def execute(self, sql, params=()):
        if not self._pg:
            return self._raw.execute(sql, params)
        if sql.strip().upper().startswith('BEGIN'):
            return _PgCursor(self._raw.cursor())
        sql, returning = translate_sql(sql, params)
        cur = self._raw.cursor()
        cur.execute(sql, params if params != () else None)
        lastrowid = None
        if returning:
            row = cur.fetchone()
            lastrowid = row['id'] if row else None
        return _PgCursor(cur, lastrowid)

    def commit(self):
        self._raw.commit()

    def rollback(self):
        self._raw.rollback()

    def close(self):
        try:
            self._raw.close()
        except Exception:
            pass


def connect():
    if USE_PG:
        last = None
        for attempt in range(3):
            try:
                raw = psycopg.connect(DATABASE_URL, row_factory=_row_factory,
                                      connect_timeout=15, prepare_threshold=None)
                return Conn(raw, True)
            except Exception as exc:
                last = exc
                time.sleep(0.8 * (attempt + 1))
        raise last
    raw = sqlite3.connect(DB_PATH, timeout=15)
    raw.row_factory = sqlite3.Row
    return Conn(raw, False)


def _has_column(conn, table, column):
    if USE_PG:
        return bool(conn.execute(
            'SELECT 1 FROM information_schema.columns WHERE table_name = ? AND column_name = ?',
            (table, column)).fetchone())
    return column in [r['name'] for r in conn.execute(f'PRAGMA table_info({table})')]


def _add_column(conn, table, column, ddl):
    if not _has_column(conn, table, column):
        conn.execute(f'ALTER TABLE {table} ADD COLUMN {column} {ddl}')


def _ddl(sql):
    if USE_PG:
        sql = sql.replace('INTEGER PRIMARY KEY AUTOINCREMENT', 'SERIAL PRIMARY KEY')
        sql = sql.replace(' REAL', ' DOUBLE PRECISION').replace('BLOB', 'BYTEA')
    return sql


SCHEMA = [
    '''CREATE TABLE IF NOT EXISTS products (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL, price REAL NOT NULL, image TEXT, category TEXT, description TEXT)''',
    '''CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL, password TEXT NOT NULL, is_admin INTEGER DEFAULT 0)''',
    '''CREATE TABLE IF NOT EXISTS categories (
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL, image TEXT)''',
    '''CREATE TABLE IF NOT EXISTS orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        total_price REAL NOT NULL, username TEXT, name TEXT, email TEXT, phone TEXT, address TEXT,
        payment_method TEXT DEFAULT 'COD', tracking_number TEXT, status TEXT DEFAULT 'Pending',
        timestamp TEXT)''',
    '''CREATE TABLE IF NOT EXISTS order_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER NOT NULL, product_id INTEGER NOT NULL, quantity INTEGER NOT NULL)''',
    '''CREATE TABLE IF NOT EXISTS coupons (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        code TEXT UNIQUE NOT NULL, type TEXT NOT NULL DEFAULT 'percent', value REAL NOT NULL,
        min_order REAL NOT NULL DEFAULT 0, max_uses INTEGER, uses INTEGER NOT NULL DEFAULT 0,
        active INTEGER NOT NULL DEFAULT 1, created_at TEXT)''',
    '''CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)''',
    '''CREATE TABLE IF NOT EXISTS images (
        path TEXT PRIMARY KEY, mime TEXT NOT NULL, data BLOB NOT NULL, created_at TEXT)''',
    '''CREATE TABLE IF NOT EXISTS reviews (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        product_id INTEGER NOT NULL, username TEXT NOT NULL, rating INTEGER NOT NULL,
        comment TEXT, created_at TEXT, UNIQUE (product_id, username))''',
    '''CREATE TABLE IF NOT EXISTS settings_backups (
        id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT, reason TEXT, data TEXT NOT NULL)''',
    '''CREATE TABLE IF NOT EXISTS throttle (
        id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT NOT NULL, ts REAL NOT NULL)''',
    '''CREATE TABLE IF NOT EXISTS wishlists (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL, product_id INTEGER NOT NULL, created_at TEXT,
        UNIQUE (username, product_id))''',
    '''CREATE TABLE IF NOT EXISTS addresses (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL, label TEXT, full_name TEXT NOT NULL, phone TEXT NOT NULL,
        line1 TEXT NOT NULL, line2 TEXT, city TEXT NOT NULL, state TEXT, pincode TEXT NOT NULL,
        is_default INTEGER NOT NULL DEFAULT 0, created_at TEXT)''',
    '''CREATE TABLE IF NOT EXISTS user_carts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL, email TEXT, cart_json TEXT NOT NULL,
        updated_at TEXT, reminder_sent_at TEXT)''',
    '''CREATE TABLE IF NOT EXISTS loyalty_ledger (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL, points INTEGER NOT NULL, reason TEXT, order_id INTEGER, created_at TEXT)''',
    '''CREATE TABLE IF NOT EXISTS shipping_partners (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT UNIQUE NOT NULL, tracking_url_template TEXT, contact_phone TEXT,
        active INTEGER NOT NULL DEFAULT 1, created_at TEXT)''',
    '''CREATE TABLE IF NOT EXISTS returns (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER NOT NULL, username TEXT NOT NULL, request_type TEXT NOT NULL DEFAULT 'Return',
        reason TEXT NOT NULL, items_summary TEXT, status TEXT NOT NULL DEFAULT 'Requested',
        refund_amount REAL NOT NULL DEFAULT 0, refund_status TEXT NOT NULL DEFAULT 'Pending',
        refund_ref TEXT, admin_notes TEXT, created_at TEXT, updated_at TEXT)''',
    '''CREATE TABLE IF NOT EXISTS invoices (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        invoice_number TEXT UNIQUE NOT NULL, order_id INTEGER,
        store_name TEXT, store_logo TEXT, store_address TEXT, store_phone TEXT, store_email TEXT, store_gstin TEXT,
        customer_name TEXT, customer_email TEXT, customer_phone TEXT, customer_address TEXT,
        invoice_date TEXT, due_date TEXT, items_json TEXT NOT NULL,
        discount REAL NOT NULL DEFAULT 0, shipping REAL NOT NULL DEFAULT 0,
        gst_rate REAL NOT NULL DEFAULT 0, tax_inclusive INTEGER NOT NULL DEFAULT 0,
        tax_amount REAL NOT NULL DEFAULT 0, subtotal REAL NOT NULL DEFAULT 0, grand_total REAL NOT NULL DEFAULT 0,
        payment_status TEXT DEFAULT 'Paid', payment_method TEXT DEFAULT 'UPI',
        notes TEXT, terms TEXT, created_by TEXT, created_at TEXT, updated_at TEXT)''',
    '''CREATE TABLE IF NOT EXISTS notifications (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL, title TEXT NOT NULL, message TEXT NOT NULL,
        type TEXT DEFAULT 'info', link TEXT, is_read INTEGER NOT NULL DEFAULT 0, created_at TEXT)''',
    '''CREATE TABLE IF NOT EXISTS audit_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        actor TEXT, action TEXT NOT NULL, target_type TEXT, target_id TEXT,
        details TEXT, ip TEXT, created_at TEXT)''',
    '''CREATE TABLE IF NOT EXISTS error_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        path TEXT, method TEXT, error TEXT, traceback_text TEXT, created_at TEXT)''',
]


def _seed_defaults(conn):
    if conn.execute('SELECT COUNT(*) FROM shipping_partners').fetchone()[0] == 0:
        partners = [
            ('Delhivery', 'https://www.delhivery.com/track/package/{tracking}', '', 1, now_utc()),
            ('BlueDart', 'https://www.bluedart.com/tracking?trackno={tracking}', '', 1, now_utc()),
            ('DTDC', 'https://www.dtdc.in/tracking/shipment-tracking.asp?strCnno={tracking}', '', 1, now_utc()),
            ('India Post', 'https://www.indiapost.gov.in/_layouts/15/dop.portal.tracking/trackconsignment.aspx?consignmentno={tracking}', '', 1, now_utc()),
        ]
        for p in partners:
            conn.execute(
                'INSERT OR IGNORE INTO shipping_partners (name, tracking_url_template, contact_phone, active, created_at) VALUES (?, ?, ?, ?, ?)',
                p)

    # Seed curated starter catalog only on a brand-new empty store
    if conn.execute('SELECT COUNT(*) FROM categories').fetchone()[0] == 0 and conn.execute('SELECT COUNT(*) FROM products').fetchone()[0] == 0:
        cats = [
            ('Blush Dresses', '/demo/cat-dresses.svg'),
            ('Evening Gowns', '/demo/cat-gowns.svg'),
            ('Little Princess', '/demo/cat-kids.svg'),
        ]
        for name, img in cats:
            conn.execute('INSERT OR IGNORE INTO categories (name, image) VALUES (?, ?)', (name, img))
        demo_products = [
            {
                'name': 'Rosewater Silk Midi Dress',
                'price': 2499,
                'mrp': 3299,
                'stock': 24,
                'category': 'Blush Dresses',
                'image': '/demo/prod-rose-midi.svg',
                'images_json': json.dumps(['/demo/prod-rose-midi.svg', '/demo/prod-pearl-detail.svg', '/demo/prod-rose-back.svg']),
                'sizes_json': json.dumps(['XS', 'S', 'M', 'L', 'XL']),
                'size_stock_json': json.dumps({'XS': 4, 'S': 6, 'M': 7, 'L': 4, 'XL': 3}),
                'colors_json': json.dumps([{'name': 'Blush Pink', 'hex': '#f3b6c6'}, {'name': 'Vanilla Cream', 'hex': '#f6ead9'}]),
                'description': 'Flowing rosewater satin-silk midi with delicate puff sleeves, sweetheart neckline, and pearl button cuffs. Breathable cotton lining for effortless comfort.',
                'featured': 1,
                'bestseller': 1,
                'sku': 'MM-DRS-101',
            },
            {
                'name': 'Lavender Organza Tiered Gown',
                'price': 3899,
                'mrp': 4999,
                'stock': 16,
                'category': 'Evening Gowns',
                'image': '/demo/prod-lavender-gown.svg',
                'images_json': json.dumps(['/demo/prod-lavender-gown.svg', '/demo/prod-pearl-detail.svg']),
                'sizes_json': json.dumps(['S', 'M', 'L', 'XL']),
                'size_stock_json': json.dumps({'S': 4, 'M': 6, 'L': 4, 'XL': 2}),
                'colors_json': json.dumps([{'name': 'Soft Lavender', 'hex': '#c8b6e2'}, {'name': 'Dusty Rose', 'hex': '#d98fa2'}]),
                'description': 'Dreamy pastel lavender organza gown with hand-pleated bodice, satin ribbon waist tie, and cascading tulle tiers.',
                'featured': 1,
                'bestseller': 1,
                'sku': 'MM-GWN-204',
            },
            {
                'name': 'Peach Blossom Wrap Dress',
                'price': 1899,
                'mrp': 2399,
                'stock': 20,
                'category': 'Blush Dresses',
                'image': '/demo/prod-peach-wrap.svg',
                'images_json': json.dumps(['/demo/prod-peach-wrap.svg', '/demo/prod-rose-back.svg']),
                'sizes_json': json.dumps(['XS', 'S', 'M', 'L']),
                'size_stock_json': json.dumps({'XS': 5, 'S': 6, 'M': 5, 'L': 4}),
                'colors_json': json.dumps([{'name': 'Warm Peach', 'hex': '#f4b59b'}, {'name': 'Sage Mist', 'hex': '#9ec2ad'}]),
                'description': 'Sunlit peach chiffon wrap silhouette adorned with dainty botanical embroidery and flutter cuffs.',
                'featured': 1,
                'bestseller': 0,
                'sku': 'MM-DRS-108',
            },
            {
                'name': 'Vanilla Pearl Bow Kids Frock',
                'price': 1299,
                'mrp': 1699,
                'stock': 18,
                'category': 'Little Princess',
                'image': '/demo/prod-kids-bow.svg',
                'images_json': json.dumps(['/demo/prod-kids-bow.svg', '/demo/prod-pearl-detail.svg']),
                'sizes_json': json.dumps(['2-3Y', '4-5Y', '6-7Y', '8-9Y']),
                'size_stock_json': json.dumps({'2-3Y': 4, '4-5Y': 6, '6-7Y': 5, '8-9Y': 3}),
                'colors_json': json.dumps([{'name': 'Vanilla Cream', 'hex': '#f7ecd8'}, {'name': 'Petal Pink', 'hex': '#f6c3d0'}]),
                'description': 'Soft breathable cotton-tulle party frock for little ones with an oversized back bow and hypoallergenic lining.',
                'featured': 1,
                'bestseller': 1,
                'sku': 'MM-KID-302',
            },
            {
                'name': 'Sage Garden Linen Sundress',
                'price': 1699,
                'mrp': 2199,
                'stock': 14,
                'category': 'Blush Dresses',
                'image': '/demo/prod-sage-linen.svg',
                'images_json': json.dumps(['/demo/prod-sage-linen.svg', '/demo/prod-rose-back.svg']),
                'sizes_json': json.dumps(['XS', 'S', 'M', 'L', 'XL']),
                'size_stock_json': json.dumps({'XS': 2, 'S': 4, 'M': 4, 'L': 3, 'XL': 1}),
                'colors_json': json.dumps([{'name': 'Sage Green', 'hex': '#8db49b'}, {'name': 'Oat Cream', 'hex': '#ede3d4'}]),
                'description': 'Airy linen-blend A-line sundress in calming sage with smocked bodice and deep side pockets.',
                'featured': 0,
                'bestseller': 1,
                'sku': 'MM-DRS-115',
            },
            {
                'name': 'Champagne Rose Bridal Reception Gown',
                'price': 5499,
                'mrp': 6999,
                'stock': 8,
                'category': 'Evening Gowns',
                'image': '/demo/prod-champagne-gown.svg',
                'images_json': json.dumps(['/demo/prod-champagne-gown.svg', '/demo/prod-pearl-detail.svg']),
                'sizes_json': json.dumps(['S', 'M', 'L']),
                'size_stock_json': json.dumps({'S': 3, 'M': 3, 'L': 2}),
                'colors_json': json.dumps([{'name': 'Champagne Blush', 'hex': '#e8c4c0'}]),
                'description': 'Heirloom embroidered champagne-blush gown featuring micro-sequin floral vines and a graceful sweeping hem.',
                'featured': 1,
                'bestseller': 0,
                'sku': 'MM-GWN-219',
            },
        ]
        for p in demo_products:
            conn.execute(
                '''INSERT INTO products (name, price, mrp, stock, category, image, images_json, sizes_json,
                                         size_stock_json, colors_json, description, featured, bestseller, active, sku)
                   VALUES (:name, :price, :mrp, :stock, :category, :image, :images_json, :sizes_json,
                           :size_stock_json, :colors_json, :description, :featured, :bestseller, 1, :sku)''',
                p)
        conn.execute(
            '''INSERT OR IGNORE INTO coupons (code, type, value, min_order, max_uses, active, created_at, description)
               VALUES (?, 'percent', 10, 999, NULL, 1, ?, 'Welcome 10% off on orders above ₹999')''',
            ('BLUSH10', now_utc()))


def init_db(force=False):
    conn = connect()
    try:
        if not force:
            try:
                row = conn.execute("SELECT value FROM settings WHERE key = '_schema_version'").fetchone()
                if row and row['value'] == SCHEMA_VERSION:
                    return
            except Exception:
                conn.rollback()

        for stmt in SCHEMA:
            conn.execute(_ddl(stmt))

        dbl = 'DOUBLE PRECISION' if USE_PG else 'REAL'
        # ---- migrations for existing tables ----
        _add_column(conn, 'products', 'stock', 'INTEGER NOT NULL DEFAULT 50')
        _add_column(conn, 'products', 'mrp', dbl)
        _add_column(conn, 'products', 'featured', 'INTEGER NOT NULL DEFAULT 0')
        _add_column(conn, 'products', 'active', 'INTEGER NOT NULL DEFAULT 1')
        _add_column(conn, 'products', 'images_json', 'TEXT')
        _add_column(conn, 'products', 'sizes_json', 'TEXT')
        _add_column(conn, 'products', 'colors_json', 'TEXT')
        _add_column(conn, 'products', 'size_stock_json', 'TEXT')
        _add_column(conn, 'products', 'low_stock_threshold', 'INTEGER NOT NULL DEFAULT 5')
        _add_column(conn, 'products', 'sku', 'TEXT')
        _add_column(conn, 'products', 'bestseller', 'INTEGER NOT NULL DEFAULT 0')

        _add_column(conn, 'users', 'created_at', 'TEXT')
        _add_column(conn, 'users', 'email', 'TEXT')
        _add_column(conn, 'users', 'google_sub', 'TEXT')
        _add_column(conn, 'users', 'full_name', 'TEXT')
        _add_column(conn, 'users', 'phone', 'TEXT')
        _add_column(conn, 'users', 'birthday', 'TEXT')
        _add_column(conn, 'users', 'role', "TEXT DEFAULT 'customer'")
        _add_column(conn, 'users', 'loyalty_points', 'INTEGER NOT NULL DEFAULT 0')
        _add_column(conn, 'users', 'referral_code', 'TEXT')
        _add_column(conn, 'users', 'referred_by', 'TEXT')

        _add_column(conn, 'orders', 'payment_method', "TEXT DEFAULT 'COD'")
        _add_column(conn, 'orders', 'tracking_number', 'TEXT')
        _add_column(conn, 'orders', 'subtotal', dbl)
        _add_column(conn, 'orders', 'discount', f'{dbl} NOT NULL DEFAULT 0')
        _add_column(conn, 'orders', 'coupon_code', 'TEXT')
        _add_column(conn, 'orders', 'payment_status', "TEXT DEFAULT 'COD'")
        _add_column(conn, 'orders', 'payment_ref', 'TEXT')
        _add_column(conn, 'orders', 'payment_proof', 'TEXT')
        _add_column(conn, 'orders', 'paid_at', 'TEXT')
        _add_column(conn, 'orders', 'shipping_cost', f'{dbl} NOT NULL DEFAULT 0')
        _add_column(conn, 'orders', 'tax_amount', f'{dbl} NOT NULL DEFAULT 0')
        _add_column(conn, 'orders', 'points_used', 'INTEGER NOT NULL DEFAULT 0')
        _add_column(conn, 'orders', 'points_discount', f'{dbl} NOT NULL DEFAULT 0')
        _add_column(conn, 'orders', 'points_earned', 'INTEGER NOT NULL DEFAULT 0')
        _add_column(conn, 'orders', 'shipping_partner', 'TEXT')
        _add_column(conn, 'orders', 'tracking_url', 'TEXT')
        _add_column(conn, 'orders', 'admin_notes', 'TEXT')
        _add_column(conn, 'orders', 'estimated_delivery', 'TEXT')

        _add_column(conn, 'order_items', 'name', 'TEXT')
        _add_column(conn, 'order_items', 'price', dbl)
        _add_column(conn, 'order_items', 'image', 'TEXT')
        _add_column(conn, 'order_items', 'size', 'TEXT')
        _add_column(conn, 'order_items', 'color', 'TEXT')

        _add_column(conn, 'coupons', 'expires_at', 'TEXT')
        _add_column(conn, 'coupons', 'description', 'TEXT')
        _add_column(conn, 'coupons', 'first_order_only', 'INTEGER NOT NULL DEFAULT 0')

        conn.execute('''
            UPDATE order_items SET
                name  = (SELECT name  FROM products WHERE products.id = order_items.product_id),
                price = (SELECT price FROM products WHERE products.id = order_items.product_id),
                image = (SELECT image FROM products WHERE products.id = order_items.product_id)
            WHERE name IS NULL
        ''')
        conn.execute("UPDATE orders SET status = 'Processing' WHERE status = 'Accepted'")
        conn.execute("UPDATE orders SET status = 'Cancelled' WHERE status = 'Rejected'")
        conn.execute('UPDATE orders SET subtotal = total_price WHERE subtotal IS NULL')
        conn.execute("UPDATE orders SET payment_status = 'COD' WHERE payment_status IS NULL")
        conn.execute("UPDATE users SET role = 'super_admin' WHERE is_admin = 1 AND (role IS NULL OR role = 'customer')")

        for key, value in DEFAULT_SETTINGS.items():
            conn.execute('INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)', (key, value))

        # ---- first-run admin account ----
        done = conn.execute("SELECT 1 FROM settings WHERE key = '_admin_bootstrapped'").fetchone()
        if not done:
            has_admin = conn.execute('SELECT 1 FROM users WHERE is_admin = 1').fetchone()
            if not has_admin:
                import secrets
                password = ADMIN_PASSWORD or secrets.token_urlsafe(12)
                hashed = generate_password_hash(password)
                row = conn.execute('SELECT id FROM users WHERE username = ?', (ADMIN_USERNAME,)).fetchone()
                if row:
                    conn.execute("UPDATE users SET password = ?, is_admin = 1, role = 'super_admin' WHERE id = ?",
                                 (hashed, row['id']))
                else:
                    conn.execute(
                        "INSERT INTO users (username, password, is_admin, role, created_at) VALUES (?, ?, 1, 'super_admin', ?)",
                        (ADMIN_USERNAME, hashed, now_utc()))
                if not ADMIN_PASSWORD:
                    print(f'[mushoo] ADMIN_PASSWORD not set. Temporary admin login: '
                          f'{ADMIN_USERNAME} / {password}')
            conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('_admin_bootstrapped', '1')")

        _seed_defaults(conn)

        conn.execute('INSERT INTO settings (key, value) VALUES (?, ?) '
                     'ON CONFLICT(key) DO UPDATE SET value = excluded.value', ('_schema_version', SCHEMA_VERSION))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == '__main__':
    init_db(force=True)
    print('Database ready:', 'PostgreSQL' if USE_PG else DB_PATH)
