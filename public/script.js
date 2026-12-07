/* Elegance By Saba storefront. All dynamic text is escaped with esc(). */
let products = [];
let cart = [];
try { cart = JSON.parse(localStorage.getItem("cart")) || []; } catch (e) { cart = []; }
let currentUser = localStorage.getItem("user");
let userProfile = null;
let siteSettings = window.__S || {};

/* ---------- helpers ---------- */
function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function money(n) { return "₹" + Number(n || 0).toLocaleString("en-IN", { maximumFractionDigits: 2 }); }
function fmtDate(ts) {
  const d = new Date(String(ts).replace(" ", "T") + "Z");
  return isNaN(d) ? String(ts) : d.toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });
}
const PLACEHOLDER = "data:image/svg+xml;utf8," + encodeURIComponent(
  '<svg xmlns="http://www.w3.org/2000/svg" width="400" height="400"><rect width="400" height="400" fill="#fdf0f3"/>' +
  '<path d="M100 270l65-80 45 54 32-34 58 60z" fill="#e9c4d0"/><circle cx="148" cy="140" r="26" fill="#e9c4d0"/></svg>');
document.addEventListener("error", e => {
  const t = e.target;
  if (t && t.tagName === "IMG" && !t.dataset.fb) { t.dataset.fb = "1"; t.src = PLACEHOLDER; }
}, true);

function toast(msg) {
  let t = document.getElementById("toast");
  if (!t) { t = document.createElement("div"); t.id = "toast"; document.body.appendChild(t); }
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => t.classList.remove("show"), 2600);
}

/* ---------- recently viewed ---------- */
function trackRecentlyViewed(id) {
  try {
    let rv = JSON.parse(localStorage.getItem("recently_viewed") || "[]");
    rv = [Number(id), ...rv.filter(x => Number(x) !== Number(id))].slice(0, 10);
    localStorage.setItem("recently_viewed", JSON.stringify(rv));
  } catch (e) { /* ignore */ }
}
function getRecentlyViewedIds() {
  try { return JSON.parse(localStorage.getItem("recently_viewed") || "[]").map(Number); } catch (e) { return []; }
}

