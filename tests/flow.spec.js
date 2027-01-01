/* Owner flow, end to end: claim -> edit (change a price, watch the preview hash) -> save (code) -> remove.
   Run:  node tests/flow.spec.js          (needs playwright; nothing else)
   Set FLOW_SHOTS=/some/folder to keep screenshots of every step.

   A throwaway folder is laid out like dist/ (claim/, edit/, remove/, assets/, lookup/, config.json and two invented
   sites) and served by a tiny static server. Each config state is walked at 390 px and 1280 px, with no console
   errors and no sideways scroll allowed. Invented businesses and 555-01xx numbers only. */
const { chromium } = require("playwright");
const http = require("http");
const fs = require("fs");
const os = require("os");
const path = require("path");
const assert = require("assert");

const ROOT = path.join(__dirname, "..");
const FIX = path.join(__dirname, "fixtures");
const owner = require(path.join(ROOT, "assets", "owner.js"));

const JUNK = "00000000-0000-4000-8000-000000000002";      // Sample Junk Removal, Shreveport (a preview)
const GARDEN = "00000000-0000-4000-8000-000000000003";    // Test Garden Services, Hull (claimed, has live overrides)
const TRICK = "trick-name-000001";                        // lookup entry whose name is markup
const TRICK_PATH = "trick-path-000001";                   // lookup entry whose path points off the site
const SHOTS = process.env.FLOW_SHOTS || "";

const EMPTY = { base_url: "", brand: "FairQuote Sites", price_month_usd: 19, checkout_url: "", contact_email: "", postal_address: "", request_endpoint: "", whatsapp: "" };
const CONTACT = { contact_email: "hello@fairquote.example", whatsapp: "+1 555 555 0100", postal_address: "1 Example Street, Exampletown", removal_days: 3 };
const VARIANTS = [
  { name: "empty", config: EMPTY },
  { name: "contact-only", config: Object.assign({}, EMPTY, CONTACT) },
  { name: "filled", config: Object.assign({}, EMPTY, CONTACT, { checkout_url: "https://fairquote.example/l/site?ref=preview" }) },
  { name: "endpoint", config: Object.assign({}, EMPTY, CONTACT, { checkout_url: "https://fairquote.example/l/site" }), endpoint: "/collect" },
  { name: "endpoint-down", config: Object.assign({}, EMPTY, CONTACT), endpoint: "/collect-down", down: true, only: 390 }
];
const WIDTHS = [390, 1280];

/* ---------------------------------------------------------------- the folder and the server */

function copyDir(from, to) {
  fs.mkdirSync(to, { recursive: true });
  for (const e of fs.readdirSync(from, { withFileTypes: true })) {
    const a = path.join(from, e.name), b = path.join(to, e.name);
    if (e.isDirectory()) copyDir(a, b); else fs.copyFileSync(a, b);
  }
}

function buildFolder() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "fq-flow-"));
  for (const d of ["claim", "edit", "remove"]) copyDir(path.join(ROOT, d), path.join(dir, d));
  fs.mkdirSync(path.join(dir, "assets"));
  for (const f of ["owner.js", "owner.css"]) fs.copyFileSync(path.join(ROOT, "assets", f), path.join(dir, "assets", f));
  copyDir(path.join(ROOT, "assets", "fonts"), path.join(dir, "assets", "fonts"));
  copyDir(path.join(FIX, "lookup"), path.join(dir, "lookup"));
  const template = fs.readFileSync(path.join(FIX, "flow_site.html"), "utf8");
  for (const biz of JSON.parse(fs.readFileSync(path.join(FIX, "flow_sites.json"), "utf8"))) {
    const out = path.join(dir, biz.path);
    fs.mkdirSync(out, { recursive: true });
    fs.writeFileSync(path.join(out, "index.html"), template.replace("__BIZ__", () => JSON.stringify(biz, null, 2).replace(/</g, "\\u003c")));
  }
  // hostile lookup rows: they must show as plain text, or not at all
  const rows = {
    [TRICK]: { name: "<img src=x onerror=\"window.__pwned=1\">Trick & Sons", path: "us/la/shreveport/sample-junk-removal", locality: "<b>Nowhere</b>", region: "", country: "US" },
    [TRICK_PATH]: { name: "Off Site Ltd", path: "//evil.example/x", locality: "Hull", region: "", country: "UK" }
  };
  for (const id of Object.keys(rows)) {
    const f = path.join(dir, "lookup", owner.lookupShard(id) + ".json");
    const have = fs.existsSync(f) ? JSON.parse(fs.readFileSync(f, "utf8")) : {};
    have[id] = rows[id];
    fs.writeFileSync(f, JSON.stringify(have));
  }
  return dir;
}

