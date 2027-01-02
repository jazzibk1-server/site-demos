#!/usr/bin/env node
/* Draws the Pinterest pins for the product page: tall 1000 x 1500 pictures, each showing a sample site on a phone.
   Usage: node factory/make_pins.js [out folder, default pins/]
   Only the invented sample sites are shown, never a real business. Each pin is saved as <out>/<key>.jpg.
   The words for each pin (title, description, link) are in pins/pins.json, written by this script. */
const http = require('http'), fs = require('fs'), path = require('path');
const { chromium } = require('playwright');

const ROOT = path.resolve(__dirname, '..');
const OUT = path.resolve(process.argv[2] || path.join(ROOT, 'pins'));
const CONFIG = JSON.parse(fs.readFileSync(path.join(ROOT, 'factory', 'config.json'), 'utf8'));
const BASE = CONFIG.base_url, PRICE = CONFIG.price_month_usd;
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.woff2': 'font/woff2', '.json': 'application/json' };

const THEMES = {
  blue:  { bg: '#1546d8', ink: '#ffffff', soft: '#e3e9ff', pill: '#ffd21f', pillInk: '#0e1a2b', dot: '#ffd21f' },
  navy:  { bg: '#0e1a2b', ink: '#ffffff', soft: '#c9d3e6', pill: '#ffd21f', pillInk: '#0e1a2b', dot: '#ffd21f' },
  sun:   { bg: '#ffd21f', ink: '#0e1a2b', soft: '#3a3413', pill: '#0e1a2b', pillInk: '#ffffff', dot: '#1546d8' },
  paper: { bg: '#f4f1ea', ink: '#0e1a2b', soft: '#4b5567', pill: '#1546d8', pillInk: '#ffffff', dot: '#1546d8' },
};

const PINS = [
  { key: 'all-trades', what: 'lawn care', site: 'sample-lawn', theme: 'blue', kicker: 'For local service businesses',
    head: 'A website that prices the job for your customer.',
    line: 'They pick a job, see a price, then call you.',
    title: `A website that prices the job for your customer | $${PRICE} a month`,
    words: 'lawn care, cleaning, car detailing, pressure washing, painting, moving, handyman work and a dozen more trades',
    tags: 'small business website, service business, quote calculator' },
  { key: 'lawn', what: 'lawn care', site: 'sample-lawn', theme: 'sun', kicker: 'For lawn care businesses',
    head: 'Lawn care business with no website?',
    line: 'Customers see a mowing price before they call.',
    title: `Lawn care website with a built-in price calculator | $${PRICE} a month`,
    words: 'mowing for small, medium and large lawns, plus edging',
    tags: 'lawn care business, landscaping business, mowing prices' },
  { key: 'clean', what: 'house cleaning', site: 'sample-clean', theme: 'paper', kicker: 'For house cleaners',
    head: 'Stop texting cleaning quotes one by one.',
    line: 'Your site gives the price. Customers call ready to book.',
    title: `House cleaning website that quotes for you | $${PRICE} a month`,
    words: 'home cleans by number of bedrooms, plus a deep clean add-on',
    tags: 'cleaning business, house cleaning prices, cleaning business tips' },
  { key: 'detail', what: 'car detailing', site: 'sample-detail', theme: 'navy', kicker: 'For car detailers',
    head: 'Your detailing prices, on your own website.',
    line: 'Wash and wax, interior or full detail: priced in one tap.',
    title: `Car detailing website with instant prices | $${PRICE} a month`,
    words: 'a wash and wax, an interior detail and a full detail',
    tags: 'auto detailing business, mobile detailing, detailing prices' },
  { key: 'wash', what: 'pressure washing', site: 'sample-wash', theme: 'blue', kicker: 'For pressure washers',
    head: 'Pressure washing quotes without the phone tag.',
    line: 'Driveway, patio, deck or siding: the price is on the page.',
    title: `Pressure washing website with a quote calculator | $${PRICE} a month`,
    words: 'driveways, patios, decks and house siding',
    tags: 'pressure washing business, power washing, exterior cleaning' },
  { key: 'paint', what: 'house painting', site: 'sample-paint', theme: 'paper', kicker: 'For house painters',
    head: 'A painter\u2019s website that answers \u201chow much?\u201d',
    line: 'Room by room, customers see a price and call you.',
    title: `Painter website with room-by-room prices | $${PRICE} a month`,
    words: 'bedrooms, living rooms, ceilings and trim',
    tags: 'painting business, house painter, painting contractor' },
  { key: 'dogwalk', what: 'dog walking', site: 'sample-dogwalk', theme: 'sun', kicker: 'For dog walkers and pet sitters',
    head: 'Dog walker with no website?',
    line: 'Walks, extra dogs and drop-in visits, all priced up front.',
    title: `Dog walking website with prices built in | $${PRICE} a month`,
    words: '30 and 60 minute walks, extra dogs and drop-in visits',
    tags: 'dog walking business, pet sitting business, pet care' },
  { key: 'handyman', what: 'handyman', site: 'sample-handyman', theme: 'navy', kicker: 'For handymen',
    head: 'One page. Your jobs. Your prices.',
    line: 'Customers pick the job, see the price, then call you.',
    title: `Handyman website with a built-in quote calculator | $${PRICE} a month`,
    words: 'handyman time, half days and full days, plus jobs like a TV wall mount',
    tags: 'handyman business, home repair, handyman services' },
];

