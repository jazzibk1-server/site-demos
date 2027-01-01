#!/usr/bin/env node
/* Browser test for the built sites. Run: node tests/site.spec.js
   Set FQ_SHOTS=<folder> to also save a full-page screenshot of every page at both widths.

   It builds, into a temporary folder, (1) the five fixture leads as previews, (2) one invented lead for every
   trade family in both countries, (3) the fixture again with two sites claimed. Then it opens every page at
   390 px and 1280 px from file://, clicks the calculator and checks the price, the picture, the preview strip,
   the claim and remove links, the ways to send a quote, console errors and sideways scroll. The claimed sites,
   the edit-preview hash and one hand-made demo are checked over http from a sub-folder. */
const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs'), os = require('os'), path = require('path'), http = require('http');

const ROOT = path.resolve(__dirname, '..');
const TMP = fs.mkdtempSync(path.join(os.tmpdir(), 'fq-site-'));
const SHOTS = process.env.FQ_SHOTS || '';
const WIDTHS = [390, 1280];
const LAWN_US = '00000000-0000-4000-8000-000000000001', WASH_UK = '00000000-0000-4000-8000-000000000004';

let checks = 0;
const failures = [];
const ok = (cond, what) => { checks++; if (!cond) { failures.push(what); console.log('  FAIL ' + what); } };
const eq = (got, want, what) => ok(got === want, `${what}: got ${JSON.stringify(got)}, wanted ${JSON.stringify(want)}`);

function build(name, leads, state) {
  const out = path.join(TMP, name), st = path.join(TMP, name + '-state');
  fs.mkdirSync(path.join(st, 'overrides'), { recursive: true });
  fs.writeFileSync(path.join(st, 'claimed.json'), JSON.stringify((state && state.claimed) || {}));
  fs.writeFileSync(path.join(st, 'suppress.txt'), '');
  for (const [id, o] of Object.entries((state && state.overrides) || {})) fs.writeFileSync(path.join(st, 'overrides', id + '.json'), JSON.stringify(o));
  execFileSync('python3', [path.join(ROOT, 'factory', 'build_sites.py'), '--leads', leads, '--out', out, '--state', st], { stdio: 'pipe' });
  return { out, index: JSON.parse(fs.readFileSync(path.join(out, 'index.json'), 'utf8')) };
}

/* A static server that mounts folders under URL prefixes, to prove the pages work from a sub-folder. */
function serve(mounts) {
  const types = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.woff2': 'font/woff2', '.jpg': 'image/jpeg' };
  const server = http.createServer((req, res) => {
    const url = decodeURIComponent(req.url.split('?')[0]);
    if (url === '/favicon.ico') { res.writeHead(204); res.end(); return; }
    const m = Object.keys(mounts).find(p => url.startsWith(p));
    let file = m ? path.join(mounts[m], url.slice(m.length)) : '';
    if (file && fs.existsSync(file) && fs.statSync(file).isDirectory()) file = path.join(file, 'index.html');
    if (!file || !file.startsWith(mounts[m]) || !fs.existsSync(file)) { res.writeHead(404); res.end('not found'); return; }
    res.writeHead(200, { 'Content-Type': types[path.extname(file)] || 'application/octet-stream' });
    fs.createReadStream(file).pipe(res);
  });
  return new Promise(r => server.listen(0, '127.0.0.1', () => r({ server, base: 'http://127.0.0.1:' + server.address().port })));
}

const b64url = o => Buffer.from((typeof o === 'string' && o[0] === '{' ? o : JSON.stringify(o)).replace(/[\u007f-\uffff]/g, c => '\\u' + c.charCodeAt(0).toString(16).padStart(4, '0')), 'ascii')
  .toString('base64').replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');