const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".json": "application/json", ".woff2": "font/woff2" };

function serve(dir, posts) {
  const server = http.createServer((req, res) => {
    const url = new URL(req.url, "http://x");
    if (req.method === "POST") {
      let body = "";
      req.on("data", c => { body += c; });
      req.on("end", () => {
        posts.push({ path: url.pathname, type: req.headers["content-type"], body });
        res.writeHead(url.pathname === "/collect" ? 200 : 503, { "Content-Type": "application/json" });
        res.end("{}");
      });
      return;
    }
    let file = path.normalize(path.join(dir, decodeURIComponent(url.pathname)));
    if (!file.startsWith(dir)) { res.writeHead(403); res.end(); return; }
    if (fs.existsSync(file) && fs.statSync(file).isDirectory()) file = path.join(file, "index.html");
    if (!fs.existsSync(file)) { res.writeHead(404, { "Content-Type": "text/plain" }); res.end("not found"); return; }
    res.writeHead(200, { "Content-Type": TYPES[path.extname(file)] || "application/octet-stream", "Cache-Control": "no-store" });
    fs.createReadStream(file).pipe(res);
  });
  return new Promise(resolve => server.listen(0, "127.0.0.1", () => resolve(server)));
}

/* ---------------------------------------------------------------- helpers */

let checks = 0;
function ok(cond, what) { checks++; assert.ok(cond, what); }
function eq(a, b, what) { checks++; assert.deepStrictEqual(a, b, what); }

async function noSidewaysScroll(page, where) {
  const m = await page.evaluate(() => ({ s: document.documentElement.scrollWidth, c: document.documentElement.clientWidth }));
  ok(m.s <= m.c, `${where}: page is ${m.s}px wide in a ${m.c}px window`);
}
async function shot(page, label) {
  if (!SHOTS) return;
  fs.mkdirSync(SHOTS, { recursive: true });
  await page.screenshot({ path: path.join(SHOTS, label + ".png"), fullPage: true });
}
function hashOverrides(href) {
  const m = /#o=([A-Za-z0-9_-]+)$/.exec(href);
  assert.ok(m, "preview link has an #o= hash: " + href);
  return JSON.parse(owner.unb64url(m[1]));
}
function mailParts(href) {
  const u = new URL(href);
  return { to: u.pathname, subject: u.searchParams.get("subject"), body: u.searchParams.get("body") };
}

/* ---------------------------------------------------------------- 1. rules shared with Python (no browser) */

function sharedRules() {
  const cases = JSON.parse(fs.readFileSync(path.join(FIX, "override_cases.json"), "utf8"));
  ok(cases.length > 50, "shared cases are present");
  for (const c of cases) {
    const r = owner.validateOverrides(c.in, c.items == null ? undefined : c.items);
    if (c.ok) { ok(r.ok, c.name + ": should pass"); eq(JSON.stringify(r.value), JSON.stringify(c.out), c.name); }
    else { ok(!r.ok, c.name + ": should fail"); eq([r.code, r.field], [c.code, c.field], c.name); }
  }
  for (const v of [NaN, Infinity, -Infinity]) ok(!owner.validateOverrides({ minimumCharge: v }).ok, "not a price: " + v);
  eq(owner.lookupShard("00000000-0000-4000-8000-000000000001"), "da2", "shard matches Python");
  eq(owner.lookupShard(JUNK), "c0f", "shard matches Python");
  const payload = { type: "edit", id: JUNK, overrides: { lede: "Caf\u00e9 clearances \u00a3" } };
  const code = owner.makeCode(payload);
  ok(/^FQ1\.[A-Za-z0-9_-]+\.[0-9a-f]{8}$/.test(code), "code shape");
  eq(owner.readCode("my code:\n" + code.slice(0, 30) + "\n" + code.slice(30)), payload, "code survives a line break");
  eq(owner.readCode(code.slice(0, -1) + (code.slice(-1) === "0" ? "1" : "0")), null, "a changed code is refused");
  eq(owner.extractBiz('<script>window.BIZ = {"a":"}<\\/script>","b":{"c":[1,2]}};</script>'), { a: "}</script>", b: { c: [1, 2] } }, "BIZ is read from a page");
  eq(owner.extractBiz("<script>window.BIZ = alert(1)</script>"), null, "only JSON is read, never run");
  const cfg = owner.readConfig({ checkout_url: "javascript:alert(1)", request_endpoint: "ftp://x", contact_email: "<b>", whatsapp: "abc", removal_days: -4, price_month_usd: "free" });
  eq([cfg.checkout, cfg.endpoint, cfg.email, cfg.whatsapp, cfg.removalDays, cfg.price], ["", "", "", "", 2, 19], "bad config values count as empty");
  eq(owner.checkoutUrl("https://fairquote.example/l/site?ref=preview", JUNK), "https://fairquote.example/l/site?ref=preview&site_id=" + JUNK + "&wanted=true", "checkout link");
}