/* ---------- site settings ---------- */
function shade(hex, amt) {
  const n = parseInt(hex.slice(1), 16);
  const f = v => Math.max(0, Math.min(255, Math.round(v * (1 + amt))));
  return "#" + [(n >> 16) & 255, (n >> 8) & 255, n & 255].map(f).map(v => v.toString(16).padStart(2, "0")).join("");
}
function applySettings() {
  const s = siteSettings;
  if (!s.store_name) return;
  if (/^#[0-9a-f]{6}$/i.test(s.accent_color || "")) {
    document.documentElement.style.setProperty("--accent-color", s.accent_color);
    document.documentElement.style.setProperty("--accent-hover", shade(s.accent_color, -0.18));
  }
  document.title = document.title.replace(/Elegance By Saba/g, s.store_name);
  document.querySelectorAll(".top-nav .logo a").forEach(a => { a.textContent = s.store_name; });

  let bar = document.getElementById("announcementBar");
  if (s.announcement_enabled === "1" && s.announcement_text) {
    if (!bar) { bar = document.createElement("div"); bar.id = "announcementBar"; bar.className = "announcement"; document.body.prepend(bar); }
    bar.textContent = s.announcement_text;
  } else if (bar) bar.remove();

  const set = (id, v) => { const el = document.getElementById(id); if (el && v != null) el.textContent = v; };
  set("heroBadge", s.hero_badge); set("heroTitle", s.hero_title); set("heroText", s.hero_text);
  set("featuredTitle", s.featured_title); set("featuredSubtitle", s.featured_subtitle);
  set("bestsellerTitle", s.bestseller_title); set("bestsellerSubtitle", s.bestseller_subtitle);
  const btn = document.getElementById("heroBtn");
  if (btn) { btn.textContent = s.hero_button_text || "Explore the Collection"; if (/^(\/|https?:\/\/)/.test(s.hero_button_link || "")) btn.href = s.hero_button_link; }
  const wrap = document.getElementById("heroImageWrap"), img = document.getElementById("heroImg"), col = document.getElementById("heroCollage");
  if (wrap && img) {
    if (s.hero_image) { img.src = s.hero_image; wrap.style.display = ""; if (col) col.style.display = "none"; }
    else { wrap.style.display = "none"; if (col) col.style.display = ""; }
  }
  renderFooter();
}
function renderFooter() {
  const s = siteSettings;
  if (/login\.html|register\.html/.test(location.pathname)) return;
  let f = document.getElementById("siteFooter");
  if (!f) { f = document.createElement("footer"); f.id = "siteFooter"; f.className = "site-footer"; document.body.appendChild(f); }
  const safe = u => /^https?:\/\//.test(u || "");
  const bits = [];
  if (s.contact_email) bits.push(`<a href="mailto:${esc(s.contact_email)}">${esc(s.contact_email)}</a>`);
  if (s.contact_phone) bits.push(`<a href="tel:${esc(s.contact_phone.replace(/[^\d+]/g, ""))}">${esc(s.contact_phone)}</a>`);
  if (s.contact_address) bits.push(`<span>${esc(s.contact_address)}</span>`);
  const social = [];
  if (safe(s.instagram_url)) social.push(`<a href="${esc(s.instagram_url)}" target="_blank" rel="noopener">Instagram</a>`);
  if (safe(s.facebook_url)) social.push(`<a href="${esc(s.facebook_url)}" target="_blank" rel="noopener">Facebook</a>`);
  f.innerHTML = `<div class="footer-inner">
      <div><strong class="serif" style="font-size:22px;">${esc(s.store_name)} ♡</strong></div>
      ${bits.length ? `<div class="footer-contact">${bits.join("")}</div>` : ""}
      ${social.length ? `<div class="footer-contact">${social.join("")}</div>` : ""}
      <div class="footer-copy">${esc(s.footer_text)}</div></div>`;
}
async function loadSettings() {
  if (!(window.__S && window.__S.store_name)) {
    try { siteSettings = await (await fetch("/api/settings")).json(); } catch (e) { siteSettings = {}; }
  }
  applySettings();
  document.dispatchEvent(new Event("settings-ready"));
}

/* ---------- Sign in with Google ---------- */
function setupGoogleSignIn() {
  const box = document.getElementById("googleBtn");
  const cid = (siteSettings.google_client_id || "").trim();
  if (!box || !cid || window._gsiStarted) return;
  window._gsiStarted = true;
  const s = document.createElement("script");
  s.src = "https://accounts.google.com/gsi/client"; s.async = true;
  s.onload = () => {
    if (!window.google || !google.accounts) return;
    google.accounts.id.initialize({ client_id: cid, callback: googleLoggedIn });
    google.accounts.id.renderButton(box, { theme: "outline", size: "large", shape: "pill", text: "continue_with", width: 280 });
    const wrap = document.getElementById("googleWrap"); if (wrap) wrap.style.display = "";
  };
  document.head.appendChild(s);
}
async function googleLoggedIn(resp) {
  try {
    const res = await fetch("/api/google-login", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ credential: resp.credential }) });
    const d = await res.json();
    if (res.ok) { localStorage.setItem("user", d.username); window.location.href = "/"; }
    else alert(d.error || "Google sign-in failed");
  } catch (e) { alert("Google sign-in failed. Please try again."); }
}
document.addEventListener("settings-ready", setupGoogleSignIn);

