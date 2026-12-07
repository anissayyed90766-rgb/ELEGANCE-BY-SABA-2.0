/* Elegance By Saba Admin Studio - single page app. All dynamic text is escaped with esc(). */
(() => {
'use strict';

const $ = (sel, el = document) => el.querySelector(sel);
const view = $('#view');
let renderToken = 0;
const state = { products: [], categories: [], partners: [], settings: {} };

/* ---------- utilities ---------- */
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const money = n => '₹' + Number(n || 0).toLocaleString('en-IN', { maximumFractionDigits: 2 });
const PLACEHOLDER = 'data:image/svg+xml;utf8,' + encodeURIComponent(
  '<svg xmlns="http://www.w3.org/2000/svg" width="120" height="120"><rect width="120" height="120" fill="#fdf0f3"/>' +
  '<path d="M30 80l20-24 14 16 10-10 16 18z" fill="#e9c4d0"/><circle cx="44" cy="42" r="8" fill="#e9c4d0"/></svg>');
const thumb = src => `<img class="thumb" src="${esc(src || PLACEHOLDER)}" alt="" loading="lazy">`;
document.addEventListener('error', e => {
  const t = e.target;
  if (t && t.tagName === 'IMG' && !t.dataset.fb) { t.dataset.fb = '1'; t.src = PLACEHOLDER; }
}, true);

function fmtDate(ts) {
  if (!ts) return '—';
  const d = new Date(String(ts).replace(' ', 'T') + 'Z');
  return isNaN(d) ? esc(ts) : d.toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' });
}
const debounce = (fn, ms = 300) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };

function toast(msg, type = '') {
  const el = document.createElement('div');
  el.className = 'toast ' + type;
  el.textContent = msg;
  $('#toasts').appendChild(el);
  setTimeout(() => el.remove(), 3500);
}

async function api(path, { method = 'GET', body, form } = {}) {
  const opts = { method, headers: {}, credentials: 'same-origin' };
  if (form) opts.body = form;
  else if (body !== undefined) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
  const res = await fetch(path, opts);
  let data = null;
  try { data = await res.json(); } catch (_) {}
  if (res.status === 401 && !path.endsWith('/admin/login')) {
    showLogin();
    throw new Error('Your session expired. Please log in again.');
  }
  if (!res.ok) {
    const e = new Error((data && data.error) || 'Request failed');
    e.status = res.status; e.data = data;
    throw e;
  }
  return data;
}

/* ---------- modal ---------- */
function closeModal() { $('#modalRoot').innerHTML = ''; }
function openModal(title, bodyHtml, { onSubmit, submitLabel = 'Save', wide = false, noFooter = false } = {}) {
  closeModal();
  const root = $('#modalRoot');
  root.innerHTML = `<div class="modal-bg"><form class="modal ${wide ? 'wide' : ''}">
      <div class="modal-head"><h3>${esc(title)}</h3><button type="button" data-close aria-label="Close">&times;</button></div>
      <div class="modal-body">${bodyHtml}</div>
      ${noFooter ? '' : `<div class="modal-foot"><button type="button" class="btn" data-close>Cancel</button>
        <button type="submit" class="btn btn-primary">${esc(submitLabel)}</button></div>`}
    </form></div>`;
  const form = $('form', root);
  $('.modal-bg', root).addEventListener('mousedown', e => { if (e.target.classList.contains('modal-bg')) closeModal(); });
  form.addEventListener('click', e => { if (e.target.closest('[data-close]')) closeModal(); });
  form.addEventListener('submit', async e => {
    e.preventDefault();
    if (!onSubmit) return;
    const btn = $('[type=submit]', form);
    btn.disabled = true;
    try { if ((await onSubmit(form)) !== false) closeModal(); }
    catch (err) { toast(err.message, 'error'); }
    finally { btn.disabled = false; }
  });
  const first = $('input:not([type=file]):not([type=checkbox]), select, textarea', form);
  if (first) first.focus();
  return form;
}
document.addEventListener('keydown', e => { if (e.key === 'Escape') closeModal(); });

/* ---------- auth + shell ---------- */
function showLogin() { $('#app').classList.add('hidden'); $('#loginScreen').classList.remove('hidden'); }
function showApp(username, role = '') {
  $('#loginScreen').classList.add('hidden');
  $('#app').classList.remove('hidden');
  $('#whoami').textContent = username + (role ? ` (${role})` : '');
}
async function loadBrand() {
  try {
    const s = await (await fetch('/api/settings')).json();
    state.settings = s;
    $('#brandName').textContent = s.store_name || 'Elegance By Saba';
    document.title = (s.store_name || 'Elegance By Saba') + ' – Admin Studio';
  } catch (_) {}
}

$('#loginForm').addEventListener('submit', async e => {
  e.preventDefault();
  const f = e.target, errBox = $('#loginError'), btn = $('[type=submit]', f);
  errBox.textContent = ''; btn.disabled = true;
  try {
    const d = await api('/api/admin/login', { method: 'POST', body: { username: f.username.value, password: f.password.value } });
    f.password.value = '';
    showApp(d.username, d.role); loadBrand(); navigate();
  } catch (err) { errBox.textContent = err.message; }
  finally { btn.disabled = false; }
});
$('#forgotLink').addEventListener('click', e => { e.preventDefault(); $('#loginForm').classList.add('hidden'); $('#recoverForm').classList.remove('hidden'); });
$('#backToLogin').addEventListener('click', e => { e.preventDefault(); $('#recoverForm').classList.add('hidden'); $('#loginForm').classList.remove('hidden'); });
$('#recoverForm').addEventListener('submit', async e => {
  e.preventDefault();
  const f = e.target, errBox = $('#recoverError');
  errBox.textContent = ''; errBox.style.color = '';
  if (f.new_password.value !== f.confirm.value) { errBox.textContent = 'Passwords do not match'; return; }
  try {
    const d = await api('/api/admin/recover', { method: 'POST', body: { recovery_key: f.recovery_key.value, username: f.username.value, new_password: f.new_password.value } });
    f.reset(); $('#recoverForm').classList.add('hidden'); $('#loginForm').classList.remove('hidden');
    $('#loginError').style.color = '#1a7f37'; $('#loginError').textContent = d.message;
  } catch (err) { errBox.textContent = err.message; }
});
$('#logoutBtn').addEventListener('click', async e => {
  e.preventDefault();
  try { await api('/api/admin/logout', { method: 'POST' }); } catch (_) {}
  showLogin();
});
const sidebar = $('#sidebar'), backdrop = $('#backdrop');
const toggleSide = open => { sidebar.classList.toggle('open', open); backdrop.classList.toggle('hidden', !open); };
$('#burger').addEventListener('click', () => toggleSide(true));
backdrop.addEventListener('click', () => toggleSide(false));

/* ---------- router ---------- */
const ROUTES = {
  dashboard: ['Dashboard & Reports', viewDashboard],
  orders: ['Orders', viewOrders],
  invoices: ['Editable Invoices', viewInvoices],
  products: ['Products & Stock', viewProducts],
  categories: ['Categories', viewCategories],
  returns: ['Returns & Refunds', viewReturns],
  customers: ['Customers & Segments', viewCustomers],
  marketing: ['Marketing, Coupons & Loyalty', viewMarketing],
  shipping: ['Shipping & Couriers', viewShipping],
  payments: ['Payments (UPI QR)', viewPayments],
  site: ['Site Content', viewSite],
  theme: ['Theme & 3D Motion', viewTheme],
  popup: ['Offer Popup', viewPopup],
  google: ['Google & SEO', viewGoogle],
  safety: ['Security, Logs & Backups', viewSafety],
  account: ['Account & Security', viewAccount],
};
async function navigate() {
  const raw = (location.hash || '#dashboard').slice(1);
  const [name, param] = raw.split('?');
  const key = ROUTES[name] ? name : 'dashboard';
  const tok = ++renderToken;
  view.onclick = null;
  view.innerHTML = '<div class="empty">Loading… ♡</div>';
  $('#pageTitle').textContent = ROUTES[key][0];
  document.querySelectorAll('#nav a').forEach(a => a.classList.toggle('active', a.dataset.route === key));
  toggleSide(false);
  try { await ROUTES[key][1](tok, param || ''); }
  catch (err) { if (tok === renderToken) view.innerHTML = `<div class="card"><p>${esc(err.message)}</p></div>`; }
  refreshPill();
  checkStorage();
}
window.addEventListener('hashchange', navigate);
async function refreshPill() {
  try {
    const s = await api('/api/admin/stats');
    const pill = $('#pendingPill'); pill.textContent = s.pending; pill.classList.toggle('hidden', !s.pending);
    const pp = $('#payPill'); if (pp) { pp.textContent = s.payments_to_verify; pp.classList.toggle('hidden', !s.payments_to_verify); }
    const rp = $('#retPill'); if (rp) { rp.textContent = s.open_returns; rp.classList.toggle('hidden', !s.open_returns); }
  } catch (_) {}
}
const stale = tok => tok !== renderToken;

/* ---------- 1. dashboard & analytics & reports ---------- */
async function viewDashboard(tok) {
  const s = await api('/api/admin/stats');
  if (stale(tok)) return;

  let period = 'daily';
  const renderChart = () => {
    const pts = period === 'daily' ? s.daily.map(d => ({ lab: d.date.slice(5), rev: d.revenue, ord: d.orders }))
      : period === 'weekly' ? s.weekly.map(w => ({ lab: w.label.slice(5), rev: w.revenue, ord: w.orders }))
      : s.monthly.map(m => ({ lab: m.label, rev: m.revenue, ord: m.orders }));
    const max = Math.max(...pts.map(p => p.rev), 1);
    return pts.map(p => `
      <div class="bar-col" title="${esc(p.lab)}: ${money(p.rev)} · ${p.ord} order(s)">
        <div class="bar" style="height:${Math.max(3, p.rev / max * 100)}%"></div>
        <span>${esc(p.lab)}</span>
      </div>`).join('');
  };

  view.innerHTML = `
    <div class="toolbar no-print">
      <span class="grow muted">Live business overview, analytics &amp; inventory valuation ♡</span>
      <a class="btn" href="/api/admin/export/report.csv">⬇ Export Sales CSV</a>
      <button class="btn btn-primary" onclick="window.print()">🖨 Print / PDF Report</button>
    </div>
    <div class="cards">
      <div class="stat"><div class="label">Total Revenue</div><div class="value">${money(s.revenue)}</div></div>
      <div class="stat"><div class="label">Orders</div><div class="value">${s.orders}</div></div>
      <div class="stat"><div class="label">Avg Order Value</div><div class="value">${money(s.aov)}</div></div>
      <div class="stat"><div class="label">Repeat Customers</div><div class="value">${s.repeat_customer_pct}%</div></div>
      <div class="stat"><div class="label">Inventory Value</div><div class="value">${money(s.inventory_valuation)}</div></div>
      <div class="stat ${s.pending ? 'warn' : ''}"><div class="label">Pending Orders</div><div class="value">${s.pending}</div></div>
      <div class="stat ${s.low_stock_count ? 'warn' : ''}"><div class="label">Low Stock Alerts</div><div class="value">${s.low_stock_count}</div></div>
      <div class="stat"><div class="label">Abandoned Carts</div><div class="value">${s.abandoned_carts_count}</div></div>
    </div>
    <div class="two">
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;gap:8px;flex-wrap:wrap;">
          <h3 style="margin:0;">Revenue &amp; Orders Chart</h3>
          <div style="display:flex;gap:6px;" class="no-print">
            <button type="button" class="btn btn-sm btn-primary" data-period="daily">Daily</button>
            <button type="button" class="btn btn-sm" data-period="weekly">Weekly</button>
            <button type="button" class="btn btn-sm" data-period="monthly">Monthly</button>
          </div>
        </div>
        <div class="chart" id="dashChart">${renderChart()}</div>
        <p class="hint">Counts confirmed, processing, packed, shipped &amp; delivered orders.</p>
      </div>
      <div class="card"><h3>Revenue by Category</h3>
        ${s.revenue_by_category.length ? `<ul class="list">${s.revenue_by_category.map(c => `<li><span>${esc(c.category)} <small class="muted">(${c.qty} pcs)</small></span><strong>${money(c.revenue)}</strong></li>`).join('')}</ul>` : '<p class="muted">No category sales yet.</p>'}
      </div>
    </div>
    <div class="two-eq">
      <div class="card"><h3>Top Selling Products</h3>
        ${s.top_products.length ? `<ul class="list">${s.top_products.map(p => `<li><span>${esc(p.name)}</span><strong>${p.qty} sold · ${money(p.revenue)}</strong></li>`).join('')}</ul>` : '<p class="muted">No sales yet.</p>'}
      </div>
      <div class="card"><h3>Needs Restocking (Size &amp; Total)</h3>
        ${s.low_stock.length ? `<ul class="list">${s.low_stock.map(p => `<li><span>${esc(p.name)}${p.low_sizes && p.low_sizes.length ? ` <small class="muted">[Sizes: ${esc(p.low_sizes.join(', '))}]</small>` : ''}</span><strong class="low">${p.stock === 0 ? 'Out' : p.stock + ' left'}</strong></li>`).join('')}</ul>` : '<p class="muted">All items well stocked 🎉</p>'}
      </div>
    </div>
    <div class="card"><h3>Recent Orders</h3>
      ${s.recent_orders.length ? `<div class="table-wrap"><table><thead><tr><th>Order</th><th>Customer</th><th>Total</th><th>Status</th><th>Payment</th></tr></thead><tbody>
        ${s.recent_orders.map(o => `<tr><td><a href="#orders" data-open-order="${o.id}">#${o.id}</a></td><td>${esc(o.name || o.username || 'Guest')}</td><td>${money(o.total_price)}</td><td><span class="badge ${esc(o.status)}">${esc(o.status)}</span></td><td>${esc(o.payment_method)} (${esc(o.payment_status)})</td></tr>`).join('')}
      </tbody></table></div>` : '<p class="muted">No orders yet.</p>'}
    </div>`;

  view.onclick = e => {
    const pb = e.target.closest('[data-period]');
    if (pb) {
      period = pb.dataset.period;
      view.querySelectorAll('[data-period]').forEach(b => b.classList.toggle('btn-primary', b === pb));
      $('#dashChart').innerHTML = renderChart();
      return;
    }
    const a = e.target.closest('[data-open-order]');
    if (a) { e.preventDefault(); location.hash = '#orders'; setTimeout(() => orderModal(a.dataset.openOrder), 250); }
  };
}

/* ---------- 2. products & variants ---------- */
async function viewProducts(tok) {
  const [products, cats] = await Promise.all([api('/api/admin/products'), api('/api/admin/categories')]);
  if (stale(tok)) return;
  state.products = products; state.categories = cats;
  view.innerHTML = `
    <div class="toolbar">
      <input id="pSearch" type="search" placeholder="Search products or SKU…">
      <select id="pCat"><option value="">All categories</option>${cats.map(c => `<option value="${esc(c.name)}">${esc(c.name)}</option>`).join('')}</select>
      <span class="grow"></span>
      <button class="btn btn-primary" data-act="add">+ Add product</button>
    </div>
    <div class="table-wrap"><table>
      <thead><tr><th></th><th>Product</th><th>Category</th><th>Price</th><th>Stock</th><th>Variants</th><th title="Featured">★</th><th>Status</th><th></th></tr></thead>
      <tbody id="pBody"></tbody></table></div>`;
  const draw = () => {
    const q = $('#pSearch').value.trim().toLowerCase(), cat = $('#pCat').value;
    const rows = state.products.filter(p => (!cat || p.category === cat) && (!q || (p.name + ' ' + (p.sku || '')).toLowerCase().includes(q)));
    $('#pBody').innerHTML = rows.length ? rows.map(p => `
      <tr>
        <td>${thumb(p.image)}</td>
        <td class="wrap"><strong>${esc(p.name)}</strong><div class="muted">#${p.id}${p.sku ? ' · ' + esc(p.sku) : ''}</div></td>
        <td>${p.category ? esc(p.category) : '<span class="muted">Uncategorized</span>'}</td>
        <td>${money(p.price)}${p.mrp > p.price ? `<span class="strike">${money(p.mrp)}</span>` : ''}</td>
        <td class="${p.stock <= (p.low_stock_threshold || 5) ? 'low' : ''}">${p.stock === 0 ? 'Out of stock' : p.stock}</td>
        <td class="wrap"><small class="muted">${(p.sizes || []).join(', ') || 'Free size'}</small></td>
        <td><button class="star ${p.featured ? 'on' : ''}" data-act="feature" data-id="${p.id}" title="Toggle featured">★</button></td>
        <td><button class="badge ${p.active ? 'on' : 'off'}" data-act="toggle" data-id="${p.id}">${p.active ? 'Visible' : 'Hidden'}</button></td>
        <td class="actions"><button class="btn btn-sm" data-act="edit" data-id="${p.id}">Edit</button>
          <button class="btn btn-sm btn-danger" data-act="delete" data-id="${p.id}">Delete</button></td>
      </tr>`).join('') : `<tr><td colspan="9" class="empty">No products found.</td></tr>`;
  };
  $('#pSearch').oninput = draw; $('#pCat').onchange = draw; draw();

  view.onclick = async e => {
    const b = e.target.closest('[data-act]');
    if (!b) return;
    const p = state.products.find(x => x.id === Number(b.dataset.id));
    try {
      if (b.dataset.act === 'add') productModal(null);
      else if (b.dataset.act === 'edit') productModal(p);
      else if (b.dataset.act === 'feature' || b.dataset.act === 'toggle') {
        const field = b.dataset.act === 'feature' ? 'featured' : 'active';
        await api(`/api/admin/products/${p.id}`, { method: 'PUT', body: { [field]: p[field] ? 0 : 1 } });
        p[field] = p[field] ? 0 : 1; draw();
      } else if (b.dataset.act === 'delete') {
        if (!confirm(`Delete "${p.name}"?`)) return;
        await api(`/api/admin/products/${p.id}`, { method: 'DELETE' });
        state.products = state.products.filter(x => x.id !== p.id); draw();
        toast('Product deleted', 'ok');
      }
    } catch (err) { toast(err.message, 'error'); }
  };
}

function productModal(p) {
  const cats = state.categories;
  if (!cats.length) { toast('Create a category first', 'error'); location.hash = '#categories'; return; }
  const hasCat = p && cats.some(c => c.name === p.category);

  let sizeStock = p && p.size_stock && Object.keys(p.size_stock).length ? { ...p.size_stock } : {};
  if (p && p.sizes && p.sizes.length && !Object.keys(sizeStock).length) {
    p.sizes.forEach(s => { sizeStock[s] = Math.floor((p.stock || 0) / p.sizes.length); });
  }
  let colors = p && Array.isArray(p.colors) ? p.colors.map(c => ({ ...c })) : [];
  let gallery = p && Array.isArray(p.images) ? [...p.images] : [];

  const form = openModal(p ? 'Edit product' : 'Add product', `
    <div class="row2">
      <label>Name<input name="name" required maxlength="120" value="${esc(p?.name)}"></label>
      <label>SKU (optional)<input name="sku" maxlength="50" value="${esc(p?.sku)}" placeholder="e.g. MM-DRS-101"></label>
    </div>
    <div class="row3">
      <label>Price (₹)<input name="price" type="number" min="0" step="0.01" required value="${p ? p.price : ''}"></label>
      <label>Original MRP (₹)<input name="mrp" type="number" min="0" step="0.01" value="${p && p.mrp ? p.mrp : ''}"></label>
      <label>Low-stock alert<input name="low_stock_threshold" type="number" min="0" step="1" value="${p ? (p.low_stock_threshold ?? 5) : 5}"></label>
    </div>
    <div class="row2">
      <label>Total Stock<input name="stock" id="pStockTotal" type="number" min="0" step="1" required value="${p ? p.stock : 15}"></label>
      <label>Category<select name="category" required>
        <option value="" disabled ${hasCat ? '' : 'selected'}>Choose…</option>
        ${cats.map(c => `<option value="${esc(c.name)}" ${p && p.category === c.name ? 'selected' : ''}>${esc(c.name)}</option>`).join('')}
      </select></label>
    </div>
    <div style="padding:12px;border-radius:14px;background:var(--blush);margin-bottom:14px;">
      <strong style="font-size:13.5px;">Size-wise Stock</strong>
      <div id="szRows" style="display:flex;flex-wrap:wrap;gap:8px;margin:8px 0;"></div>
      <div style="display:flex;gap:8px;">
        <input id="newSzName" placeholder="Size (e.g. S, M, L)" style="max-width:140px;margin:0;">
        <input id="newSzQty" type="number" min="0" value="5" style="max-width:90px;margin:0;">
        <button type="button" class="btn btn-sm" id="addSzBtn">+ Add Size</button>
      </div>
    </div>
    <div style="padding:12px;border-radius:14px;background:var(--lavender);margin-bottom:14px;">
      <strong style="font-size:13.5px;">Colour Variants</strong>
      <div id="clrRows" style="display:flex;flex-wrap:wrap;gap:8px;margin:8px 0;"></div>
      <div style="display:flex;gap:8px;align-items:center;">
        <input id="newClrName" placeholder="Colour (e.g. Blush Pink)" style="max-width:180px;margin:0;">
        <input id="newClrHex" type="color" value="#f3b6c6" style="width:52px;height:36px;margin:0;">
        <button type="button" class="btn btn-sm" id="addClrBtn">+ Add Colour</button>
      </div>
    </div>
    <label>Description<textarea name="description" maxlength="2000">${esc(p?.description)}</textarea></label>
    <div class="row2">
      <label>Primary Image<input name="image" type="file" accept="image/png,image/jpeg,image/gif,image/webp">
        ${p && p.image ? `<img class="preview" src="${esc(p.image)}" alt="">` : ''}</label>
      <label>Extra Gallery Images (multiple)<input name="gallery_images" type="file" multiple accept="image/png,image/jpeg,image/gif,image/webp"></label>
    </div>
    <div id="galBox" style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px;"></div>
    <div style="display:flex;gap:18px;flex-wrap:wrap;">
      <label class="check"><input type="checkbox" name="featured" ${p && p.featured ? 'checked' : ''}>Featured</label>
      <label class="check"><input type="checkbox" name="bestseller" ${p && p.bestseller ? 'checked' : ''}>Bestseller</label>
      <label class="check"><input type="checkbox" name="active" ${!p || p.active ? 'checked' : ''}>Visible in store</label>
    </div>`,
  {
    wide: true,
    onSubmit: async f => {
      const fd = new FormData(f);
      fd.set('featured', f.featured.checked ? '1' : '0');
      fd.set('bestseller', f.bestseller.checked ? '1' : '0');
      fd.set('active', f.active.checked ? '1' : '0');
      fd.set('sizes_json', JSON.stringify(Object.keys(sizeStock)));
      fd.set('size_stock_json', JSON.stringify(sizeStock));
      fd.set('colors_json', JSON.stringify(colors));
      fd.set('images_json', JSON.stringify(gallery));
      if (!f.image.files.length) fd.delete('image');
      await api(p ? `/api/admin/products/${p.id}` : '/api/admin/products', { method: p ? 'PUT' : 'POST', form: fd });
      toast(p ? 'Product updated' : 'Product added', 'ok');
      navigate();
    },
  });

  const drawSizes = () => {
    const entries = Object.entries(sizeStock);
    $('#szRows', form).innerHTML = entries.map(([sz, q]) => `
      <span style="display:inline-flex;align-items:center;gap:6px;background:#fff;padding:5px 10px;border-radius:999px;border:1px solid var(--border);font-size:13px;">
        <strong>${esc(sz)}</strong>:
        <input type="number" min="0" value="${q}" data-szq="${esc(sz)}" style="width:62px;padding:3px 6px;margin:0;border-radius:8px;">
        <button type="button" data-rmsz="${esc(sz)}" style="border:0;background:none;color:#c0392b;cursor:pointer;font-weight:700;">×</button>
      </span>`).join('') || '<span class="muted">No sizes added (uses Total Stock).</span>';
    if (entries.length) {
      $('#pStockTotal', form).value = entries.reduce((a, [, b]) => a + Number(b || 0), 0);
    }
  };
  const drawColors = () => {
    $('#clrRows', form).innerHTML = colors.map((c, idx) => `
      <span style="display:inline-flex;align-items:center;gap:6px;background:#fff;padding:5px 10px;border-radius:999px;border:1px solid var(--border);font-size:13px;">
        <span style="width:14px;height:14px;border-radius:50%;background:${esc(c.hex)};border:1px solid rgba(0,0,0,.2);"></span>
        ${esc(c.name)}
        <button type="button" data-rmclr="${idx}" style="border:0;background:none;color:#c0392b;cursor:pointer;font-weight:700;">×</button>
      </span>`).join('') || '<span class="muted">No colour swatches added.</span>';
  };
  const drawGal = () => {
    $('#galBox', form).innerHTML = gallery.map((u, idx) => `
      <div style="position:relative;">
        <img src="${esc(u)}" class="thumb" style="width:64px;height:64px;">
        <button type="button" data-rmgal="${idx}" style="position:absolute;top:-6px;right:-6px;width:20px;height:20px;border-radius:50%;border:0;background:#c0392b;color:#fff;cursor:pointer;font-size:12px;">×</button>
      </div>`).join('');
  };

  drawSizes(); drawColors(); drawGal();

  $('#addSzBtn', form).onclick = () => {
    const s = $('#newSzName', form).value.trim();
    const q = Math.max(0, parseInt($('#newSzQty', form).value || '0', 10));
    if (!s) return;
    sizeStock[s] = q; $('#newSzName', form).value = ''; drawSizes();
  };
  $('#addClrBtn', form).onclick = () => {
    const n = $('#newClrName', form).value.trim();
    const hx = $('#newClrHex', form).value;
    if (!n) return;
    colors.push({ name: n, hex: hx }); $('#newClrName', form).value = ''; drawColors();
  };
  form.addEventListener('input', e => {
    if (e.target.dataset.szq) {
      sizeStock[e.target.dataset.szq] = Math.max(0, parseInt(e.target.value || '0', 10));
      $('#pStockTotal', form).value = Object.values(sizeStock).reduce((a, b) => a + Number(b || 0), 0);
    }
  });
  form.addEventListener('click', e => {
    const rs = e.target.closest('[data-rmsz]');
    if (rs) { delete sizeStock[rs.dataset.rmsz]; drawSizes(); }
    const rc = e.target.closest('[data-rmclr]');
    if (rc) { colors.splice(Number(rc.dataset.rmclr), 1); drawColors(); }
    const rg = e.target.closest('[data-rmgal]');
    if (rg) { gallery.splice(Number(rg.dataset.rmgal), 1); drawGal(); }
  });
}

/* ---------- 3. categories ---------- */
async function viewCategories(tok) {
  const cats = await api('/api/admin/categories');
  if (stale(tok)) return;
  state.categories = cats;
  view.innerHTML = `
    <div class="toolbar"><span class="grow muted">Categories group your products on the store.</span>
      <button class="btn btn-primary" data-act="add">+ Add category</button></div>
    ${cats.length ? `<div class="grid">${cats.map(c => `
      <div class="cat-card"><img src="${esc(c.image || PLACEHOLDER)}" alt="">
        <div class="body"><h4>${esc(c.name)}</h4><div class="muted">${c.product_count} product(s)</div>
          <div class="actions" style="justify-content:flex-start;margin-top:10px">
            <button class="btn btn-sm" data-act="edit" data-id="${c.id}">Edit</button>
            <button class="btn btn-sm btn-danger" data-act="delete" data-id="${c.id}">Delete</button></div></div></div>`).join('')}</div>`
      : '<div class="card empty">No categories yet. Add your first one!</div>'}`;
  view.onclick = async e => {
    const b = e.target.closest('[data-act]');
    if (!b) return;
    const c = cats.find(x => x.id === Number(b.dataset.id));
    if (b.dataset.act === 'add') categoryModal(null);
    else if (b.dataset.act === 'edit') categoryModal(c);
    else if (b.dataset.act === 'delete') {
      if (!confirm(`Delete category "${c.name}"?`)) return;
      try {
        await api(`/api/admin/categories/${c.id}`, { method: 'DELETE' });
        toast('Category deleted', 'ok'); navigate();
      } catch (err) {
        if (err.status === 409 && err.data && err.data.products) {
          if (!confirm(`"${c.name}" still has ${err.data.products} product(s). Delete anyway?`)) return;
          try { await api(`/api/admin/categories/${c.id}?force=1`, { method: 'DELETE' }); toast('Category deleted', 'ok'); navigate(); }
          catch (e2) { toast(e2.message, 'error'); }
        } else toast(err.message, 'error');
      }
    }
  };
}
function categoryModal(c) {
  openModal(c ? 'Edit category' : 'Add category', `
    <label>Name<input name="name" required maxlength="60" value="${esc(c?.name)}"></label>
    ${c ? '<p class="hint">Renaming also updates every product in this category.</p>' : ''}
    <label>Image<input name="image" type="file" accept="image/png,image/jpeg,image/gif,image/webp">
      ${c && c.image ? `<img class="preview" src="${esc(c.image)}" alt="">` : ''}</label>`,
  {
    onSubmit: async f => {
      const fd = new FormData(f);
      if (!f.image.files.length) fd.delete('image');
      await api(c ? `/api/admin/categories/${c.id}` : '/api/admin/categories', { method: c ? 'PUT' : 'POST', form: fd });
      toast(c ? 'Category updated' : 'Category added', 'ok'); navigate();
    },
  });
}

/* ---------- 4. orders & bulk actions & courier & invoice link ---------- */
const ALL_STATUSES = ['Pending', 'Confirmed', 'Processing', 'Packed', 'Shipped', 'Out for Delivery', 'Delivered', 'Cancelled', 'Returned'];
const STEPS = ['Pending', 'Confirmed', 'Processing', 'Packed', 'Shipped', 'Delivered'];
let reloadOrders = null;

async function viewOrders(tok) {
  state.partners = await api('/api/admin/shipping-partners').catch(() => []);
  if (stale(tok)) return;
  view.innerHTML = `
    <div class="toolbar">
      <select id="oStatus"><option value="">All statuses</option>${ALL_STATUSES.map(s => `<option>${s}</option>`).join('')}</select>
      <input id="oSearch" type="search" placeholder="Search name, phone, tracking, #id…">
      <select id="bulkStatus"><option value="">Bulk update selected…</option>${ALL_STATUSES.map(s => `<option value="${s}">Set → ${s}</option>`).join('')}</select>
      <button class="btn btn-sm" id="bulkApplyBtn">Apply</button>
      <span class="grow"></span>
      <a class="btn" href="/api/admin/export/orders.csv">⬇ Export CSV</a>
    </div>
    <div class="table-wrap"><table>
      <thead><tr><th><input type="checkbox" id="chkAll"></th><th>Order</th><th>Date</th><th>Customer</th><th>Items</th><th>Total</th><th>Status &amp; Tracking</th><th></th></tr></thead>
      <tbody id="oBody"><tr><td colspan="8" class="empty">Loading…</td></tr></tbody></table></div>`;
  const load = async () => {
    const qs = new URLSearchParams({ status: $('#oStatus').value, q: $('#oSearch').value.trim() });
    const rows = await api('/api/admin/orders?' + qs);
    if (stale(tok)) return;
    $('#oBody').innerHTML = rows.length ? rows.map(o => `
      <tr>
        <td><input type="checkbox" class="ord-chk" value="${o.id}"></td>
        <td><strong>#${o.id}</strong></td><td>${fmtDate(o.timestamp)}</td>
        <td>${esc(o.name || o.username || 'Guest')}<div class="muted">${esc(o.phone || '')}</div></td>
        <td>${o.item_count}</td>
        <td>${money(o.total_price)}${o.discount > 0 ? `<div class="muted">−${money(o.discount)} ${esc(o.coupon_code || '')}</div>` : ''}</td>
        <td><span class="badge ${esc(o.status)}">${esc(o.status)}</span>
          ${o.shipping_partner ? `<div class="muted">${esc(o.shipping_partner)} · ${esc(o.tracking_number || '')}</div>` : ''}
          ${o.payment_method === 'UPI' ? `<div class="muted">UPI: ${esc(o.payment_status || '')}</div>` : ''}</td>
        <td class="actions">
          <button class="btn btn-sm" data-act="view" data-id="${o.id}">Manage</button>
          <button class="btn btn-sm" data-act="inv" data-id="${o.id}" title="Create / Edit Invoice">🧾</button>
        </td>
      </tr>`).join('') : '<tr><td colspan="8" class="empty">No orders found.</td></tr>';
  };
  reloadOrders = load;
  $('#oStatus').onchange = load; $('#oSearch').oninput = debounce(load);
  $('#chkAll').onchange = e => view.querySelectorAll('.ord-chk').forEach(c => { c.checked = e.target.checked; });
  $('#bulkApplyBtn').onclick = async () => {
    const ids = [...view.querySelectorAll('.ord-chk:checked')].map(c => Number(c.value));
    const status = $('#bulkStatus').value;
    if (!ids.length || !status) return toast('Select orders and choose a status', 'error');
    try {
      const d = await api('/api/admin/orders/bulk', { method: 'POST', body: { ids, status } });
      toast(d.message, 'ok'); $('#bulkStatus').value = ''; load(); refreshPill();
    } catch (err) { toast(err.message, 'error'); }
  };
  view.onclick = async e => {
    const b = e.target.closest('[data-act]');
    if (!b) return;
    if (b.dataset.act === 'view') orderModal(b.dataset.id);
    if (b.dataset.act === 'inv') {
      try {
        const inv = await api(`/api/admin/orders/${b.dataset.id}/invoice`, { method: 'POST' });
        location.hash = `#invoices?edit=${inv.id}`;
      } catch (err) { toast(err.message, 'error'); }
    }
  };
  await load();
}

function timelineHtml(status) {
  if (status === 'Cancelled' || status === 'Returned') return `<div class="form-error" style="background:#fadbd8;padding:12px;border-radius:10px;font-weight:600">This order is ${esc(status)}.</div>`;
  const idx = status === 'Out for Delivery' ? 4 : STEPS.indexOf(status);
  return `<div class="timeline">${STEPS.map((s, i) => `<div class="step ${i <= idx ? 'done' : ''}"><div class="dot">${i <= idx ? '✓' : ''}</div>${s}</div>`).join('')}</div>`;
}

async function orderModal(id) {
  let o;
  try { o = await api(`/api/admin/orders/${id}`); } catch (err) { toast(err.message, 'error'); return; }
  const waPhone = String(o.phone || '').replace(/\D/g, '');
  const waText = encodeURIComponent(
    `Hi ${o.name || 'there'} ♡ Your ${state.settings.store_name || 'Elegance By Saba'} Order #${o.id} is *${o.status}*!` +
    (o.tracking_number ? `\nTracking: ${o.tracking_number}` : '') +
    (o.shipping_partner ? ` (${o.shipping_partner})` : '') +
    (o.tracking_url ? `\nTrack: ${o.tracking_url}` : '') +
    `\nTotal: ₹${o.total_price}`
  );
  const partnerOpts = (state.partners || []).map(p => `<option value="${esc(p.name)}" ${o.shipping_partner === p.name ? 'selected' : ''}>${esc(p.name)}</option>`).join('');

  const body = () => `
    <div id="oTimeline">${timelineHtml(o.status)}</div>
    <div class="row2">
      <div class="kv">
        <p><strong>Customer:</strong> ${esc(o.name || o.username || 'Guest')}</p>
        <p><strong>Username:</strong> ${esc(o.username || '—')}</p>
        <p><strong>Email:</strong> ${esc(o.email || '—')}</p>
        <p><strong>Phone:</strong> ${esc(o.phone || '—')}</p>
        <p><strong>Address:</strong> ${esc(o.address || '—')}</p>
        <p><strong>Placed:</strong> ${fmtDate(o.timestamp)}</p>
        <p><strong>Payment:</strong> ${esc(o.payment_method || 'COD')} · <span class="badge ${o.payment_status === 'Paid' ? 'Delivered' : o.payment_status === 'Rejected' ? 'Cancelled' : 'Pending'}">${esc(o.payment_status || 'COD')}</span></p>
        ${o.payment_method === 'UPI' ? `
          <p><strong>UTR / Ref:</strong> ${esc(o.payment_ref || 'not sent yet')}</p>
          ${o.payment_proof ? `<p><a href="${esc(o.payment_proof)}" target="_blank" rel="noopener">View payment screenshot ↗</a></p>` : ''}
          <div style="display:flex;gap:8px;flex-wrap:wrap;margin:8px 0">
            <button type="button" class="btn btn-sm btn-primary" data-pay="Paid">✔ Mark Paid</button>
            <button type="button" class="btn btn-sm btn-danger" data-pay="Rejected">✖ Reject</button>
          </div>` : ''}
      </div>
      <div>
        <label>Order Status<select name="status">${ALL_STATUSES.map(s => `<option ${o.status === s ? 'selected' : ''}>${s}</option>`).join('')}</select></label>
        <label>Shipping Partner<select name="shipping_partner"><option value="">None</option>${partnerOpts}</select></label>
        <div class="row2">
          <label>Tracking ID<input name="tracking_number" value="${esc(o.tracking_number || '')}"></label>
          <label>Est. Delivery<input name="estimated_delivery" placeholder="e.g. 12 Dec" value="${esc(o.estimated_delivery || '')}"></label>
        </div>
        <label>Tracking Link (auto-filled from courier)<input name="tracking_url" value="${esc(o.tracking_url || '')}" placeholder="https://..."></label>
        <label>Admin Notes<textarea name="admin_notes" rows="2">${esc(o.admin_notes || '')}</textarea></label>
      </div>
    </div>
    <div class="table-wrap" style="margin-top:10px;"><table><thead><tr><th></th><th>Item</th><th>Price</th><th>Qty</th><th>Total</th></tr></thead><tbody>
      ${o.items.map(i => `<tr><td>${thumb(i.image)}</td><td class="wrap">${esc(i.name)}${i.size ? ` <small class="muted">[${esc(i.size)}]</small>` : ''}${i.color ? ` <small class="muted">${esc(i.color)}</small>` : ''}</td><td>${money(i.price)}</td><td>${i.quantity}</td><td>${money(i.price * i.quantity)}</td></tr>`).join('')}
    </tbody></table></div>
    <div style="text-align:right;margin:12px 0 4px">
      ${o.discount > 0 ? `<div class="muted">Subtotal ${money(o.subtotal)} · Coupon ${esc(o.coupon_code || '')}: −${money(o.discount)}</div>` : ''}
      ${o.points_discount > 0 ? `<div class="muted">Love Points: −${money(o.points_discount)}</div>` : ''}
      ${o.shipping_cost > 0 ? `<div class="muted">Shipping: ${money(o.shipping_cost)}</div>` : ''}
      <div style="font-size:20px;color:var(--dark)"><strong>Total ${money(o.total_price)}</strong></div>
    </div>
    <div class="modal-foot">
      ${waPhone ? `<a class="btn" style="background:#25d366;color:#fff;border-color:#25d366;" target="_blank" rel="noopener" href="https://wa.me/${waPhone.length === 10 ? '91' + waPhone : waPhone}?text=${waText}">💬 WhatsApp Notify</a>` : ''}
      <button type="button" class="btn" data-inv>🧾 Open Invoice</button>
      <button type="button" class="btn btn-danger" data-del>Delete</button>
      <button type="submit" class="btn btn-primary">Save Order Updates</button>
    </div>`;

  const form = openModal(`Order #${o.id}`, body(), {
    wide: true,
    noFooter: true,
    onSubmit: async f => {
      await api(`/api/admin/orders/${o.id}`, {
        method: 'PUT',
        body: {
          status: f.status.value,
          shipping_partner: f.shipping_partner.value,
          tracking_number: f.tracking_number.value,
          tracking_url: f.tracking_url.value,
          estimated_delivery: f.estimated_delivery.value,
          admin_notes: f.admin_notes.value,
        },
      });
      toast('Order updated ♡', 'ok');
      if (reloadOrders) reloadOrders();
      refreshPill();
    },
  });

  form.addEventListener('click', async e => {
    const pb = e.target.closest('[data-pay]');
    if (pb) {
      try {
        await api(`/api/admin/orders/${o.id}`, { method: 'PUT', body: { payment_status: pb.dataset.pay } });
        toast('Payment marked ' + pb.dataset.pay, 'ok');
        if (reloadOrders) reloadOrders();
        closeModal(); refreshPill(); orderModal(o.id);
      } catch (err) { toast(err.message, 'error'); }
      return;
    }
    if (e.target.closest('[data-inv]')) {
      try {
        const inv = await api(`/api/admin/orders/${o.id}/invoice`, { method: 'POST' });
        closeModal();
        location.hash = `#invoices?edit=${inv.id}`;
      } catch (err) { toast(err.message, 'error'); }
      return;
    }
    if (e.target.closest('[data-del]')) {
      if (!confirm(`Permanently delete order #${o.id}?`)) return;
      try {
        await api(`/api/admin/orders/${o.id}`, { method: 'DELETE' });
        closeModal(); toast('Order deleted', 'ok');
        if (reloadOrders) reloadOrders(); refreshPill();
      } catch (err) { toast(err.message, 'error'); }
    }
  });
}

/* ---------- 5. FULLY EDITABLE PASTEL INVOICE STUDIO ---------- */
async function viewInvoices(tok, param) {
  const m = /edit=(\d+)/.exec(param || '');
  if (m) {
    const inv = await api(`/api/admin/invoices/${m[1]}`);
    if (stale(tok)) return;
    return renderInvoiceEditor(tok, inv);
  }
  const [invoices, prods] = await Promise.all([api('/api/admin/invoices'), api('/api/admin/products')]);
  if (stale(tok)) return;
  state.products = prods;

  view.innerHTML = `
    <div class="toolbar">
      <input id="invSearch" type="search" placeholder="Search invoice #, customer, phone…">
      <span class="grow"></span>
      <button class="btn btn-primary" id="newInvBtn">+ Create Blank Invoice</button>
    </div>
    <div class="table-wrap"><table>
      <thead><tr><th>Invoice #</th><th>Date</th><th>Customer</th><th>Payment</th><th>Tax (GST)</th><th>Grand Total</th><th></th></tr></thead>
      <tbody id="invBody"></tbody>
    </table></div>`;

  const draw = () => {
    const q = $('#invSearch').value.trim().toLowerCase();
    const list = invoices.filter(i => !q || (i.invoice_number + ' ' + i.customer_name + ' ' + i.customer_phone).toLowerCase().includes(q));
    $('#invBody').innerHTML = list.length ? list.map(i => `
      <tr>
        <td><strong>${esc(i.invoice_number)}</strong>${i.order_id ? ` <small class="muted">(Order #${i.order_id})</small>` : ''}</td>
        <td>${esc(i.invoice_date)}</td>
        <td>${esc(i.customer_name || 'Walk-in')}<div class="muted">${esc(i.customer_phone || i.customer_email || '')}</div></td>
        <td><span class="badge ${i.payment_status === 'Paid' ? 'Delivered' : i.payment_status === 'Unpaid' ? 'Cancelled' : 'Pending'}">${esc(i.payment_status)}</span> <small class="muted">${esc(i.payment_method)}</small></td>
        <td>${i.gst_rate ? `${i.gst_rate}% (${money(i.tax_amount)})` : '—'}</td>
        <td><strong>${money(i.grand_total)}</strong></td>
        <td class="actions">
          <button class="btn btn-sm" data-act="edit" data-id="${i.id}">Edit / Print</button>
          <button class="btn btn-sm" data-act="dup" data-id="${i.id}">Duplicate</button>
          <button class="btn btn-sm btn-danger" data-act="del" data-id="${i.id}">Delete</button>
        </td>
      </tr>`).join('') : '<tr><td colspan="7" class="empty">No invoices yet. Create one above or from any Order! ♡</td></tr>';
  };
  $('#invSearch').oninput = draw; draw();

  $('#newInvBtn').onclick = () => {
    const s = state.settings || {};
    const today = new Date().toISOString().slice(0, 10);
    renderInvoiceEditor(tok, {
      id: null, invoice_number: '', store_name: s.store_name || 'Elegance By Saba', store_logo: s.store_logo || '',
      store_address: s.contact_address || '', store_phone: s.contact_phone || '', store_email: s.contact_email || '',
      store_gstin: s.store_gstin || '', customer_name: '', customer_email: '', customer_phone: '', customer_address: '',
      invoice_date: today, due_date: today, items: [{ name: 'Rosewater Silk Midi Dress', qty: 1, price: 2499 }],
      discount: 0, shipping: 0, gst_rate: Number(s.invoice_default_gst || 5), tax_inclusive: 1,
      payment_status: 'Paid', payment_method: 'UPI',
      notes: s.invoice_default_notes || 'Thank you for shopping with us! ♡',
      terms: s.invoice_default_terms || 'Returns accepted within 7 days with tags intact.',
    });
  };

  view.onclick = async e => {
    const b = e.target.closest('[data-act]');
    if (!b) return;
    const id = Number(b.dataset.id);
    if (b.dataset.act === 'edit') {
      const inv = await api(`/api/admin/invoices/${id}`);
      renderInvoiceEditor(tok, inv);
    } else if (b.dataset.act === 'dup') {
      const copy = await api(`/api/admin/invoices/${id}/duplicate`, { method: 'POST' });
      toast(`Duplicated as ${copy.invoice_number}`, 'ok');
      renderInvoiceEditor(tok, copy);
    } else if (b.dataset.act === 'del') {
      if (!confirm('Delete this invoice?')) return;
      await api(`/api/admin/invoices/${id}`, { method: 'DELETE' });
      toast('Invoice deleted', 'ok'); navigate();
    }
  };
}

async function renderInvoiceEditor(tok, inv) {
  if (!state.products.length) state.products = await api('/api/admin/products').catch(() => []);
  if (stale(tok)) return;
  let data = JSON.parse(JSON.stringify(inv));
  if (!Array.isArray(data.items) || !data.items.length) data.items = [{ name: '', qty: 1, price: 0 }];

  const calc = () => {
    const sub = data.items.reduce((s, it) => s + (Math.max(0, Number(it.qty || 0)) * Math.max(0, Number(it.price || 0))), 0);
    const disc = Math.max(0, Math.min(sub, Number(data.discount || 0)));
    const ship = Math.max(0, Number(data.shipping || 0));
    const taxable = Math.max(0, sub - disc);
    const rate = Math.max(0, Number(data.gst_rate || 0));
    const tax = data.tax_inclusive
      ? (rate > 0 ? taxable - (taxable / (1 + rate / 100)) : 0)
      : (taxable * rate / 100);
    const grand = data.tax_inclusive ? (taxable + ship) : (taxable + tax + ship);
    return { sub, disc, ship, tax, grand, rate };
  };

  const renderPaper = () => {
    const t = calc();
    const halfTax = (t.tax / 2).toFixed(2);
    $('#invPaper').innerHTML = `
      <div class="inv-paper-head">
        <div>
          ${data.store_logo ? `<img src="${esc(data.store_logo)}" style="max-height:50px;border-radius:8px;margin-bottom:6px;display:block;">` : ''}
          <h2>${esc(data.store_name || 'Elegance By Saba')} ♡</h2>
          <div style="font-size:12.5px;white-space:pre-line;">${esc(data.store_address || '')}</div>
          <div style="font-size:12px;margin-top:3px;">${[data.store_phone, data.store_email].filter(Boolean).map(esc).join(' · ')}</div>
          ${data.store_gstin ? `<div style="font-size:12px;font-weight:600;margin-top:2px;">GSTIN: ${esc(data.store_gstin)}</div>` : ''}
        </div>
        <div style="text-align:right;">
          <div style="font-size:11px;letter-spacing:1.8px;text-transform:uppercase;color:#b84c6b;font-weight:700;">Tax Invoice</div>
          <div style="font-size:18px;font-weight:700;">${esc(data.invoice_number || 'AUTO')}</div>
          <div style="font-size:12.5px;">Date: ${esc(data.invoice_date)}</div>
          ${data.due_date ? `<div style="font-size:12.5px;">Due: ${esc(data.due_date)}</div>` : ''}
          <div style="margin-top:6px;"><span class="badge ${data.payment_status === 'Paid' ? 'Delivered' : 'Pending'}">${esc(data.payment_status)}</span> <small>${esc(data.payment_method)}</small></div>
        </div>
      </div>
      <div style="margin-bottom:14px;padding:12px;background:rgba(255,255,255,.72);border-radius:12px;border:1px solid #f4dde4;font-size:13px;">
        <div style="font-size:11px;text-transform:uppercase;letter-spacing:1px;color:#b84c6b;font-weight:700;margin-bottom:3px;">Bill To</div>
        <strong>${esc(data.customer_name || 'Valued Customer')}</strong><br>
        ${[data.customer_phone, data.customer_email].filter(Boolean).map(esc).join(' · ')}
        ${data.customer_address ? `<div>${esc(data.customer_address)}</div>` : ''}
      </div>
      <table>
        <thead><tr><th>Description</th><th>Qty</th><th>Rate</th><th style="text-align:right;">Amount</th></tr></thead>
        <tbody>
          ${data.items.map(it => `<tr>
            <td>${esc(it.name || 'Item')}</td>
            <td>${Number(it.qty || 0)}</td>
            <td>${money(it.price)}</td>
            <td style="text-align:right;">${money((it.qty || 0) * (it.price || 0))}</td>
          </tr>`).join('')}
        </tbody>
      </table>
      <div style="text-align:right;margin-top:14px;font-size:13px;line-height:1.75;">
        <div>Subtotal: <strong>${money(t.sub)}</strong></div>
        ${t.disc > 0 ? `<div style="color:#2d7a52;">Discount: −${money(t.disc)}</div>` : ''}
        ${t.ship > 0 ? `<div>Shipping: ${money(t.ship)}</div>` : ''}
        ${t.rate > 0 ? `<div>CGST (${(t.rate / 2).toFixed(1)}%): ₹${halfTax} · SGST (${(t.rate / 2).toFixed(1)}%): ₹${halfTax} ${data.tax_inclusive ? '(Incl.)' : ''}</div>` : ''}
        <div style="font-size:22px;font-weight:700;color:#963854;margin-top:6px;font-family:'Cormorant Garamond',serif;">
          Grand Total: ${money(t.grand)}
        </div>
      </div>
      ${data.notes ? `<div style="margin-top:18px;padding-top:12px;border-top:1px dashed #e6c2ce;font-size:12.5px;">${esc(data.notes)}</div>` : ''}
      ${data.terms ? `<div style="margin-top:6px;font-size:11.5px;opacity:.75;"><strong>Terms:</strong> ${esc(data.terms)}</div>` : ''}
    `;
  };

  const renderItemRows = () => {
    $('#invItemsBox').innerHTML = data.items.map((it, idx) => `
      <div style="display:grid;grid-template-columns:1.8fr 0.6fr 0.8fr auto;gap:8px;align-items:center;margin-bottom:8px;">
        <input type="text" data-it-name="${idx}" value="${esc(it.name)}" placeholder="Product / service name" style="margin:0;">
        <input type="number" step="0.01" min="0.01" data-it-qty="${idx}" value="${it.qty}" placeholder="Qty" style="margin:0;">
        <input type="number" step="0.01" min="0" data-it-price="${idx}" value="${it.price}" placeholder="Price" style="margin:0;">
        <button type="button" class="btn btn-sm btn-danger" data-it-del="${idx}">×</button>
      </div>`).join('');
  };

  view.innerHTML = `
    <div class="toolbar no-print">
      <button class="btn" id="backInvBtn">&larr; All Invoices</button>
      <span class="grow"></span>
      ${data.id ? `<button class="btn" id="dupInvBtn">Duplicate Invoice</button>` : ''}
      <button class="btn" onclick="window.print()">🖨 Print / Save PDF</button>
      <button class="btn btn-primary" id="saveInvBtn">Save Invoice ♡</button>
    </div>
    <div class="inv-studio">
      <div class="card inv-editor-col">
        <h3>Edit Invoice Details</h3>
        <div class="row2">
          <label>Invoice #<input id="eInvNo" value="${esc(data.invoice_number)}" placeholder="Auto (INV-YYYY-XXXX)"></label>
          <label>Invoice Date<input type="date" id="eInvDate" value="${esc(data.invoice_date)}"></label>
        </div>
        <div class="row2">
          <label>Due Date<input type="date" id="eDueDate" value="${esc(data.due_date || '')}"></label>
          <label>Payment Status<select id="ePayStat">${['Paid', 'Unpaid', 'Partially Paid', 'COD', 'Verification pending', 'Refunded'].map(s => `<option ${data.payment_status === s ? 'selected' : ''}>${s}</option>`).join('')}</select></label>
        </div>
        <div class="row2">
          <label>Store Name<input id="eStName" value="${esc(data.store_name || '')}"></label>
          <label>Store GSTIN<input id="eStGst" value="${esc(data.store_gstin || '')}" placeholder="Optional"></label>
        </div>
        <div class="row2">
          <label>Store Logo URL / Upload<input id="eStLogo" value="${esc(data.store_logo || '')}" placeholder="/site_images/...">
            <input type="file" id="eLogoFile" accept="image/png,image/jpeg,image/webp" style="margin-top:6px;"></label>
          <label>Store Address<textarea id="eStAddr" rows="2">${esc(data.store_address || '')}</textarea></label>
        </div>
        <hr style="border:0;border-top:1px solid var(--border);margin:12px 0;">
        <div class="row2">
          <label>Customer Name<input id="eCuName" value="${esc(data.customer_name || '')}" placeholder="Customer full name"></label>
          <label>Customer Phone<input id="eCuPhone" value="${esc(data.customer_phone || '')}"></label>
        </div>
        <div class="row2">
          <label>Customer Email<input id="eCuEmail" value="${esc(data.customer_email || '')}"></label>
          <label>Payment Method<select id="ePayMeth">${['UPI', 'COD', 'Card', 'Bank Transfer', 'Cash'].map(m => `<option ${data.payment_method === m ? 'selected' : ''}>${m}</option>`).join('')}</select></label>
        </div>
        <label>Customer Billing Address<textarea id="eCuAddr" rows="2">${esc(data.customer_address || '')}</textarea></label>

        <div style="display:flex;justify-content:space-between;align-items:center;margin:12px 0 8px;">
          <strong style="font-size:14px;">Line Items (Editable)</strong>
          <div style="display:flex;gap:6px;">
            <select id="quickProdPick" style="max-width:190px;margin:0;padding:5px 8px;font-size:12.5px;">
              <option value="">+ Pick from catalog…</option>
              ${state.products.map(p => `<option value="${p.id}">${esc(p.name)} (${money(p.price)})</option>`).join('')}
            </select>
            <button type="button" class="btn btn-sm" id="addItBtn">+ Blank Row</button>
          </div>
        </div>
        <div id="invItemsBox"></div>

        <div class="row3" style="margin-top:10px;">
          <label>Discount (₹)<input type="number" min="0" step="0.01" id="eDisc" value="${data.discount || 0}"></label>
          <label>Shipping (₹)<input type="number" min="0" step="0.01" id="eShip" value="${data.shipping || 0}"></label>
          <label>GST Rate (%)<input type="number" min="0" max="50" step="0.1" id="eGst" value="${data.gst_rate || 0}"></label>
        </div>
        <label class="check"><input type="checkbox" id="eTaxInc" ${data.tax_inclusive ? 'checked' : ''}>Prices include GST (Tax Inclusive)</label>
        <label>Notes<textarea id="eNotes" rows="2">${esc(data.notes || '')}</textarea></label>
        <label>Terms &amp; Conditions<textarea id="eTerms" rows="2">${esc(data.terms || '')}</textarea></label>
      </div>
      <div class="inv-paper" id="invPaper"></div>
    </div>`;

  renderItemRows();
  renderPaper();

  const bindField = (id, key, num = false) => {
    $(id).addEventListener('input', e => {
      data[key] = num ? (parseFloat(e.target.value) || 0) : e.target.value;
      renderPaper();
    });
  };
  bindField('#eInvNo', 'invoice_number'); bindField('#eInvDate', 'invoice_date'); bindField('#eDueDate', 'due_date');
  bindField('#ePayStat', 'payment_status'); bindField('#ePayMeth', 'payment_method');
  bindField('#eStName', 'store_name'); bindField('#eStGst', 'store_gstin'); bindField('#eStLogo', 'store_logo'); bindField('#eStAddr', 'store_address');
  bindField('#eCuName', 'customer_name'); bindField('#eCuPhone', 'customer_phone'); bindField('#eCuEmail', 'customer_email'); bindField('#eCuAddr', 'customer_address');
  bindField('#eDisc', 'discount', true); bindField('#eShip', 'shipping', true); bindField('#eGst', 'gst_rate', true);
  bindField('#eNotes', 'notes'); bindField('#eTerms', 'terms');
  $('#eTaxInc').addEventListener('change', e => { data.tax_inclusive = e.target.checked ? 1 : 0; renderPaper(); });

  $('#eLogoFile').addEventListener('change', async e => {
    if (!e.target.files.length) return;
    const fd = new FormData(); fd.append('field', 'store_logo'); fd.append('image', e.target.files[0]);
    try {
      const d = await api('/api/admin/settings/image', { method: 'POST', form: fd });
      data.store_logo = d.image; $('#eStLogo').value = d.image; renderPaper(); toast('Logo uploaded', 'ok');
    } catch (err) { toast(err.message, 'error'); }
  });

  $('#invItemsBox').addEventListener('input', e => {
    if (e.target.dataset.itName != null) data.items[Number(e.target.dataset.itName)].name = e.target.value;
    if (e.target.dataset.itQty != null) data.items[Number(e.target.dataset.itQty)].qty = parseFloat(e.target.value) || 0;
    if (e.target.dataset.itPrice != null) data.items[Number(e.target.dataset.itPrice)].price = parseFloat(e.target.value) || 0;
    renderPaper();
  });
  $('#invItemsBox').addEventListener('click', e => {
    const d = e.target.closest('[data-it-del]');
    if (!d) return;
    if (data.items.length <= 1) return toast('Keep at least one item', 'error');
    data.items.splice(Number(d.dataset.itDel), 1);
    renderItemRows(); renderPaper();
  });
  $('#addItBtn').onclick = () => { data.items.push({ name: '', qty: 1, price: 0 }); renderItemRows(); renderPaper(); };
  $('#quickProdPick').onchange = e => {
    const pid = Number(e.target.value);
    const p = state.products.find(x => x.id === pid);
    if (p) {
      data.items.push({ name: p.name, qty: 1, price: p.price });
      renderItemRows(); renderPaper();
    }
    e.target.value = '';
  };

  $('#backInvBtn').onclick = () => { location.hash = '#invoices'; viewInvoices(tok, ''); };
  if ($('#dupInvBtn')) {
    $('#dupInvBtn').onclick = async () => {
      const copy = await api(`/api/admin/invoices/${data.id}/duplicate`, { method: 'POST' });
      toast(`Duplicated as ${copy.invoice_number}`, 'ok');
      renderInvoiceEditor(tok, copy);
    };
  }
  $('#saveInvBtn').onclick = async () => {
    try {
      const saved = await api(data.id ? `/api/admin/invoices/${data.id}` : '/api/admin/invoices', {
        method: data.id ? 'PUT' : 'POST', body: data
      });
      data = saved;
      $('#eInvNo').value = saved.invoice_number;
      toast(`Invoice ${saved.invoice_number} saved ♡`, 'ok');
      renderPaper();
    } catch (err) { toast(err.message, 'error'); }
  };
}

/* ---------- 6. returns & refunds ---------- */
async function viewReturns(tok) {
  const rows = await api('/api/admin/returns');
  if (stale(tok)) return;
  view.innerHTML = `
    <div class="table-wrap"><table>
      <thead><tr><th>ID</th><th>Order</th><th>Customer</th><th>Type &amp; Reason</th><th>Status</th><th>Refund</th><th></th></tr></thead>
      <tbody>${rows.length ? rows.map(r => `<tr>
        <td>#${r.id}</td>
        <td><strong>Order #${r.order_id}</strong><div class="muted">${money(r.order_total)}</div></td>
        <td>${esc(r.customer_name || r.username)}<div class="muted">${esc(r.customer_phone || '')}</div></td>
        <td class="wrap"><strong>${esc(r.request_type)}</strong>: ${esc(r.reason)}</td>
        <td><span class="badge ${r.status === 'Refunded' ? 'Delivered' : r.status === 'Rejected' ? 'Cancelled' : 'Pending'}">${esc(r.status)}</span></td>
        <td>${money(r.refund_amount)}<div class="muted">${esc(r.refund_status)}</div></td>
        <td class="actions"><button class="btn btn-sm" data-ret="${r.id}">Manage</button></td>
      </tr>`).join('') : '<tr><td colspan="7" class="empty">No return or exchange requests yet.</td></tr>'}</tbody>
    </table></div>`;

  view.onclick = e => {
    const b = e.target.closest('[data-ret]');
    if (!b) return;
    const r = rows.find(x => x.id === Number(b.dataset.ret));
    openModal(`Return / Exchange #${r.id} (Order #${r.order_id})`, `
      <p><strong>Reason:</strong> ${esc(r.reason)}</p>
      <div class="row2">
        <label>Request Status<select name="status">${['Requested', 'Approved', 'Picked Up', 'Exchanged', 'Refunded', 'Rejected'].map(s => `<option ${r.status === s ? 'selected' : ''}>${s}</option>`).join('')}</select></label>
        <label>Refund Status<select name="refund_status">${['Pending', 'Initiated', 'Completed', 'Not Applicable'].map(s => `<option ${r.refund_status === s ? 'selected' : ''}>${s}</option>`).join('')}</select></label>
      </div>
      <div class="row2">
        <label>Refund Amount (₹)<input type="number" step="0.01" min="0" name="refund_amount" value="${r.refund_amount || 0}"></label>
        <label>Refund Reference / UTR<input name="refund_ref" value="${esc(r.refund_ref || '')}"></label>
      </div>
      <label>Admin Notes<textarea name="admin_notes">${esc(r.admin_notes || '')}</textarea></label>`,
    {
      onSubmit: async f => {
        await api(`/api/admin/returns/${r.id}`, {
          method: 'PUT',
          body: {
            status: f.status.value, refund_status: f.refund_status.value,
            refund_amount: f.refund_amount.value, refund_ref: f.refund_ref.value, admin_notes: f.admin_notes.value,
          },
        });
        toast('Return updated ♡', 'ok'); navigate();
      },
    });
  };
}

/* ---------- 7. customers & segmentation ---------- */
async function viewCustomers(tok) {
  const [users, me] = await Promise.all([api('/api/admin/users'), api('/api/admin/me')]);
  if (stale(tok)) return;
  view.innerHTML = `
    <div class="toolbar">
      <input id="uSearch" type="search" placeholder="Search username, name, email…">
      <select id="uSeg">
        <option value="">All segments</option>
        <option value="VIP">VIP Buyers</option>
        <option value="Repeat">Repeat Buyers</option>
        <option value="New Buyer">New Buyers</option>
        <option value="Browser">Browsers (0 orders)</option>
        <option value="Birthday">Birthday This Month 🎀</option>
        <option value="Admin">Admins &amp; Staff</option>
      </select>
    </div>
    <div class="table-wrap"><table>
      <thead><tr><th>Customer</th><th>Segment / Role</th><th>Orders</th><th>Spent</th><th>Love Points</th><th></th></tr></thead>
      <tbody id="uBody"></tbody></table></div>`;
  const draw = () => {
    const q = $('#uSearch').value.trim().toLowerCase(), seg = $('#uSeg').value;
    const rows = users.filter(u => {
      if (q && !(u.username + ' ' + (u.full_name || '') + ' ' + (u.email || '')).toLowerCase().includes(q)) return false;
      if (seg === 'Birthday') return u.birthday_soon;
      if (seg && u.segment !== seg) return false;
      return true;
    });
    $('#uBody').innerHTML = rows.length ? rows.map(u => {
      const self = u.username === me.username;
      return `<tr>
        <td><strong>${esc(u.username)}</strong>${self ? ' <span class="muted">(you)</span>' : ''}${u.birthday_soon ? ' 🎀' : ''}
          <div class="muted">${esc(u.full_name || '')} ${esc(u.email || '')}</div></td>
        <td><span class="badge ${u.is_admin ? 'on' : 'Confirmed'}">${esc(u.is_admin ? u.role : u.segment)}</span></td>
        <td>${u.orders}</td><td>${money(u.spent)}</td>
        <td><strong>${u.loyalty_points || 0}</strong> pts</td>
        <td class="actions">
          <button class="btn btn-sm" data-act="pts" data-id="${u.id}">± Points</button>
          <button class="btn btn-sm" data-act="pw" data-id="${u.id}">Reset PW</button>
          ${self ? '' : `<button class="btn btn-sm" data-act="role" data-id="${u.id}">Role</button>
          <button class="btn btn-sm btn-danger" data-act="delete" data-id="${u.id}">Delete</button>`}
        </td></tr>`;
    }).join('') : '<tr><td colspan="6" class="empty">No users found.</td></tr>';
  };
  $('#uSearch').oninput = draw; $('#uSeg').onchange = draw; draw();

  view.onclick = async e => {
    const b = e.target.closest('[data-act]');
    if (!b) return;
    const u = users.find(x => x.id === Number(b.dataset.id));
    try {
      if (b.dataset.act === 'pts') {
        openModal(`Adjust Love Points – ${u.username}`, `
          <p>Current balance: <strong>${u.loyalty_points || 0} points</strong></p>
          <label>Points to add (use negative to deduct)<input name="delta" type="number" required value="50"></label>
          <label>Reason<input name="reason" value="Birthday / VIP Gift ♡"></label>`,
        { onSubmit: async f => {
          await api(`/api/admin/users/${u.id}`, { method: 'PUT', body: { loyalty_points_delta: f.delta.value, reason: f.reason.value } });
          toast('Points updated ♡', 'ok'); navigate();
        } });
      } else if (b.dataset.act === 'pw') {
        openModal(`Reset password – ${u.username}`, `
          <label>New password<input name="password" type="text" minlength="6" required autocomplete="off"></label>`,
        { onSubmit: async f => {
          await api(`/api/admin/users/${u.id}`, { method: 'PUT', body: { password: f.password.value } });
          toast('Password updated', 'ok');
        } });
      } else if (b.dataset.act === 'role') {
        openModal(`Role & Permissions – ${u.username}`, `
          <label>Role<select name="role">
            <option value="customer" ${!u.is_admin ? 'selected' : ''}>Customer</option>
            <option value="staff" ${u.is_admin && u.role === 'staff' ? 'selected' : ''}>Admin Staff (View &amp; Manage Orders/Products)</option>
            <option value="manager" ${u.is_admin && u.role === 'manager' ? 'selected' : ''}>Admin Manager (Delete &amp; Restore)</option>
            <option value="super_admin" ${u.is_admin && u.role === 'super_admin' ? 'selected' : ''}>Super Admin (Full Control)</option>
          </select></label>`,
        { onSubmit: async f => {
          const r = f.role.value;
          await api(`/api/admin/users/${u.id}`, { method: 'PUT', body: { is_admin: r !== 'customer' ? 1 : 0, role: r } });
          toast('Role updated', 'ok'); navigate();
        } });
      } else if (b.dataset.act === 'delete') {
        if (!confirm(`Delete user "${u.username}"?`)) return;
        await api(`/api/admin/users/${u.id}`, { method: 'DELETE' });
        toast('User deleted', 'ok'); navigate();
      }
    } catch (err) { toast(err.message, 'error'); }
  };
}

/* ---------- 8. marketing, coupons, loyalty, abandoned carts & broadcasts ---------- */
async function viewMarketing(tok) {
  const [coupons, carts, s] = await Promise.all([
    api('/api/admin/coupons'), api('/api/admin/abandoned-carts'), api('/api/admin/settings')
  ]);
  if (stale(tok)) return;
  view.innerHTML = `
    <div class="card">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
        <h3 style="margin:0;">Coupons &amp; Campaign Analytics</h3>
        <button class="btn btn-primary btn-sm" data-act="addCoupon">+ New Coupon</button>
      </div>
      <div class="table-wrap"><table>
        <thead><tr><th>Code</th><th>Discount</th><th>Min Order</th><th>Expiry</th><th>Uses</th><th>Status</th><th></th></tr></thead><tbody>
        ${coupons.length ? coupons.map(c => `<tr>
          <td><strong>${esc(c.code)}</strong>${c.first_order_only ? ' <span class="badge">1st Order</span>' : ''}</td>
          <td>${c.type === 'percent' ? c.value + '% off' : money(c.value) + ' off'}</td>
          <td>${c.min_order ? money(c.min_order) : '—'}</td>
          <td>${c.expires_at ? esc(c.expires_at) : 'No expiry'}</td>
          <td>${c.uses}${c.max_uses ? ' / ' + c.max_uses : ''}</td>
          <td><button class="badge ${c.active ? 'on' : 'off'}" data-act="toggleCoupon" data-id="${c.id}">${c.active ? 'Active' : 'Disabled'}</button></td>
          <td class="actions"><button class="btn btn-sm" data-act="editCoupon" data-id="${c.id}">Edit</button>
            <button class="btn btn-sm btn-danger" data-act="delCoupon" data-id="${c.id}">Delete</button></td>
        </tr>`).join('') : '<tr><td colspan="7" class="empty">No coupons yet.</td></tr>'}
      </tbody></table></div>
    </div>

    <div class="two-eq">
      <div class="card">
        <h3>Loyalty, Referrals &amp; Birthday Offers ♡</h3>
        <form id="loyForm">
          <label class="check"><input type="checkbox" name="loyalty_enabled" ${s.loyalty_enabled === '1' ? 'checked' : ''}>Enable Love Points loyalty program</label>
          <div class="row2">
            <label>Points per ₹100 spent<input type="number" name="points_per_100" value="${esc(s.points_per_100 || 5)}"></label>
            <label>1 Point Value (₹)<input type="number" step="0.1" name="point_value_inr" value="${esc(s.point_value_inr || 1)}"></label>
          </div>
          <div class="row2">
            <label>Referral Bonus (pts)<input type="number" name="referral_bonus_points" value="${esc(s.referral_bonus_points || 100)}"></label>
            <label>Birthday Offer (%)<input type="number" name="birthday_discount_percent" value="${esc(s.birthday_discount_percent || 15)}"></label>
          </div>
          <button class="btn btn-primary btn-sm" type="submit">Save Loyalty Settings</button>
        </form>
      </div>

      <div class="card">
        <h3>Broadcast Announcement / Birthday Gift 🎀</h3>
        <form id="bcForm">
          <label>Target Audience<select name="segment">
            <option value="all">All Customers</option>
            <option value="vip">VIP Buyers (₹5,000+)</option>
            <option value="birthday">Birthday This Month 🎀</option>
          </select></label>
          <label>Title<input name="title" required placeholder="e.g. New Pastel Collection Live ✿"></label>
          <label>Message<textarea name="message" rows="2" required placeholder="Use code BLUSH10 for 10% off today!"></textarea></label>
          <button class="btn btn-primary btn-sm" type="submit">Send Notification ♡</button>
        </form>
      </div>
    </div>

    <div class="card">
      <h3>Abandoned Carts &amp; Recovery Reminders</h3>
      <div class="table-wrap"><table>
        <thead><tr><th>Customer</th><th>Bag Value</th><th>Items</th><th>Updated</th><th>Last Reminder</th><th></th></tr></thead>
        <tbody>${carts.length ? carts.map(c => {
          const ph = String(c.phone || '').replace(/\D/g, '');
          const wa = ph ? `https://wa.me/${ph.length === 10 ? '91' + ph : ph}?text=${encodeURIComponent('Hi ' + (c.full_name || c.username) + ' ♡ Your blush bag at Elegance By Saba is waiting for you!')}` : '';
          return `<tr>
            <td><strong>${esc(c.username)}</strong><div class="muted">${esc(c.email || c.phone || '')}</div></td>
            <td><strong>${money(c.cart_value)}</strong></td>
            <td class="wrap">${(c.items || []).map(i => `${esc(i.name)} ×${i.qty}`).join(', ')}</td>
            <td>${fmtDate(c.updated_at)}</td>
            <td>${c.reminder_sent_at ? fmtDate(c.reminder_sent_at) : '<span class="muted">Not sent</span>'}</td>
            <td class="actions">
              <button class="btn btn-sm btn-primary" data-remind="${c.id}">🔔 Send Reminder</button>
              ${wa ? `<a class="btn btn-sm" style="background:#25d366;color:#fff;border-color:#25d366;" target="_blank" rel="noopener" href="${wa}">WhatsApp</a>` : ''}
            </td>
          </tr>`;
        }).join('') : '<tr><td colspan="6" class="empty">No abandoned carts right now 🎉</td></tr>'}</tbody>
      </table></div>
    </div>`;

  $('#loyForm').onsubmit = async e => {
    e.preventDefault(); const f = e.target;
    await api('/api/admin/settings', { method: 'PUT', body: {
      loyalty_enabled: f.loyalty_enabled.checked ? '1' : '0',
      points_per_100: f.points_per_100.value, point_value_inr: f.point_value_inr.value,
      referral_bonus_points: f.referral_bonus_points.value, birthday_discount_percent: f.birthday_discount_percent.value,
    } });
    toast('Loyalty settings saved ♡', 'ok');
  };
  $('#bcForm').onsubmit = async e => {
    e.preventDefault(); const f = e.target;
    const d = await api('/api/admin/notifications/broadcast', { method: 'POST', body: { segment: f.segment.value, title: f.title.value, message: f.message.value } });
    toast(d.message, 'ok'); f.reset();
  };

  view.onclick = async e => {
    const rb = e.target.closest('[data-remind]');
    if (rb) {
      const d = await api(`/api/admin/abandoned-carts/${rb.dataset.remind}/remind`, { method: 'POST' });
      toast(d.message, 'ok'); navigate(); return;
    }
    const b = e.target.closest('[data-act]');
    if (!b) return;
    const c = coupons.find(x => x.id === Number(b.dataset.id));
    if (b.dataset.act === 'addCoupon') couponModal(null);
    else if (b.dataset.act === 'editCoupon') couponModal(c);
    else if (b.dataset.act === 'toggleCoupon') { await api(`/api/admin/coupons/${c.id}`, { method: 'PUT', body: { active: c.active ? 0 : 1 } }); navigate(); }
    else if (b.dataset.act === 'delCoupon') { if (confirm(`Delete ${c.code}?`)) { await api(`/api/admin/coupons/${c.id}`, { method: 'DELETE' }); navigate(); } }
  };
}

function couponModal(c) {
  openModal(c ? 'Edit coupon' : 'New coupon', `
    <label>Code<input name="code" required maxlength="20" style="text-transform:uppercase" value="${esc(c?.code)}" placeholder="e.g. BLUSH15"></label>
    <div class="row2">
      <label>Type<select name="type"><option value="percent" ${!c || c.type === 'percent' ? 'selected' : ''}>Percent (%)</option><option value="flat" ${c && c.type === 'flat' ? 'selected' : ''}>Flat amount (₹)</option></select></label>
      <label>Value<input name="value" type="number" min="1" step="0.01" required value="${c ? c.value : ''}"></label>
    </div>
    <div class="row3">
      <label>Min order (₹)<input name="min_order" type="number" min="0" step="1" value="${c ? c.min_order : 0}"></label>
      <label>Max uses<input name="max_uses" type="number" min="1" step="1" value="${c && c.max_uses ? c.max_uses : ''}"></label>
      <label>Expires on<input name="expires_at" type="date" value="${esc(c?.expires_at || '')}"></label>
    </div>
    <label>Description<input name="description" value="${esc(c?.description || '')}" placeholder="Shown in analytics"></label>
    <label class="check"><input type="checkbox" name="first_order_only" ${c && c.first_order_only ? 'checked' : ''}>First order only</label>
    <label class="check"><input type="checkbox" name="active" ${!c || c.active ? 'checked' : ''}>Active</label>`,
  {
    onSubmit: async f => {
      await api(c ? `/api/admin/coupons/${c.id}` : '/api/admin/coupons', {
        method: c ? 'PUT' : 'POST',
        body: {
          code: f.code.value, type: f.type.value, value: f.value.value, min_order: f.min_order.value,
          max_uses: f.max_uses.value, expires_at: f.expires_at.value, description: f.description.value,
          first_order_only: f.first_order_only.checked ? 1 : 0, active: f.active.checked ? 1 : 0,
        },
      });
      toast(c ? 'Coupon updated' : 'Coupon created', 'ok'); navigate();
    },
  });
}

/* ---------- 9. shipping & couriers ---------- */
async function viewShipping(tok) {
  const [s, partners] = await Promise.all([api('/api/admin/settings'), api('/api/admin/shipping-partners')]);
  if (stale(tok)) return;
  view.innerHTML = `
    <div class="card"><h3>Delivery Charges &amp; Free Shipping</h3>
      <form id="shipCfgForm" class="row2">
        <label>Standard Shipping Fee (₹)<input type="number" min="0" step="1" name="shipping_fee" value="${esc(s.shipping_fee || 99)}"></label>
        <label>Free Shipping Above (₹, 0 = never free)<input type="number" min="0" step="1" name="free_shipping_min" value="${esc(s.free_shipping_min || 1999)}"></label>
        <div><button class="btn btn-primary" type="submit">Save Delivery Rules</button></div>
      </form>
    </div>
    <div class="card">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;">
        <h3 style="margin:0;">Shipping Partners (Couriers)</h3>
        <button class="btn btn-primary btn-sm" id="addPartnerBtn">+ Add Partner</button>
      </div>
      <div class="table-wrap"><table>
        <thead><tr><th>Partner</th><th>Tracking URL Template</th><th>Contact</th><th></th></tr></thead>
        <tbody>${partners.map(p => `<tr>
          <td><strong>${esc(p.name)}</strong></td>
          <td class="wrap"><code>${esc(p.tracking_url_template || '—')}</code></td>
          <td>${esc(p.contact_phone || '—')}</td>
          <td class="actions"><button class="btn btn-sm btn-danger" data-delsp="${p.id}">Remove</button></td>
        </tr>`).join('')}</tbody>
      </table></div>
    </div>`;

  $('#shipCfgForm').onsubmit = async e => {
    e.preventDefault();
    await api('/api/admin/settings', { method: 'PUT', body: { shipping_fee: e.target.shipping_fee.value, free_shipping_min: e.target.free_shipping_min.value } });
    toast('Delivery charges saved ♡', 'ok');
  };
  $('#addPartnerBtn').onclick = () => openModal('Add Shipping Partner', `
    <label>Courier Name<input name="name" required placeholder="e.g. Shiprocket / Xpressbees"></label>
    <label>Tracking URL Template<input name="tracking_url_template" placeholder="https://track.com/{tracking}"><span class="hint">Use <code>{tracking}</code> where tracking ID goes.</span></label>
    <label>Contact Phone<input name="contact_phone"></label>`,
  { onSubmit: async f => {
    await api('/api/admin/shipping-partners', { method: 'POST', body: { name: f.name.value, tracking_url_template: f.tracking_url_template.value, contact_phone: f.contact_phone.value } });
    toast('Partner added', 'ok'); navigate();
  } });
  view.onclick = async e => {
    const b = e.target.closest('[data-delsp]');
    if (b && confirm('Remove this courier?')) { await api(`/api/admin/shipping-partners/${b.dataset.delsp}`, { method: 'DELETE' }); navigate(); }
  };
}

/* ---------- 10. site content, payments, theme, popup, google, safety, account ---------- */
const SITE_FIELDS = [
  ['Branding & Invoice Defaults', [
    ['store_name', 'Store name', 'text'], ['accent_color', 'Accent colour', 'color'],
    ['store_gstin', 'Store GSTIN (optional, for invoices)', 'text'],
    ['invoice_prefix', 'Invoice prefix', 'text', 'INV'],
    ['invoice_default_gst', 'Default GST (%)', 'text', '5'],
    ['invoice_default_notes', 'Default invoice notes', 'textarea'],
    ['invoice_default_terms', 'Default invoice terms', 'textarea'],
  ]],
  ['Announcement bar', [['announcement_enabled', 'Show announcement bar', 'bool'], ['announcement_text', 'Announcement text', 'text']]],
  ['Homepage hero', [['hero_badge', 'Small badge', 'text'], ['hero_title', 'Headline', 'text'], ['hero_text', 'Description', 'textarea'],
    ['hero_button_text', 'Button text', 'text'], ['hero_button_link', 'Button link', 'text']]],
  ['Featured & Bestsellers', [['featured_title', 'Arrivals title', 'text'], ['featured_subtitle', 'Arrivals subtitle', 'text'],
    ['bestseller_title', 'Bestsellers title', 'text'], ['bestseller_subtitle', 'Bestsellers subtitle', 'text']]],
  ['Contact & footer', [['contact_email', 'Email', 'text'], ['contact_phone', 'Phone / WhatsApp', 'text'], ['contact_address', 'Address', 'textarea'],
    ['instagram_url', 'Instagram link', 'text'], ['facebook_url', 'Facebook link', 'text'], ['footer_text', 'Footer text', 'text']]],
  ['Store status', [['orders_enabled', 'Accept new orders', 'bool']]],
];

async function viewSite(tok) {
  const s = await api('/api/admin/settings');
  if (stale(tok)) return;
  const field = ([key, label, type, ph]) => {
    const v = s[key] ?? '';
    if (type === 'bool') return `<label class="check"><input type="checkbox" name="${key}" ${v === '1' ? 'checked' : ''}>${esc(label)}</label>`;
    if (type === 'textarea') return `<label>${esc(label)}<textarea name="${key}" maxlength="1000">${esc(v)}</textarea></label>`;
    if (type === 'color') return `<label>${esc(label)}<input type="color" name="${key}" value="${esc(v)}" style="max-width:120px"></label>`;
    return `<label>${esc(label)}<input type="text" name="${key}" maxlength="1000" value="${esc(v)}" ${ph ? `placeholder="${esc(ph)}"` : ''}></label>`;
  };
  view.innerHTML = `<form id="siteForm">
    ${SITE_FIELDS.map(([title, fields]) => `
      <div class="card"><h3>${esc(title)}</h3>
        ${fields.map(field).join('')}
        ${title === 'Homepage hero' ? `
          <label>Hero image<input type="file" id="heroFile" accept="image/png,image/jpeg,image/gif,image/webp"></label>
          <img id="heroPrev" class="preview hero ${s.hero_image ? '' : 'hidden'}" src="${esc(s.hero_image || PLACEHOLDER)}" alt="">
          <button type="button" class="btn btn-sm btn-danger" id="heroRemove" style="margin-top:10px" ${s.hero_image ? '' : 'hidden'}>Remove hero image</button>` : ''}
      </div>`).join('')}
    <button class="btn btn-primary" type="submit">Save changes ♡</button>
    <a class="btn" href="/" target="_blank" rel="noopener">Preview store ↗</a>
  </form>`;
  const form = $('#siteForm');
  form.addEventListener('submit', async e => {
    e.preventDefault();
    const body = {};
    SITE_FIELDS.forEach(([, fields]) => fields.forEach(([key, , type]) => {
      body[key] = type === 'bool' ? (form.elements[key].checked ? '1' : '0') : form.elements[key].value;
    }));
    await api('/api/admin/settings', { method: 'PUT', body });
    $('#brandName').textContent = body.store_name;
    toast('Site content saved ♡', 'ok');
  });
  $('#heroFile').addEventListener('change', async e => {
    if (!e.target.files.length) return;
    const fd = new FormData(); fd.append('image', e.target.files[0]);
    const d = await api('/api/admin/settings/image', { method: 'POST', form: fd });
    $('#heroPrev').src = d.image; $('#heroPrev').classList.remove('hidden'); $('#heroRemove').hidden = false;
    toast('Hero image updated', 'ok'); e.target.value = '';
  });
  $('#heroRemove').addEventListener('click', async () => {
    await api('/api/admin/settings', { method: 'PUT', body: { hero_image: '' } });
    $('#heroPrev').classList.add('hidden'); $('#heroRemove').hidden = true; toast('Hero image removed', 'ok');
  });
}

function upiLink(s, amount, note) {
  const q = new URLSearchParams({ pa: s.upi_id, pn: s.upi_name || s.store_name || 'Store', cu: 'INR' });
  if (amount) q.set('am', Number(amount).toFixed(2));
  if (note) q.set('tn', note);
  return 'upi://pay?' + q.toString().replace(/\+/g, '%20');
}
async function viewPayments(tok) {
  const s = await api('/api/admin/settings');
  if (stale(tok)) return;
  view.innerHTML = `<form id="payForm">
    <div class="card"><h3>Payment methods</h3>
      <label class="check"><input type="checkbox" name="cod_enabled" ${s.cod_enabled === '1' ? 'checked' : ''}>Cash on Delivery</label>
      <label class="check"><input type="checkbox" name="upi_enabled" ${s.upi_enabled === '1' ? 'checked' : ''}>Online payment by UPI / QR scan</label>
    </div>
    <div class="card"><h3>Your UPI details</h3>
      <label>UPI ID<input type="text" name="upi_id" value="${esc(s.upi_id)}" placeholder="yourshop@okaxis" maxlength="100"></label>
      <label>Payee name<input type="text" name="upi_name" value="${esc(s.upi_name)}" placeholder="${esc(s.store_name)}" maxlength="60"></label>
      <label>Instruction for customers<textarea name="upi_note" maxlength="300">${esc(s.upi_note)}</textarea></label>
      <div id="qrPreview" style="margin:8px 0"></div>
    </div>
    <div class="card"><h3>Or use your own QR image</h3>
      <input type="file" id="qrFile" accept="image/png,image/jpeg,image/webp">
      <img id="qrImg" class="preview ${s.upi_qr_image ? '' : 'hidden'}" src="${esc(s.upi_qr_image || PLACEHOLDER)}" alt="" style="max-width:220px">
      <button type="button" class="btn btn-sm btn-danger" id="qrRemove" style="margin-top:10px" ${s.upi_qr_image ? '' : 'hidden'}>Remove my QR image</button>
    </div>
    <div class="card"><h3>WhatsApp</h3>
      <label>WhatsApp number (digits with country code)<input type="text" name="whatsapp_number" value="${esc(s.whatsapp_number)}" placeholder="919876543210" maxlength="20"></label>
    </div>
    <button class="btn btn-primary" type="submit">Save payment settings</button>
  </form>`;
  const form = $('#payForm');
  const drawQr = () => {
    const box = $('#qrPreview'); box.innerHTML = '';
    const id = form.upi_id.value.trim();
    if (!id || typeof QRCode === 'undefined') return;
    box.innerHTML = '<div class="muted" style="margin-bottom:6px">Preview (₹1 test):</div><div id="qrBox"></div>';
    new QRCode($('#qrBox'), { text: upiLink({ upi_id: id, upi_name: form.upi_name.value || s.store_name }, 1, 'Test'), width: 170, height: 170 });
  };
  form.upi_id.addEventListener('input', debounce(drawQr, 400)); form.upi_name.addEventListener('input', debounce(drawQr, 400)); drawQr();
  form.addEventListener('submit', async e => {
    e.preventDefault();
    const body = { cod_enabled: form.cod_enabled.checked ? '1' : '0', upi_enabled: form.upi_enabled.checked ? '1' : '0',
      upi_id: form.upi_id.value.trim(), upi_name: form.upi_name.value.trim(), upi_note: form.upi_note.value,
      whatsapp_number: form.whatsapp_number.value };
    if (body.cod_enabled === '0' && body.upi_enabled === '0') return toast('Keep at least one payment method on', 'error');
    await api('/api/admin/settings', { method: 'PUT', body }); toast('Payment settings saved', 'ok');
  });
  $('#qrFile').addEventListener('change', async e => {
    if (!e.target.files.length) return;
    const fd = new FormData(); fd.append('image', e.target.files[0]);
    const d = await api('/api/admin/settings/qr', { method: 'POST', form: fd });
    s.upi_qr_image = d.image; $('#qrImg').src = d.image; $('#qrImg').classList.remove('hidden'); $('#qrRemove').hidden = false;
    toast('QR image saved', 'ok'); e.target.value = '';
  });
  $('#qrRemove').addEventListener('click', async () => {
    await api('/api/admin/settings', { method: 'PUT', body: { upi_qr_image: '' } });
    s.upi_qr_image = ''; $('#qrImg').classList.add('hidden'); $('#qrRemove').hidden = true; toast('QR removed', 'ok');
  });
}

async function viewAccount(tok) {
  const me = await api('/api/admin/me');
  if (stale(tok)) return;
  view.innerHTML = `<div class="card" style="max-width:520px"><h3>Change login details</h3>
    <p class="muted">Signed in as <strong>${esc(me.username)}</strong> (${esc(me.role)}).</p>
    <form id="credForm" autocomplete="off">
      <label>Current password<input type="password" name="current_password" required></label>
      <label>New username<input type="text" name="new_username" minlength="3" maxlength="40"></label>
      <label>New password<input type="password" name="new_password" minlength="8"></label>
      <label>Confirm new password<input type="password" name="confirm"></label>
      <button class="btn btn-primary" type="submit">Update</button>
    </form></div>`;
  $('#credForm').addEventListener('submit', async e => {
    e.preventDefault(); const f = e.target;
    if (f.new_password.value !== f.confirm.value) return toast('New passwords do not match', 'error');
    await api('/api/admin/credentials', { method: 'POST', body: { current_password: f.current_password.value, new_username: f.new_username.value, new_password: f.new_password.value } });
    toast('Credentials updated', 'ok'); f.reset(); navigate();
  });
}

const FONT_OPTS = ['Cormorant Garamond', 'Playfair Display', 'Lora', 'Poppins', 'Montserrat', 'Inter', 'DM Sans', 'Nunito', 'Raleway', 'Space Grotesk'];
const BG_OPTS = [['gradient', 'Pastel gradient (recommended)'], ['color', 'Plain colour'], ['image', 'Picture (can be blurred)']];
const FREQ_OPTS = [['session', 'Once per visit'], ['daily', 'Once a day'], ['once', 'Only once per person'], ['always', 'Every page load']];

async function shrinkImage(file, max = 2400) {
  if (!file || !/^image\/(jpeg|png|webp)$/.test(file.type) || file.size < 2.5 * 1024 * 1024) return file;
  try {
    const bmp = await createImageBitmap(file);
    const k = Math.min(1, max / Math.max(bmp.width, bmp.height));
    const c = document.createElement('canvas'); c.width = Math.round(bmp.width * k); c.height = Math.round(bmp.height * k);
    c.getContext('2d').drawImage(bmp, 0, 0, c.width, c.height);
    const blob = await new Promise(r => c.toBlob(r, 'image/jpeg', 0.86));
    return blob ? new File([blob], 'image.jpg', { type: 'image/jpeg' }) : file;
  } catch (_) { return file; }
}

function fieldHtml(f, s) {
  const v = s[f.k] ?? '';
  const sh = f.show ? ` data-show="${f.show}"` : '';
  const hint = f.hint ? `<span class="hint">${f.hint}</span>` : '';
  const ph = f.ph ? ` placeholder="${esc(f.ph)}"` : '';
  switch (f.type) {
    case 'bool': return `<label class="check"${sh}><input type="checkbox" name="${f.k}" ${v === '1' ? 'checked' : ''}>${esc(f.label)}</label>`;
    case 'textarea': return `<label${sh}>${esc(f.label)}<textarea name="${f.k}" maxlength="${f.max || 1000}" rows="${f.rows || 3}"${ph}>${esc(v)}</textarea>${hint}</label>`;
    case 'color': return `<label${sh}>${esc(f.label)}<input type="color" name="${f.k}" value="${esc(v || '#ffffff')}" style="max-width:120px">${hint}</label>`;
    case 'select': return `<label${sh}>${esc(f.label)}<select name="${f.k}">${f.opts.map(o => { const [val, lab] = Array.isArray(o) ? o : [o, o]; return `<option value="${esc(val)}" ${val === v ? 'selected' : ''}>${esc(lab)}</option>`; }).join('')}</select>${hint}</label>`;
    case 'range': return `<label${sh}>${esc(f.label)}: <b class="rv">${esc(v)}${f.unit || ''}</b><input type="range" name="${f.k}" min="${f.min}" max="${f.max}" value="${esc(v)}" data-unit="${f.unit || ''}">${hint}</label>`;
    case 'image': return `<div class="imgfield" data-key="${f.k}"${sh}><label>${esc(f.label)}<input type="file" accept="image/png,image/jpeg,image/gif,image/webp">${hint}</label>
        <img class="preview hero ${v ? '' : 'hidden'}" src="${esc(v || PLACEHOLDER)}" alt="">
        <button type="button" class="btn btn-sm btn-danger" ${v ? '' : 'hidden'} style="margin-top:10px">Remove picture</button></div>`;
    case 'date': return `<label${sh}>${esc(f.label)}<input type="date" name="${f.k}" value="${esc(v)}" style="max-width:200px">${hint}</label>`;
    case 'number': return `<label${sh}>${esc(f.label)}<input type="number" name="${f.k}" min="${f.min ?? 0}" max="${f.max ?? 999}" value="${esc(v)}" style="max-width:140px">${hint}</label>`;
    default: return `<label${sh}>${esc(f.label)}<input type="text" name="${f.k}" maxlength="${f.max || 1000}" value="${esc(v)}"${ph}>${hint}</label>`;
  }
}

async function settingsPage(tok, cfg) {
  const s = await api('/api/admin/settings');
  if (stale(tok)) return;
  const imgs = {};
  cfg.sections.forEach(sec => sec.fields.forEach(f => { if (f.type === 'image') imgs[f.k] = s[f.k] || ''; }));
  view.innerHTML = `${cfg.top ? cfg.top(s) : ''}
    <form id="sf">${cfg.sections.map(sec => `<div class="card"><h3>${esc(sec.title)}</h3>
        ${sec.intro ? `<p class="hint" style="margin:-6px 0 14px;font-size:13.5px">${sec.intro}</p>` : ''}
        ${sec.fields.map(f => fieldHtml(f, s)).join('')}</div>`).join('')}
      <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center">
        <button class="btn btn-primary" type="submit">Save changes ♡</button>${cfg.actions || ''}
      </div>
    </form>`;
  const form = $('#sf');
  const refreshVisibility = () => form.querySelectorAll('[data-show]').forEach(el => {
    const [name, val] = el.dataset.show.split('=');
    el.style.display = form.elements[name] && form.elements[name].value === val ? '' : 'none';
  });
  form.addEventListener('input', e => {
    if (e.target.type === 'range') { const b = e.target.parentElement.querySelector('.rv'); if (b) b.textContent = e.target.value + (e.target.dataset.unit || ''); }
    refreshVisibility();
  });
  refreshVisibility();

  form.querySelectorAll('.imgfield').forEach(box => {
    const key = box.dataset.key, img = $('img', box), rm = $('button', box);
    $('input[type=file]', box).addEventListener('change', async e => {
      if (!e.target.files.length) return;
      const fd = new FormData(); fd.append('field', key); fd.append('image', await shrinkImage(e.target.files[0]));
      const d = await api('/api/admin/settings/image', { method: 'POST', form: fd });
      imgs[key] = d.image; delete img.dataset.fb; img.src = d.image; img.classList.remove('hidden'); rm.hidden = false;
      toast('Picture saved', 'ok'); e.target.value = '';
    });
    rm.addEventListener('click', async () => {
      await api('/api/admin/settings', { method: 'PUT', body: { [key]: '' } });
      imgs[key] = ''; img.classList.add('hidden'); rm.hidden = true; toast('Picture removed', 'ok');
    });
  });

  form.addEventListener('submit', async e => {
    e.preventDefault();
    const body = {};
    [...form.elements].forEach(el => { if (el.name) body[el.name] = el.type === 'checkbox' ? (el.checked ? '1' : '0') : el.value; });
    const d = await api('/api/admin/settings', { method: 'PUT', body });
    toast(d.message === 'Nothing changed' ? 'Nothing changed' : 'Saved permanently ✓', 'ok');
  });
  if (cfg.onReady) cfg.onReady({ form, imgs, s });
}

const PRESETS = {
  'Blush & Cream ♡': { bg_mode: 'gradient', bg_color: '#fffaf7', bg_color2: '#fbe8ef', accent_color: '#b84c6b', glass_ui: '1', card_radius: '18', font_heading: 'Cormorant Garamond', font_body: 'Inter' },
  'Lavender Dream': { bg_mode: 'gradient', bg_color: '#fdf6ff', bg_color2: '#e9defc', accent_color: '#845ec2', glass_ui: '1', card_radius: '22', font_heading: 'Cormorant Garamond', font_body: 'Poppins' },
  'Peach & Sage': { bg_mode: 'gradient', bg_color: '#fff8f3', bg_color2: '#e4f0e8', accent_color: '#c96f55', glass_ui: '1', card_radius: '20', font_heading: 'Playfair Display', font_body: 'Inter' },
  'Classic Ivory': { bg_mode: 'color', bg_color: '#faf7f2', accent_color: '#94344d', glass_ui: '0', card_radius: '14', font_heading: 'Playfair Display', font_body: 'Inter' },
};

function viewTheme(tok) {
  return settingsPage(tok, {
    top: () => `<div class="card"><h3>Live preview</h3>
      <div class="tp" id="tp"><div class="tp-bg" id="tpBg"></div><div class="tp-ov" id="tpOv"></div>
        <div class="tp-ui"><div class="tp-nav" id="tpNav">Elegance By Saba ♡</div>
          <div class="tp-card" id="tpCard"><b id="tpH">Elegance Woven in Blush &amp; Grace</b><p id="tpP">Soft rounded cards, gentle shadows &amp; Cormorant Garamond.</p><span class="tp-btn" id="tpBtn">Shop now</span></div></div></div>
      <div style="display:flex;gap:8px;flex-wrap:wrap">${Object.keys(PRESETS).map(n => `<button type="button" class="btn btn-sm" data-preset="${esc(n)}">${esc(n)}</button>`).join('')}</div></div>`,
    sections: [
      { title: 'Colours, fonts & 3D motion', fields: [
        { k: 'accent_color', label: 'Main colour', type: 'color' },
        { k: 'font_heading', label: 'Heading font', type: 'select', opts: FONT_OPTS },
        { k: 'font_body', label: 'Text font', type: 'select', opts: FONT_OPTS },
        { k: 'card_radius', label: 'Card roundness', type: 'range', min: 0, max: 32, unit: 'px' },
        { k: 'enable_3d_effects', label: 'Enable 3D parallax scrolling & floating cards', type: 'bool' }] },
      { title: 'Website background', fields: [
        { k: 'bg_mode', label: 'Background type', type: 'select', opts: BG_OPTS },
        { k: 'bg_color', label: 'Base colour (Vanilla Cream)', type: 'color' },
        { k: 'bg_color2', label: 'Second colour (Blush Pink)', type: 'color', show: 'bg_mode=gradient' },
        { k: 'bg_image', label: 'Background picture', type: 'image', show: 'bg_mode=image' },
        { k: 'bg_blur', label: 'Blur', type: 'range', min: 0, max: 40, unit: 'px', show: 'bg_mode=image' },
        { k: 'bg_overlay', label: 'Colour wash', type: 'range', min: 0, max: 95, unit: '%', show: 'bg_mode=image' },
        { k: 'glass_ui', label: 'Frosted-glass cards & header', type: 'bool' }] },
      { title: 'Advanced CSS', fields: [{ k: 'custom_css', label: 'Extra CSS', type: 'textarea', rows: 4, max: 4000 }] },
    ],
    actions: '<a class="btn" href="/" target="_blank" rel="noopener">Preview store ↗</a>',
    onReady: ({ form, imgs }) => {
      const f = form.elements, $$ = id => document.getElementById(id);
      const upd = () => {
        const mode = f.bg_mode.value, c1 = f.bg_color.value, c2 = f.bg_color2.value;
        $$('tpBg').style.cssText = mode === 'gradient' ? `background:linear-gradient(135deg,${c1},${c2})` : `background:${c1}`;
        const glass = f.glass_ui.checked, r = f.card_radius.value + 'px';
        $$('tpNav').style.cssText = glass ? 'background:rgba(255,255,255,.55);backdrop-filter:blur(8px)' : `background:${c1}`;
        $$('tpCard').style.cssText = (glass ? 'background:rgba(255,255,255,.72);' : 'background:#fff;') + `border-radius:${r}`;
        $$('tpBtn').style.cssText = `background:${f.accent_color.value};border-radius:${f.card_radius.value * 2}px`;
      };
      form.addEventListener('input', upd); form.addEventListener('change', upd); upd();
      document.querySelectorAll('[data-preset]').forEach(b => b.addEventListener('click', () => {
        Object.entries(PRESETS[b.dataset.preset]).forEach(([k, v]) => { if (f[k].type === 'checkbox') f[k].checked = v === '1'; else f[k].value = v; });
        form.dispatchEvent(new Event('input', { bubbles: true })); toast('Preset applied – click Save changes');
      }));
    },
  });
}

function viewPopup(tok) {
  return settingsPage(tok, {
    sections: [
      { title: 'Offer popup', fields: [
        { k: 'popup_enabled', label: 'Show offer popup', type: 'bool' },
        { k: 'popup_title', label: 'Headline', type: 'text', max: 80 },
        { k: 'popup_text', label: 'Message', type: 'textarea', max: 600 },
        { k: 'popup_image', label: 'Banner picture', type: 'image' },
        { k: 'popup_code', label: 'Coupon code', type: 'text', max: 40 },
        { k: 'popup_button_text', label: 'Button text', type: 'text', max: 40 },
        { k: 'popup_button_link', label: 'Button link', type: 'text' },
        { k: 'popup_delay', label: 'Delay (seconds)', type: 'number', min: 0, max: 60 },
        { k: 'popup_frequency', label: 'Frequency', type: 'select', opts: FREQ_OPTS },
        { k: 'popup_end_date', label: 'End date', type: 'date' }] },
    ],
    actions: '<a class="btn" href="/?popup=preview" target="_blank" rel="noopener">Preview popup ↗</a>',
  });
}

function viewGoogle(tok) {
  return settingsPage(tok, {
    sections: [
      { title: 'SEO & Search Console', fields: [
        { k: 'site_url', label: 'Website URL', type: 'text' },
        { k: 'seo_title', label: 'Homepage SEO title', type: 'text', max: 70 },
        { k: 'seo_description', label: 'SEO description', type: 'textarea', max: 300 },
        { k: 'seo_keywords', label: 'Keywords', type: 'text', max: 300 },
        { k: 'og_image', label: 'Share image', type: 'image' },
        { k: 'google_site_verification', label: 'Verification tag', type: 'text', max: 400 },
        { k: 'google_client_id', label: 'Google Client ID (OAuth)', type: 'text' },
        { k: 'google_analytics_id', label: 'Google Analytics ID', type: 'text' }] },
    ],
  });
}

async function viewSafety(tok) {
  const [h, backups, audits, errs] = await Promise.all([
    api('/api/admin/health'), api('/api/admin/backups'),
    api('/api/admin/audit-logs'), api('/api/admin/error-logs')
  ]);
  if (stale(tok)) return;
  view.innerHTML = `
    <div class="card"><h3>Database Status &amp; Backups</h3>
      <p>${h.persistent ? `<span class="pill" style="background:#e6f4ea;color:#1e6b34">● Permanent storage</span>` : `<span class="pill" style="background:#fde8e6;color:#a32517">● TEMPORARY</span>`} &nbsp; ${esc(h.database)}</p>
      <div class="cards" style="margin-top:12px">
        <div class="stat"><div class="label">Products</div><div class="value">${h.products}</div></div>
        <div class="stat"><div class="label">Orders</div><div class="value">${h.orders}</div></div>
        <div class="stat"><div class="label">Invoices</div><div class="value">${h.invoices || 0}</div></div>
        <div class="stat"><div class="label">Customers</div><div class="value">${h.customers}</div></div>
      </div>
      <div style="display:flex;gap:12px;flex-wrap:wrap;align-items:center;">
        <a class="btn btn-primary" href="/api/admin/export/full.json">⬇ Export Full Backup (.json)</a>
        <label class="btn" style="margin:0;cursor:pointer;">⬆ Restore JSON Backup<input type="file" id="restoreJsonFile" accept=".json,application/json" style="display:none;"></label>
      </div>
    </div>

    <div class="two-eq">
      <div class="card"><h3>Settings Undo History</h3>
        ${backups.length ? `<ul class="list">${backups.slice(0, 12).map(b => `<li><span><b>#${b.id}</b> · ${esc(fmtDate(b.created_at))}<br><small class="muted">${esc(b.reason || '')}</small></span><button class="btn btn-sm" data-restore="${b.id}">Restore</button></li>`).join('')}</ul>` : '<p class="muted">No changes saved yet.</p>'}
      </div>
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
          <h3 style="margin:0;">Error Monitoring</h3>
          ${errs.length ? `<button class="btn btn-sm btn-danger" id="clrErrBtn">Clear</button>` : ''}
        </div>
        ${errs.length ? `<ul class="list" style="max-height:280px;overflow:auto;">${errs.map(er => `<li><span class="wrap"><b>${esc(er.method)} ${esc(er.path)}</b><br><small class="low">${esc(er.error)}</small></span><small class="muted">${esc(fmtDate(er.created_at))}</small></li>`).join('')}</ul>` : '<p class="muted">No server errors logged 🎉</p>'}
      </div>
    </div>

    <div class="card"><h3>Admin Audit Logs</h3>
      <div class="table-wrap" style="max-height:320px;overflow:auto;"><table>
        <thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Target</th><th>Details</th><th>IP</th></tr></thead>
        <tbody>${audits.length ? audits.map(a => `<tr>
          <td>${fmtDate(a.created_at)}</td><td><strong>${esc(a.actor)}</strong></td>
          <td><code>${esc(a.action)}</code></td><td>${esc(a.target_type)} ${esc(a.target_id)}</td>
          <td class="wrap">${esc(a.details)}</td><td><small class="muted">${esc(a.ip)}</small></td>
        </tr>`).join('') : '<tr><td colspan="6" class="empty">No audit entries yet.</td></tr>'}</tbody>
      </table></div>
    </div>`;

  $('#restoreJsonFile').onchange = async e => {
    const file = e.target.files[0]; if (!file) return;
    if (!confirm('Restore settings, categories & shipping partners from this JSON file?')) return;
    try {
      const json = JSON.parse(await file.text());
      const d = await api('/api/admin/import/full.json', { method: 'POST', body: json });
      toast(d.message, 'ok'); navigate();
    } catch (err) { toast(err.message || 'Invalid JSON file', 'error'); }
  };
  if ($('#clrErrBtn')) $('#clrErrBtn').onclick = async () => { await api('/api/admin/error-logs', { method: 'DELETE' }); navigate(); };
  view.onclick = async e => {
    const id = e.target.dataset && e.target.dataset.restore;
    if (!id) return;
    if (!confirm('Restore settings to backup #' + id + '?')) return;
    await api(`/api/admin/backups/${id}/restore`, { method: 'POST' });
    toast('Settings restored', 'ok'); navigate();
  };
}

let storageChecked = false;
async function checkStorage() {
  if (storageChecked) return;
  storageChecked = true;
  try {
    const h = await api('/api/admin/health');
    if (h.persistent) return;
    const bar = document.createElement('div');
    bar.style.cssText = 'background:#a32517;color:#fff;padding:10px 18px;font-size:14px;text-align:center;position:sticky;top:0;z-index:50';
    bar.innerHTML = '⚠ Database is TEMPORARY – set <b>DATABASE_URL</b> (Neon) in Vercel. <a href="#safety" style="color:#fff;text-decoration:underline">Details</a>';
    document.querySelector('.main').prepend(bar);
  } catch (_) { storageChecked = false; }
}

(async function boot() {
  loadBrand();
  try { const me = await api('/api/admin/me'); showApp(me.username, me.role); navigate(); }
  catch (_) { showLogin(); }
})();
})();