/* ---------------------------------------------------------------- 2. the walk */

async function walk(browser, base, dir, variant, width, posts) {
  const tag = `${variant.name}@${width}`;
  const config = Object.assign({}, variant.config, variant.endpoint ? { request_endpoint: base + variant.endpoint } : {});
  const cfg = owner.readConfig(config);
  fs.writeFileSync(path.join(dir, "config.json"), JSON.stringify(config));
  posts.length = 0;
  const context = await browser.newContext({ viewport: { width, height: width < 600 ? 844 : 900 } });
  const page = await context.newPage();
  const problems = [];
  page.on("console", m => { if (m.type() === "error") problems.push(m.text()); });
  page.on("pageerror", e => problems.push(String(e)));
  // wa.me and the checkout host must never be fetched by the pages themselves
  const outside = [];
  page.on("request", r => { if (!r.url().startsWith(base) && !r.url().startsWith("mailto:") && !r.url().startsWith("about:")) outside.push(r.url()); });

  /* ---- claim */
  await page.goto(`${base}/claim/?id=${JUNK}`);
  await page.waitForSelector("#found:not([hidden])");
  eq(await page.textContent("#found h1"), "Sample Junk Removal", tag + ": business name");
  eq(await page.textContent("#found .where"), "Shreveport, LA", tag + ": town");
  ok((await page.getAttribute("#viewPreview", "href")).endsWith("/us/la/shreveport/sample-junk-removal/"), tag + ": preview link");
  const whole = await page.innerText("body");
  for (const words of ["FairQuote Sites", "You did not ask for this", "one click removes it", "a month", "Cancel any time", "Your own prices", "Found on Google", "Quotes sent to your phone"])
    ok(whole.includes(words), `${tag}: claim page says "${words}"`);
  eq(await page.textContent("[data-price]"), "$19", tag + ": price");
  ok((await page.getAttribute("#removeLink", "href")).endsWith("/remove/?id=" + JUNK), tag + ": remove link");
  if (cfg.checkout) {
    ok(await page.isVisible("#checkout"), tag + ": checkout button shows");
    const u = new URL(await page.getAttribute("#checkout", "href"));
    eq([u.hostname, u.searchParams.get("site_id"), u.searchParams.get("wanted")], ["fairquote.example", JUNK, "true"], tag + ": checkout link carries the site");
    eq(await page.textContent("#checkoutHost"), "fairquote.example", tag + ": says where you pay");
    ok(!(await page.isVisible("#planClosed")), tag + ": no 'opens soon' when open");
  } else {
    ok(!(await page.isVisible("#checkout")), tag + ": no checkout button when there is no checkout");
    ok(whole.includes("The plan is not open yet"), tag + ": says the plan is not open");
    if (cfg.email) {
      const m = mailParts(await page.getAttribute("#notify", "href"));
      eq(m.to, "hello@fairquote.example", tag + ": tell-me email goes to the contact");
      eq(owner.readCode(m.body).type + ":" + owner.readCode(m.body).id, "claim:" + JUNK, tag + ": tell-me email names the site");
    } else {
      ok(!(await page.isVisible("#notify")), tag + ": no tell-me button without a contact");
      ok(await page.isVisible("#notifyNo"), tag + ": says honestly there is nothing to sign up to");
    }
  }
  eq(await page.isVisible("#footContact"), !!cfg.email, tag + ": contact in footer only when set");
  eq(await page.isVisible("#footAddress"), !!cfg.address, tag + ": address in footer only when set");
  await noSidewaysScroll(page, tag + " claim");
  await shot(page, `${tag}-1-claim`);

  /* ---- edit */
  await page.click("#editFirst");
  await page.waitForSelector("#price0");
  eq(await page.inputValue("#price0"), "40", tag + ": first price is the site's own");
  eq(await page.inputValue("#label1"), "Sofa or large item", tag + ": job name");
  eq(await page.inputValue("#areas"), "Shreveport\nBossier City\nHaughton\nBlanchard\nGreenwood", tag + ": areas");
  ok(await page.isVisible("#noteUnclaimed"), tag + ": says it is free and unclaimed");
  await page.waitForFunction(() => document.getElementById("previewLink").href.includes("#o="));
  const before = await page.getAttribute("#previewLink", "href");
  eq(hashOverrides(before), {}, tag + ": no changes yet");
  ok(await page.isDisabled("#save"), tag + ": nothing to save yet");

  await page.fill("#price0", "42.50");
  await page.waitForFunction(old => document.getElementById("previewLink").getAttribute("href") !== old, before);
  const after = await page.getAttribute("#previewLink", "href");
  eq(hashOverrides(after), { items: [{ price: 42.5 }] }, tag + ": preview hash carries the new price");
  ok(after.includes("/us/la/shreveport/sample-junk-removal/#o="), tag + ": preview link points at the site");
  if (width >= 1000) {
    const frame = page.frameLocator("#frame");
    await frame.locator("#item0", { hasText: "Single item: $42.5" }).waitFor();
    ok((await page.getAttribute("#frame", "src")).endsWith(after.slice(after.indexOf("#o="))), tag + ": preview frame uses the same hash");
  } else {
    ok(!(await page.isVisible("#frame")), tag + ": no frame on a phone, just the link");
  }

  // bad input is caught beside the box and blocks saving
  await page.fill("#price1", "lots");
  await page.waitForSelector("#priceErr1:not([hidden])");
  ok(await page.isDisabled("#save"), tag + ": cannot save a bad price");
  await page.fill("#price1", "100001");
  await page.waitForFunction(() => document.getElementById("priceErr1").textContent.includes("100,000"));
  await page.fill("#price1", "70");
  await page.fill("#label2", "<b>Half</b> load");
  await page.waitForSelector("#labelErr2:not([hidden])");
  ok((await page.textContent("#labelErr2")).includes("Plain text"), tag + ": markup in a job name is refused");
  await page.fill("#label2", "Half a truck");
  await page.fill("#minimumCharge", "80");
  await page.fill("#areas", "Shreveport, Bossier City\nHaughton\nhaughton\n");
  await page.fill("#hours", "Mon to Sat, 8am to 6pm");
  await page.fill("#replyTo", "owner@example.com");
  const want = { items: [{ price: 42.5 }, {}, { label: "Half a truck" }], minimumCharge: 80, areas: ["Shreveport", "Bossier City", "Haughton"], hours: "Mon to Sat, 8am to 6pm" };
  await page.waitForFunction(() => !document.getElementById("save").disabled && document.getElementById("status").textContent.startsWith("5 changes"));
  eq(hashOverrides(await page.getAttribute("#previewLink", "href")), want, tag + ": every change is in the preview");

  // the draft survives leaving and coming back
  await page.reload();
  await page.waitForSelector("#price0");
  eq(await page.inputValue("#price0"), "42.50", tag + ": draft kept after reload");
  ok(await page.isVisible("#draftNote"), tag + ": says a draft was kept");
  await page.waitForFunction(() => !document.getElementById("save").disabled);
  await noSidewaysScroll(page, tag + " edit");
  await shot(page, `${tag}-2-edit`);

  /* ---- save */
  await page.click("#save");
  await page.waitForSelector("#sendPanel:not([hidden])");
  const code = await page.inputValue("#code");
  ok(/^FQ1\.[A-Za-z0-9_-]+\.[0-9a-f]{8}$/.test(code), tag + ": a code is produced");
  const sent = owner.readCode(code);
  eq([sent.type, sent.id, sent.reply_to], ["edit", JUNK, "owner@example.com"], tag + ": code says what and for which site");
  eq(sent.overrides, want, tag + ": code carries exactly the changes");
  ok(!isNaN(Date.parse(sent.at)), tag + ": code is dated");
  if (variant.endpoint && !variant.down) {
    await page.waitForSelector("#sentOk:not([hidden])");
    eq(posts.length, 1, tag + ": one POST");
    const body = JSON.parse(posts[0].body);
    eq([posts[0].path, posts[0].type, body.type, body.id, body.code], ["/collect", "application/json", "edit", JUNK, code], tag + ": endpoint got the request as JSON");
    eq(body.overrides, want, tag + ": endpoint got the changes");
    ok(!(await page.isVisible("#codeWrap")), tag + ": no code to copy when it was sent");
  } else if (variant.down) {
    await page.waitForSelector("#sendFailed:not([hidden])");
    ok(await page.isVisible("#sendEmail"), tag + ": falls back to email when the endpoint is down");
    ok(await page.isVisible("#codeWrap"), tag + ": and shows the code");
  } else if (cfg.email) {
    ok(await page.isVisible("#byLink"), tag + ": explains the message route");
    const m = mailParts(await page.getAttribute("#sendEmail", "href"));
    eq([m.to, m.subject], ["hello@fairquote.example", "My prices: Sample Junk Removal"], tag + ": email is addressed and titled");
    eq(owner.readCode(m.body), sent, tag + ": email body carries the code");
    const wa = new URL(await page.getAttribute("#sendWhatsapp", "href"));
    eq([wa.hostname, wa.pathname], ["wa.me", "/15555550100"], tag + ": WhatsApp link goes to the contact number");
    eq(owner.readCode(wa.searchParams.get("text")), sent, tag + ": WhatsApp text carries the code");
  } else {
    ok(await page.isVisible("#byCode"), tag + ": with no contact, says so and gives plain instructions");
    ok(!(await page.isVisible("#sendEmail")) && !(await page.isVisible("#sendWhatsapp")), tag + ": no dead buttons");
    ok(await page.isVisible("#codeWrap"), tag + ": shows the code to copy");
  }
  if (await page.isVisible("#copy")) await page.click("#copy");
  await noSidewaysScroll(page, tag + " save");
  await shot(page, `${tag}-3-save`);

  /* ---- remove */
  posts.length = 0;
  await page.click(".foot-links a[data-link='remove']");
  await page.waitForSelector("#go");
  eq(await page.textContent("#ask h1"), "Sample Junk Removal", tag + ": remove page names the business");
  const promise = await page.innerText("#found");
  ok(promise.includes(`within ${cfg.removalDays} days at the most`), tag + ": says when (" + cfg.removalDays + " days)");
  ok(promise.includes("do-not-contact list") && promise.includes("never approach this business again"), tag + ": says the number is never contacted again");
  ok(promise.includes("No questions, no account, no reason needed"), tag + ": no questions asked");
  eq(await page.locator("#found button:visible, #found input:visible, #found select:visible").count(), 1, tag + ": one button and nothing to fill in");
  await noSidewaysScroll(page, tag + " remove");
  await shot(page, `${tag}-4-remove`);
  await page.waitForTimeout(150);   // let the phone number for the do-not-contact list load
  await page.click("#go");
  await page.waitForSelector("#done:not([hidden])");
  const rcode = owner.readCode(await page.inputValue("#code"));
  eq([rcode.type, rcode.id, rcode.phone], ["remove", JUNK, "+13185550155"], tag + ": removal code names the site and its phone");
  ok(!isNaN(Date.parse(await page.evaluate(id => localStorage.getItem("fq:removed:" + id), JUNK))), tag + ": removal is remembered on this device");
  if (variant.endpoint && !variant.down) {
    await page.waitForSelector("#doneSent:not([hidden])");
    const body = JSON.parse(posts[0].body);
    eq([posts.length, body.type, body.id, body.phone], [1, "remove", JUNK, "+13185550155"], tag + ": endpoint got the removal");
    eq(await page.textContent("#doneTitle"), "Removal requested", tag + ": confirmed");
  } else if (cfg.email) {
    if (variant.down) await page.waitForSelector("#sendFailed:not([hidden])");
    ok(await page.isVisible("#doneEmail"), tag + ": tells the owner to press Send");
    const m = mailParts(await page.getAttribute("#altEmail", "href"));
    eq([m.to, m.subject], ["hello@fairquote.example", "Remove my page: Sample Junk Removal"], tag + ": removal email is addressed and titled");
    eq(owner.readCode(m.body), rcode, tag + ": removal email carries the code");
    ok(await page.isVisible("#altWhatsapp"), tag + ": WhatsApp offered as well");
  } else {
    ok(await page.isVisible("#doneCode"), tag + ": with no contact, says to reply with the code or the word REMOVE");
    ok(!(await page.isVisible("#altEmail")) && !(await page.isVisible("#altWhatsapp")), tag + ": no dead buttons");
  }
  await noSidewaysScroll(page, tag + " removed");
  await shot(page, `${tag}-5-removed`);

  // the preview (stand-in) and the claim page now show the removal on this device
  await page.goto(`${base}/us/la/shreveport/sample-junk-removal/`);
  ok((await page.textContent("#strip")).startsWith("Removal requested"), tag + ": preview shows 'Removal requested'");
  await page.goto(`${base}/claim/?id=${JUNK}`);
  await page.waitForSelector("#removedNote:not([hidden])");
  ok(!(await page.isVisible("#checkout")), tag + ": a page being removed cannot be paid for");
  await page.goto(`${base}/remove/?id=${JUNK}`);
  await page.waitForSelector("#earlier:not([hidden])");

  // the browser itself logs the endpoint's 503 in the "down" run; that is the only message allowed anywhere
  eq(problems.filter(t => !(variant.down && /503/.test(t))), [], tag + ": no console errors");
  eq(outside, [], tag + ": no requests to other sites");
  await context.close();
}

