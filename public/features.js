/* Elegance By Saba - extra features: light-mode default, account-synced wishlist, notifications, stylist, UPI, reviews, PWA */
(function () {
  'use strict';
  const $ = (s, el = document) => el.querySelector(s);
  const h = esc;

  const loadScript = src => new Promise((ok, no) => {
    const s = document.createElement('script'); s.src = src; s.onload = ok; s.onerror = no; document.head.appendChild(s);
  });
  const ensureQR = async () => {
    if (window.QRCode) return true;
    try { await loadScript('https://cdnjs.cloudflare.com/ajax/libs/qrcodejs/1.0.0/qrcode.min.js'); return !!window.QRCode; }
    catch (_) { return false; }
  };
  function overlay(inner, onClose) {
    const o = document.createElement('div'); o.className = 'fx-overlay';
    o.innerHTML = `<div class="fx-modal"><button class="fx-close" aria-label="Close">×</button>${inner}</div>`;
    const close = () => { o.remove(); if (onClose) onClose(); };
    o.addEventListener('click', e => { if (e.target === o) close(); });
    $('.fx-close', o).onclick = close;
    document.body.appendChild(o);
    return { el: o, close };
  }
  async function shrink(file, max = 1280) {
    if (!file || !/^image\/(jpeg|png|webp)$/.test(file.type) || file.size < 800 * 1024) return file;
    try {
      const bmp = await createImageBitmap(file);
      const k = Math.min(1, max / Math.max(bmp.width, bmp.height));
      const c = document.createElement('canvas'); c.width = Math.round(bmp.width * k); c.height = Math.round(bmp.height * k);
      c.getContext('2d').drawImage(bmp, 0, 0, c.width, c.height);
      const blob = await new Promise(r => c.toBlob(r, 'image/jpeg', 0.82));
      return blob ? new File([blob], 'proof.jpg', { type: 'image/jpeg' }) : file;
    } catch (_) { return file; }
  }

  /* ---------- 1. Light mode is the default! ---------- */
  const theme = localStorage.getItem('theme') || 'light';
  document.documentElement.dataset.theme = theme;

  /* ---------- 2. Wishlist (synced with account) ---------- */
  let wish = [];
  try { wish = JSON.parse(localStorage.getItem('wishlist')) || []; } catch (_) { wish = []; }
  const saveWish = () => {
    localStorage.setItem('wishlist', JSON.stringify(wish));
    paintHearts();
    const d = $('#fxWishDot');
    if (d) { d.textContent = wish.length; d.classList.toggle('on', wish.length > 0); }
  };

  async function syncWishlistWithAccount() {
    if (!currentUser) return;
    try {
      if (wish.length) {
        const res = await fetch('/api/wishlist', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ids: wish })
        });
        if (res.ok) { const d = await res.json(); wish = d.ids || wish; saveWish(); }
      } else {
        const res = await fetch('/api/wishlist');
        if (res.ok) { const d = await res.json(); wish = d.ids || []; saveWish(); }
      }
    } catch (_) { /* offline */ }
  }

  async function toggleWishItem(id) {
    if (currentUser) {
      try {
        const res = await fetch('/api/wishlist', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ product_id: id })
        });
        if (res.ok) {
          const d = await res.json();
          wish = d.ids || [];
          saveWish();
          toast(d.saved ? 'Saved to your account wishlist ♥' : 'Removed from wishlist');
          return;
        }
      } catch (_) { /* fallback local */ }
    }
    wish = wish.includes(id) ? wish.filter(x => x !== id) : [...wish, id];
    saveWish();
    toast(wish.includes(id) ? 'Saved to wishlist ♥' : 'Removed from wishlist');
  }

  /* ---------- 3. Notifications Bell ---------- */
  let notifsCache = { unread: 0, notifications: [] };
  async function refreshNotifications() {
    if (!currentUser) return;
    try {
      const res = await fetch('/api/notifications');
      if (res.ok) {
        notifsCache = await res.json();
        const dot = $('#fxNotifDot');
        if (dot) { dot.textContent = notifsCache.unread; dot.classList.toggle('on', notifsCache.unread > 0); }
      }
    } catch (_) { /* ignore */ }
  }
  async function openNotifications() {
    if (!currentUser) { location.href = '/login.html'; return; }
    await refreshNotifications();
    const list = notifsCache.notifications || [];
    const m = overlay(`<h3>Notifications ♡</h3>
      ${list.length ? list.map(n => `
        <div class="fx-pick" style="align-items:flex-start;flex-direction:column;gap:4px">
          <div style="display:flex;justify-content:space-between;width:100%">
            <strong>${h(n.title)}</strong>
            <small style="opacity:.7">${h(fmtDate(n.created_at))}</small>
          </div>
          <div style="font-size:13.5px">${h(n.message)}</div>
          ${n.link ? `<a href="${h(n.link)}" style="font-size:12.5px;color:var(--accent-color)">View details &rarr;</a>` : ''}
        </div>`).join('') : '<p>All caught up! No notifications yet ✿</p>'}`);
    if (notifsCache.unread > 0) {
      fetch('/api/notifications/read', { method: 'POST' }).then(() => {
        const dot = $('#fxNotifDot'); if (dot) dot.classList.remove('on');
      }).catch(() => {});
    }
    return m;
  }

  /* ---------- 4. Header extras ---------- */
  function buildHeader() {
    const actions = $('.nav-actions');
    if (!actions || $('#fxTheme')) return;
    const mk = (id, html, title) => { const b = document.createElement('button'); b.id = id; b.type = 'button'; b.className = 'fx-icon-btn'; b.title = title; b.innerHTML = html; return b; };
    const t = mk('fxTheme', document.documentElement.dataset.theme === 'dark' ? '☀️' : '🌙', 'Dark / light mode');
    t.onclick = () => {
      const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
      document.documentElement.dataset.theme = next; localStorage.setItem('theme', next); t.textContent = next === 'dark' ? '☀️' : '🌙';
    };
    const w = mk('fxWish', '♥<span class="dot" id="fxWishDot"></span>', 'Wishlist'); w.onclick = openWishlist;
    const nb = mk('fxNotif', '🔔<span class="dot" id="fxNotifDot"></span>', 'Notifications'); nb.onclick = openNotifications;
    actions.insertBefore(t, actions.firstChild);
    actions.insertBefore(nb, actions.firstChild);
    actions.insertBefore(w, actions.firstChild);

    const nl = $('.nav-links');
    if (nl) {
      if (!nl.querySelector('a[href="/track.html"]')) nl.insertAdjacentHTML('beforeend', '<a href="/track.html">Track</a>');
      if (!nl.querySelector('a[href="/account.html"]')) nl.insertAdjacentHTML('beforeend', '<a href="/account.html">Account</a>');
    }

    const input = $('#searchInput');
    if (input) {
      const wrap = document.createElement('span'); wrap.className = 'fx-search-wrap';
      input.parentNode.insertBefore(wrap, input); wrap.appendChild(input);
      input.removeAttribute('onkeypress'); input.setAttribute('autocomplete', 'off');
      const box = document.createElement('div'); box.className = 'fx-suggest'; wrap.appendChild(box);
      const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (SR) {
        const mic = mk('fxMic', '🎤', 'Voice search (Hindi / English)'); wrap.appendChild(mic);
        mic.onclick = () => {
          const r = new SR(); r.lang = 'hi-IN'; r.interimResults = false;
          mic.classList.add('listening');
          r.onresult = e => { input.value = e.results[0][0].transcript.replace(/[.।]$/, ''); input.dispatchEvent(new Event('input')); };
          r.onend = () => mic.classList.remove('listening'); r.onerror = () => mic.classList.remove('listening');
          try { r.start(); } catch (_) { mic.classList.remove('listening'); }
        };
      }
      const go = q => { location.href = '/products.html?q=' + encodeURIComponent(q); };
      let sel = -1;
      input.addEventListener('input', async () => {
        const q = input.value.trim().toLowerCase();
        if (q.length < 2) { box.classList.remove('on'); return; }
        if (!products.length) await init();
        const hits = products.filter(p => {
          const clrs = (p.colors || []).map(c => c.name).join(' ');
          return (p.name + ' ' + p.category + ' ' + clrs + ' ' + (p.description || '')).toLowerCase().includes(q);
        }).slice(0, 6);
        sel = -1;
        box.innerHTML = hits.length ? hits.map(p => `<a href="/product.html?id=${Number(p.id)}"><img src="${h(p.image || PLACEHOLDER)}" alt=""><span>${h(p.name)}<small>${money(p.price)} · ${h(p.category)}</small></span></a>`).join('')
          : `<a href="#" onclick="return false"><span>No match for “${h(q)}”<small>Press Enter to filter all pieces</small></span></a>`;
        box.classList.add('on');
      });
      input.addEventListener('keydown', e => {
        const items = [...box.querySelectorAll('a[href^="/product"]')];
        if (e.key === 'ArrowDown' && items.length) { e.preventDefault(); sel = (sel + 1) % items.length; }
        else if (e.key === 'ArrowUp' && items.length) { e.preventDefault(); sel = (sel - 1 + items.length) % items.length; }
        else if (e.key === 'Enter') { e.preventDefault(); if (sel >= 0 && items[sel]) location.href = items[sel].href; else if (input.value.trim()) go(input.value.trim()); return; }
        else if (e.key === 'Escape') { box.classList.remove('on'); return; }
        else return;
        items.forEach((a, i) => a.classList.toggle('sel', i === sel));
      });
      document.addEventListener('click', e => { if (!wrap.contains(e.target)) box.classList.remove('on'); });
    }
    saveWish();
    refreshNotifications();
  }

  /* ---------- wishlist hearts ---------- */
  function paintHearts() {
    document.querySelectorAll('.fx-heart').forEach(b => { const on = wish.includes(Number(b.dataset.id)); b.classList.toggle('on', on); b.textContent = on ? '♥' : '♡'; });
  }
  function addHearts() {
    document.querySelectorAll('.card .card-img-wrapper').forEach(w => {
      if (w.querySelector('.fx-heart')) return;
      const a = w.querySelector('a[href*="product.html?id="]'); if (!a) return;
      const id = Number(new URL(a.href).searchParams.get('id'));
      const b = document.createElement('button'); b.className = 'fx-heart'; b.type = 'button'; b.dataset.id = id; b.title = 'Save to wishlist';
      b.onclick = e => { e.preventDefault(); e.stopPropagation(); toggleWishItem(id); };
      w.appendChild(b);
    });
    paintHearts();
  }
  async function openWishlist() {
    if (!products.length) await init();
    const list = wish.map(id => products.find(p => p.id === id)).filter(Boolean);
    const m = overlay(`<h3>My Wishlist ♥</h3>${list.length ? list.map(p => `
      <div class="fx-pick"><img src="${h(p.image || PLACEHOLDER)}" alt=""><div style="flex:1"><a href="/product.html?id=${Number(p.id)}">${h(p.name)}</a><div>${money(p.price)}</div></div>
      <button class="fx-chip" data-add="${Number(p.id)}">+ Bag</button><button class="fx-chip" data-rm="${Number(p.id)}">✕</button></div>`).join('')
      : '<p>Nothing saved yet. Tap the ♡ on any piece you adore.</p>'}`);
    m.el.addEventListener('click', e => {
      const a = e.target.closest('[data-add]'), r = e.target.closest('[data-rm]');
      if (a) addToCart(Number(a.dataset.add));
      if (r) { toggleWishItem(Number(r.dataset.rm)).then(() => { m.close(); openWishlist(); }); }
    });
  }
  const grid = new MutationObserver(() => addHearts());
  function watchGrid() {
    document.querySelectorAll('#productGrid, #bestsellerGrid, #relatedGrid, #recentGrid').forEach(g => {
      grid.observe(g, { childList: true });
    });
    addHearts();
  }

  /* ---------- smart stylist ---------- */
  const LOOKS = {
    party: ['gown', 'party', 'dress', 'evening', 'sequin', 'maxi', 'elegant', 'rosewater'],
    casual: ['linen', 'casual', 'floral', 'cotton', 'sundress', 'wrap', 'peach', 'sage'],
    wedding: ['gown', 'festive', 'silk', 'bridal', 'champagne', 'lavender', 'organza', 'embroider'],
    office: ['shirt', 'blouse', 'formal', 'linen', 'midi', 'tailored'],
    kids: ['kids', 'frock', 'princess', 'bow', 'tulle'],
  };
  function openStylist() {
    let occ = 'party', who = 'any', budget = 5000;
    const m = overlay(`<h3>✨ Smart Stylist ♡</h3><p>Tell me the occasion – I'll curate pieces from our live collection.</p>
      <b>Occasion</b><div class="fx-chips" id="sOcc">${Object.keys(LOOKS).map(k => `<button class="fx-chip ${k === occ ? 'on' : ''}" data-v="${k}">${k[0].toUpperCase() + k.slice(1)}</button>`).join('')}</div>
      <b>For</b><div class="fx-chips" id="sWho">${['any', 'women', 'kids'].map(k => `<button class="fx-chip ${k === who ? 'on' : ''}" data-v="${k}">${k === 'any' ? 'Anyone' : k[0].toUpperCase() + k.slice(1)}</button>`).join('')}</div>
      <b>Budget: <span id="sBudgetV">₹5,000</span></b><input type="range" id="sBudget" min="500" max="12000" step="100" value="5000" style="width:100%">
      <div id="sOut" style="margin-top:12px"></div>`);
    const pick = async () => {
      if (!products.length) await init();
      const words = LOOKS[occ];
      const scored = products.filter(p => p.stock > 0 && p.price <= budget).map(p => {
        const text = (p.name + ' ' + p.category + ' ' + (p.description || '')).toLowerCase();
        let sc = words.reduce((n, w) => n + (text.includes(w) ? 2 : 0), 0);
        if (who !== 'any') sc += text.includes(who) || (who === 'women' && !/kids|frock|princess/.test(text)) ? 2 : -2;
        sc += p.featured ? 1 : 0;
        return { p, sc };
      }).sort((a, b) => b.sc - a.sc).slice(0, 4);
      $('#sOut', m.el).innerHTML = scored.length ? scored.map(({ p }) => `<div class="fx-pick"><img src="${h(p.image || PLACEHOLDER)}" alt=""><div style="flex:1"><a href="/product.html?id=${Number(p.id)}">${h(p.name)}</a><div>${money(p.price)}</div></div><button class="fx-chip" data-add="${Number(p.id)}">+ Bag</button></div>`).join('')
        : '<p>No perfect match in this budget – try adjusting the slider ♡</p>';
    };
    m.el.addEventListener('click', e => {
      const c = e.target.closest('.fx-chip[data-v]');
      if (c) { const par = c.parentNode; par.querySelectorAll('.fx-chip').forEach(x => x.classList.remove('on')); c.classList.add('on'); if (par.id === 'sOcc') occ = c.dataset.v; else who = c.dataset.v; pick(); }
      const a = e.target.closest('[data-add]'); if (a) addToCart(Number(a.dataset.add));
    });
    $('#sBudget', m.el).oninput = e => { budget = Number(e.target.value); $('#sBudgetV', m.el).textContent = money(budget); pick(); };
    pick();
  }
  window.aiAssistant = openStylist;

  /* ---------- floating buttons ---------- */
  function floaters() {
    if (/admin|login|register|checkout/.test(location.pathname)) return;
    if (!$('.fx-fab.stylist')) { const b = document.createElement('button'); b.className = 'fx-fab stylist'; b.innerHTML = '✨<span>Stylist</span>'; b.onclick = openStylist; document.body.appendChild(b); }
    const num = String(siteSettings.whatsapp_number || '').replace(/\D/g, '');
    if (num && !$('.fx-fab.wa')) {
      const a = document.createElement('a'); a.className = 'fx-fab wa'; a.target = '_blank'; a.rel = 'noopener';
      a.href = 'https://wa.me/' + num + '?text=' + encodeURIComponent('Hi! I have a question about ' + (siteSettings.store_name || 'your store')); a.innerHTML = '💬<span>WhatsApp</span>';
      document.body.appendChild(a);
    }
  }

  /* ---------- UPI payment window ---------- */
  function upiLink(i, orderId) {
    const q = new URLSearchParams({ pa: i.upi_id, pn: i.upi_name || 'Store', cu: 'INR', am: Number(i.total).toFixed(2), tn: 'Order ' + orderId });
    return 'upi://pay?' + q.toString().replace(/\+/g, '%20');
  }
  async function openPayModal(orderId, after) {
    let i;
    try {
      const r = await fetch(`/api/orders/${orderId}/payment-info`); i = await r.json();
      if (!r.ok) throw new Error(i.error || 'Could not load payment details');
    } catch (e) { alert(e.message); if (after) after(); return; }
    if (i.payment_status === 'Paid') { toast('This order is already paid ✔'); return; }
    const hasQr = !!i.upi_qr_image, hasId = !!i.upi_id;
    const m = overlay(`<h3>Scan & Pay ♡</h3><div class="fx-amount">${money(i.total)}</div>
      <div class="fx-steps" style="text-align:center">Order #${Number(orderId)} · ${h(i.upi_name || '')}</div>
      <div class="fx-qr" id="fxQr">${hasId ? '' : `<img src="${h(i.upi_qr_image)}" alt="Payment QR">`}</div>
      ${hasId ? `<div class="fx-upi"><span>${h(i.upi_id)}</span><button class="fx-chip" id="fxCopy">Copy</button></div>
        <a class="fx-btn ghost" id="fxOpen" href="${h(upiLink(i, orderId))}" style="margin-bottom:12px">Open UPI app</a>` : ''}
      ${hasId && hasQr ? `<details style="margin-bottom:10px"><summary>Use shop's own QR instead</summary><div class="fx-qr"><img src="${h(i.upi_qr_image)}" alt="Shop QR"></div></details>` : ''}
      <div class="fx-steps">${h(i.upi_note || '')}</div>
      <label><b>UPI reference / UTR number</b></label>
      <input class="fx-input" id="fxUtr" placeholder="e.g. 412345678901" maxlength="30" value="${h(i.payment_ref || '')}" inputmode="text">
      <label><b>Payment screenshot</b> (optional)</label>
      <input class="fx-input" id="fxShot" type="file" accept="image/png,image/jpeg,image/webp">
      <div id="fxPayErr" style="color:#c0392b;margin-bottom:8px"></div>
      <button class="fx-btn" id="fxSend">I have paid – send for verification</button>
      <p class="fx-steps" style="margin-top:10px">${i.payment_status === 'Verification pending' ? '<span class="fx-pay-badge">Verification pending</span> You can update the details above.' : 'We confirm the payment manually, usually within a few hours.'}</p>`, after);
    if (hasId && await ensureQR()) new QRCode($('#fxQr', m.el), { text: upiLink(i, orderId), width: 200, height: 200 });
    const cp = $('#fxCopy', m.el); if (cp) cp.onclick = () => { navigator.clipboard && navigator.clipboard.writeText(i.upi_id); toast('UPI ID copied'); };
    $('#fxSend', m.el).onclick = async e => {
      const btn = e.target, err = $('#fxPayErr', m.el); err.textContent = '';
      const utr = $('#fxUtr', m.el).value.trim();
      if (utr.replace(/\s/g, '').length < 8) { err.textContent = 'Please enter the UTR / reference number from your payment app.'; return; }
      btn.disabled = true;
      const fd = new FormData(); fd.append('utr', utr);
      const f = await shrink($('#fxShot', m.el).files[0]); if (f) fd.append('screenshot', f);
      try {
        const res = await fetch(`/api/orders/${orderId}/payment`, { method: 'POST', body: fd });
        const d = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(d.error || 'Could not send payment details');
        m.close(); toast('Thanks! Payment sent for verification ✔');
      } catch (ex) { err.textContent = ex.message; btn.disabled = false; }
    };
  }
  window.openPayModal = openPayModal;

  /* ---------- reviews ---------- */
  async function reviews() {
    if (!/\/product\.html/.test(location.pathname)) return;
    const id = Number(new URLSearchParams(location.search).get('id')); if (!id) return;
    const sec = document.createElement('section'); sec.className = 'fx-reviews'; sec.innerHTML = '<h3>Customer Reviews ♡</h3><div id="fxRv">Loading…</div>';
    const host = $('.main-wrapper') || document.body; host.appendChild(sec);
    const draw = async () => {
      const d = await (await fetch(`/api/products/${id}/reviews`)).json();
      const stars = n => '★'.repeat(Math.round(n)) + '☆'.repeat(5 - Math.round(n));
      $('#fxRv').innerHTML = `<p><span class="fx-stars">${stars(d.average)}</span> ${d.count ? d.average + ' / 5 · ' + d.count + ' review(s)' : 'No reviews yet – be the first!'}</p>
        <div class="fx-review-form"><div class="fx-starpick" id="fxPick">${[1, 2, 3, 4, 5].map(n => `<button type="button" data-n="${n}">★</button>`).join('')}</div>
        <textarea class="fx-input" id="fxCmt" rows="2" maxlength="600" placeholder="Share your experience (optional)"></textarea>
        <button class="fx-btn" id="fxRvBtn" style="max-width:220px">Submit review</button></div>
        ${d.reviews.map(r => `<div class="fx-review"><span class="fx-stars">${stars(r.rating)}</span> <b>${h(r.username)}</b> <small style="opacity:.65">${h(fmtDate(r.created_at))}</small><div>${h(r.comment || '')}</div></div>`).join('')}`;
      let rating = 0;
      $('#fxPick').onclick = e => { const b = e.target.closest('button'); if (!b) return; rating = Number(b.dataset.n); document.querySelectorAll('#fxPick button').forEach(x => x.classList.toggle('on', Number(x.dataset.n) <= rating)); };
      $('#fxRvBtn').onclick = async () => {
        if (!currentUser) { location.href = '/login.html'; return; }
        const res = await fetch(`/api/products/${id}/reviews`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ rating, comment: $('#fxCmt').value }) });
        const j = await res.json().catch(() => ({})); toast(j.message || j.error || 'Error'); if (res.ok) draw();
      };
    };
    draw();
  }

  /* ---------- PWA ---------- */
  function pwa() {
    if (!document.querySelector('link[rel=manifest]')) {
      const l = document.createElement('link'); l.rel = 'manifest'; l.href = '/manifest.webmanifest'; document.head.appendChild(l);
      const t = document.createElement('meta'); t.name = 'theme-color'; t.content = '#b84c6b'; document.head.appendChild(t);
    }
    if ('serviceWorker' in navigator && location.protocol === 'https:') navigator.serviceWorker.register('/sw.js').catch(() => {});
  }

  document.addEventListener('user-ready', () => {
    syncWishlistWithAccount();
    refreshNotifications();
  });

  function boot() {
    buildHeader(); watchGrid(); pwa(); reviews();
    const t = setInterval(() => { if (siteSettings && siteSettings.store_name) { clearInterval(t); floaters(); } }, 300);
    setTimeout(() => clearInterval(t), 6000);
    setTimeout(() => { if (!$('.fx-fab.stylist')) floaters(); }, 6100);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot); else boot();
})();
