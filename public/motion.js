/* Elegance By Saba - 3D Parallax Scrolling, Magnetic Buttons, Cursor Aura & Smooth Transitions */
(function () {
  'use strict';

  const reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const finePointer = window.matchMedia && window.matchMedia('(hover: hover) and (pointer: fine)').matches;

  /* 1. Cute blooming loader veil + smooth page transition */
  const veil = document.createElement('div');
  veil.className = 'mm-veil';
  veil.innerHTML = '<div class="mm-veil-heart">♡</div><div class="mm-veil-text">Elegance By Saba ✿</div>';
  if (!reduced && !/admin/.test(location.pathname)) {
    document.documentElement.appendChild(veil);
    const hideVeil = () => {
      veil.classList.add('hide');
      setTimeout(() => veil.remove(), 450);
    };
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => requestAnimationFrame(hideVeil));
    } else {
      requestAnimationFrame(hideVeil);
    }
    setTimeout(hideVeil, 900);
    window.addEventListener('pageshow', e => {
      if (e.persisted) veil.remove();
    });
  }

  /* 2. Subtle pastel cursor aura on desktop */
  if (!reduced && finePointer && !/admin/.test(location.pathname)) {
    const aura = document.createElement('div');
    aura.className = 'mm-cursor-aura';
    document.body.appendChild(aura);
    let tx = -100, ty = -100, cx = -100, cy = -100, rafId = null;
    const tick = () => {
      cx += (tx - cx) * 0.22;
      cy += (ty - cy) * 0.22;
      aura.style.transform = `translate3d(${cx - (aura.offsetWidth / 2)}px, ${cy - (aura.offsetHeight / 2)}px, 0)`;
      if (Math.abs(tx - cx) > 0.2 || Math.abs(ty - cy) > 0.2) {
        rafId = requestAnimationFrame(tick);
      } else {
        rafId = null;
      }
    };
    document.addEventListener('mousemove', e => {
      tx = e.clientX;
      ty = e.clientY;
      aura.classList.add('active');
      const interactive = e.target.closest('a, button, .card, .cat-tile, input, select');
      aura.classList.toggle('hover', !!interactive);
      if (!rafId) rafId = requestAnimationFrame(tick);
    }, { passive: true });
    document.addEventListener('mouseleave', () => aura.classList.remove('active'));
  }

  /* 3. 3D Scroll Parallax */
  function initParallax() {
    if (reduced) return;
    const layers = () => [...document.querySelectorAll('[data-parallax]')];
    let ticking = false;
    const update = () => {
      ticking = false;
      const sy = window.scrollY || window.pageYOffset || 0;
      const vh = window.innerHeight || 800;
      layers().forEach(el => {
        const speed = parseFloat(el.dataset.parallax || '0.15');
        const rot = parseFloat(el.dataset.parallaxTilt || '0');
        const rect = el.getBoundingClientRect();
        const center = rect.top + rect.height / 2 - vh / 2;
        const offset = Math.max(-90, Math.min(90, center * speed * -0.35));
        const rx = rot ? Math.max(-8, Math.min(8, (center / vh) * rot)) : 0;
        const depth = Math.max(-24, Math.min(24, (sy * 0.04) * speed));
        el.style.transform = `perspective(1100px) translate3d(0, ${offset.toFixed(1)}px, ${depth.toFixed(1)}px) rotateX(${rx.toFixed(2)}deg)`;
      });
    };
    window.addEventListener('scroll', () => {
      if (!ticking) {
        ticking = true;
        requestAnimationFrame(update);
      }
    }, { passive: true });
    update();
  }

  /* 4. Scroll-based 3D Reveal Observer */
  const io = (!reduced && 'IntersectionObserver' in window)
    ? new IntersectionObserver(entries => {
        entries.forEach(en => {
          if (en.isIntersecting) {
            en.target.classList.add('in-view');
            io.unobserve(en.target);
          }
        });
      }, { threshold: 0.08, rootMargin: '0px 0px -30px 0px' })
    : null;

  function observeReveals(root = document) {
    const els = root.querySelectorAll('.reveal-3d, .card, .cat-tile, .section-header, .collection-strip');
    els.forEach((el, idx) => {
      if (!el.classList.contains('reveal-3d')) el.classList.add('reveal-3d');
      if (reduced || !io) {
        el.classList.add('in-view');
        return;
      }
      el.style.transitionDelay = Math.min((idx % 6) * 55, 280) + 'ms';
      io.observe(el);
    });
  }

  /* 5. Desktop 3D Card Tilt & Magnetic Buttons */
  function bindInteractive3D() {
    if (reduced || !finePointer) return;
    document.addEventListener('mousemove', e => {
      const card = e.target.closest('.card, .hero-collage, .cat-tile');
      if (card) {
        const r = card.getBoundingClientRect();
        const x = (e.clientX - r.left) / r.width;
        const y = (e.clientY - r.top) / r.height;
        const rx = (0.5 - y) * 7;
        const ry = (x - 0.5) * 8;
        card.style.setProperty('--mx', (x * 100).toFixed(1) + '%');
        card.style.setProperty('--my', (y * 100).toFixed(1) + '%');
        card.style.transform = `perspective(950px) translateY(-5px) rotateX(${rx.toFixed(2)}deg) rotateY(${ry.toFixed(2)}deg)`;
      }
      const mag = e.target.closest('.btn-primary, .magnetic-btn');
      if (mag) {
        const r = mag.getBoundingClientRect();
        const dx = (e.clientX - (r.left + r.width / 2)) * 0.16;
        const dy = (e.clientY - (r.top + r.height / 2)) * 0.22;
        mag.style.transform = `translate3d(${dx.toFixed(1)}px, ${dy.toFixed(1)}px, 0)`;
      }
    }, { passive: true });

    document.addEventListener('mouseout', e => {
      const card = e.target.closest('.card, .hero-collage, .cat-tile');
      if (card && !card.contains(e.relatedTarget)) {
        card.style.transform = '';
      }
      const mag = e.target.closest('.btn-primary, .magnetic-btn');
      if (mag && !mag.contains(e.relatedTarget)) {
        mag.style.transform = '';
      }
    });
  }

  /* 6. Smooth Page Transitions on Internal Links */
  function bindPageTransitions() {
    if (reduced) return;
    document.addEventListener('click', e => {
      const a = e.target.closest('a[href]');
      if (!a || a.target === '_blank' || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      const href = a.getAttribute('href') || '';
      if (!href || href.startsWith('#') || href.startsWith('mailto:') || href.startsWith('tel:') || href.startsWith('javascript:')) return;
      const url = new URL(a.href, location.origin);
      if (url.origin !== location.origin || url.pathname.startsWith('/admin')) return;
      if (url.pathname === location.pathname && url.search === location.search) return;
      e.preventDefault();
      document.body.style.transition = 'opacity 0.22s ease';
      document.body.style.opacity = '0.25';
      setTimeout(() => { location.href = a.href; }, 180);
    });
  }

  window.MMMotion = { observeReveals };

  const boot = () => {
    initParallax();
    observeReveals(document);
    bindInteractive3D();
    bindPageTransitions();
    const grid = document.getElementById('productGrid');
    if (grid) new MutationObserver(() => observeReveals(grid)).observe(grid, { childList: true });
    const catGrid = document.querySelector('.category-grid, .cat-strip');
    if (catGrid) new MutationObserver(() => observeReveals(catGrid)).observe(catGrid, { childList: true });
  };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