/* ---------------------------------------------------------------- 3. a claimed site, and hostile input */

async function edges(browser, base, dir, width) {
  const tag = `edges@${width}`;
  fs.writeFileSync(path.join(dir, "config.json"), JSON.stringify(Object.assign({}, EMPTY, CONTACT)));
  const context = await browser.newContext({ viewport: { width, height: 844 } });
  const page = await context.newPage();
  const problems = [];
  page.on("console", m => { if (m.type() === "error" && !/404/.test(m.text())) problems.push(m.text()); });
  page.on("pageerror", e => problems.push(String(e)));
  page.on("dialog", d => { problems.push("dialog: " + d.message()); d.dismiss(); });

  // a claimed site opens with what is live now, and a job name we cannot accept is shown as text and flagged
  await page.goto(`${base}/edit/?id=${GARDEN}`);
  await page.waitForSelector("#price0");
  eq([await page.inputValue("#price0"), await page.inputValue("#minimumCharge"), await page.inputValue("#hours")], ["28", "35", "Mon to Sat, 8am to 6pm"], tag + ": live prices are loaded");
  eq(await page.inputValue("#price2"), "35.50", tag + ": pennies are shown");
  eq(await page.inputValue("#label2"), "Hedge trim <per side>", tag + ": markup in site data is shown as plain text");
  eq(await page.inputValue("#headline1"), "Hedges & borders too.", tag + ": ampersand is plain text");
  ok(await page.isVisible("#noteClaimed"), tag + ": says the site is claimed");
  await page.waitForSelector("#labelErr2:not([hidden])");
  await page.fill("#label2", "Hedge trim, per side");
  await page.fill("#price0", "25");                       // back to the site's own price
  await page.waitForFunction(() => !document.getElementById("save").disabled);
  const o = hashOverrides(await page.getAttribute("#previewLink", "href"));
  eq(o, { items: [{ price: 25 }, {}, { label: "Hedge trim, per side" }], minimumCharge: 35, hours: "Mon to Sat, 8am to 6pm" }, tag + ": preview puts a reverted price back");
  await page.click("#save");
  await page.waitForSelector("#sendPanel:not([hidden])");
  eq(owner.readCode(await page.inputValue("#code")).overrides, { items: [{}, {}, { label: "Hedge trim, per side" }], minimumCharge: 35, hours: "Mon to Sat, 8am to 6pm" }, tag + ": code is measured against the site's own data");
  ok(await page.isVisible("#afterClaimed"), tag + ": says when claimed changes apply");
  // undo needs two taps and no pop-up
  await page.click("#undo");
  eq(await page.inputValue("#price0"), "25", tag + ": one tap does not undo");
  await page.click("#undo");
  eq(await page.inputValue("#price0"), "28", tag + ": second tap undoes");
  await noSidewaysScroll(page, tag + " claimed edit");

  // ids and lookup rows are untrusted
  const hostile = ["<img src=x onerror=window.__pwned=1>", "\"><script>window.__pwned=1</script>", "../../etc/passwd", "", "a".repeat(500), "javascript:alert(1)"];
  for (const p of ["claim", "edit", "remove"]) {
    for (const id of hostile) {
      await page.goto(`${base}/${p}/?id=${encodeURIComponent(id)}`);
      await page.waitForSelector("#missing:not([hidden])");
      ok(!(await page.isVisible("#found")), `${tag}: ${p} shows nothing for a bad id`);
      eq(await page.locator("main img, main script").count(), 0, `${tag}: ${p} injects nothing`);
    }
    await page.goto(`${base}/${p}/?id=unknown-but-well-formed-1`);      // its shard does not exist: a 404, handled
    await page.waitForSelector("#missing:not([hidden])");
    ok((await page.textContent("#missingWhy")).includes("may already have been removed"), `${tag}: ${p} explains an unknown id`);
    await page.goto(`${base}/${p}/?id=${TRICK_PATH}`);
    await page.waitForSelector("#missing:not([hidden])");
    await noSidewaysScroll(page, `${tag} ${p} missing`);
  }
  await page.goto(`${base}/claim/?id=${TRICK}`);
  await page.waitForSelector("#found:not([hidden])");
  eq(await page.textContent("#found h1"), "<img src=x onerror=\"window.__pwned=1\">Trick & Sons", tag + ": a hostile name is shown as text");
  eq(await page.locator("#found img").count(), 0, tag + ": and makes no element");
  await noSidewaysScroll(page, tag + " long hostile name");
  eq(await page.evaluate(() => window.__pwned), undefined, tag + ": nothing ran");

  // private mode: localStorage throws, the pages still work
  const strict = await context.newPage();
  await strict.addInitScript(() => { Object.defineProperty(window, "localStorage", { get() { throw new Error("denied"); } }); });
  strict.on("pageerror", e => problems.push("no-storage: " + e));
  await strict.goto(`${base}/edit/?id=${JUNK}`);
  await strict.waitForSelector("#price0");
  await strict.fill("#price0", "45");
  await strict.waitForFunction(() => !document.getElementById("save").disabled);
  await strict.click("#save");
  await strict.waitForSelector("#sendPanel:not([hidden])");
  await strict.goto(`${base}/remove/?id=${JUNK}`);
  await strict.click("#go");
  await strict.waitForSelector("#done:not([hidden])");

  eq(problems, [], tag + ": no console errors");
  await context.close();
}

/* ---------------------------------------------------------------- run */

(async () => {
  sharedRules();
  const dir = buildFolder();
  const posts = [];
  const server = await serve(dir, posts);
  const base = "http://127.0.0.1:" + server.address().port;
  const browser = await chromium.launch();
  let failed = null;
  try {
    for (const variant of VARIANTS) {
      for (const width of WIDTHS) {
        if (variant.only && variant.only !== width) continue;
        await walk(browser, base, dir, variant, width, posts);
        console.log(`ok  ${variant.name} @ ${width}px`);
      }
    }
    for (const width of WIDTHS) { await edges(browser, base, dir, width); console.log(`ok  claimed site and hostile input @ ${width}px`); }
  } catch (e) { failed = e; }
  await browser.close();
  server.close();
  fs.rmSync(dir, { recursive: true, force: true });
  if (failed) { console.error("FAILED after " + checks + " checks\n" + (failed.stack || failed)); process.exit(1); }
  console.log(`PASS  ${checks} checks`);
})();