(async () => {
  const samples = path.join(TMP, 'samples.jsonl');
  execFileSync('python3', [path.join(ROOT, 'factory', 'build_sites.py'), '--make-samples', samples], { stdio: 'pipe' });
  const fixture = build('fixture', path.join(ROOT, 'tests', 'fixtures', 'leads.jsonl'));
  const families = build('families', samples);
  const claimed = build('claimed', path.join(ROOT, 'tests', 'fixtures', 'leads.jsonl'), {
    claimed: { [LAWN_US]: { status: 'active' }, [WASH_UK]: { status: 'active' } },
    overrides: { [LAWN_US]: { items: [{ price: 52.5, label: 'Small lawn, weekly' }, {}, { price: 90 }], minimumCharge: 50, areas: ['Dayton', 'Oakwood'],
      headline: ['Lawns done right, every single week.'], lede: 'Family run since 1999.', hours: 'Mon to Sat, 8am to 6pm', email: '' } }
  });
  eq(fixture.index.length, 5, 'fixture sites built');
  ok(families.index.length >= 38, 'one site per family and country: ' + families.index.length);

  const browser = await chromium.launch();
  const watch = page => {
    const errors = [];
    page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
    page.on('pageerror', e => errors.push('page error: ' + e.message));
    page.on('requestfailed', r => errors.push('request failed: ' + r.url()));
    page.on('response', r => { if (r.status() >= 400) errors.push(r.status() + ' ' + r.url()); });
    return errors;
  };
  const overflow = page => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  const priceIs = (page, want) => page.waitForFunction(w => ['#price', '#tagPrice', '#dockPrice'].every(s => document.querySelector(s).textContent === w), want, { timeout: 4000 }).then(() => true, () => false);

  /* ---------- every preview, both widths, from file:// ---------- */
  async function checkPreview(page, errors, set, row, width, still) {
    const tag = `${row.family} ${row.country} ${width}px`;
    errors.length = 0;
    const file = path.join(set.out, row.path, 'index.html');
    await page.goto('file://' + file);
    const B = await page.evaluate(() => window.BIZ);
    const html = fs.readFileSync(file, 'utf8');
    ok(/<meta name="robots" content="noindex">/.test(html), tag + ' is noindex');
    ok(html.includes(' — your new website is ready to look at">'), tag + ' link preview title');
    eq(B.id, row.id, tag + ' id');
    eq(await overflow(page), 0, tag + ' sideways scroll on load');

    // strip and links
    const strip = await page.evaluate(() => { const s = document.querySelector('.demo-strip.preview'); return s ? s.querySelector('span').textContent : null; });
    eq(strip, `Preview made for ${row.name}${row.name.endsWith('.') ? '' : '.'} Not live yet. Prices are examples.`, tag + ' strip');
    const links = await page.evaluate(() => [...document.querySelectorAll('.demo-strip.preview a')].map(a => [a.textContent, a.href]));
    eq(links.length, 2, tag + ' strip links');
    eq(links[0] && links[0][0], 'Is this your business? Claim it', tag + ' claim link text');
    eq(links[1] && links[1][0], 'Remove this page', tag + ' remove link text');
    for (const [i, folder] of [[0, 'claim'], [1, 'remove']]) {
      const href = (links[i] || [])[1] || '';
      eq(href, 'file://' + path.join(set.out, folder, 'index.html') + '?id=' + row.id, tag + ' ' + folder + ' link');
      if (fs.existsSync(path.join(ROOT, folder))) ok(fs.existsSync(path.join(set.out, folder, 'index.html')), tag + ' ' + folder + ' page exists in dist');
    }
    ok(await page.locator('footer a.claim').count() === 1 && await page.locator('footer a.remove').count() === 1, tag + ' footer links');
    ok((await page.locator('footer').textContent()).includes('The prices are examples'), tag + ' footer says the prices are examples');

    // never a rating; photos only where the family has them; right picture and wording
    eq(await page.locator('.proof').count(), 0, tag + ' no rating line');
    eq(await page.locator('.shots').count(), ['clear', 'wash', 'move'].includes(row.family) ? 1 : 0, tag + ' photo band');
    const G = B.graphic;
    eq(await page.locator(G === 'van' ? 'svg.van' : G === 'patio' ? '#patio' : `svg.pic.g-${G}`).count(), 1, tag + ' picture ' + G);
    eq(await page.locator('#loadNote').textContent(), B.emptyNote, tag + ' note before adding');
    const text = await page.evaluate(() => document.body.innerText);
    if (row.family !== 'wash') ok(!/to clean\b/.test(await page.locator('.stage').innerText()), tag + ' no paving wording');
    ok(!text.includes('undefined') && !text.includes('NaN') && !text.includes('null') && !text.includes('{'), tag + ' no stray values in the text');
    ok(!/\d{5}|[A-Z]{1,2}\d{1,2} \d[A-Z]{2}/.test(text.replace(/\(?\d{3,5}\)?[ -]\d{3}[ -]?\d{3,4}|\d{5} \d{6}/g, '')), tag + ' no postcode or ZIP in the text');

    // calculator: price goes up, picture reacts, price comes back down
    const fmt = n => B.currency + n.toLocaleString(B.country === 'US' ? 'en-US' : 'en-GB');
    eq(await page.locator('#price').textContent(), B.currency + '0', tag + ' starts at zero');
    await page.click('#row0 button[data-d="1"]');
    const first = Math.max(B.items[0].price, B.minimumCharge);
    ok(await priceIs(page, fmt(first)), `${tag} price after one tap should be ${fmt(first)}, is ${await page.locator('#price').textContent()}`);
    eq(await page.locator('#q0').textContent(), '1', tag + ' quantity');
    eq(await page.locator('#lines li').count(), 1, tag + ' one line on the ticket');
    ok((await page.locator('#note').textContent()).includes('Example prices only.'), tag + ' ticket says example prices');
    ok(await page.locator('#loadNote').textContent() !== B.emptyNote, tag + ' note changes');
    if (G !== 'van' && G !== 'patio') ok(await page.locator('#pic .p.on').count() >= 1, tag + ' picture reacts');
    if (G === 'patio') ok(await page.locator('#patio i.clean').count() >= 1, tag + ' paving reacts');
    for (let i = 0; i < 3; i++) await page.click(`#row${B.items.length - 1} button[data-d="1"]`);
    await page.click('#row1 button[data-d="1"]');
    const sum = B.items[0].price + B.items[1].price + 3 * B.items[B.items.length - 1].price;
    ok(await priceIs(page, fmt(Math.max(sum, B.minimumCharge))), `${tag} price after five taps should be ${fmt(Math.max(sum, B.minimumCharge))}, is ${await page.locator('#price').textContent()}`);
    eq(await overflow(page), 0, tag + ' sideways scroll after adding');
    if (width < 900) ok(await page.locator('#dock.show').count() === 1, tag + ' price bar shows on a phone');

    // ways to send the quote
    const hrefs = await page.evaluate(() => [...document.querySelectorAll('a')].map(a => a.getAttribute('href') || ''));
    const wa = hrefs.filter(h => h.startsWith('https://wa.me/')), sms = hrefs.filter(h => h.startsWith('sms:'));
    ok(hrefs.filter(h => h === 'tel:' + B.phoneDial).length >= 3, tag + ' call links');
    eq(hrefs.filter(h => h.startsWith('mailto:')).length, 0, tag + ' no email button on an unclaimed page');
    if (B.country === 'US') {
      eq(sms.length, 3, tag + ' text links'); eq(wa.length, 0, tag + ' no WhatsApp in the US');
      ok(decodeURIComponent(sms[0]).includes('example prices') && decodeURIComponent(sms[0]).includes('Can you give me your real price?'), tag + ' the text does not pass an example off as a quote');
      ok(!text.includes('WhatsApp'), tag + ' no WhatsApp wording');
    } else if (B.phoneKind === 'mobile') {
      eq(wa.length, 3, tag + ' WhatsApp links'); ok(wa[0].startsWith('https://wa.me/' + B.phoneDial.slice(1) + '?text='), tag + ' WhatsApp number');
    } else {
      eq(wa.length + sms.length, 0, tag + ' a landline gets no WhatsApp or text link');
      ok(!text.includes('WhatsApp') && !/\btext (us|quote)\b/i.test(text), tag + ' a landline page does not mention WhatsApp or texting');
      eq(await page.locator('#send').count(), 0, tag + ' no send button');
      eq(await page.locator('#callBtn').textContent(), 'Call ' + B.phoneDisplay, tag + ' call button');
      eq(await page.locator('#copy').textContent(), 'Copy my quote', tag + ' copy button');
      ok(B.lede.endsWith('then call to book.'), tag + ' lede says call to book');
      await page.click('#copy');
      await page.waitForFunction(() => document.querySelector('#copied').textContent.length > 0, null, { timeout: 3000 }).catch(() => {});
      const said = await page.locator('#copied').textContent();
      ok(/^Copied\./.test(said) || said.includes('example prices'), tag + ' copy gives feedback: ' + said.slice(0, 40));
    }
    if (SHOTS) { await page.waitForTimeout(still ? 100 : 700); await page.screenshot({ path: path.join(SHOTS, `${row.family}-${row.country}-${width}.png`), fullPage: true }); }

    // and back to nothing
    for (let i = 0; i < 3; i++) await page.click(`#row${B.items.length - 1} button[data-d="-1"]`);
    await page.click('#row1 button[data-d="-1"]'); await page.click('#row0 button[data-d="-1"]');
    ok(await priceIs(page, B.currency + '0'), tag + ' back to zero');
    eq(await page.locator('#loadNote').textContent(), B.emptyNote, tag + ' note resets');
    eq(errors.length, 0, tag + ' console errors: ' + errors.slice(0, 2).join(' | '));
  }

  if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
  for (const width of WIDTHS) {
    // the fixture with animations running, every family with them switched off (same code, much faster)
    for (const [set, still] of [[fixture, false], [families, true]]) {
      const ctx = await browser.newContext({ viewport: { width, height: 900 }, reducedMotion: still ? 'reduce' : 'no-preference' });
      const page = await ctx.newPage(), errors = watch(page);
      for (const row of set.index) await checkPreview(page, errors, set, row, width, still);
      await ctx.close();
    }
    console.log(`previews at ${width}px: ${fixture.index.length + families.index.length} pages checked from file://`);
  }
  const seen = new Set(families.index.map(r => r.family));
  for (const fam of ['lawn', 'tree', 'clean', 'carpet', 'windows', 'wash', 'gutter', 'clear', 'detail', 'handyman', 'move', 'dogwalk', 'pool', 'chimney', 'pest', 'snow', 'petwaste', 'lights', 'paint'])
    ok(seen.has(fam), 'family opened: ' + fam);

  /* ---------- over http, from a sub-folder ---------- */
  const { server, base } = await serve({ '/deep/sub/folder/': claimed.out + path.sep, '/demos/': ROOT + path.sep });
  const site = base + '/deep/sub/folder/';
  for (const width of WIDTHS) {
    const ctx = await browser.newContext({ viewport: { width, height: 900 }, reducedMotion: 'reduce' });
    const page = await ctx.newPage(), errors = watch(page);
    const t = `http ${width}px`;

    // a claimed site with the owner's own prices
    await page.goto(site + 'us/oh/dayton/example-lawn-co/');
    eq(await page.locator('.demo-strip').count(), 0, t + ' claimed: no strip');
    ok(!fs.readFileSync(path.join(claimed.out, 'us/oh/dayton/example-lawn-co/index.html'), 'utf8').includes('noindex'), t + ' claimed: no noindex');
    eq(await page.locator('#row0 b').textContent(), 'Small lawn, weekly', t + ' claimed: label override');
    eq(await page.locator('#row0 .each').textContent(), '$52.50 per visit', t + ' claimed: price override');
    eq(await page.locator('#row1 .each').textContent(), '$60 per visit', t + ' claimed: untouched row');
    eq(await page.locator('h1').textContent(), 'Lawns done right, every single week.', t + ' claimed: headline');
    eq(await page.locator('.lede').textContent(), 'Family run since 1999.', t + ' claimed: lede');
    eq(await page.locator('.chips li').count(), 2, t + ' claimed: areas');
    eq(await page.locator('.close .hours').textContent(), 'Hours: Mon to Sat, 8am to 6pm', t + ' claimed: hours');
    eq(await page.locator('#mail').count(), 0, t + ' claimed: owner blanked the email, so no email button');
    await page.click('#row0 button[data-d="1"]');
    ok(await priceIs(page, '$52.50'), t + ' claimed: price with cents, above the owner minimum of $50');
    ok((await page.locator('#note').textContent()).startsWith('Estimate only.'), t + ' claimed: no example wording');
    ok(decodeURIComponent(await page.locator('#send').getAttribute('href')).includes('I got an online estimate of $52.50'), t + ' claimed: quote text');
    ok(!(await page.locator('footer').textContent()).includes('Preview'), t + ' claimed: footer');
    eq(await overflow(page), 0, t + ' claimed: sideways scroll with a long headline');

    // a claimed landline with an email: Email this quote, Call, Copy
    await page.goto(site + 'uk/doncaster/demo-exterior-cleaning/');
    await page.click('#row0 button[data-d="1"]');
    ok(await priceIs(page, '£80'), t + ' landline: minimum applies');
    const mailto = await page.locator('#mail').getAttribute('href');
    ok(mailto.startsWith('mailto:hello@example.org?subject=Quote%20request&body='), t + ' landline: email link ' + mailto.slice(0, 40));
    ok(decodeURIComponent(mailto).includes('1 x Driveway'), t + ' landline: email carries the quote');
    eq(await page.locator('#mail').textContent(), 'Email this quote', t + ' landline: email button');
    eq(await page.locator('#copy').count(), 1, t + ' landline: copy button');
    eq(await page.locator('a[href^="https://wa.me"], a[href^="sms:"]').count(), 0, t + ' landline: no WhatsApp or text');
    eq(await overflow(page), 0, t + ' landline: sideways scroll');

    // an unclaimed page: links resolve inside the sub-folder and the pages are there
    await page.goto(site + 'us/ok/tulsa/placeholder-home-cleaning/');
    const links = await page.evaluate(() => [...document.querySelectorAll('.demo-strip.preview a')].map(a => a.href));
    eq(links[0], site + 'claim/?id=00000000-0000-4000-8000-000000000005', t + ' claim link inside the sub-folder');
    eq(links[1], site + 'remove/?id=00000000-0000-4000-8000-000000000005', t + ' remove link inside the sub-folder');
    for (const folder of ['claim', 'remove']) if (fs.existsSync(path.join(ROOT, folder))) eq((await page.request.get(site + folder + '/')).status(), 200, t + ' ' + folder + ' page is served');

    // removal requested on this device
    await page.evaluate(() => localStorage.setItem('fq:removed:00000000-0000-4000-8000-000000000005', new Date().toISOString()));
    await page.reload();
    eq(await page.locator('.demo-strip.preview').textContent(), 'Removal requested. This page will be taken down at the next update.', t + ' removal requested');
    eq(await page.locator('a.claim, a.remove').count(), 0, t + ' removal requested: no claim or remove link');
    await page.evaluate(() => localStorage.clear());

    // edit preview: #o=<base64url JSON>, applied on top of the page
    const good = { items: [{ label: 'Whole home', price: 99.5 }, {}, { price: 300 }], minimumCharge: 0, areas: ['Tulsa', 'Jenks'], headline: ['Sparkle', 'guaranteed.'], lede: 'New wording.', hours: 'Every day', email: 'a@b.example' };
    await page.goto(site + 'us/ok/tulsa/placeholder-home-cleaning/?pv=1#o=' + b64url(good));
    eq(await page.locator('#editStrip').textContent(), 'Preview of unsaved changes. This is not the live page.', t + ' edit preview strip');
    eq(await page.locator('#row0 b').textContent(), 'Whole home', t + ' preview label');
    eq(await page.locator('#row0 .each').textContent(), '$99.50 per visit', t + ' preview price');
    eq(await page.locator('#row2 .each').textContent(), '$300 per visit', t + ' preview price, third row');
    eq(await page.locator('h1').innerText(), 'Sparkle\nguaranteed.', t + ' preview headline');
    eq(await page.locator('.chips li').count(), 2, t + ' preview areas');
    eq(await page.locator('#mail').count(), 0, t + ' preview: still no email button on an unclaimed page');

    // the hash is untrusted: bad values are dropped one by one and nothing is ever run
    const bad = { items: [{ label: '<img src=x onerror="window.__pwned=1">', price: 1e9 }, { label: 'ok', price: -1 }, { price: '5' }, { price: null, label: 7 }, 'x', { price: 12, label: 'Visit https://evil.example' }],
      minimumCharge: 1e6, areas: ['<script>window.__pwned=1</script>', { a: 1 }], headline: '"><script>window.__pwned=1</script>', lede: '<b onmouseover=alert(1)>x</b>',
      hours: 'javascript://x', email: 'x@y.example?cc=evil@z.example', name: 'Hijacked', phoneDial: '+19005550199', claimed: true, claimUrl: 'https://evil.example/',
      costs: { wage: 0 }, photos: [{ src: 'https://evil.example/x.jpg', alt: 'x' }], constructor: { prototype: { polluted: 1 } } };
    const badJson = JSON.stringify(bad).slice(0, -1) + ',"__proto__":{"polluted":1,"items":[{"price":1}]}}';
    await page.goto(site + 'us/ok/tulsa/placeholder-home-cleaning/?pv=2#o=' + b64url(badJson));
    const after = await page.evaluate(() => ({ B: window.BIZ, pwned: window.__pwned, polluted: ({}).polluted, imgs: document.querySelectorAll('img[src="x"], script:not([src])').length, b: document.querySelectorAll('.lede b').length, brand: document.querySelector('.brand').textContent }));
    eq(after.pwned, undefined, t + ' hostile hash: nothing ran');
    eq(after.polluted, undefined, t + ' hostile hash: no prototype pollution');
    eq(after.b, 0, t + ' hostile hash: no markup');
    eq(after.brand, 'Placeholder Home Cleaning', t + ' hostile hash: name cannot change');
    eq(after.B.phoneDial, '+19185550177', t + ' hostile hash: phone cannot change');
    eq(after.B.claimed, false, t + ' hostile hash: cannot mark a page claimed');
    eq(after.B.claimUrl, 'claim/?id=00000000-0000-4000-8000-000000000005', t + ' hostile hash: claim link cannot change');
    eq(JSON.stringify(after.B.items.map(i => [i.label, i.price])), JSON.stringify([['1 or 2 bedroom home', 140], ['ok', 180], ['4 or more bedrooms', 220], ['Deep clean add-on', 110], ['Inside oven', 35], ['Inside fridge', 12]]), t + ' hostile hash: only the clean label and the one valid price got through');
    eq(after.B.minimumCharge, 100, t + ' hostile hash: minimum untouched');
    eq(JSON.stringify(after.B.headline), JSON.stringify(['Home spotless.', 'Price up front.']), t + ' hostile hash: headline untouched');
    eq(after.B.areas[0], 'Tulsa', t + ' hostile hash: areas untouched');
    ok(!after.B.hours && !after.B.email && after.B.costs.wage === 20 && !after.B.photos, t + ' hostile hash: hours, email, costs, photos untouched');
    eq(await page.locator('.demo-strip.preview').count(), 1, t + ' hostile hash: the preview strip stays');
    for (const junk of ['#o=!!!', '#o=' + 'A'.repeat(9000), '#o=bm90IGpzb24', '#o=' + b64url([1, 2]), '#o=' + b64url('x'), '#o=' + b64url(null)]) {
      await page.goto(site + 'us/ok/tulsa/placeholder-home-cleaning/?pv=' + junk.length + junk);
      eq(await page.locator('#row0 .each').textContent(), '$140 per visit', t + ' junk hash ignored: ' + junk.slice(0, 14));
      eq(await page.locator('#editStrip').count(), 0, t + ' junk hash: no edit strip: ' + junk.slice(0, 14));
    }

    // a hand-made demo still behaves as it did
    await page.goto(base + '/demos/dayton-junk-hauling/');
    eq(await page.locator('.demo-strip').textContent(), 'Demo preview made for Junk Removal & Trash Hauling. Not live. Prices shown are examples.', t + ' old demo strip');
    eq(await page.locator('.demo-strip a').count(), 0, t + ' old demo: no claim or remove link');
    eq((await page.locator('.proof').textContent()).trim(), '★★★★★ 4.9 on Google from 33 reviews', t + ' old demo keeps its real rating');
    eq(await page.locator('svg.van').count(), 1, t + ' old demo van');
    await page.click('#row0 button[data-d="1"]'); await page.click('#row2 button[data-d="1"]');
    ok(await priceIs(page, '$255'), t + ' old demo price');
    eq(await page.locator('#note').textContent(), 'Estimate only. We confirm the final price before we start.', t + ' old demo note');
    eq(await page.locator('#loadNote').textContent(), 'About 30% of a truck', t + ' old demo load note');
    ok(decodeURIComponent(await page.locator('#send').getAttribute('href')).startsWith('sms:+19373212741?&body=Hi Junk Removal & Trash Hauling, I got an online estimate of $255 for:'), t + ' old demo text link');
    await page.goto(base + '/demos/dannys-dirt-away/');
    await page.click('#row0 button[data-d="1"]');
    eq(await page.locator('#loadNote').textContent(), 'About 10 m² to clean', t + ' old wash demo note');
    ok((await page.locator('#send').getAttribute('href')).startsWith('https://wa.me/447872414289?text='), t + ' old wash demo WhatsApp');
    eq(await overflow(page), 0, t + ' old demo sideways scroll');

    eq(errors.length, 0, t + ' console errors: ' + errors.slice(0, 3).join(' | '));
    await ctx.close();
    console.log(`claimed sites, edit preview, hostile input and old demos at ${width}px: checked over http from ${'/deep/sub/folder/'}`);
  }
  server.close();
  await browser.close();
  fs.rmSync(TMP, { recursive: true, force: true });

  console.log(failures.length ? `\n${failures.length} of ${checks} checks FAILED` : `\nall ${checks} checks passed`);
  process.exit(failures.length ? 1 : 0);
})().catch(e => { console.error(e); try { fs.rmSync(TMP, { recursive: true, force: true }); } catch (x) { /* leave it */ } process.exit(1); });
