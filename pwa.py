"""Installable-app (PWA) support for the school systems.

Serves /manifest.webmanifest, /sw.js and /offline. The service worker caches static files and, for
offline use, a copy of each page a signed-in person opens (kept per account and deleted on sign-out). Forms sent
without internet are queued on the device and synced automatically when the connection returns.
"""
import hashlib
import json
from pathlib import Path

from flask import Response, render_template_string

OFFLINE_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="theme-color" content="{{ theme }}">
<title>Offline | {{ name }}</title><link rel="stylesheet" href="/static/style.css"></head>
<body style="margin:0;min-height:100vh;display:grid;place-items:center;background:{{ background }};font-family:system-ui,sans-serif">
<main style="max-width:420px;margin:24px;padding:32px 26px;background:#fff;border-radius:18px;text-align:center;box-shadow:0 12px 40px #0001">
<img src="/static/icons/icon-192.png" alt="" width="84" height="84" style="border-radius:20px">
<h1 style="font-size:22px;margin:18px 0 8px;color:{{ theme }}">You are offline</h1>
<p style="color:#4a4452;line-height:1.6;margin:0 0 20px">This page has not been opened on this device while online, so there is no saved copy of it yet. Pages you have opened before still work offline, and changes you make are kept and sent automatically when the internet returns.</p>
<a href="/" style="display:inline-block;background:{{ theme }};color:#fff;padding:12px 22px;border-radius:10px;font-weight:700;text-decoration:none">Try again</a>
</main></body></html>"""

SERVICE_WORKER = r"""'use strict';
// Kings Gate offline mode.
//  - Static files: cached, refreshed in the background.
//  - Pages: fetched from the network; a copy of each page a signed-in person opens is kept for that person only,
//    so it can be shown when there is no internet. Signing out deletes that person's copies.
//  - Forms submitted with no internet are kept on this device (IndexedDB) and sent automatically, in order,
//    when the connection returns (Background Sync where the browser supports it, otherwise when a page opens or
//    the device comes back online). Each change carries an ID so the server never saves it twice, and a change is
//    only ever sent under the same account that made it.
const STATIC = 'kg-static-__VERSION__';
const OFFLINE_URL = '/offline';
const PRECACHE = __PRECACHE__;
const NO_QUEUE = ['/login', '/logout', '/admin/', '/import', '/communications', '/portal/pay', '/fees/mobile-money', '/webhooks/', '/sync/'];
const DB = 'kg-offline', DBV = 1;
const NO_WARM = ['/login', '/logout', '/admin/', '/sync/', '/private/', '/offline', '/portal/pay', '/export', '/import/template'];

function idb() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB, DBV);
    req.onupgradeneeded = () => { const d = req.result;
      if (!d.objectStoreNames.contains('queue')) d.createObjectStore('queue', { keyPath: 'id' });
      if (!d.objectStoreNames.contains('failed')) d.createObjectStore('failed', { keyPath: 'id' });
      if (!d.objectStoreNames.contains('meta')) d.createObjectStore('meta'); };
    req.onsuccess = () => resolve(req.result); req.onerror = () => reject(req.error);
  });
}
async function tx(store, mode, fn) {
  const d = await idb();
  return new Promise((resolve, reject) => {
    const t = d.transaction(store, mode), st = t.objectStore(store); let out;
    Promise.resolve(fn(st)).then(v => { out = v; });
    t.oncomplete = () => resolve(out); t.onerror = () => reject(t.error);
  });
}
const all = store => tx(store, 'readonly', st => new Promise(r => { const q = st.getAll(); q.onsuccess = () => r(q.result || []); }));
const put = (store, value, key) => tx(store, 'readwrite', st => { key === undefined ? st.put(value) : st.put(value, key); });
const del = (store, key) => tx(store, 'readwrite', st => { st.delete(key); });
const getMeta = key => tx('meta', 'readonly', st => new Promise(r => { const q = st.get(key); q.onsuccess = () => r(q.result); }));

