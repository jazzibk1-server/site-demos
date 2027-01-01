#!/usr/bin/env node
/* Draws one poster per business for the outreach emails: its own preview site on a phone, with its name.
   Usage: node factory/make_posters.js <batch.json> [out folder, default posters/]
   batch.json is a list of {id, name, path}. The preview pages must already be at the repository root
   (run factory/publish.py first). Each poster is saved as <out>/<id>.jpg, about 600 px wide in an email. */
const http = require('http'), fs = require('fs'), path = require('path');
const { chromium } = require('playwright');

const ROOT = path.resolve(__dirname, '..');
const batch = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const OUT = path.resolve(process.argv[3] || path.join(ROOT, 'posters'));
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.woff2': 'font/woff2', '.json': 'application/json' };
const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

function poster(item) {
  const size = item.name.length > 44 ? 34 : item.name.length > 28 ? 40 : 48;
  return `<!DOCTYPE html><html><head><meta charset="utf-8"><style>
@font-face{font-family:"Bricolage";src:url("/assets/fonts/bricolage.woff2") format("woff2");font-weight:200 800}
@font-face{font-family:"Instrument";src:url("/assets/fonts/instrument.woff2") format("woff2");font-weight:400 700}
*{box-sizing:border-box}html,body{margin:0;width:600px;height:720px;overflow:hidden}
body{background:#1546d8;color:#fff;font-family:"Instrument",sans-serif;position:relative}
.brand{position:absolute;left:36px;top:30px;font:800 19px "Bricolage";display:flex;gap:9px;align-items:center}
.brand i{width:13px;height:13px;border-radius:4px;background:#ffd21f}
.top{position:absolute;left:36px;right:36px;top:74px}
.kicker{font-size:18px;color:#e3e9ff;margin:0 0 6px}
h1{margin:0;font:800 ${size}px/1.04 "Bricolage";letter-spacing:-.02em;text-wrap:balance}
.phone{position:absolute;left:120px;top:262px;width:360px;height:520px;border:10px solid #0e1a2b;border-radius:34px;overflow:hidden;background:#fff}
.phone iframe{width:390px;height:700px;border:0;transform-origin:0 0;transform:scale(.872)}
.pill{position:absolute;left:50%;transform:translateX(-50%);bottom:34px;white-space:nowrap;background:#ffd21f;color:#0e1a2b;font:800 21px "Bricolage";padding:12px 20px;border-radius:12px;box-shadow:0 4px 0 #0e1a2b}
.stripe{position:absolute;left:0;right:0;bottom:0;height:12px;background:repeating-linear-gradient(135deg,#ffd21f 0 16px,#0e1a2b 16px 32px)}
</style></head><body>
<div class="brand"><i></i>FairQuote Sites</div>
<div class="top"><p class="kicker">A preview website, made for</p><h1>${esc(item.name)}</h1></div>
<div class="phone"><iframe src="/${item.path}/index.html"></iframe></div>
<div class="pill">Free to look at. $19 a month to keep.</div>
<div class="stripe"></div>
</body></html>`;
}

const server = http.createServer((req, res) => {
  const u = decodeURIComponent(req.url.split('?')[0]);
  const m = u.match(/^\/__poster\/(\d+)$/);
  if (m) { res.writeHead(200, { 'content-type': 'text/html' }); res.end(poster(batch[+m[1]])); return; }
  const f = path.join(ROOT, u);
  if (!f.startsWith(ROOT)) { res.writeHead(403); res.end(); return; }
  fs.readFile(f, (e, d) => {
    if (e) { res.writeHead(404); res.end(); return; }
    res.writeHead(200, { 'content-type': TYPES[path.extname(f)] || 'application/octet-stream' }); res.end(d);
  });
}).listen(0, async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 600, height: 720 }, deviceScaleFactor: 2 });
  let made = 0, missing = 0;
  for (let i = 0; i < batch.length; i++) {
    const item = batch[i];
    if (!/^[A-Za-z0-9._:-]{1,80}$/.test(String(item.id)) || !/^[a-z0-9][a-z0-9/_-]{0,200}$/.test(String(item.path)) ||
        !fs.existsSync(path.join(ROOT, item.path, 'index.html'))) { missing++; continue; }
    await page.goto(`http://127.0.0.1:${server.address().port}/__poster/${i}`, { waitUntil: 'networkidle' });
    await page.waitForTimeout(250);
    await page.screenshot({ path: path.join(OUT, item.id + '.jpg'), type: 'jpeg', quality: 84 });
    made++;
  }
  await browser.close(); server.close();
  console.log(`posters: ${made} made, ${missing} skipped (no page or bad id) -> ${OUT}`);
});