/* ---------- auth state ---------- */
function updateAuthUI() {
  const navActions = document.querySelector(".nav-actions");
  if (!navActions) return;
  if (/login\.html|register\.html/.test(location.pathname)) return;
  let authStatus = document.getElementById("authStatus");
  if (!authStatus) {
    authStatus = document.createElement("span");
    authStatus.id = "authStatus";
    navActions.insertBefore(authStatus, navActions.querySelector(".cart-btn") || navActions.firstChild);
  }
  authStatus.innerHTML = currentUser
    ? `<a href="/account.html" style="font-weight:600; font-size:14px; color:var(--text-dark); text-decoration:none; margin-right:10px;">Hi, ${esc(currentUser)} ♡</a>
       <a href="#" onclick="logout(event)" style="color:var(--accent-color); font-weight:600; text-decoration:none; margin-right:8px; font-size:13.5px;">Logout</a>`
    : `<a href="/login.html" style="color:var(--text-dark); font-weight:600; text-decoration:none; margin-right:10px;">Login</a>`;
}
async function syncSession() {
  try {
    const d = await (await fetch("/api/me")).json();
    currentUser = d.user || null;
    userProfile = d.profile || null;
    if (currentUser) {
      localStorage.setItem("user", currentUser);
      document.dispatchEvent(new CustomEvent("user-ready", { detail: userProfile }));
    } else {
      localStorage.removeItem("user");
    }
  } catch (e) { /* offline */ }
  updateAuthUI();
}
async function logout(e) {
  if (e) e.preventDefault();
  try { await fetch("/api/logout", { method: "POST" }); } catch (err) { /* ignore */ }
  localStorage.removeItem("user");
  window.location.href = "/";
}

/* ---------- cart (variant-aware + server sync for abandoned cart recovery) ---------- */
function updateCartCount() {
  const el = document.getElementById("cartCount");
  if (el) el.innerText = cart.reduce((sum, i) => sum + i.qty, 0);
}
let _cartSyncTimer = null;
function saveCart() {
  localStorage.setItem("cart", JSON.stringify(cart));
  updateCartCount();
  if (currentUser) {
    clearTimeout(_cartSyncTimer);
    _cartSyncTimer = setTimeout(() => {
      fetch("/api/cart", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ cart }),
      }).catch(() => {});
    }, 500);
  }
}
function syncCartWithProducts() {
  cart = cart.filter(i => products.some(p => p.id === i.id && p.stock > 0)).map(i => {
    const p = products.find(x => x.id === i.id);
    const maxStock = (i.size && p.size_stock && p.size_stock[i.size] != null) ? Number(p.size_stock[i.size]) : p.stock;
    return { ...i, name: p.name, price: p.price, image: p.image, stock: Math.max(1, maxStock), qty: Math.min(i.qty, Math.max(1, maxStock)) };
  });
  saveCart();
}
async function init() {
  try {
    const res = await fetch("/api/products");
    products = await res.json();
    syncCartWithProducts();
  } catch (err) { console.error("Error fetching products:", err); }
  updateCartCount();
}
function addToCart(id, opts = {}) {
  const p = products.find(x => x.id === id);
  if (!p) return;
  const sizes = Array.isArray(p.sizes) ? p.sizes : [];
  const colors = Array.isArray(p.colors) ? p.colors : [];
  const size = opts.size !== undefined ? opts.size : (sizes[0] || "");
  const color = opts.color !== undefined ? opts.color : (colors[0] ? colors[0].name : "");
  const qtyAdd = Math.max(1, Number(opts.qty || 1));

  let avail = p.stock;
  if (size && p.size_stock && p.size_stock[size] != null) {
    avail = Number(p.size_stock[size]);
  }
  if (avail <= 0) { toast("Sorry, this option is sold out"); return; }

  const item = cart.find(x => x.id === id && (x.size || "") === size && (x.color || "") === color);
  if (item) {
    if (item.qty + qtyAdd > avail) { toast("Only " + avail + " available"); return; }
    item.qty += qtyAdd;
  } else {
    cart.push({ id: p.id, name: p.name, price: p.price, image: p.image, stock: avail, qty: Math.min(qtyAdd, avail), size, color });
  }
  saveCart();
  const label = [p.name, size, color].filter(Boolean).join(" · ");
  toast(label + " added to bag ♡");
}

