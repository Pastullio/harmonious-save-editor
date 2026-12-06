/* light/dark for the web pages, as in DryDock: localStorage hse-theme ('light' | 'dark'), else the system's choice;
   every .theme button switches it and shows the sun (go light) or the moon (go dark). Runs before the page draws. */
(function () {
  var K = 'hse-theme', root = document.documentElement, mq = window.matchMedia ? matchMedia('(prefers-color-scheme: dark)') : null;
  var SUN = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><circle cx="12" cy="12" r="4.2"/><path d="M12 2.5v2.2M12 19.3v2.2M2.5 12h2.2M19.3 12h2.2M5.3 5.3l1.6 1.6M17.1 17.1l1.6 1.6M5.3 18.7l1.6-1.6M17.1 6.9l1.6-1.6"/></svg>';
  var MOON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" aria-hidden="true"><path d="M20 14.6A8.2 8.2 0 0 1 9.4 4a8.2 8.2 0 1 0 10.6 10.6z"/></svg>';
  try { var t = localStorage.getItem(K); if (t === 'dark' || t === 'light') root.setAttribute('data-theme', t); } catch (e) {}
  function dark() { var t = root.getAttribute('data-theme'); return t ? t === 'dark' : !!(mq && mq.matches); }
  function sync() {
    var d = dark(), label = d ? 'Light mode' : 'Dark mode';
    document.querySelectorAll('.theme').forEach(function (b) { b.innerHTML = d ? SUN : MOON; b.title = label; b.setAttribute('aria-label', label); });
  }
  document.addEventListener('click', function (e) {
    if (!e.target.closest || !e.target.closest('.theme')) return;
    var next = dark() ? 'light' : 'dark'; root.setAttribute('data-theme', next);
    try { localStorage.setItem(K, next); } catch (err) {}
    sync();
  });
  if (mq && mq.addEventListener) mq.addEventListener('change', sync);
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', sync); else sync();
})();
