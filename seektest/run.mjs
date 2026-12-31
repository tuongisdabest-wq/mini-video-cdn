// Máy chủ giả lập mạng (độ trễ + băng thông chung, KHÔNG hỗ trợ Range) và đo thời gian tua bằng Chrome
import http from 'node:http';
import {readFile, appendFile} from 'node:fs/promises';
import path from 'node:path';
import {chromium} from 'playwright';

const [media] = process.argv.slice(2);
const MBPS = +(process.env.MBPS || 20), LATENCY = +(process.env.LATENCY || 80);
const here = path.dirname(new URL(import.meta.url).pathname);
const sleep = ms => new Promise(r => setTimeout(r, ms));
let free = 0;                                   // đường truyền chung rảnh từ lúc nào
const server = http.createServer(async (req, res) => {
  const p = decodeURIComponent(new URL(req.url, 'http://x').pathname).slice(1) || 'index.html';
  const file = p === 'index.html' ? path.join(here, p) : p === 'hls.min.js' ? path.resolve('node_modules/hls.js/dist/hls.min.js')
    : /^(main6|main2|proxy)\/[\w.]+$/.test(p) ? path.join(media, p) : null;
  let body;
  try { body = await readFile(file); } catch { res.writeHead(404).end(); return; }
  await sleep(LATENCY);
  res.writeHead(200, {'content-length': body.length, 'cache-control': 'no-store',
    'content-type': p.endsWith('.html') ? 'text/html' : p.endsWith('.js') ? 'text/javascript' : 'application/octet-stream'});
  for (let i = 0; i < body.length && !res.destroyed; i += 16384) {
    const chunk = body.subarray(i, i + 16384);
    free = Math.max(Date.now(), free) + chunk.length * 8 / (MBPS * 1000);
    await sleep(free - Date.now());
    res.write(chunk);
  }
  res.end();
});
await new Promise(r => server.listen(0, r));

// 20 điểm tua cố định, chủ yếu nhảy xa, giống nhau cho mọi phương án
const TARGETS = [150, 265, 40, 210, 120, 285, 15, 180, 245, 75, 135, 270, 55, 195, 100, 230, 25, 165, 280, 90].map(t => t + 0.5);
const CASES = [['A: mảnh 6s (như hiện nay)', 'main=main6'], ['B: mảnh 2s', 'main=main2'], ['C: mảnh 6s + bản nháp', 'main=main6&proxy=1']];
const browser = await chromium.launch({channel: 'chrome', args: ['--autoplay-policy=no-user-gesture-required']});
const median = a => a.length ? [...a].sort((x, y) => x - y)[Math.floor(a.length / 2)] : '-';
const rows = [];
for (const [name, query] of CASES) {
  const page = await browser.newPage();
  page.on('pageerror', e => console.log('lỗi trang:', e.message));
  await page.goto(`http://localhost:${server.address().port}/?${query}`);
  await page.waitForFunction(() => document.getElementById('main').currentTime > 0.5, null, {timeout: 60000});
  if (query.includes('proxy')) await page.waitForFunction(() => window.proxyReadyMs !== null, null, {timeout: 120000});
  const out = [];
  for (const t of TARGETS) {
    out.push(await page.evaluate(t => Promise.race([window.seek(t), new Promise((_, no) => setTimeout(() => no(new Error('quá 30s')), 30000))]), t));
    await sleep(1500);
  }
  const far = out.filter(o => !o.buffered);
  rows.push({name, far: far.length, first: median(far.map(o => o.first)), worst: Math.max(...far.map(o => o.first)),
    sharp: median(far.map(o => o.sharp)), near: median(out.filter(o => o.buffered).map(o => o.first)), nearN: out.length - far.length,
    ready: await page.evaluate(() => window.proxyReadyMs)});
  console.log(name, JSON.stringify(out));
  await page.close();
}
await browser.close(); server.close();

const table = [`Mạng giả lập: ${MBPS} Mbps, độ trễ ${LATENCY} ms. Đơn vị: ms (trung vị).`, '',
  '| Phương án | Số lần tua xa | Thấy hình | Chậm nhất | Nét | Tua đoạn đã tải (số lần) | Bản nháp tải xong |', '|---|---|---|---|---|---|---|',
  ...rows.map(r => `| ${r.name} | ${r.far} | ${r.first} | ${r.worst} | ${r.sharp} | ${r.near} (${r.nearN}) | ${r.ready ?? '-'} |`)].join('\n');
console.log('\n' + table);
if (process.env.GITHUB_STEP_SUMMARY) await appendFile(process.env.GITHUB_STEP_SUMMARY, table + '\n');
