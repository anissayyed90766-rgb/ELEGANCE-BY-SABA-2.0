"""One-time import of your OLD local store.db (and images) into the NEW database.

Usage (on your computer):
    pip install -r requirements.txt
    set DATABASE_URL=postgresql://...your Neon connection string...     (Windows)
    export DATABASE_URL=postgresql://...                               (Mac/Linux)
    python migrate_old_data.py path/to/old/store.db [path/to/folder_with_product_images]

* Copies products, categories, users (passwords stay valid), orders, coupons, settings.
* Uploads any images found in product_images/, category_images/, site_images/ next to the
  old store.db (or in the optional 2nd folder) into the database.
* Safe to run again: rows that already exist are skipped.
"""
import mimetypes
import os
import sqlite3
import sys

import database as db

TABLES = ['categories', 'users', 'products', 'orders', 'order_items', 'coupons', 'settings']


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    old_path = sys.argv[1]
    img_root = sys.argv[2] if len(sys.argv) > 2 else os.path.dirname(os.path.abspath(old_path))
    db.init_db(force=True)
    src = sqlite3.connect(old_path)
    src.row_factory = sqlite3.Row
    dst = db.connect()
    # a brand-new database only holds the auto-created temporary admin: drop it so your
    # real users (with their real passwords) come across untouched
    if not dst.execute('SELECT 1 FROM orders LIMIT 1').fetchone():
        dst.execute('DELETE FROM users')
        dst.commit()
    for table in TABLES:
        try:
            rows = src.execute(f'SELECT * FROM {table}').fetchall()
        except sqlite3.Error:
            continue
        n = 0
        for r in rows:
            d = dict(r)
            if table == 'settings' and (d['key'].startswith('_')):
                continue
            cols = list(d)
            pk = 'key' if table == 'settings' else 'id'
            exists = dst.execute(f'SELECT 1 FROM {table} WHERE {pk} = ?', (d[pk],)).fetchone()
            if exists:
                if table == 'settings':
                    dst.execute('UPDATE settings SET value = ? WHERE key = ?', (d['value'], d['key']))
                continue
            marks = ','.join('?' * len(cols))
            try:
                dst.execute(f'INSERT INTO {table} ({",".join(cols)}) VALUES ({marks})', [d[c] for c in cols])
                n += 1
            except Exception as e:           # a column that no longer exists etc.
                dst.rollback()
                print(f'  skipped a row in {table}: {e}')
        dst.commit()
        print(f'{table}: {n} new rows')
    # keep serial counters correct on Postgres
    if db.USE_PG:
        for t in ['categories', 'users', 'products', 'orders', 'order_items', 'coupons']:
            dst.execute(f"SELECT setval(pg_get_serial_sequence('{t}', 'id'), COALESCE((SELECT MAX(id) FROM {t}), 1))")
        dst.commit()
    count = 0
    for folder in ('product_images', 'category_images', 'site_images'):
        d = os.path.join(img_root, folder)
        if not os.path.isdir(d):
            continue
        for fn in os.listdir(d):
            data = open(os.path.join(d, fn), 'rb').read()
            if len(data) > 4 * 1024 * 1024:
                print(f'  too big for upload (>4MB), shrink it first: {folder}/{fn}')
                continue
            mime = mimetypes.guess_type(fn)[0] or 'image/jpeg'
            dst.execute('INSERT OR IGNORE INTO images (path, mime, data, created_at) VALUES (?, ?, ?, ?)',
                        (f'/{folder}/{fn}', mime, data, db.now_utc()))
            count += 1
    dst.commit()
    print(f'images uploaded: {count}')
    print('Done. Your old data is now in the new database.')


if __name__ == '__main__':
    main()