async function notify(msg) { (await self.clients.matchAll({ includeUncontrolled: true })).forEach(c => c.postMessage(Object.assign({ kg: 'sync' }, msg))); }
async function status(extra) {
  const user = await getMeta('user'), q = await all('queue'), f = await all('failed');
  const mine = q.filter(i => i.user === user);
  await notify(Object.assign({ pending: mine.length, otherUser: q.length - mine.length, failed: f.filter(i => i.user === user) }, extra || {}));
}

self.addEventListener('install', event => {
  event.waitUntil(caches.open(STATIC).then(cache => cache.addAll(PRECACHE)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k.startsWith('kg-static-') && k !== STATIC || k.startsWith('school-static-')).map(k => caches.delete(k))))
    .then(() => self.clients.claim())
    .then(() => whoAmI()).then(user => { if (user !== undefined) warm(['/'], user); }));   // get the device ready straight away
});

function savedPage(back) {
  const href = back && new URL(back).origin === self.location.origin ? back : '/';
  return new Response(`<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Saved on this device</title><link rel="stylesheet" href="/static/style.css"></head>
<body style="margin:0;min-height:100vh;display:grid;place-items:center;background:#f7f6fa;font-family:system-ui,sans-serif">
<main style="max-width:440px;margin:24px;padding:30px 26px;background:#fff;border-radius:18px;text-align:center;box-shadow:0 12px 40px #0001">
<div style="font-size:40px" aria-hidden="true">💾</div><h1 style="font-size:22px;margin:12px 0 8px;color:#50106e">Saved on this device</h1>
<p style="color:#4a4452;line-height:1.6;margin:0 0 20px">There is no internet connection right now, so this change has been kept on this device. It will be sent to the school system automatically as soon as the connection returns. You can keep working.</p>
<a href="${href}" style="display:inline-block;background:#50106e;color:#fff;padding:12px 22px;border-radius:10px;font-weight:700;text-decoration:none">Continue</a>
</main></body></html>`, { status: 200, headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' } });
}

async function queueForm(request, copy) {
  const user = await getMeta('user');
  if (user === undefined) return null;                       // nobody signed in on this device: cannot keep it
  const form = await copy.formData(), fields = [];
  for (const [k, v] of form.entries()) fields.push([k, v]);
  const id = (self.crypto && crypto.randomUUID) ? crypto.randomUUID() : String(Date.now()) + Math.random().toString(16).slice(2);
  await put('queue', { id, user, url: request.url, fields, created: Date.now(), from: request.referrer || '' });
  try { await self.registration.sync.register('kg-sync'); } catch (e) {}
  await status({ state: 'queued' });
  return savedPage(request.referrer);
}

self.addEventListener('fetch', event => {
  const request = event.request, url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  if (request.method === 'POST' && request.mode === 'navigate') {
    if (NO_QUEUE.some(p => url.pathname.startsWith(p))) return;
    const copy = request.clone();
    event.respondWith(fetch(request).catch(async () => (await queueForm(request, copy)) || caches.match(OFFLINE_URL)));
    return;
  }
  if (request.method !== 'GET') return;

  if (request.mode === 'navigate') {
    lastNav = Date.now();                                   // the person is moving around: background downloads wait
    event.respondWith((async () => {
      try {
        const response = await fetch(request);
        lastNav = Date.now();
        const user = response.headers.get('X-KG-User');
        if (user) {
          // Show the page straight away; keeping the offline copy happens afterwards, in the background.
          const copy = response.ok && response.headers.get('X-KG-Offline') === 'keep' ? response.clone() : null;
          event.waitUntil((async () => {
            await put('meta', Number(user), 'user');
            if (copy) await keepPage(user, request.url, copy);
            const w = await getMeta('warmed');
            if (!w || w.user !== Number(user) || Date.now() - w.at > FRESH) warm(['/'], Number(user));   // no page script needed
          })().catch(() => {}));
        }
        if (url.pathname === '/login') flush();
        return response;
      } catch (err) {
        const user = await getMeta('user');
        const cache = user !== undefined && await caches.open('kg-pages-u' + user);
        const plain = new URL(request.url); plain.hash = '';
        const hit = cache && (await cache.match(plain.href, { ignoreVary: true }) || await cache.match(request, { ignoreVary: true }));
        if (hit) return hit.redirected ? new Response(await hit.blob(), { status: hit.status, headers: hit.headers }) : hit;
        return caches.match(OFFLINE_URL);
      }
    })());
    return;
  }
  if (url.pathname.startsWith('/static/')) {
    const code = /\.(js|css)$/.test(url.pathname);
    if (url.searchParams.has('v')) {                         // e.g. /static/app.js?v=1a2b3c: the file for this exact release
      event.respondWith(caches.open(STATIC).then(async cache => {
        const hit = await cache.match(request);
        if (hit) return hit;
        try { const r = await fetch(request); if (r.ok && r.type === 'basic') cache.put(request, r.clone()); return r; }
        catch (e) { return (await cache.match(request, { ignoreSearch: true })) || Response.error(); }
      }));
      return;
    }
    event.respondWith(caches.open(STATIC).then(async cache => {
      const cached = await cache.match(request, { ignoreSearch: code });
      const network = fetch(request).then(response => { if (response.ok && response.type === 'basic') cache.put(request, response.clone()); return response; });
      if (code) return network.catch(() => cached || Response.error());   // newest code when online, saved copy offline
      return cached || network.catch(() => cached);
    }));
  }
});

// A page reached through a redirect (for example the start address '/' -> '/dashboard') cannot be replayed as-is,
// so store a clean copy under both the address asked for and the final address.
async function keepPage(user, askedUrl, response) {
  const headers = new Headers(response.headers); headers.set('X-KG-Saved', String(Date.now()));
  const copy = new Response(await response.clone().blob(), { status: response.status, statusText: response.statusText, headers });
  const cache = await caches.open('kg-pages-u' + user);
  const strip = u => { const x = new URL(u); x.hash = ''; return x.href; };
  await cache.put(strip(askedUrl), copy.clone());
  if (response.url && strip(response.url) !== strip(askedUrl)) await cache.put(strip(response.url), copy);
}

// Download the person's pages in the background, so the whole menu works offline without visiting each page first.
// Resumable: a page saved in the last 20 minutes is skipped, so an interrupted download (phone locked, slow network)
// carries on where it stopped the next time a page opens. Progress is reported to open pages.
const FRESH = 3 * 60 * 60 * 1000;    // a page opened by the person is refreshed on every visit anyway
let warming = null, lastNav = 0;
const sleep = ms => new Promise(r => setTimeout(r, ms));
// Background downloads must never slow down what the person is doing: wait until they have not opened a page for a few seconds.
async function idle() { while (Date.now() - lastNav < 4000) await sleep(1000); }
async function warm(urls, user) {
  if (warming) return warming;
  warming = (async () => {
    const seen = new Set(), queue = [];
    const add = u => { try { const x = new URL(u, self.location.origin); x.hash = '';
      if (x.origin !== self.location.origin || NO_WARM.some(p => x.pathname.startsWith(p)) || /\.(csv|xlsx|pdf|sql|png|jpe?g)$/i.test(x.pathname)) return;
      if (!seen.has(x.href)) { seen.add(x.href); queue.push(x.href); } } catch (e) {} };
    urls.forEach(add);
    const cache = await caches.open('kg-pages-u' + user);
    let done = 0, saved = 0, stopped = false;
    const report = finished => notify({ kg: 'warm', done, total: seen.size, saved, finished });
    while (queue.length && done < 900 && !stopped) {
      let fetched = false;
      const batch = queue.splice(0, 1);                    // one page at a time, so the school's server stays free for people
      await Promise.all(batch.map(async url => {
        try {
          const old = await cache.match(url, { ignoreVary: true });
          const path = new URL(url).pathname, follow = path === '/students' || path === '/fees/new';
          if (old && !old.redirected && Date.now() - Number(old.headers.get('X-KG-Saved') || 0) < FRESH && !follow && path !== '/') { done++; return; }
          await idle(); fetched = true;
          const r = await fetch(url, { credentials: 'same-origin', headers: { 'X-KG-Prefetch': '1' }, redirect: 'follow', priority: 'low' });
          if (r.headers.get('X-KG-User') !== String(user)) { stopped = true; return; }   // signed out meanwhile
          if (r.ok && r.headers.get('X-KG-Offline') === 'keep') {
            await keepPage(user, url, r); saved++;
            if (path === '/') {                                             // the home page carries the person's menu
              const html = await r.clone().text(), menu = (html.split('data-pn-drawer')[1] || '').split('</nav>')[0];
              for (const m of menu.matchAll(/href="(\/[^"#]*)"/g)) {
                add(m[1].replace(/&amp;/g, '&'));
                const mod = m[1].match(/^\/modules\/([a-z0-9-]+)$/); if (mod) add('/modules/' + mod[1] + '/new');
              }
              ['/students/new', '/fees/new', '/change-password'].forEach(add);
            }
            if (follow) {                                                  // pupil profiles and payment forms, one level down
              const html = await r.clone().text();
              for (const m of html.matchAll(/href="(\/(?:students\/\d+|fees\/new\/\d+))"/g)) add(m[1]);
            }
          }
        } catch (e) { stopped = !navigator.onLine; }
        done++;
      }));
      if (done % 12 === 0) report(false);
      if (fetched) await sleep(300);
    }
    if (!stopped) await put('meta', { user, at: Date.now(), pages: seen.size }, 'warmed');
    report(!stopped);
  })().finally(() => { warming = null; });
  return warming;
}

// Who is signed in on this device: remembered from page responses, otherwise asked from the server.
async function whoAmI() {
  const known = await getMeta('user'); if (known !== undefined) return known;
  try { const r = await fetch('/sync/token', { credentials: 'same-origin', cache: 'no-store' });
    if (r.ok) { const j = await r.json(); await put('meta', j.user, 'user'); return j.user; } } catch (e) {}
  return undefined;
}

let flushing = null;
function flush() { if (!flushing) flushing = doFlush().finally(() => { flushing = null; }); return flushing; }
async function doFlush() {
  const queue = (await all('queue')).sort((a, b) => a.created - b.created);
  if (!queue.length) { await status({ state: 'idle' }); return; }
  let token;
  try {
    const r = await fetch('/sync/token', { credentials: 'same-origin', cache: 'no-store' });
    if (r.status === 401) { await status({ state: 'signin' }); return; }
    if (!r.ok) throw new Error('token');
    token = await r.json();
  } catch (e) { await status({ state: 'offline' }); return; }
  await put('meta', token.user, 'user');
  let synced = 0;
  await status({ state: 'syncing' });
  for (const item of queue) {
    if (item.user !== token.user) continue;                  // only the account that made a change may send it
    const body = new FormData();
    for (const [k, v] of item.fields) body.append(k, k === '_csrf' ? token.csrf : v);
    let res;
    try { res = await fetch(item.url, { method: 'POST', body, credentials: 'same-origin', headers: { 'X-Offline-Id': item.id, 'X-Offline-User': String(token.user) } }); }
    catch (e) { await status({ state: 'offline', synced }); return; }   // connection dropped again: try later
    let result = null;
    try { result = await res.clone().json(); } catch (e) {}
    if (result && (result.status === 'ok' || result.status === 'duplicate')) { await del('queue', item.id); synced++; }
    else if (res.status === 401) { await status({ state: 'signin', synced }); return; }
    else {
      const messages = result && result.messages && result.messages.length ? result.messages : [['error', 'The school system could not save this change (code ' + res.status + ').']];
      await put('failed', Object.assign({}, item, { messages, url: item.url, failedAt: Date.now(), fields: item.fields.filter(([k, v]) => typeof v === 'string' && k !== '_csrf') }));
      await del('queue', item.id);
    }
  }
  await status({ state: 'done', synced });
}

self.addEventListener('sync', event => { if (event.tag === 'kg-sync') event.waitUntil(flush()); });
self.addEventListener('message', event => {
  const m = event.data || {};
  if (m.kg === 'flush') event.waitUntil(flush());
  else if (m.kg === 'warm') event.waitUntil(whoAmI().then(u => u !== undefined && warm(['/'].concat(m.urls || []), u)));
  else if (m.kg === 'status') event.waitUntil(status());
  else if (m.kg === 'dismiss') event.waitUntil(del('failed', m.id).then(() => status()));
  else if (m.kg === 'logout') event.waitUntil((async () => {
    const user = await getMeta('user');
    if (user !== undefined) await caches.delete('kg-pages-u' + user);
    await del('meta', 'user'); await del('meta', 'warmed');
  })());
});
"""


def _asset_version(static_dir: Path) -> str:
    digest = hashlib.sha256()
    for name in ('style.css', 'app.js', 'phone-nav.css', 'phone-nav.js', 'phone.css'):
        path = static_dir / name
        if path.exists():
            digest.update(path.read_bytes())
    return digest.hexdigest()[:10]


def register_pwa(app, *, name, short_name, theme, background, description):
    static_dir = Path(app.static_folder)
    manifest = {
        'id': '/', 'name': name, 'short_name': short_name, 'description': description,
        'start_url': '/', 'scope': '/', 'display': 'standalone', 'orientation': 'any',
        'background_color': background, 'theme_color': theme, 'lang': 'en', 'categories': ['education'],
        'icons': [
            {'src': '/static/icons/icon-192.png', 'sizes': '192x192', 'type': 'image/png', 'purpose': 'any'},
            {'src': '/static/icons/icon-512.png', 'sizes': '512x512', 'type': 'image/png', 'purpose': 'any'},
            {'src': '/static/icons/icon-maskable-512.png', 'sizes': '512x512', 'type': 'image/png', 'purpose': 'maskable'},
        ],
    }
    code_files = [f for f in ('style.css', 'app.js', 'phone-nav.css', 'phone-nav.js', 'phone.css') if (static_dir / f).exists()]
    version = _asset_version(static_dir)
    precache = ['/offline'] + ['/static/' + f for f in code_files] + [f'/static/{f}?v={version}' for f in code_files] + [i['src'] for i in manifest['icons']]

    @app.url_defaults
    def _static_version(endpoint, values):
        # /static/app.js?v=<release>: a new address for each release, so phones can keep these files and still never run old code.
        if endpoint == 'static' and 'v' not in values and str(values.get('filename', '')).endswith(('.js', '.css')):
            values['v'] = version

    worker = SERVICE_WORKER.replace('__VERSION__', version).replace('__PRECACHE__', json.dumps(precache))
    manifest_json = json.dumps(manifest, indent=2)

    @app.route('/manifest.webmanifest', endpoint='pwa_manifest')
    def pwa_manifest():
        return Response(manifest_json, mimetype='application/manifest+json', headers={'Cache-Control': 'no-cache'})

    @app.route('/sw.js', endpoint='pwa_sw')
    def pwa_sw():
        return Response(worker, mimetype='application/javascript',
                        headers={'Cache-Control': 'no-cache', 'Service-Worker-Allowed': '/'})

    @app.route('/offline', endpoint='pwa_offline')
    def pwa_offline():
        return render_template_string(OFFLINE_PAGE, name=name, theme=theme, background=background)

    return {'pwa_manifest', 'pwa_sw', 'pwa_offline'}
