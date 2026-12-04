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

SERVICE_WORKER = """'use strict';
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
    .then(() => self.clients.claim()));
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
    event.respondWith((async () => {
      try {
        const response = await fetch(request);
        const user = response.headers.get('X-KG-User');
        if (user) {
          await put('meta', Number(user), 'user');
          if (response.ok && response.headers.get('X-KG-Offline') === 'keep') (await caches.open('kg-pages-u' + user)).put(request, response.clone());
        }
        if (url.pathname === '/login') flush();
        return response;
      } catch (err) {
        const user = await getMeta('user');
        const hit = user !== undefined && await (await caches.open('kg-pages-u' + user)).match(request, { ignoreVary: true });
        return hit || caches.match(OFFLINE_URL);
      }
    })());
    return;
  }
  if (url.pathname.startsWith('/static/')) {
    event.respondWith(caches.open(STATIC).then(async cache => {
      const cached = await cache.match(request);
      const network = fetch(request).then(response => { if (response.ok && response.type === 'basic') cache.put(request, response.clone()); return response; }).catch(() => cached);
      return cached || network;
    }));
  }
});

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
  else if (m.kg === 'status') event.waitUntil(status());
  else if (m.kg === 'dismiss') event.waitUntil(del('failed', m.id).then(() => status()));
  else if (m.kg === 'logout') event.waitUntil((async () => {
    const user = await getMeta('user');
    if (user !== undefined) await caches.delete('kg-pages-u' + user);
    await del('meta', 'user');
  })());
});
"""


def _asset_version(static_dir: Path) -> str:
    digest = hashlib.sha256()
    for name in ('style.css', 'app.js'):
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
    precache = ['/offline', '/static/style.css', '/static/app.js'] + [i['src'] for i in manifest['icons']]
    worker = SERVICE_WORKER.replace('__VERSION__', _asset_version(static_dir)).replace('__PRECACHE__', json.dumps(precache))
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
