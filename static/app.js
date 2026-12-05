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

/* ---- Webcam capture for passport photographs -------------------------------
   Adds a "Take photo" button beside every passport photo upload. The captured
   picture is placed in the normal file input, so the server validates and
   stores it exactly like an uploaded file. Needs HTTPS (or localhost). */
(function () {
  function setup(input) {
    if (input.dataset.cameraReady) return;
    input.dataset.cameraReady = '1';
    var box = document.createElement('div');
    box.className = 'cam-box';
    var openBtn = document.createElement('button');
    openBtn.type = 'button'; openBtn.className = 'btn ghost cam-open'; openBtn.textContent = '📷 Take photo with camera';
    var msg = document.createElement('p'); msg.className = 'cam-msg subtle'; msg.setAttribute('role', 'status');
    var panel = document.createElement('div'); panel.className = 'cam-panel'; panel.hidden = true;
    var video = document.createElement('video'); video.autoplay = true; video.muted = true; video.setAttribute('playsinline', '');
    var canvas = document.createElement('canvas'); canvas.hidden = true;
    var bar = document.createElement('div'); bar.className = 'cam-bar';
    function mk(t, c) { var b = document.createElement('button'); b.type = 'button'; b.className = c; b.textContent = t; return b; }
    var snap = mk('Capture', 'btn cam-snap'), retake = mk('Retake', 'btn ghost cam-retake'), close = mk('Cancel', 'btn ghost cam-close');
    var flip = mk('\u21c4 Switch camera', 'btn ghost cam-switch');
    flip.setAttribute('aria-label', 'Switch camera (front, back or another webcam)');
    retake.hidden = true; flip.hidden = true;
    bar.appendChild(snap); bar.appendChild(flip); bar.appendChild(retake); bar.appendChild(close);
    panel.appendChild(video); panel.appendChild(canvas); panel.appendChild(bar);
    box.appendChild(openBtn); box.appendChild(msg); box.appendChild(panel);
    input.parentNode.insertBefore(box, input.nextSibling);

    var stream = null;
    // Switchable camera: every camera the browser reports (front/back on phones, each webcam on a computer).
    // The last one chosen is remembered on this device. Without device ids, front/back is toggled instead.
    var KEY = 'school-camera-device', KEY_F = 'school-camera-facing';
    function stored(k) { try { return localStorage.getItem(k) || ''; } catch (e) { return ''; } }
    function store(k, v) { try { if (v) localStorage.setItem(k, v); } catch (e) {} }
    // Front or back is also remembered: it still works where a browser changes camera ids between visits.
    var cams = [], camIndex = -1, facing = stored(KEY_F) === 'environment' ? 'environment' : 'user';
    var touch = !!(window.matchMedia && window.matchMedia('(pointer: coarse)').matches);
    function canSwitch() { return cams.length > 1 || (cams.length === 0 && touch); }
    function remembered() { return stored(KEY); }
    function remember(id) { store(KEY, id); }
    function constraints() {
      var v = { width: { ideal: 1280 }, height: { ideal: 960 } };
      var id = camIndex >= 0 && cams[camIndex] ? cams[camIndex].deviceId : remembered();
      if (id) v.deviceId = { exact: id }; else v.facingMode = facing;
      return { video: v, audio: false };
    }
    function describe(track) {
      var set = track && track.getSettings ? track.getSettings() : {};
      var label = (track && track.label) || '';
      var rear = set.facingMode === 'environment' || /back|rear|environment/i.test(label);
      panel.classList.toggle('cam-rear', rear);        // the back camera is not mirrored
      if (set.facingMode === 'user' || set.facingMode === 'environment') { facing = set.facingMode; store(KEY_F, facing); }
      else if (rear) { facing = 'environment'; store(KEY_F, facing); }
      return { id: set.deviceId || '', rear: rear, label: label };
    }
    function listCameras(track) {
      var now = describe(track);
      if (!navigator.mediaDevices.enumerateDevices) { cams = []; flip.hidden = !canSwitch(); return; }
      navigator.mediaDevices.enumerateDevices().then(function (list) {
        cams = list.filter(function (d) { return d.kind === 'videoinput' && d.deviceId; });
        camIndex = -1;
        for (var i = 0; i < cams.length; i++) { if (cams[i].deviceId === now.id) { camIndex = i; break; } }
        if (now.id) remember(now.id);
        flip.hidden = !canSwitch();
      }).catch(function () { cams = []; flip.hidden = !canSwitch(); });
    }
    function stop() { if (stream) { stream.getTracks().forEach(function (t) { t.stop(); }); stream = null; } video.srcObject = null; }
    function say(t) { msg.textContent = t || ''; }
    function show(live) { video.hidden = !live; canvas.hidden = live; snap.hidden = !live; retake.hidden = live; flip.hidden = !live || !canSwitch(); }

    var attempt = 0;
    function start() {
      var mine = ++attempt;
      say('');
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        say(window.isSecureContext ? 'This browser cannot use the camera. Please upload a photo file instead.' : 'The camera only works on a secure (https) connection. Please upload a photo file instead.');
        return;
      }
      navigator.mediaDevices.getUserMedia(constraints()).then(function (s) {
        if (mine !== attempt) { s.getTracks().forEach(function (t) { t.stop(); }); return; }
        stream = s; video.srcObject = s; panel.hidden = false; openBtn.hidden = true; show(true);
        listCameras(s.getVideoTracks()[0]);
        var p = video.play(); if (p && p.catch) p.catch(function () {});
      }).catch(function (e) {
        if (mine !== attempt) return;
        var n = e && e.name;
        if (n === 'NotReadableError' || n === 'TrackStartError') { say('That camera is busy in another app. Close the other app, or switch to another camera.'); return; }
        if (n === 'OverconstrainedError' || n === 'NotFoundError') {
          // A remembered or chosen camera is no longer there: forget it and fall back to the default camera once.
          if (camIndex >= 0 || remembered()) { camIndex = -1; try { localStorage.removeItem(KEY); } catch (err) {} start(); return; }
        }
        say(n === 'NotAllowedError' || n === 'SecurityError' ? 'Camera permission was blocked. Allow the camera for this site in your browser settings, or upload a photo file.'
          : n === 'NotFoundError' || n === 'OverconstrainedError' ? 'No camera was found on this device. Please upload a photo file instead.'
          : 'The camera could not be started. Please upload a photo file instead.');
      });
    }
    function closePanel() { stop(); panel.hidden = true; openBtn.hidden = false; }

    snap.addEventListener('click', function () {
      var w = video.videoWidth, h = video.videoHeight;
      if (!w || !h) { say('The camera is still starting. Try again in a moment.'); return; }
      canvas.width = w; canvas.height = h;
      canvas.getContext('2d').drawImage(video, 0, 0, w, h);
      canvas.toBlob(function (blob) {
        if (!blob) { say('The photo could not be captured. Please try again.'); return; }
        try {
          var file = new File([blob], 'camera-photo.jpg', { type: 'image/jpeg' });
          var dt = new DataTransfer(); dt.items.add(file); input.files = dt.files;
          input.dispatchEvent(new Event('change', { bubbles: true }));
        } catch (err) { say('This browser could not attach the photo. Please upload a photo file instead.'); closePanel(); return; }
        stop(); show(false); say('Photo captured and attached. Save the form to keep it, or Retake.');
      }, 'image/jpeg', 0.92);
    });
    retake.addEventListener('click', function () { input.value = ''; start(); });
    flip.addEventListener('click', function () {
      if (cams.length > 1) { camIndex = (camIndex + 1) % cams.length; remember(cams[camIndex].deviceId); }
      else { facing = facing === 'user' ? 'environment' : 'user'; store(KEY_F, facing); camIndex = -1; try { localStorage.removeItem(KEY); } catch (e) {} }
      stop(); start();
      say(cams.length > 1 ? 'Switched to camera ' + (camIndex + 1) + ' of ' + cams.length + (cams[camIndex].label ? ': ' + cams[camIndex].label : '') + '.' : 'Switched camera.');
    });
    close.addEventListener('click', function () { closePanel(); say(input.files && input.files.length ? 'Photo attached.' : ''); });
    openBtn.addEventListener('click', start);
    window.addEventListener('pagehide', stop);
  }
  function init() { Array.prototype.forEach.call(document.querySelectorAll('input[type=file][name=passport_photo]'), setup); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();

/* User form: a new Subject Teacher defaults to all three JHS classes (Basic 7-9). */
(function () {
  function init() {
    var role = document.querySelector('select[name=role]'), cls = document.querySelector('select[name=assigned_class]');
    if (!role || !cls) return;
    role.addEventListener('change', function () {
      if (role.value === 'Subject Teacher' && !cls.value) {
        for (var i = 0; i < cls.options.length; i++) { if (cls.options[i].value === 'ST:Basic 7,Basic 8,Basic 9') { cls.selectedIndex = i; break; } }
      }
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();

/* Phone menu: mark the sidebar link for the current page, so the menu highlights it and scrolls to it when opened. */
(function () {
  function init() {
    var links = document.querySelectorAll('.sidebar nav a[href]'), here = location.pathname, best = null;
    Array.prototype.forEach.call(links, function (a) {
      var p = a.pathname;
      if (p === here || (p.length > 1 && here.indexOf(p + '/') === 0)) { if (!best || p.length > best.pathname.length) best = a; }
    });
    if (best) best.setAttribute('aria-current', 'page');
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();

/* Offline mode: shows whether you are offline, how many changes are waiting on this device, and sync results.
   The service worker (sw.js) keeps the changes and sends them when the internet returns. */
(function () {
  if (!('serviceWorker' in navigator)) return;
  var bar = null, hideTimer = null;
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text) e.textContent = text; return e; }
  function show(kind, text, failed) {
    if (!bar) { bar = el('div', 'kg-sync'); bar.setAttribute('role', 'status'); bar.setAttribute('aria-live', 'polite'); bar.title = 'Tap to close';
      bar.addEventListener('click', function (e) { if (!e.target.closest('button')) { clearTimeout(hideTimer); bar.hidden = true; } });
      document.body.appendChild(bar); }
    clearTimeout(hideTimer);
    bar.className = 'kg-sync kg-sync-' + kind; bar.textContent = '';
    bar.appendChild(el('span', 'kg-sync-text', text));
    (failed || []).forEach(function (f) {
      var row = el('div', 'kg-sync-failed');
      var what = (f.url || '').replace(location.origin, '');
      row.appendChild(el('span', '', 'Not saved (' + what + '): ' + ((f.messages && f.messages[0] && f.messages[0][1]) || 'check this change') + ' '));
      var b = el('button', 'kg-sync-dismiss', 'Dismiss'); b.type = 'button';
      b.addEventListener('click', function () { post({ kg: 'dismiss', id: f.id }); });
      row.appendChild(b); bar.appendChild(row);
    });
    bar.hidden = false;
    if (kind === 'offline' && !(failed && failed.length)) hideTimer = setTimeout(function () { bar.hidden = true; }, 15000);
  }
  function offlineNotice(text, failed) {
    // Shown once each time the device goes offline (and again when a change is saved), for 15 seconds.
    var seen = false; try { seen = sessionStorage.getItem('kg-offline-shown') === '1'; } catch (x) {}
    if (seen) return;
    try { sessionStorage.setItem('kg-offline-shown', '1'); } catch (x) {}
    show('offline', text, failed);
  }
  function hideSoon() { clearTimeout(hideTimer); hideTimer = setTimeout(function () { if (bar && navigator.onLine) bar.hidden = true; }, 6000); }
  function post(msg) { navigator.serviceWorker.ready.then(function (r) { if (r.active) r.active.postMessage(msg); }); }
  function plural(n, w) { return n + ' ' + w + (n === 1 ? '' : 's'); }

  navigator.serviceWorker.addEventListener('message', function (e) {
    var m = e.data || {}; if (m.kg !== 'sync') return;
    var waiting = m.pending ? ' ' + plural(m.pending, 'change') + ' saved on this device will be sent automatically.' : '';
    var others = m.otherUser ? ' ' + plural(m.otherUser, 'change') + ' from another account will be sent when that person signs in.' : '';
    if (m.state === 'queued') show('offline', 'Saved on this device. It will be sent automatically when the internet returns.' + (m.pending > 1 ? ' ' + plural(m.pending, 'change') + ' waiting.' : ''), m.failed);
    else if (!navigator.onLine || m.state === 'offline') offlineNotice( 'You are offline. Your pages are available from this device.' + (waiting || ' Changes you make are kept on this device and sent when the internet returns.') + others, m.failed);
    else if (m.state === 'syncing') show('syncing', 'Back online: sending ' + plural(m.pending, 'saved change') + '…', m.failed);
    else if (m.state === 'signin') show('signin', 'Sign in to send ' + plural(m.pending, 'change') + ' saved on this device.' + others, m.failed);
    else if (m.state === 'done' && m.synced) { show('done', 'Synced: ' + plural(m.synced, 'change') + ' made offline ' + (m.synced === 1 ? 'is' : 'are') + ' now saved in the school system.' + waiting + others, m.failed); if (!m.failed || !m.failed.length) hideSoon(); }
    else if (m.failed && m.failed.length) show('error', plural(m.failed.length, 'change') + ' made offline could not be saved:', m.failed);
    else if (m.pending || m.otherUser) show('waiting', (waiting || '') + others);
    else if (bar && navigator.onLine) bar.hidden = true;
  });
  window.addEventListener('offline', function () { try { sessionStorage.removeItem('kg-offline-shown'); } catch (x) {}
    offlineNotice('You are offline. Your pages are available from this device. Changes you make are kept on this device and sent when the internet returns.'); });
  window.addEventListener('online', function () { try { sessionStorage.removeItem('kg-offline-shown'); } catch (x) {} if (bar && bar.className.indexOf('kg-sync-offline') >= 0) bar.hidden = true; post({ kg: 'flush' }); });
  function start() {
    if (navigator.onLine) post({ kg: 'flush' }); else post({ kg: 'status' });
    var out = document.querySelector('form[action$="/logout"]');
    if (out) out.addEventListener('submit', function () { post({ kg: 'logout' }); });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();

/* Offline mode: after signing in, ask the service worker to download this person's menu pages and entry forms in the
   background, so the system works offline without opening every page first. Pages saved in the last 20 minutes are
   skipped, so an interrupted download simply carries on next time. Shows progress, then "Ready to work offline". */
(function () {
  if (!('serviceWorker' in navigator) || !document.querySelector('.sidebar nav')) return;
  var saveData = navigator.connection && navigator.connection.saveData;
  function urls() {
    var list = ['/'];
    Array.prototype.forEach.call(document.querySelectorAll('.sidebar nav a[href]'), function (a) {
      if (a.origin !== location.origin) return;
      list.push(a.pathname + a.search);
      var m = a.pathname.match(/^\/modules\/([a-z0-9-]+)$/);
      if (m) list.push('/modules/' + m[1] + '/new');
    });
    return list.concat(['/students/new', '/fees/new', '/change-password']);
  }
  function warm() {
    if (!navigator.onLine || saveData) return;
    navigator.serviceWorker.ready.then(function (r) { if (r.active) r.active.postMessage({ kg: 'warm', urls: urls() }); });
  }
  var chip = null, hide = null;
  function say(text, ok) {
    if (!chip) { chip = document.createElement('div'); chip.className = 'kg-ready'; chip.setAttribute('role', 'status'); document.body.appendChild(chip); }
    clearTimeout(hide); chip.textContent = text; chip.classList.toggle('ok', !!ok); chip.hidden = false;
    if (ok) hide = setTimeout(function () { chip.hidden = true; }, 5000);
  }
  navigator.serviceWorker.addEventListener('message', function (e) {
    var m = e.data || {}; if (m.kg !== 'warm') return;
    var announced = false; try { announced = sessionStorage.getItem('kg-ready') === '1'; } catch (x) {}
    if (!m.finished) { if (m.saved) say('Getting ready to work offline… ' + m.done + ' of ' + m.total + ' pages'); }
    else if (m.saved || !announced) { say('✓ Ready to work offline', true); try { sessionStorage.setItem('kg-ready', '1'); } catch (x) {} }
  });
  navigator.serviceWorker.addEventListener('controllerchange', function () { setTimeout(warm, 500); });   // new offline code took over
  window.addEventListener('online', function () { setTimeout(warm, 2000); });
  setInterval(function () { if (document.visibilityState === 'visible') warm(); }, 10 * 60 * 1000);
  if (document.readyState === 'complete') setTimeout(warm, 800); else window.addEventListener('load', function () { setTimeout(warm, 800); });
})();

/* "Check on WAEC" links: copy the pupil's index number so it can be pasted on the WAEC portal, which opens in a new tab. */
(function () {
  document.addEventListener('click', function (e) {
    var a = e.target.closest && e.target.closest('[data-copy]'); if (!a) return;
    var text = a.getAttribute('data-copy');
    function note(msg) { var t = document.createElement('div'); t.className = 'kg-ready ok'; t.setAttribute('role', 'status'); t.textContent = msg; document.body.appendChild(t); setTimeout(function () { t.remove(); }, 4000); }
    var done = a.getAttribute('data-copy-note') || ('Index number ' + text + ' copied — paste it on the WAEC page.');
    if (a.tagName === 'BUTTON') e.preventDefault();
    try { navigator.clipboard.writeText(text).then(function () { note(done); }, function () { note(text); }); }
    catch (x) { note(text); }
  });
})();

/* Pages opened with ?print=1 (the "Print" links beside each payslip) open the print dialog straight away. */
(function () {
  if (document.querySelector('[data-autoprint]')) window.addEventListener('load', function () { setTimeout(function () { window.print(); }, 300); });
})();
