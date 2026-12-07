/* Elegance By Saba - offer popup. Everything shown comes from the admin panel (Offer Popup tab).
   All text goes through esc() (from script.js). Preview: open the store with ?popup=preview while logged in as admin. */
(function () {
  'use strict';
  const PAGES = /^\/($|index\.html|products\.html|categories\.html|product\.html)/;
  if (!PAGES.test(location.pathname)) return;
  const preview = new URLSearchParams(location.search).get('popup') === 'preview';
  let started = false;

  const today = () => new Date().toLocaleDateString('en-CA');           // YYYY-MM-DD in the visitor's timezone
  const safeLink = u => (/^(\/|https?:\/\/)/.test(u || '') ? u : '/products.html');

  function alreadySeen(s) {
    const key = 'popup_seen_v' + (s.popup_version || '1');
    try {
      switch (s.popup_frequency) {
        case 'always': return false;
        case 'once': return !!localStorage.getItem(key);
        case 'daily': return localStorage.getItem(key) === today();
        default: return !!sessionStorage.getItem(key);                   // session
      }
    } catch (e) { return false; }
  }
  function markSeen(s) {
    const key = 'popup_seen_v' + (s.popup_version || '1');
    try {
      if (s.popup_frequency === 'once') localStorage.setItem(key, '1');
      else if (s.popup_frequency === 'daily') localStorage.setItem(key, today());
      else if (s.popup_frequency !== 'always') sessionStorage.setItem(key, '1');
    } catch (e) { /* private mode: just show it again next time */ }
  }

  function show(s) {
    if (document.getElementById('pmOverlay')) return;
    const code = (s.popup_code || '').trim();
    const o = document.createElement('div');
    o.id = 'pmOverlay'; o.className = 'pm-overlay';
    o.innerHTML = `
      <div class="pm-box" role="dialog" aria-modal="true" aria-labelledby="pmTitle">
        <button class="pm-close" aria-label="Close">×</button>
        ${s.popup_image ? `<img class="pm-img" src="${esc(s.popup_image)}" alt="">` : ''}
        <div class="pm-body">
          <h2 id="pmTitle">${esc(s.popup_title || 'Special offer')}</h2>
          ${s.popup_text ? `<p>${esc(s.popup_text).replace(/\n/g, '<br>')}</p>` : ''}
          ${code ? `<div class="pm-code"><span>${esc(code)}</span><button type="button" id="pmCopy">Copy code</button></div>` : ''}
          <a class="pm-cta" href="${esc(safeLink(s.popup_button_link))}">${esc(s.popup_button_text || 'Shop now')}</a>
          <button type="button" class="pm-skip">No thanks</button>
        </div>
      </div>`;
    const close = () => { o.classList.remove('show'); setTimeout(() => o.remove(), 250); document.removeEventListener('keydown', onKey); };
    const onKey = e => { if (e.key === 'Escape') close(); };
    o.addEventListener('click', e => { if (e.target === o) close(); });
    o.querySelector('.pm-close').onclick = close;
    o.querySelector('.pm-skip').onclick = close;
    o.querySelector('.pm-cta').addEventListener('click', () => { if (!preview) markSeen(s); });
    const copy = o.querySelector('#pmCopy');
    if (copy) copy.onclick = async () => {
      try { await navigator.clipboard.writeText(code); }
      catch (e) { const t = document.createElement('textarea'); t.value = code; document.body.appendChild(t); t.select(); document.execCommand('copy'); t.remove(); }
      copy.textContent = 'Copied ✓';
      if (typeof toast === 'function') toast('Code ' + code + ' copied');
    };
    document.addEventListener('keydown', onKey);
    document.body.appendChild(o);
    requestAnimationFrame(() => { o.classList.add('show'); o.querySelector('.pm-close').focus(); });
    if (!preview) markSeen(s);
  }

  async function start() {
    if (started) return;
    const s = (typeof siteSettings === 'object' && siteSettings) || {};
    if (!s.store_name) return;                       // settings not here yet (event will call us again)
    started = true;
    let allowed = s.popup_enabled === '1';
    if (preview && !allowed) {                       // admins may preview a popup that is still switched off
      try { allowed = (await fetch('/api/admin/me')).ok; } catch (e) { allowed = false; }
    }
    if (!allowed) return;
    if (!preview) {
      if (s.popup_end_date && today() > s.popup_end_date) return;
      if (alreadySeen(s)) return;
    }
    const delay = preview ? 400 : Math.max(0, Math.min(60, parseInt(s.popup_delay, 10) || 0)) * 1000;
    setTimeout(() => show(s), delay);
  }
  document.addEventListener('settings-ready', start);
  start();
})();
