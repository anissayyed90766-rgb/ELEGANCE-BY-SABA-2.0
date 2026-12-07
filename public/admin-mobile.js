/* Admin mobile helper: har table cell par uska column-naam (data-label) laga deta hai,
   taaki phone par table "card" ki tarah saaf dikhe. Desktop par koi asar nahi. */
(function () {
  function label() {
    document.querySelectorAll('.table-wrap table').forEach(function (t) {
      var heads = Array.prototype.map.call(t.querySelectorAll('thead th'), function (h) { return h.textContent.trim(); });
      t.querySelectorAll('tbody tr').forEach(function (r) {
        Array.prototype.forEach.call(r.children, function (c, i) {
          if (c.tagName === 'TD' && !c.hasAttribute('data-label')) c.setAttribute('data-label', heads[i] || '');
        });
      });
    });
  }
  new MutationObserver(label).observe(document.body, { childList: true, subtree: true });
  label();
})();
