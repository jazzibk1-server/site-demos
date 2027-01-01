/* FairQuote Sites: the owner flow (claim, edit, remove).
   Plain JS, no build step. The only network requests are same-site files (config.json, lookup/<shard>.json,
   the site's own page) and, when the owner of FairQuote has set one, a POST to config.request_endpoint.

   Everything that comes from the URL, from localStorage or from a fetched file is treated as untrusted:
   it is validated, and it only ever reaches the page through textContent, value or a checked attribute.

   The first half (no DOM) is shared with Node tests and mirrored line for line by factory/apply_requests.py.
   If you change a rule here, change it there and add a case to tests/fixtures/override_cases.json. */
(function (root) {
  "use strict";

  /* ------------------------------------------------------------------ shared rules (keep in step with Python) */

  var LIMITS = {
    priceMax: 100000, itemsMax: 20, label: 60, lede: 300,
    headlineLines: 3, headlineLine: 60, areasMax: 10, area: 40, hours: 80, email: 120
  };
  var KEYS = ["items", "minimumCharge", "areas", "headline", "lede", "hours", "email"];
  var ID_RE = /^[A-Za-z0-9][A-Za-z0-9_-]{5,63}$/;
  var PATH_RE = /^[a-z0-9][a-z0-9-]*(?:\/[a-z0-9][a-z0-9-]*)*$/;
  var EMAIL_RE = /^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63})+$/;
  var PHONE_RE = /^\+[1-9][0-9]{6,14}$/;
  var WS_RE = /[\t\n\u000b\f\r \u00a0]+/g;
  var CTRL_RE = /[\u0000-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/;
  var LONE_SURROGATE_RE = /[\uD800-\uDFFF]/u;

  function utf8(s) { return unescape(encodeURIComponent(s)); }

  /* FNV-1a, 32 bit, over the UTF-8 bytes. Used for lookup shards and the check digits on a request code. */
  function fnv1a(s) {
    var b = utf8(String(s)), h = 0x811c9dc5;
    for (var i = 0; i < b.length; i++) { h ^= b.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; }
    return h >>> 0;
  }
  function hex(n, width) { var s = n.toString(16); while (s.length < width) s = "0" + s; return s; }
  /* lookup/<shard>.json: the low 12 bits of the hash, so 4096 small files whatever the ids look like. */
  function lookupShard(id) { return hex(fnv1a(id) & 0xfff, 3); }

  function fail(code, field) { return { ok: false, code: code, field: field || "" }; }
  function pass(value) { return { ok: true, value: value }; }

  /* One line of plain text: runs of spaces collapsed, no HTML, no links, no control characters. */
  function checkText(v, max, allowEmpty) {
    if (typeof v !== "string") return fail("type");
    if (LONE_SURROGATE_RE.test(v)) return fail("chars");
    var s = v.normalize("NFC").replace(WS_RE, " ").replace(/^ +| +$/g, "");
    if (CTRL_RE.test(s)) return fail("chars");
    if (s.indexOf("<") !== -1 || s.indexOf(">") !== -1) return fail("html");
    if (s.indexOf("://") !== -1 || s.toLowerCase().indexOf("www.") !== -1) return fail("link");
    if (!s && !allowEmpty) return fail("empty");
    if (Array.from(s).length > max) return fail("long");
    return pass(s);
  }

  /* A price: a real number from 0 to 100000 with at most two decimal places. */
  function checkPrice(v) {
    if (typeof v !== "number" || !isFinite(v)) return fail("type");
    if (v < 0 || v > LIMITS.priceMax) return fail("range");
    var cents = Math.floor(v * 100 + 0.5);
    if (Math.abs(v * 100 - cents) > 1e-6) return fail("decimals");
    return pass(cents / 100);
  }

  function checkEmail(v, allowEmpty) {
    var t = checkText(v, LIMITS.email, true);
    if (!t.ok) return t;
    if (!t.value) return allowEmpty ? pass("") : fail("empty");
    if (!EMAIL_RE.test(t.value)) return fail("email");
    return pass(t.value);
  }

  function isPlainObject(o) { return !!o && typeof o === "object" && !Array.isArray(o); }
  function at(r, field) { return r.ok ? r : fail(r.code, field); }

  /* The whole overrides object. Returns {ok:true, value: normalised copy} or {ok:false, code, field}.
     itemCount is the number of items the site has, when known. */
  function validateOverrides(o, itemCount) {
    if (!isPlainObject(o)) return fail("type", "overrides");
    var keys = Object.keys(o).sort(), i, j, r, out = {};
    for (i = 0; i < keys.length; i++) if (KEYS.indexOf(keys[i]) === -1) return fail("unknown_key", keys[i]);

    if ("items" in o) {
      var max = typeof itemCount === "number" ? Math.min(itemCount, LIMITS.itemsMax) : LIMITS.itemsMax;
      if (!Array.isArray(o.items)) return fail("type", "items");
      if (o.items.length > max) return fail("count", "items");
      var items = [];
      for (i = 0; i < o.items.length; i++) {
        var it = o.items[i], row = {};
        if (it === null) { items.push(row); continue; }
        if (!isPlainObject(it)) return fail("type", "items[" + i + "]");
        var ik = Object.keys(it).sort();
        for (j = 0; j < ik.length; j++) if (ik[j] !== "label" && ik[j] !== "price") return fail("unknown_key", "items[" + i + "]." + ik[j]);
        if ("label" in it) { r = at(checkText(it.label, LIMITS.label, false), "items[" + i + "].label"); if (!r.ok) return r; row.label = r.value; }
        if ("price" in it) { r = at(checkPrice(it.price), "items[" + i + "].price"); if (!r.ok) return r; row.price = r.value; }
        items.push(row);
      }
      while (items.length && !Object.keys(items[items.length - 1]).length) items.pop();
      if (items.length) out.items = items;
    }
    if ("minimumCharge" in o) { r = at(checkPrice(o.minimumCharge), "minimumCharge"); if (!r.ok) return r; out.minimumCharge = r.value; }
    if ("areas" in o) {
      if (!Array.isArray(o.areas)) return fail("type", "areas");
      if (o.areas.length < 1 || o.areas.length > LIMITS.areasMax) return fail("count", "areas");
      out.areas = [];
      for (i = 0; i < o.areas.length; i++) { r = at(checkText(o.areas[i], LIMITS.area, false), "areas[" + i + "]"); if (!r.ok) return r; out.areas.push(r.value); }
    }
    if ("headline" in o) {
      if (!Array.isArray(o.headline)) return fail("type", "headline");
      if (o.headline.length < 1 || o.headline.length > LIMITS.headlineLines) return fail("count", "headline");
      out.headline = [];
      for (i = 0; i < o.headline.length; i++) { r = at(checkText(o.headline[i], LIMITS.headlineLine, false), "headline[" + i + "]"); if (!r.ok) return r; out.headline.push(r.value); }
    }
    if ("lede" in o) { r = at(checkText(o.lede, LIMITS.lede, false), "lede"); if (!r.ok) return r; out.lede = r.value; }
    if ("hours" in o) { r = at(checkText(o.hours, LIMITS.hours, true), "hours"); if (!r.ok) return r; out.hours = r.value; }
    if ("email" in o) { r = at(checkEmail(o.email, true), "email"); if (!r.ok) return r; out.email = r.value; }
    return pass(out);
  }

  /* JSON with every non-ASCII character written as \uXXXX, so base64 of it is safe everywhere. */
  function asciiJson(o) {
    return JSON.stringify(o).replace(/[\u007f-\uffff]/g, function (c) { return "\\u" + hex(c.charCodeAt(0), 4); });
  }
  function b64url(ascii) { return btoa(ascii).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, ""); }
  function unb64url(s) {
    s = s.replace(/-/g, "+").replace(/_/g, "/");
    while (s.length % 4) s += "=";
    return atob(s);
  }
  /* The preview hash site.js reads: #o=<base64url JSON of the overrides>. */
  function previewHash(overrides) { return "#o=" + b64url(asciiJson(overrides)); }

  /* A request code: FQ1.<base64url JSON>.<8 check digits>. The check digits catch a code that was cut short or
     mangled in an email. They are NOT a signature: anyone can make a code, so the back office decides what to trust. */
  function makeCode(payload) {
    var body = b64url(asciiJson(payload));
    return "FQ1." + body + "." + hex(fnv1a(body), 8);
  }
  function readCode(text) {
    var m = /FQ1\.([A-Za-z0-9_\-\s]+)\.\s*((?:[0-9a-f]\s*){8})/.exec(String(text));
    if (!m) return null;
    var body = m[1].replace(/\s+/g, "");
    if (hex(fnv1a(body), 8) !== m[2].replace(/\s+/g, "")) return null;
    try { var o = JSON.parse(unb64url(body)); return isPlainObject(o) ? o : null; } catch (e) { return null; }
  }

  /* Read the JSON object written after "window.BIZ = " in a site page. */
  function extractBiz(html) {
    var m = /window\.BIZ\s*=\s*/.exec(html);
    if (!m) return null;
    var start = m.index + m[0].length, depth = 0, inStr = false, esc = false;
    if (html.charAt(start) !== "{") return null;
    for (var j = start; j < html.length; j++) {
      var c = html.charAt(j);
      if (inStr) { if (esc) esc = false; else if (c === "\\") esc = true; else if (c === '"') inStr = false; }
      else if (c === '"') inStr = true;
      else if (c === "{") depth++;
      else if (c === "}" && --depth === 0) {
        try { var o = JSON.parse(html.slice(start, j + 1)); return isPlainObject(o) ? o : null; } catch (e) { return null; }
      }
    }
    return null;
  }

  function httpUrl(v) {
    if (typeof v !== "string" || !v.trim()) return "";
    try { var u = new URL(v.trim()); return (u.protocol === "https:" || u.protocol === "http:") ? u.href : ""; } catch (e) { return ""; }
  }
  function wholeNumber(v, lo, hi, dflt) { return (typeof v === "number" && isFinite(v) && Math.floor(v) === v && v >= lo && v <= hi) ? v : dflt; }

  /* Every config value may be missing or empty; each feature has to cope. */
  function readConfig(c) {
    c = isPlainObject(c) ? c : {};
    var brand = checkText(c.brand, 60, false), email = checkEmail(c.contact_email, false), addr = checkText(c.postal_address, 200, true);
    var price = (typeof c.price_month_usd === "number" && isFinite(c.price_month_usd) && c.price_month_usd > 0 && c.price_month_usd < 10000) ? c.price_month_usd : 19;
    var wa = typeof c.whatsapp === "string" ? c.whatsapp.replace(/[^0-9]/g, "") : "";
    return {
      brand: brand.ok ? brand.value : "FairQuote Sites",
      price: price,
      checkout: httpUrl(c.checkout_url),
      email: email.ok ? email.value : "",
      endpoint: httpUrl(c.request_endpoint),
      whatsapp: (wa.length >= 7 && wa.length <= 15) ? wa : "",
      address: addr.ok ? addr.value : "",
      removalDays: wholeNumber(c.removal_days, 1, 60, 2),
      updateDays: wholeNumber(c.update_days, 1, 60, 7)
    };
  }

  /* Checkout link with the site attached, so the sale can be matched to the page. */
  function checkoutUrl(base, id) {
    var u = new URL(base);
    u.searchParams.set("site_id", id);
    u.searchParams.set("wanted", "true");
    return u.href;
  }

  function mailtoHref(to, subject, body) {
    return "mailto:" + to + "?subject=" + encodeURIComponent(subject) + "&body=" + encodeURIComponent(body.replace(/\n/g, "\r\n"));
  }
  function whatsappHref(number, text) { return "https://wa.me/" + number + "?text=" + encodeURIComponent(text); }

  /* What the owner changed, as an overrides object measured against the site's own data. */
  function diffOverrides(base, now) {
    var out = {}, items = [], i, last = -1;
    for (i = 0; i < base.items.length; i++) {
      var row = {};
      if (now.items[i].label !== base.items[i].label) row.label = now.items[i].label;
      if (now.items[i].price !== base.items[i].price) row.price = now.items[i].price;
      if (Object.keys(row).length) last = i;
      items.push(row);
    }
    if (last >= 0) out.items = items.slice(0, last + 1);
    if (now.minimumCharge !== base.minimumCharge) out.minimumCharge = now.minimumCharge;
    if (JSON.stringify(now.areas) !== JSON.stringify(base.areas)) out.areas = now.areas;
    if (JSON.stringify(now.headline) !== JSON.stringify(base.headline)) out.headline = now.headline;
    if (now.lede !== base.lede) out.lede = now.lede;
    if (now.hours !== base.hours) out.hours = now.hours;
    if (now.email !== base.email) out.email = now.email;
    return out;
  }

  var api = {
    LIMITS: LIMITS, KEYS: KEYS, ID_RE: ID_RE, PATH_RE: PATH_RE, PHONE_RE: PHONE_RE,
    fnv1a: fnv1a, lookupShard: lookupShard, checkText: checkText, checkPrice: checkPrice, checkEmail: checkEmail,
    validateOverrides: validateOverrides, asciiJson: asciiJson, b64url: b64url, unb64url: unb64url,
    previewHash: previewHash, makeCode: makeCode, readCode: readCode, extractBiz: extractBiz,
    readConfig: readConfig, checkoutUrl: checkoutUrl, mailtoHref: mailtoHref, whatsappHref: whatsappHref,
    diffOverrides: diffOverrides
  };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.FQOwner = api;
  if (typeof document === "undefined") return;

  /* ------------------------------------------------------------------ browser only from here */

  function $(id) { return document.getElementById(id); }
  function show(el, on) { if (el) el.hidden = !on; }
  function setText(el, s) { if (el) el.textContent = s; }
  function each(sel, fn) { Array.prototype.forEach.call(document.querySelectorAll(sel), fn); }
  function el(tag, cls, text) { var n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; }

  var store = {
    get: function (k) { try { return root.localStorage.getItem(k); } catch (e) { return null; } },
    set: function (k, v) { try { root.localStorage.setItem(k, v); return true; } catch (e) { return false; } },
    del: function (k) { try { root.localStorage.removeItem(k); } catch (e) { /* private mode: nothing to do */ } }
  };

  function getJson(url) {
    return fetch(url, { credentials: "omit" }).then(function (r) {
      if (r.status === 404) return { status: "missing" };
      if (!r.ok) return { status: "error" };
      return r.json().then(function (d) { return { status: "ok", data: d }; }, function () { return { status: "error" }; });
    }, function () { return { status: "error" }; });
  }

  function loadConfig() {
    return getJson("../config.json").then(function (r) { return readConfig(r.status === "ok" ? r.data : null); });
  }

  /* Text from a file we did not write by hand: kept as text (it only ever goes into textContent), tidied and capped. */
  function plain(v, max) {
    if (typeof v !== "string") return "";
    return Array.from(v.replace(WS_RE, " ").replace(new RegExp(CTRL_RE.source, "g"), "").replace(/^ +| +$/g, "")).slice(0, max).join("");
  }

  /* id -> {name, path, locality, region, country}, or a reason it could not be found. */
  function lookup(id) {
    if (!ID_RE.test(id)) return Promise.resolve({ status: "bad" });
    return getJson("../lookup/" + lookupShard(id) + ".json").then(function (r) {
      if (r.status !== "ok") return { status: r.status };
      var e = isPlainObject(r.data) && Object.prototype.hasOwnProperty.call(r.data, id) ? r.data[id] : null;
      if (!isPlainObject(e)) return { status: "missing" };
      var name = plain(e.name, 120), where = plain(e.locality, 80), region = plain(e.region, 80);
      if (!name || typeof e.path !== "string" || e.path.length > 200 || !PATH_RE.test(e.path)) return { status: "missing" };
      if (region && region !== where) where = where ? where + ", " + region : region;
      return { status: "ok", site: { id: id, name: name, path: e.path, where: where, url: "../" + e.path + "/" } };
    });
  }

  function loadBiz(site) {
    return fetch(site.url + "index.html", { credentials: "omit" }).then(function (r) { return r.ok ? r.text() : ""; }, function () { return ""; })
      .then(function (html) {
        var b = html ? extractBiz(html) : null;
        return (b && (b.id === undefined || b.id === site.id)) ? b : null;
      });
  }

  function niceDate(iso) {
    var d = new Date(iso);
    if (isNaN(d.getTime())) return "";
    try { return d.toLocaleDateString(undefined, { day: "numeric", month: "long" }); } catch (e) { return d.toDateString(); }
  }
  function days(n) { return n === 1 ? "1 day" : n + " days"; }
  function nameAndTown(site) { return site.where ? site.name + ", " + site.where : site.name; }

  /* POST the request as JSON. Resolves true only on a 2xx answer; anything else falls back to email or the code. */
  function postRequest(endpoint, body) {
    var ctl = typeof AbortController === "function" ? new AbortController() : null;
    var timer = ctl ? setTimeout(function () { ctl.abort(); }, 12000) : 0;
    return fetch(endpoint, {
      method: "POST", credentials: "omit", signal: ctl ? ctl.signal : undefined,
      headers: { "Content-Type": "application/json", "Accept": "application/json" }, body: JSON.stringify(body)
    }).then(function (r) { clearTimeout(timer); return r.ok; }, function () { clearTimeout(timer); return false; });
  }

  function copyFrom(box, note) {
    function done(ok) { setText(note, ok ? "Copied." : "Press and hold the code to copy it."); }
    box.focus(); box.select();
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(box.value).then(function () { done(true); }, function () { done(false); });
    else { var ok = false; try { ok = document.execCommand("copy"); } catch (e) { ok = false; } done(ok); }
  }

  function fillCommon(cfg, site) {
    each("[data-brand]", function (n) { n.textContent = cfg.brand; });
    each("[data-name]", function (n) { n.textContent = site ? site.name : ""; });
    each("[data-where]", function (n) { n.textContent = site ? site.where : ""; n.hidden = !site || !site.where; });
    each("[data-removal-days]", function (n) { n.textContent = days(cfg.removalDays); });
    each("[data-update-days]", function (n) { n.textContent = days(cfg.updateDays); });
    each("[data-price]", function (n) { n.textContent = "$" + cfg.price; });
    if (site) {
      each("a[data-link='preview']", function (a) { a.href = site.url; });
      each("a[data-link='claim']", function (a) { a.href = "../claim/?id=" + encodeURIComponent(site.id); });
      each("a[data-link='edit']", function (a) { a.href = "../edit/?id=" + encodeURIComponent(site.id); });
      each("a[data-link='remove']", function (a) { a.href = "../remove/?id=" + encodeURIComponent(site.id); });
    }
    var contact = $("footContact");
    if (contact) {
      if (cfg.email) { var a = el("a", "", cfg.email); a.href = "mailto:" + cfg.email; contact.textContent = "Contact: "; contact.appendChild(a); }
      show(contact, !!cfg.email);
    }
    var addr = $("footAddress");
    if (addr) { setText(addr, cfg.address); show(addr, !!cfg.address); }
  }

  function notFound(status, cfg) {
    show($("loading"), false); show($("found"), false); show($("missing"), true);
    setText($("missingWhy"), status === "error"
      ? "We could not load this page just now. Check your connection and try again."
      : "We cannot find a page for that link. It may already have been removed, in which case there is nothing more to do.");
    show($("retry"), status === "error");
    var help = $("missingHelp");
    if (help) {
      show(help, !!cfg.email && status !== "error");
      if (cfg.email) { var a = help.querySelector("a"); a.href = "mailto:" + cfg.email; a.textContent = cfg.email; }
    }
  }

  /* ------------------------------------------------------------------ claim */

  function claimPage(cfg, site) {
    document.title = "Claim the site for " + site.name + " | " + cfg.brand;
    var removed = store.get("fq:removed:" + site.id);
    if (removed) {
      setText($("removedWhen"), niceDate(removed) ? " on " + niceDate(removed) : "");
      show($("removedNote"), true);
    }
    var open = !!cfg.checkout && !removed;
    show($("planOpen"), open);
    show($("planClosed"), !cfg.checkout && !removed);
    show($("planRemoved"), !!removed);
    if (open) {
      $("checkout").href = checkoutUrl(cfg.checkout, site.id);
      try { setText($("checkoutHost"), new URL(cfg.checkout).hostname.replace(/^www\./, "")); } catch (e) { /* already validated */ }
    } else if (!cfg.checkout) {
      show($("notifyYes"), !!cfg.email);
      show($("notifyNo"), !cfg.email);
      if (cfg.email) {
        var code = makeCode({ type: "claim", id: site.id, at: new Date().toISOString() });
        $("notify").href = mailtoHref(cfg.email, "Tell me when claiming opens: " + site.name,
          "Please email me when I can claim the site for " + nameAndTown(site) + ".\n\nReference (please leave this line in):\n" + code + "\n");
      }
    }
  }

  /* ------------------------------------------------------------------ remove */

  function removePage(cfg, site) {
    document.title = "Remove the page for " + site.name + " | " + cfg.brand;
    var key = "fq:removed:" + site.id, phone = "";
    /* Best effort: put the phone number in the request so it can go on the do-not-contact list even if the
       back office no longer has the listing. Never blocks the button. */
    loadBiz(site).then(function (b) { if (b && typeof b.phoneDial === "string" && PHONE_RE.test(b.phoneDial)) phone = b.phoneDial; });

    function request() {
      var p = { type: "remove", id: site.id, at: new Date().toISOString() };
      if (phone) p.phone = phone;
      return p;
    }
    function message(code) {
      return "Please remove the preview page for " + nameAndTown(site) + " and do not contact this business again.\n\n" +
        "Request code (please leave this line in):\n" + code + "\n";
    }
    function after(state, code) {
      /* state: "sent" (endpoint took it), "email" / "whatsapp" (their app has the message, they must press send), "code" */
      show($("ask"), false); show($("done"), true);
      setText($("doneTitle"), state === "sent" ? "Removal requested" : "One step left");
      show($("doneSent"), state === "sent");
      show($("doneEmail"), state === "email");
      show($("doneWhatsapp"), state === "whatsapp");
      show($("doneCode"), state === "code");
      show($("codeWrap"), state !== "sent");
      show($("altEmail"), !!cfg.email && state !== "sent");
      show($("altWhatsapp"), !!cfg.whatsapp && state !== "sent");
      $("code").value = code;
      if (cfg.email) $("altEmail").href = mailtoHref(cfg.email, "Remove my page: " + site.name, message(code));
      if (cfg.whatsapp) $("altWhatsapp").href = whatsappHref(cfg.whatsapp, message(code));
      $("doneTitle").focus();
    }

    var earlier = store.get(key);
    if (earlier) {
      setText($("earlierWhen"), niceDate(earlier) ? " on " + niceDate(earlier) : "");
      show($("earlier"), true);
      setText($("go"), "Send the request again");
    }

    $("go").addEventListener("click", function () {
      var btn = $("go"), p = request(), code = makeCode(p);
      store.set(key, p.at);
      if (cfg.endpoint) {
        btn.disabled = true; setText(btn, "Sending…");
        postRequest(cfg.endpoint, { type: "remove", id: site.id, at: p.at, phone: phone, name: site.name, code: code, subject: "Remove my page: " + site.name })
          .then(function (ok) { after(ok ? "sent" : (cfg.email ? "email" : cfg.whatsapp ? "whatsapp" : "code"), code); if (!ok) show($("sendFailed"), true); });
      } else if (cfg.email) {
        after("email", code);
        root.location.href = mailtoHref(cfg.email, "Remove my page: " + site.name, message(code));
      } else if (cfg.whatsapp) {
        after("whatsapp", code);
      } else {
        after("code", code);
      }
    });
    $("copy").addEventListener("click", function () { copyFrom($("code"), $("copyNote")); });
  }

  /* ------------------------------------------------------------------ edit */

  var MESSAGES = {
    empty: "This can't be empty.",
    html: "Plain text only, please: no < or > signs.",
    chars: "That has a character we can't use. Try typing it again.",
    link: "No web links here, please.",
    range: "Use a price from 0 to 100,000.",
    decimals: "Use numbers only, like 45 or 45.50.",
    type: "Use numbers only, like 45 or 45.50.",
    email: "That email address doesn't look right.",
    count: "Up to " + LIMITS.areasMax + " areas, one per line."
  };
  function sayWhy(r, max) { return r.code === "long" ? "Too long. Keep it under " + max + " characters." : (MESSAGES[r.code] || "Please check this box."); }

  /* "45" or "45.50" -> 45 / 45.5; anything else is not a price. */
  function parsePrice(s) {
    s = String(s).replace(/^\s+|\s+$/g, "");
    return /^[0-9]{1,6}(?:\.[0-9]{1,2})?$/.test(s) ? Number(s) : NaN;
  }
  function priceText(n) { return Math.floor(n) === n ? String(n) : n.toFixed(2); }

  /* The site's own values, coerced to the shapes the form needs. Null when the page is not one we can edit. */
  function baseFrom(biz) {
    if (!isPlainObject(biz) || !Array.isArray(biz.items) || !biz.items.length || biz.items.length > LIMITS.itemsMax) return null;
    var items = [];
    for (var i = 0; i < biz.items.length; i++) {
      var it = biz.items[i];
      if (!isPlainObject(it) || typeof it.label !== "string" || typeof it.price !== "number" || !isFinite(it.price)) return null;
      items.push({ label: it.label, price: it.price });
    }
    /* Tidy spacing the same way the checks do, so an untouched box never counts as a change. */
    function tidy(s) { if (typeof s !== "string") return ""; var r = checkText(s, 100000, true); return r.ok ? r.value : s; }
    function strings(a) { return Array.isArray(a) ? a.map(tidy).filter(Boolean) : []; }
    items.forEach(function (it) { it.label = tidy(it.label); });
    return {
      items: items,
      minimumCharge: (typeof biz.minimumCharge === "number" && isFinite(biz.minimumCharge)) ? biz.minimumCharge : 0,
      areas: strings(biz.areas), headline: strings(biz.headline),
      lede: tidy(biz.lede), hours: tidy(biz.hours), email: tidy(biz.email)
    };
  }
  /* base + overrides, for filling the form with what is live now. */
  function applyOverrides(base, o) {
    var v = JSON.parse(JSON.stringify(base));
    (o.items || []).forEach(function (row, i) { if (v.items[i]) { if ("label" in row) v.items[i].label = row.label; if ("price" in row) v.items[i].price = row.price; } });
    ["minimumCharge", "areas", "headline", "lede", "hours", "email"].forEach(function (k) { if (k in o) v[k] = o[k]; });
    return v;
  }

  /* What the preview needs: the changes, plus the site's own value for anything that is live now but has been
     put back, so the preview shows it put back. */
  function forPreview(base, live, diff) {
    var o = JSON.parse(JSON.stringify(diff));
    KEYS.forEach(function (k) { if (k !== "items" && k in live && !(k in o)) o[k] = base[k]; });
    (live.items || []).forEach(function (row, i) {
      Object.keys(row).forEach(function (k) {
        o.items = o.items || [];
        while (o.items.length <= i) o.items.push({});
        if (!(k in o.items[i])) o.items[i][k] = base.items[i][k];
      });
    });
    return o;
  }

  function editPage(cfg, site, biz) {
    document.title = "Set your prices: " + site.name + " | " + cfg.brand;
    var base = baseFrom(biz);
    if (!base) { show($("found"), false); show($("loading"), false); show($("broken"), true); return; }
    var liveCheck = validateOverrides(isPlainObject(biz.overrides) ? biz.overrides : {}, base.items.length);
    var live = liveCheck.ok ? liveCheck.value : {};
    var claimed = biz.claimed === true;
    var currency = typeof biz.currency === "string" ? biz.currency.slice(0, 3) : "";
    var draftKey = "fq:draft:" + site.id, sentKey = "fq:sent:" + site.id;
    var fields = [];   /* {input, err, read()} in page order */
    var current = { ok: false, overrides: {} }, timer = 0, frameCount = 0, lastCode = "";

    show($("noteUnclaimed"), !claimed); show($("noteClaimed"), claimed);
    show($("afterUnclaimed"), !claimed); show($("afterClaimed"), claimed);

    function field(input, errId, read) {
      var err = el("p", "err"); err.id = errId; err.hidden = true; err.setAttribute("role", "alert");
      input.setAttribute("aria-describedby", errId);
      var f = { input: input, err: err, read: read };
      fields.push(f);
      return f;
    }
    function textInput(id, max, value) {
      var i = el("input"); i.type = "text"; i.id = id; i.maxLength = max + 20; i.value = value; i.autocomplete = "off";
      return i;
    }

    /* ----- build the price rows */
    var list = $("items"), start = applyOverrides(base, live);
    base.items.forEach(function (it, i) {
      var row = el("div", "price-row");
      var a = el("label", "grow"), b = el("label", "money");
      a.appendChild(el("span", "lab", "Job " + (i + 1)));
      var name = textInput("label" + i, LIMITS.label, start.items[i].label);
      a.appendChild(name);
      b.appendChild(el("span", "lab", "Price"));
      var wrap = el("span", "money-box"); wrap.appendChild(el("span", "cur", currency));
      var price = textInput("price" + i, 9, priceText(start.items[i].price)); price.inputMode = "decimal";
      wrap.appendChild(price); b.appendChild(wrap);
      row.appendChild(a); row.appendChild(b);
      var f1 = field(name, "labelErr" + i, function () { return checkText(name.value, LIMITS.label, false); });
      var f2 = field(price, "priceErr" + i, function () { return checkPrice(parsePrice(price.value)); });
      f1.max = LIMITS.label; f1.key = "label"; f1.index = i; f2.key = "price"; f2.index = i;
      list.appendChild(row); list.appendChild(f1.err); list.appendChild(f2.err);
    });
    each("[data-currency]", function (n) { n.textContent = currency; });

    /* ----- the fixed fields */
    function bind(id, key, max, read, value) {
      var input = $(id); input.value = value;
      var f = field(input, id + "Err", read); f.key = key; f.max = max;
      $(id + "Box").appendChild(f.err);
      return f;
    }
    var minInput = $("minimumCharge");
    var fMin = field(minInput, "minimumChargeErr", function () { return checkPrice(parsePrice(minInput.value)); });
    fMin.key = "minimumCharge"; minInput.value = priceText(start.minimumCharge);
    $("minimumChargeBox").appendChild(fMin.err);

    var areasInput = $("areas");
    bind("areas", "areas", LIMITS.area, function () {
      var seen = {}, out = [], parts = areasInput.value.split(/[\n,]/);
      for (var i = 0; i < parts.length; i++) {
        var r = checkText(parts[i], LIMITS.area, true);
        if (!r.ok) return r;
        var k = r.value.toLowerCase();
        if (r.value && !seen[k]) { seen[k] = 1; out.push(r.value); }
      }
      if (!out.length) return fail("empty");
      if (out.length > LIMITS.areasMax) return fail("count");
      return pass(out);
    }, start.areas.join("\n"));

    var headInputs = [$("headline0"), $("headline1"), $("headline2")];
    headInputs.forEach(function (h, i) { h.value = start.headline[i] || ""; });
    var fHead = field(headInputs[0], "headlineErr", function () {
      var out = [];
      for (var i = 0; i < headInputs.length; i++) {
        var r = checkText(headInputs[i].value, LIMITS.headlineLine, true);
        if (!r.ok) return r;
        if (r.value) out.push(r.value);
      }
      return out.length ? pass(out) : fail("empty");
    });
    fHead.key = "headline"; fHead.max = LIMITS.headlineLine;
    $("headlineBox").appendChild(fHead.err);

    bind("lede", "lede", LIMITS.lede, function () { return checkText($("lede").value, LIMITS.lede, false); }, start.lede);
    bind("hours", "hours", LIMITS.hours, function () { return checkText($("hours").value, LIMITS.hours, true); }, start.hours);
    bind("email", "email", LIMITS.email, function () { return checkEmail($("email").value, true); }, start.email);
    bind("replyTo", "reply_to", LIMITS.email, function () { return checkEmail($("replyTo").value, true); }, "");

    var inputs = Array.prototype.slice.call($("form").querySelectorAll("input,textarea"));

    /* ----- local draft: raw text of every box, so nothing typed is lost */
    function saveDraft() {
      var d = { at: new Date().toISOString(), v: {} };
      inputs.forEach(function (i) { d.v[i.id] = i.value; });
      store.set(draftKey, JSON.stringify(d));
    }
    function restoreDraft() {
      var raw = store.get(draftKey), d = null;
      if (!raw) return;
      try { d = JSON.parse(raw); } catch (e) { d = null; }
      if (!isPlainObject(d) || !isPlainObject(d.v)) { store.del(draftKey); return; }
      var any = false;
      inputs.forEach(function (i) {
        var v = d.v[i.id];
        if (typeof v === "string" && v.length <= 2000 && v !== i.value) { i.value = v; any = true; }
      });
      if (any) { setText($("draftWhen"), niceDate(d.at) ? " on " + niceDate(d.at) : ""); show($("draftNote"), true); }
    }

    /* ----- read every box; show what is wrong beside it */
    function readAll(loud) {
      var now = { items: base.items.map(function () { return {}; }) }, firstBad = null, replyTo = "";
      fields.forEach(function (f) {
        var r = f.read();
        var bad = !r.ok;
        f.input.setAttribute("aria-invalid", bad ? "true" : "false");
        if (f.key === "headline") headInputs.forEach(function (h) { h.setAttribute("aria-invalid", bad ? "true" : "false"); });
        f.err.hidden = !bad;
        if (bad) { f.err.textContent = sayWhy(r, f.max); firstBad = firstBad || f; return; }
        if (f.index !== undefined) now.items[f.index][f.key] = r.value;
        else if (f.key === "reply_to") replyTo = r.value;
        else now[f.key] = r.value;
      });
      if (firstBad) { if (loud) firstBad.input.focus(); return { ok: false }; }
      var o = validateOverrides(diffOverrides(base, now), base.items.length);
      return o.ok ? { ok: true, overrides: o.value, replyTo: replyTo } : { ok: false };
    }

    function countChanges(o) {
      var n = 0;
      (o.items || []).forEach(function (r) { n += Object.keys(r).length; });
      KEYS.forEach(function (k) { if (k !== "items" && k in o) n++; });
      return n;
    }

    function refresh() {
      current = readAll(false);
      var status = $("status"), save = $("save");
      if (!current.ok) { setText(status, "Check the boxes marked in red."); save.disabled = true; return; }
      var n = countChanges(current.overrides), same = JSON.stringify(current.overrides) === JSON.stringify(live);
      setText(status, same ? (n ? "These are the prices on your page now." : "No changes yet. These are our example prices.")
        : (n === 1 ? "1 change" : n + " changes") + ", kept on this device until you save.");
      save.disabled = same;
      var hash = previewHash(forPreview(base, live, current.overrides));
      each("a[data-link='mypage']", function (a) { a.href = site.url + hash; });
      var frame = $("frame");
      if (frame && frame.offsetParent !== null) {
        /* Reload the preview with the new hash, and put it back where the owner was looking (the first time:
           at the price calculator). Same-site frame, so this is allowed; if it ever is not, nothing breaks. */
        var y = -1;
        try { if (frameCount) y = frame.contentWindow.scrollY; } catch (e) { y = -1; }
        frame.onload = function () {
          try {
            var w = frame.contentWindow, calc = w.document.getElementById("quote");
            if (y >= 0) w.scrollTo(0, y); else if (calc) w.scrollTo(0, calc.offsetTop);
          } catch (e) { /* leave the preview at the top */ }
        };
        frame.src = site.url + "?pv=" + (++frameCount) + hash;
      }
    }
    function changed() {
      show($("sendPanel"), false);
      clearTimeout(timer);
      timer = setTimeout(function () { saveDraft(); refresh(); }, 350);
    }
    $("form").addEventListener("input", changed);
    $("form").addEventListener("submit", function (e) { e.preventDefault(); });

    /* ----- undo: two taps, no pop-up */
    var undo = $("undo"), undoArmed = 0;
    undo.addEventListener("click", function () {
      if (!undoArmed) {
        setText(undo, "Tap again to undo every change");
        undoArmed = setTimeout(function () { undoArmed = 0; setText(undo, "Undo all my changes"); }, 5000);
        return;
      }
      clearTimeout(undoArmed); undoArmed = 0; setText(undo, "Undo all my changes");
      store.del(draftKey);
      var s = applyOverrides(base, live);
      s.items.forEach(function (it, i) { $("label" + i).value = it.label; $("price" + i).value = priceText(it.price); });
      minInput.value = priceText(s.minimumCharge); areasInput.value = s.areas.join("\n");
      headInputs.forEach(function (h, i) { h.value = s.headline[i] || ""; });
      $("lede").value = s.lede; $("hours").value = s.hours; $("email").value = s.email;
      show($("draftNote"), false); show($("sendPanel"), false);
      refresh();
    });

    /* ----- save: make the code, then send it by whichever route exists */
    function message(code) {
      return "Here are my changes for " + nameAndTown(site) + ".\n\nChange code (please leave this line in):\n" + code + "\n";
    }
    $("save").addEventListener("click", function () {
      clearTimeout(timer);
      var r = readAll(true);
      if (!r.ok) { refresh(); return; }
      saveDraft();
      var p = { type: "edit", id: site.id, at: new Date().toISOString(), overrides: r.overrides };
      if (r.replyTo) p.reply_to = r.replyTo;
      lastCode = makeCode(p);
      $("code").value = lastCode;
      setText($("copyNote"), "");
      var routes = !!cfg.email || !!cfg.whatsapp;
      show($("sendPanel"), true);
      show($("sending"), !!cfg.endpoint); show($("sentOk"), false); show($("sendFailed"), false);
      show($("byLink"), !cfg.endpoint && routes); show($("byCode"), !cfg.endpoint && !routes);
      show($("codeWrap"), !cfg.endpoint);
      show($("sendEmail"), !!cfg.email); show($("sendWhatsapp"), !!cfg.whatsapp);
      if (cfg.email) $("sendEmail").href = mailtoHref(cfg.email, "My prices: " + site.name, message(lastCode));
      if (cfg.whatsapp) $("sendWhatsapp").href = whatsappHref(cfg.whatsapp, message(lastCode));
      $("sendTitle").focus();
      if (cfg.endpoint) {
        var code = lastCode;
        postRequest(cfg.endpoint, { type: "edit", id: site.id, at: p.at, overrides: r.overrides, reply_to: r.replyTo, name: site.name, code: code, subject: "My prices: " + site.name })
          .then(function (ok) {
            if (code !== lastCode) return;
            show($("sending"), false);
            if (ok) { show($("sentOk"), true); store.set(sentKey, p.at); return; }
            show($("sendFailed"), true); show($("codeWrap"), true);
            show($("byLink"), routes); show($("byCode"), !routes);
          });
      }
    });
    $("copy").addEventListener("click", function () { copyFrom($("code"), $("copyNote")); });

    restoreDraft();
    var sent = store.get(sentKey);
    if (sent && niceDate(sent)) { setText($("sentWhen"), niceDate(sent)); show($("sentNote"), true); }
    refresh();
  }

  /* ------------------------------------------------------------------ start */

  function boot() {
    var page = document.body.getAttribute("data-page"), id = "";
    try { id = new URLSearchParams(root.location.search).get("id") || ""; } catch (e) { id = ""; }
    var retry = $("retry");
    if (retry) retry.addEventListener("click", function () { root.location.reload(); });
    Promise.all([loadConfig(), lookup(id)]).then(function (got) {
      var cfg = got[0], found = got[1];
      if (found.status !== "ok") { fillCommon(cfg, null); notFound(found.status, cfg); return null; }
      var site = found.site;
      fillCommon(cfg, site);
      if (page === "edit") {
        return loadBiz(site).then(function (biz) {
          show($("loading"), false); show($("found"), true);
          editPage(cfg, site, biz);
        });
      }
      show($("loading"), false); show($("found"), true);
      if (page === "claim") claimPage(cfg, site);
      if (page === "remove") removePage(cfg, site);
      return null;
    }).catch(function () {
      show($("loading"), false); show($("found"), false); show($("missing"), true);
      setText($("missingWhy"), "Something went wrong loading this page. Please try again.");
      show($("retry"), true);
    });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot); else boot();
})(typeof window !== "undefined" ? window : globalThis);