const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

function pin(p) {
  const t = THEMES[p.theme];
  const size = p.head.length > 40 ? 76 : p.head.length > 30 ? 86 : 96;
  return `<!DOCTYPE html><html><head><meta charset="utf-8"><style>
@font-face{font-family:"Bricolage";src:url("/assets/fonts/bricolage.woff2") format("woff2");font-weight:200 800}
@font-face{font-family:"Instrument";src:url("/assets/fonts/instrument.woff2") format("woff2");font-weight:400 700}
*{box-sizing:border-box}html,body{margin:0;width:1000px;height:1500px;overflow:hidden}
body{background:${t.bg};color:${t.ink};font-family:"Instrument",sans-serif;display:flex;flex-direction:column;padding:64px 70px 0}
.brand{font:800 30px "Bricolage";display:flex;gap:13px;align-items:center}
.brand i{width:20px;height:20px;border-radius:6px;background:${t.dot}}
.kicker{font-size:30px;color:${t.soft};margin:44px 0 12px;font-weight:600}
h1{margin:0;font:800 ${size}px/1.02 "Bricolage";letter-spacing:-.025em;text-wrap:balance}
.line{font-size:35px;line-height:1.25;color:${t.soft};margin:22px 0 0;text-wrap:balance}
.stage{flex:1;position:relative;margin-top:44px;min-height:0}
.phone{position:absolute;left:50%;top:0;margin-left:-250px;width:500px;height:1000px;border:14px solid #0e1a2b;outline:2px solid rgba(255,255,255,.25);border-radius:48px;overflow:hidden;background:#fff;box-shadow:0 24px 60px rgba(0,0,0,.28)}
.phone::after{content:"";position:absolute;left:0;right:0;bottom:0;height:170px;background:linear-gradient(rgba(255,255,255,0),#fff 45%)}
.phone iframe{width:390px;height:900px;border:0;transform-origin:0 0;transform:scale(1.2103)}
.pill{position:absolute;left:50%;transform:translateX(-50%);bottom:56px;white-space:nowrap;background:${t.pill};color:${t.pillInk};font:800 40px "Bricolage";padding:20px 34px;border-radius:18px;box-shadow:0 6px 0 ${p.theme === 'navy' || p.theme === 'blue' ? '#0e1a2b' : 'rgba(14,26,43,.35)'}}
.stripe{position:absolute;left:0;right:0;bottom:0;height:18px;background:repeating-linear-gradient(135deg,#ffd21f 0 22px,#0e1a2b 22px 44px)}
</style></head><body>
<div class="brand"><i></i>${esc(CONFIG.brand)}</div>
<p class="kicker">${esc(p.kicker)}</p>
<h1>${esc(p.head)}</h1>
<p class="line">${esc(p.line)}</p>
<div class="stage"><div class="phone"><iframe src="/us/oh/dayton/${p.site}/index.html"></iframe></div></div>
<div class="pill">$${PRICE} a month. Cancel any time.</div>
<div class="stripe"></div>
</body></html>`;
}

function describe(p) {
  return `A one-page website for your business with a quote calculator built in. Your customer picks a job, sees a price, ` +
    `then calls you. It prices ${p.words}. You set your own prices. $${PRICE} a month, cancel any time. ` +
    `The site in the picture is a sample, not a real business. ` + p.tags.split(', ').map(x => '#' + x.replace(/[^a-z]/gi, '')).join(' ');
}

const server = http.createServer((req, res) => {
  const u = decodeURIComponent(req.url.split('?')[0]);
  const m = u.match(/^\/__pin\/(\d+)$/);
  if (m) { res.writeHead(200, { 'content-type': 'text/html' }); res.end(pin(PINS[+m[1]])); return; }
  const f = path.join(ROOT, u);
  if (!f.startsWith(ROOT)) { res.writeHead(403); res.end(); return; }
  fs.readFile(f, (e, d) => {
    if (e) { res.writeHead(404); res.end(); return; }
    res.writeHead(200, { 'content-type': TYPES[path.extname(f)] || 'application/octet-stream' }); res.end(d);
  });
}).listen(0, async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1000, height: 1500 }, deviceScaleFactor: 1 });
  const list = [];
  for (let i = 0; i < PINS.length; i++) {
    const p = PINS[i];
    await page.goto(`http://127.0.0.1:${server.address().port}/__pin/${i}`, { waitUntil: 'networkidle' });
    await page.waitForTimeout(300);
    await page.screenshot({ path: path.join(OUT, p.key + '.jpg'), type: 'jpeg', quality: 88 });
    list.push({ key: p.key, image: `${BASE}/pins/${p.key}.jpg`, link: `${BASE}/`, title: p.title, description: describe(p),
      alt: `Poster reading: ${p.head} A phone shows a sample ${p.what} website with a price calculator. $${PRICE} a month, cancel any time.` });
  }
  await browser.close(); server.close();
  fs.writeFileSync(path.join(OUT, 'pins.json'), JSON.stringify(list, null, 1) + '\n');
  console.log(`pins: ${list.length} made -> ${OUT}`);
});
