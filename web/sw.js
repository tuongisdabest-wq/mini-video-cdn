// Bộ điều phối cache: tải xa theo phút, ưu tiên chỗ vừa tua, giữ mảnh đã xem
const NAME = 'seg-v1', MAX_BYTES = 1.2e9, PARALLEL = 2;
let on = true, secs = 300, index = null;
const stat = {hit: 0, join: 0, miss: 0, left: 0};
const flight = new Map(), lists = new Map(), dirs = new Map();
const dirOf = url => new URL('.', url).href;
const state = dir => dirs.get(dir) || dirs.set(dir, {queue: [], workers: new Set(), latest: ''}).get(dir);

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('message', e => {
  const d = e.data;
  if (d.clear) { stop(); index = null; e.waitUntil(caches.delete(NAME)); return; }
  on = d.on; secs = d.secs;
  if (!on) stop();
});
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (!on || e.request.method !== 'GET' || e.request.headers.has('range') || u.origin !== location.origin
      || !/^\/videos\/.+\/segment_\d+\.(m4s|ts)$/.test(u.pathname)) return;
  const url = u.href;
  state(dirOf(url)).latest = url;
  cancel(url);                       // vừa tua: bỏ ngay hàng cũ, nhường mạng cho mảnh đang cần
  const res = serve(url);
  e.respondWith(res);
  e.waitUntil(res.then(() => plan(url)).catch(() => {}));
});

function stop() {
  for (const s of dirs.values()) s.queue = [];
  for (const [u, f] of flight) if (!f.asked) { f.ac.abort(); flight.delete(u); }
}

function windowOf(list, url) {     // các mảnh trong `secs` giây kế tiếp
  const out = [];
  let i = list.findIndex(s => s.u === url), t = 0;
  if (i < 0) return out;
  while (++i < list.length && t < secs) { out.push(list[i].u); t += list[i].d; }
  return out;
}

function cancel(url) {
  const dir = dirOf(url), list = lists.get(dir);
  if (!list) return;
  const keep = new Set([url, ...windowOf(list, url)]);
  state(dir).queue = state(dir).queue.filter(u => keep.has(u));
  for (const [u, f] of flight)
    if (dirOf(u) === dir && !f.asked && !keep.has(u)) { f.ac.abort(); flight.delete(u); }
}

async function serve(url) {
  const hit = await (await caches.open(NAME)).match(url);
  if (hit) { stat.hit++; report(); return hit; }
  let f = flight.get(url);
  if (f && f.asked && !f.ready) { f.ac.abort(); flight.delete(url); f = null; }
  if (f) stat.join++; else { stat.miss++; f = load(url); }
  f.asked = true; report();
  return (await f.res).clone();
}

function load(url) {
  const f = {ac: new AbortController(), ready: false, asked: false};
  f.res = fetch(url, {signal: f.ac.signal}).then(r => { f.ready = true; return r; });
  f.done = f.res.then(r => r.status === 200 ? save(url, r.clone()) : null)
    .catch(() => {}).finally(() => { if (flight.get(url) === f) flight.delete(url); });
  flight.set(url, f);
  return f;
}

async function loadIndex(c) {
  const map = new Map();
  for (const k of await c.keys()) {
    const r = await c.match(k);
    if (r) map.set(k.url || k, +r.headers.get('x-size') || 0);
  }
  return map;
}

async function save(url, r) {
  const body = await r.blob(), headers = new Headers(r.headers);
  headers.set('x-size', body.size);
  const c = await caches.open(NAME);
  await c.put(url, new Response(body, {headers}));
  const map = await (index ||= loadIndex(c));
  map.delete(url); map.set(url, body.size);
  let total = 0;
  for (const n of map.values()) total += n;
  for (const [old, n] of map) {      // đầy thì xoá mảnh lưu lâu nhất
    if (total <= MAX_BYTES) break;
    map.delete(old); total -= n; await c.delete(old);
  }
}

async function playlist(url) {
  const dir = dirOf(url);
  if (!lists.has(dir)) {
    const src = new URL('index.m3u8', url).href, out = [];
    let d = 4;
    for (const line of (await (await fetch(src)).text()).split('\n').map(l => l.trim())) {
      if (line.startsWith('#EXTINF:')) d = parseFloat(line.slice(8));
      else if (line && !line.startsWith('#')) out.push({u: new URL(line, src).href, d});
    }
    lists.set(dir, out);
  }
  return lists.get(dir);
}

async function worker(s) {
  const c = await caches.open(NAME);
  while (s.queue.length) {
    const u = s.queue.shift();
    stat.left = s.queue.length;
    if (flight.has(u) || await c.match(u) || flight.has(u)) continue;
    await load(u).done;
    report();
  }
}

async function plan(url) {
  const list = await playlist(url), s = state(dirOf(url));
  if (s.latest !== url) return;      // đã có yêu cầu mới hơn
  s.queue = windowOf(list, url);
  while (s.workers.size < PARALLEL) {
    const w = worker(s).catch(() => {}).finally(() => s.workers.delete(w));
    s.workers.add(w);
  }
  await Promise.all(s.workers);
}

async function report() {
  for (const cl of await self.clients.matchAll()) cl.postMessage(stat);
}
