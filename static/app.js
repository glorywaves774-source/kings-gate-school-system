document.addEventListener('click', function (e) {
  var t = e.target.closest('[data-print]'); if (t) { e.preventDefault(); window.print(); }
});
document.addEventListener('change', function (e) {
  var t = e.target.closest('[data-autosubmit]'); if (t && t.form) t.form.submit();
});

/* Installable app: service worker registration and a dismissible install prompt. */
(function () {
  if ('serviceWorker' in navigator && (location.protocol === 'https:' || location.hostname === 'localhost' || location.hostname === '127.0.0.1')) {
    window.addEventListener('load', function () { navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(function () {}); });
  }
  var standalone = (window.matchMedia && matchMedia('(display-mode: standalone)').matches) || navigator.standalone;
  if (standalone) return;
  try { if (localStorage.getItem('pwa-dismissed') === '1') return; } catch (e) {}
  var deferred = null, bar = null;
  function show(message, canInstall) {
    if (bar) return;
    bar = document.createElement('div'); bar.className = 'install-bar'; bar.setAttribute('role', 'region'); bar.setAttribute('aria-label', 'Install app');
    var text = document.createElement('span'); text.textContent = message; bar.appendChild(text);
    if (canInstall) {
      var go = document.createElement('button'); go.type = 'button'; go.className = 'install-go'; go.textContent = 'Install';
      go.addEventListener('click', function () { if (!deferred) return; deferred.prompt(); deferred.userChoice.finally(function () { deferred = null; hide(); }); });
      bar.appendChild(go);
    }
    var close = document.createElement('button'); close.type = 'button'; close.className = 'install-close'; close.setAttribute('aria-label', 'Dismiss'); close.textContent = '×';
    close.addEventListener('click', function () { try { localStorage.setItem('pwa-dismissed', '1'); } catch (e) {} hide(); });
    bar.appendChild(close); document.body.appendChild(bar);
  }
  function hide() { if (bar) { bar.remove(); bar = null; } }
  window.addEventListener('beforeinstallprompt', function (e) { e.preventDefault(); deferred = e; show('Install this app on your device for quick access.', true); });
  window.addEventListener('appinstalled', hide);
  if (/iphone|ipad|ipod/i.test(navigator.userAgent) && !/crios|fxios/i.test(navigator.userAgent)) {
    document.addEventListener('DOMContentLoaded', function () { show('To install: tap Share, then Add to Home Screen.', false); });
  }
})();