/* ---------- product grid ---------- */
function productCardHtml(p) {
  const out = p.stock <= 0;
  const off = p.mrp && p.mrp > p.price ? Math.round((1 - p.price / p.mrp) * 100) : 0;
  const id = Number(p.id);
  const colors = Array.isArray(p.colors) ? p.colors : [];
  const ratingHtml = p.review_count > 0 ? `<span class="card-rating">★ ${p.avg_rating} (${p.review_count})</span>` : `<span class="card-rating" style="opacity:.55">✿ New</span>`;
  const swatchHtml = colors.length ? `<span class="card-swatches">${colors.slice(0, 4).map(c => `<span class="card-swatch" style="background:${esc(c.hex)}" title="${esc(c.name)}"></span>`).join("")}</span>` : "";
  return `
    <div class="card ${out ? "sold-out" : ""}">
      <div class="card-img-wrapper">
        <span class="category-badge">${esc(p.category)}</span>
        ${off ? `<span class="sale-badge">-${off}%</span>` : ""}
        ${out ? `<span class="stock-badge">Sold out</span>` : p.stock <= (p.low_stock_threshold || 5) ? `<span class="stock-badge low">Only ${p.stock} left</span>` : ""}
        <a href="/product.html?id=${id}"><img src="${esc(p.image || PLACEHOLDER)}" alt="${esc(p.name)}" loading="lazy"></a>
      </div>
      <div class="card-details">
        <h3><a href="/product.html?id=${id}" style="text-decoration:none; color:inherit;">${esc(p.name)}</a></h3>
        <div class="card-meta-row">${ratingHtml}${swatchHtml}</div>
        <div class="card-bottom">
          <p>${money(p.price)}${off ? ` <span class="old-price">${money(p.mrp)}</span>` : ""}</p>
          <button ${out ? "disabled" : ""} onclick="addToCart(${id})">${out ? "Sold out" : "+ Add"}</button>
        </div>
      </div>
    </div>`;
}

function renderProducts(list = products, targetId = "productGrid") {
  const box = document.getElementById(targetId);
  if (!box) return;
  if (list.length === 0) {
    box.innerHTML = `<p style="grid-column: 1 / -1; text-align: center; color: #8e7880; font-size: 18px; padding: 40px;">No pieces match your selection yet ♡</p>`;
    return;
  }
  box.innerHTML = list.map(productCardHtml).join("");
  if (window.MMMotion) window.MMMotion.observeReveals(box);
}

function filterProducts(cat) {
  if (cat === "all") renderProducts(); else renderProducts(products.filter(p => p.category === cat));
  document.querySelectorAll(".filters button").forEach(b => {
    b.classList.toggle("active", (cat === "all" && b.textContent === "All") || b.textContent === cat);
  });
}

function aiAssistant() {}

async function renderCategoriesUI() {
  try {
    const categories = await (await fetch("/api/categories")).json();
    const catGrid = document.querySelector(".category-grid");
    if (catGrid) {
      catGrid.innerHTML = categories.length ? categories.map(c => `
        <a href="/products.html?cat=${encodeURIComponent(c.name)}" class="category-card" style="background-image: linear-gradient(rgba(47,28,36,0.34), rgba(47,28,36,0.58)), url('${encodeURI(c.image || "").replace(/'/g, "%27")}'); background-size: cover; background-position: center; color: white; background-color:#b84c6b;">
          <h3 style="color: white; text-shadow: 1px 1px 8px rgba(0,0,0,0.55);">${esc(c.name)}</h3>
          <p style="color: #fff; text-shadow: 1px 1px 4px rgba(0,0,0,0.55);">Explore Collection ♡</p>
        </a>`).join("") : `<p style="grid-column:1/-1;text-align:center;color:#888;">No categories yet.</p>`;
    }
    const filtersDiv = document.querySelector(".filters");
    if (filtersDiv) {
      filtersDiv.innerHTML = "";
      const mk = (label, cat) => {
        const b = document.createElement("button");
        b.textContent = label;
        b.onclick = () => filterProducts(cat);
        filtersDiv.appendChild(b);
      };
      mk("All", "all");
      categories.forEach(c => mk(c.name, c.name));
    }
    return categories;
  } catch (err) { console.error("Error fetching categories:", err); return []; }
}

/* ---------- boot ---------- */
updateCartCount();
updateAuthUI();
syncSession();
loadSettings();

(function () {
  ["/features.css", "/pro.css", "/mobile.css"].forEach(href => {
    const l = document.createElement("link"); l.rel = "stylesheet"; l.href = href; document.head.appendChild(l);
  });
  ["/motion.js", "/features.js", "/popup.js"].forEach(src => {
    const j = document.createElement("script"); j.src = src; document.body.appendChild(j);
  });
})();
