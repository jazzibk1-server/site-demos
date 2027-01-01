(() => {
  const B = window.BIZ;
  const $ = (s, r = document) => r.querySelector(s);
  const esc = s => String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const loc = B.country === "US" ? "en-US" : "en-GB";
  const money = n => B.currency + Math.round(n).toLocaleString(loc);
  /* Whole prices print as before; a price with pence or cents (an owner can set one) prints both decimals. */
  const exact = n => Number.isInteger(n) ? money(n) : B.currency + n.toLocaleString(loc, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const cents = n => Math.round(n * 100) / 100;

  /* ---------- owner overrides ----------
     B.overrides is written by the builder for a claimed site. #o=<base64url JSON> is the edit page's live preview.
     The hash can be typed by anyone, so every value is checked here and only these keys are read:
     items[i].price, items[i].label, minimumCharge, areas, headline, lede, hours, email. */
  const CTRL = /[\u0000-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/g;
  const EMAIL = /^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63})+$/;
  const text = (v, max) => {
    if (typeof v !== "string") return null;
    const s = v.replace(CTRL, " ").replace(/\s+/g, " ").trim();
    if (/[<>]|:\/\/|www\./i.test(s)) return null;               // no markup, no links
    return Array.from(s).slice(0, max).join("");
  };
  const price = v => typeof v === "number" && isFinite(v) && v >= 0 && v <= 100000 ? cents(v) : null;
  const plain = o => !!o && typeof o === "object" && !Array.isArray(o);
  const list = (v, most, max) => {
    if (!Array.isArray(v)) return null;
    const out = v.slice(0, most).map(x => text(x, max)).filter(Boolean);
    return out.length ? out : null;
  };
  function applyOverrides(o) {
    if (!plain(o)) return false;
    const own = k => Object.prototype.hasOwnProperty.call(o, k);
    if (own("items") && Array.isArray(o.items)) o.items.slice(0, B.items.length).forEach((x, i) => {
      if (!plain(x)) return;
      const p = price(x.price), l = text(x.label, 60);
      if (p !== null) B.items[i].price = p;
      if (l) B.items[i].label = l;
    });
    if (own("minimumCharge")) { const m = price(o.minimumCharge); if (m !== null) B.minimumCharge = m; }
    if (own("areas")) { const a = list(o.areas, 10, 40); if (a) B.areas = a; }
    if (own("headline")) { const h = list(o.headline, 3, 60); if (h) B.headline = h; }
    if (own("lede")) { const l = text(o.lede, 300); if (l) B.lede = l; }
    if (own("hours")) { const h = text(o.hours, 80); if (h !== null) B.hours = h; }
    if (own("email")) { const e = text(o.email, 120); if (e === "") B.email = ""; else if (e && EMAIL.test(e)) B.email = e; }
    return true;
  }
  applyOverrides(B.overrides);
  let editPreview = false;
  const hm = /^#o=([A-Za-z0-9_-]{2,8000})$/.exec(location.hash);
  if (hm) {
    try {
      let s = hm[1].replace(/-/g, "+").replace(/_/g, "/");
      while (s.length % 4) s += "=";
      editPreview = applyOverrides(JSON.parse(atob(s)));
    } catch (e) { /* not ours: show the page as it is */ }
  }

  /* ---------- what kind of page this is ---------- */
  const qty = B.items.map(() => 0);
  const isWash = B.trade === "wash";
  const KNOWN = ["van", "patio", "lawn", "home", "vehicle", "pets", "pool", "tree", "snow", "ticket"];
  const G = KNOWN.includes(B.graphic) ? B.graphic : ({ wash: "patio", clear: "van", move: "van" }[B.trade] || "ticket");
  const claimed = B.claimed === true;
  const preview = !claimed && typeof B.claimUrl === "string" && !!B.claimUrl;   // built by the factory, nobody has claimed it
  const example = preview && B.examplePrices === true;

  /* How a customer can send the quote. A UK landline cannot take WhatsApp or a text, so it gets Call and Copy. */
  const landline = B.phoneKind === "landline";
  const usesWhatsApp = !!B.whatsapp && !landline;
  const canText = !usesWhatsApp && !landline && (B.country === "US" || !B.phoneKind);
  const way = usesWhatsApp ? "wa" : canText ? "sms" : "copy";
  const mail = claimed && typeof B.email === "string" && EMAIL.test(B.email) ? B.email : "";
  const sendLabel = usesWhatsApp ? "Send this quote on WhatsApp" : "Text us this quote";
  const sendShort = usesWhatsApp ? "WhatsApp quote" : "Text quote";

  /* Links to the claim and remove pages are kept relative to the site root, which is wherever assets/ lives.
     That works from a domain root, a sub-folder and file:// alike. */
  const src = (document.currentScript && document.currentScript.src) || "";
  const ROOT = /assets\/site\.js(\?.*)?$/.test(src) ? src.replace(/assets\/site\.js(\?.*)?$/, "")
    : String(B.path || "").split("/").filter(Boolean).map(() => "../").join("");
  const siteUrl = u => {
    u = String(u || "").replace(/^\/+/, "");
    if (!/^[a-z0-9][a-z0-9/_-]*\/?(\?[A-Za-z0-9=&_.%-]*)?$/i.test(u)) return "";
    if (location.protocol === "file:") u = u.replace(/\/(\?|$)/, "/index.html$1");
    return ROOT + u;
  };

  document.documentElement.dataset.theme = B.theme || "";
  document.title = `${B.name} | ${B.town} | instant prices`;
  if (B.id) document.body.classList.add("fq");

  /* ---------- pictures drawn in code ---------- */
  function vanSvg() {
    /* A very long name is cut at a word so it can still be read on the side of the van. */
    const fit = s => { if (s.length <= 32) return s; const i = s.slice(0, 33).lastIndexOf(" "); return s.slice(0, i > 12 ? i : 32).replace(/[\s,&-]+$/, ""); };
    const name = B.vanName || fit(B.name);
    const fs = Math.max(11, Math.min(24, 300 / (name.length * 0.58)));
    const squeeze = name.length * 0.58 * fs > 310 ? ` textLength="300" lengthAdjust="spacingAndGlyphs"` : "";
    return `
    <svg class="van drive" viewBox="0 0 560 250" role="img" aria-label="A van that fills up as you add items">
      <defs><clipPath id="bay"><rect x="34" y="84" width="302" height="96" rx="4"/></clipPath></defs>
      <rect x="20" y="36" width="330" height="160" rx="12" fill="#fff"/>
      <path d="M350 76h78c12 0 22 5 30 15l42 52c8 4 14 12 14 22v19c0 7-5 12-12 12H350z" fill="#fff"/>
      <path d="M368 92h56c7 0 13 3 17 9l30 40h-103z" fill="var(--brand-deep)" opacity=".85"/>
      <rect x="20" y="170" width="494" height="26" rx="6" fill="var(--ink)"/>
      <text x="185" y="68" text-anchor="middle" font-family="Bricolage,system-ui,sans-serif" font-weight="800" font-size="${fs}" fill="var(--ink)" letter-spacing="-.5"${squeeze}>${esc(name)}</text>
      <rect x="34" y="84" width="302" height="96" rx="4" fill="var(--paper)" stroke="var(--ink)" stroke-width="2" stroke-dasharray="6 5"/>
      <g clip-path="url(#bay)">
        <g class="load" id="load" style="transform:translateY(96px)">
          <rect x="34" y="84" width="302" height="96" fill="var(--signal)"/>
          <g fill="none" stroke="var(--ink)" stroke-width="2" opacity=".55">
            <rect x="44" y="92" width="62" height="40" rx="3"/><rect x="112" y="100" width="48" height="32" rx="3"/>
            <rect x="166" y="90" width="76" height="42" rx="3"/><rect x="248" y="98" width="78" height="34" rx="3"/>
            <rect x="44" y="138" width="92" height="38" rx="3"/><rect x="142" y="138" width="60" height="38" rx="3"/>
            <rect x="208" y="138" width="118" height="38" rx="3"/>
          </g>
        </g>
      </g>
      <g class="wheel"><circle cx="118" cy="204" r="32" fill="var(--ink)"/><circle cx="118" cy="204" r="13" fill="#fff"/><rect x="116" y="176" width="4" height="56" fill="var(--ink)"/></g>
      <g class="wheel"><circle cx="432" cy="204" r="32" fill="var(--ink)"/><circle cx="432" cy="204" r="13" fill="#fff"/><rect x="430" y="176" width="4" height="56" fill="var(--ink)"/></g>
    </svg>
    <div class="road"></div>
    <div class="load-note" id="loadNote">${esc(B.emptyNote)}</div>`;
  }
  function patioHtml() {
    return `<div class="patio drive" id="patio" role="img" aria-label="Paving that turns clean as you add areas">${"<i></i>".repeat(40)}</div>
    <div class="road"></div><div class="load-note" id="loadNote">${esc(B.emptyNote)}</div>`;
  }

  /* The newer pictures share one frame. Inside it, a group with class "ps" holds parts (class "p") that switch
     on one by one as the quote grows: "show" parts appear, "hide" parts vanish, "lit" parts change colour.
     --f on the svg runs from 0 to 1 for anything that moves smoothly. */
  const n2 = x => Math.round(x * 10) / 10;
  const times = (n, fn) => Array.from({ length: n }, (_, i) => fn(i)).join("");
  const star = (x, y, r = 11) => { const a = n2(r * .28), b = n2(r * .72); return `<path class="spark" d="M${x} ${y - r}l${a} ${b} ${b} ${a}-${b} ${a}-${a} ${b}-${a}-${b}-${b}-${a} ${b}-${a}z" fill="var(--signal)"/>`; };
  const PICS = {
    lawn: () => ["A lawn that gets mown in stripes as you add jobs", `
      <defs><clipPath id="turf"><rect x="14" y="106" width="532" height="144" rx="10"/></clipPath></defs>
      <g fill="#fff">${times(14, i => `<path d="M${n2(19 + i * 38.5)} 110V66l11-10 11 10v44z"/>`)}<rect x="14" y="74" width="532" height="7"/><rect x="14" y="93" width="532" height="7"/></g>
      <g clip-path="url(#turf)">
        <rect x="14" y="106" width="532" height="144" fill="#3f6b32"/>
        <g fill="none" stroke="#2c4d24" stroke-width="3" stroke-linecap="round">${times(28, i => { const x = 34 + (i % 7) * 78 + (i % 2) * 22, y = 136 + Math.floor(i / 7) * 32; return `<path d="M${x} ${y}l-5-12M${x} ${y}l1-14M${x} ${y}l6-11"/>`; })}</g>
        <g class="ps show">${times(10, i => `<rect class="p" x="${n2(14 + i * 53.2)}" y="106" width="53.4" height="144" fill="${i % 2 ? "#8fd163" : "#79bd4f"}"/>`)}</g>
      </g>
      <g class="mower">
        <path d="M44 212 12 160" stroke="#fff" stroke-width="6" stroke-linecap="round"/><path d="M4 163l17-9" stroke="var(--ink)" stroke-width="8" stroke-linecap="round"/>
        <rect x="30" y="204" width="70" height="24" rx="9" fill="var(--signal)"/><rect x="50" y="187" width="32" height="19" rx="5" fill="var(--ink)"/>
        <circle cx="44" cy="230" r="12" fill="var(--ink)"/><circle cx="44" cy="230" r="4.5" fill="#fff"/><circle cx="90" cy="232" r="10" fill="var(--ink)"/><circle cx="90" cy="232" r="3.5" fill="#fff"/>
      </g>`],
    home: () => {
      const win = (x, y, w, h) => `<g class="p"><rect x="${x}" y="${y}" width="${w}" height="${h}" rx="3"/><path d="M${x + w / 2} ${y}v${h}M${x} ${y + h / 2}h${w}" stroke="#fff" stroke-width="3"/></g>`;
      const bulbs = B.trade === "lights" ? `<g class="ps lit bulbs">${times(16, i => { const k = i >> 1, t = (k + .5) / 8, left = i % 2 === 0; return `<circle class="p" cx="${n2(left ? 36 + 244 * t : 524 - 244 * t)}" cy="${n2(118 - 92 * t - 3)}" r="6.5"/>`; })}</g>` : "";
      return ["A house whose windows light up as you add jobs", `
      <path d="M356 100V40h40v76z" fill="var(--ink)"/>
      <path d="M36 118 280 26l244 92z" fill="var(--ink)"/>
      <rect x="70" y="116" width="420" height="134" fill="#fff"/>
      <rect x="252" y="176" width="56" height="74" rx="4" fill="var(--brand-deep)"/><circle cx="296" cy="216" r="4.5" fill="var(--signal)"/>
      <g class="ps lit">${win(96, 194, 56, 40)}${win(408, 194, 56, 40)}${win(176, 194, 56, 40)}${win(328, 194, 56, 40)}${win(96, 132, 56, 38)}${win(408, 132, 56, 38)}${win(176, 132, 56, 38)}${win(328, 132, 56, 38)}<g class="p"><circle cx="280" cy="84" r="17"/><path d="M280 67v34M263 84h34" stroke="var(--ink)" stroke-width="3"/></g></g>
      ${bulbs}${star(54, 70)}${star(506, 58, 14)}${star(528, 170, 9)}`];
    },
    vehicle: () => ["A car that comes clean as you add services", `
      <g transform="translate(16 2)">
        <path id="carBody" d="M36 200v-26q0-14 14-18l62-14q44-56 104-56h78q44 0 86 52l84 16q28 6 28 32v14q0 8-8 8H44q-8 0-8-8z" fill="#fff"/>
        <path class="dull" d="M36 200v-26q0-14 14-18l62-14q44-56 104-56h78q44 0 86 52l84 16q28 6 28 32v14q0 8-8 8H44q-8 0-8-8z" fill="#8f8468"/>
        <path d="M150 138q34-40 70-40h70q30 0 62 40z" fill="var(--brand-deep)" opacity=".88"/><rect x="246" y="96" width="9" height="44" fill="#fff"/>
        <path d="M250 142v56" stroke="var(--ink)" stroke-width="2" opacity=".25"/><rect x="266" y="152" width="26" height="6" rx="3" fill="var(--ink)" opacity=".35"/>
        <rect x="470" y="160" width="20" height="12" rx="5" fill="var(--signal)"/><rect x="36" y="164" width="12" height="16" rx="4" fill="#e4572e"/>
        <rect x="36" y="192" width="456" height="16" rx="6" fill="var(--ink)"/>
        <g class="ps hide" fill="#6b5536">${[[92, 176, 17, 9], [206, 168, 15, 10], [318, 180, 21, 9], [398, 166, 14, 8], [452, 178, 12, 7], [236, 120, 12, 7], [132, 156, 10, 6], [352, 152, 9, 6]].map(([x, y, a, b]) => `<ellipse class="p" cx="${x}" cy="${y}" rx="${a}" ry="${b}"/>`).join("")}</g>
        <g><circle cx="150" cy="206" r="31" fill="var(--ink)"/><circle cx="150" cy="206" r="12" fill="#fff"/></g>
        <g><circle cx="412" cy="206" r="31" fill="var(--ink)"/><circle cx="412" cy="206" r="12" fill="#fff"/></g>
      </g>
      ${star(70, 96, 13)}${star(456, 84, 15)}${star(520, 128, 9)}${star(316, 56, 9)}`],
    pets: () => ["A dog whose paw prints appear as you add walks", `
      <g class="ps show paws">${times(6, i => { const x = 34 + i * 50, y = i % 2 ? 228 : 204; return `<g class="p"><ellipse cx="${x}" cy="${y}" rx="11" ry="9.5"/><circle cx="${x + 15}" cy="${y - 10}" r="4.6"/><circle cx="${x + 19}" cy="${y}" r="4.6"/><circle cx="${x + 15}" cy="${y + 10}" r="4.6"/></g>`; })}</g>
      <path class="wag" d="M342 152q-30-6-34-44" stroke="#fff" stroke-width="14" stroke-linecap="round" fill="none"/>
      <g fill="#fff"><rect x="344" y="176" width="19" height="64" rx="9.5"/><rect x="372" y="176" width="19" height="64" rx="9.5"/><rect x="436" y="176" width="19" height="64" rx="9.5"/><rect x="462" y="176" width="19" height="64" rx="9.5"/>
        <rect x="330" y="130" width="160" height="72" rx="36"/><circle cx="488" cy="110" r="40"/><rect x="498" y="106" width="56" height="32" rx="16"/></g>
      <path d="M466 76q-26 8-20 50q24 2 32-26z" fill="var(--brand-deep)"/>
      <circle cx="548" cy="114" r="7.5" fill="var(--ink)"/><circle cx="502" cy="98" r="5" fill="var(--ink)"/>
      <path d="M452 140q10 14 30 14" stroke="var(--signal)" stroke-width="11" stroke-linecap="round" fill="none"/>`],
    pool: () => ["A pool whose water clears as you add jobs", `
      <rect x="24" y="66" width="512" height="180" rx="48" fill="#fff"/>
      <rect x="46" y="88" width="468" height="136" rx="30" fill="#6f8a52"/>
      <g class="clear"><rect x="46" y="88" width="468" height="136" rx="30" fill="#38bdf0"/>
        <path d="M96 128q14-12 28 0t28 0 28 0M300 150q14-12 28 0t28 0 28 0 28 0M150 192q14-12 28 0t28 0 28 0M380 198q14-12 28 0t28 0" stroke="#fff" stroke-width="4" stroke-linecap="round" fill="none" opacity=".75"/></g>
      <g class="ps hide" fill="#b4792a">${[[120, 120, 20], [236, 172, -30], [330, 116, 50], [420, 176, 10], [186, 204, 70], [300, 196, -15], [452, 124, -50], [84, 178, 35]].map(([x, y, a]) => `<path class="p" d="M${x - 13} ${y}q13-11 26 0q-13 11-26 0z" transform="rotate(${a} ${x} ${y})"/>`).join("")}</g>
      <circle cx="398" cy="150" r="19" fill="none" stroke="var(--signal)" stroke-width="11"/>
      <path d="M150 100V60a9 9 0 0 1 18 0M186 100V60a9 9 0 0 1 18 0" stroke="var(--ink)" stroke-width="6" stroke-linecap="round" fill="none"/>
      ${star(60, 44, 10)}${star(500, 40, 13)}${star(282, 34, 9)}`],
    tree: () => ["A shaggy tree that gets tidy as you add jobs", `
      <path d="M258 250q8-40 6-92h32q-2 52 6 92z" fill="#8a5a33"/>
      <g class="ps hide" fill="#2f6b35">${[[180, 33], [222, 30], [262, 33], [300, 31], [338, 32], [5, 30], [150, 28], [34, 26]].map(([a, r]) => `<circle class="p" cx="${n2(280 + 66 * Math.cos(a * Math.PI / 180))}" cy="${n2(104 + 62 * Math.sin(a * Math.PI / 180))}" r="${r}"/>`).join("")}</g>
      <circle cx="280" cy="104" r="70" fill="#58b368"/>
      <path d="M238 80q14-22 40-24M230 112q2 26 24 38" stroke="#8fd89a" stroke-width="6" stroke-linecap="round" fill="none"/>
      <g class="ps show" fill="#d9a465" stroke="var(--ink)" stroke-width="3">${[[424, 228], [458, 228], [492, 228], [441, 200], [475, 200], [458, 172]].map(([x, y]) => `<g class="p"><circle cx="${x}" cy="${y}" r="15"/><circle cx="${x}" cy="${y}" r="6" fill="none" stroke="#8a5a33" stroke-width="2.5"/></g>`).join("")}</g>
      <path d="M60 250q6-40 44-40t44 40z" fill="#58b368"/>
      ${star(176, 40, 10)}${star(396, 64, 13)}`],
    snow: () => {
      const L = y => n2(196 - (y - 92) * .92), R = y => n2(364 + (y - 92) * .92);
      return ["A snowy driveway that clears as you add visits", `
      <g fill="#fff" opacity=".85">${[[40, 30, 4], [92, 66, 3], [128, 22, 3], [58, 96, 3], [470, 44, 4], [516, 84, 3], [436, 18, 3], [536, 26, 3], [12, 62, 3], [500, 118, 3]].map(([x, y, r]) => `<circle cx="${x}" cy="${y}" r="${r}"/>`).join("")}</g>
      <rect x="150" y="14" width="260" height="80" fill="#fff"/><rect x="136" y="4" width="288" height="16" rx="4" fill="var(--ink)"/>
      <rect x="188" y="34" width="184" height="60" fill="var(--paper)" stroke="var(--ink)" stroke-width="3"/><path d="M188 54h184M188 74h184" stroke="var(--ink)" stroke-width="2" opacity=".5"/>
      <path d="M0 250v-118q70-26 150-36h260q80 10 150 36v118z" fill="#fff"/>
      <path d="M0 250v-90q60-22 110-10t70 100zM560 250v-90q-60-22-110-10t-70 100z" fill="#dfe9f5"/>
      <g class="ps lit drive-way">${times(8, i => { const y1 = 250 - i * 19.75, y0 = y1 - 19.75; return `<path class="p" d="M${L(y0)} ${n2(y0)}H${R(y0)}L${R(y1)} ${n2(y1)}H${L(y1)}z"/>`; })}</g>`];
    },
    ticket: () => ["A job ticket that gets ticked off as you add items", `
      <rect x="140" y="26" width="280" height="224" rx="12" fill="#fff"/><rect x="226" y="10" width="108" height="34" rx="9" fill="var(--ink)"/><circle cx="280" cy="27" r="6" fill="var(--signal)"/>
      <rect x="166" y="62" width="120" height="12" rx="6" fill="var(--ink)"/>
      <g class="ps show">${times(5, i => { const y = 92 + i * 30; return `<g class="p"><rect x="158" y="${y - 4}" width="244" height="28" rx="6" fill="var(--signal)" opacity=".55"/><path d="M170 ${y + 10}l6 6 10-13" stroke="var(--ink)" stroke-width="4" stroke-linecap="round" stroke-linejoin="round" fill="none"/></g>`; })}</g>
      ${times(5, i => { const y = 92 + i * 30; return `<rect x="166" y="${y}" width="20" height="20" rx="4" fill="none" stroke="var(--ink)" stroke-width="3"/><rect x="200" y="${y + 6}" width="${[176, 140, 164, 120, 150][i]}" height="8" rx="4" fill="var(--ink)" opacity=".22"/>`; })}`]
  };
  function picHtml() {
    const [label, inner] = PICS[G]();
    return `<svg class="pic g-${G} drive" id="pic" viewBox="0 0 560 250" role="img" aria-label="${label}" style="--f:0">${inner}</svg>
    <div class="road"></div><div class="load-note" id="loadNote">${esc(B.emptyNote)}</div>`;
  }

  /* ---------- page ---------- */
  /* The rating line shows only for a rating that is in the data. Nothing here ever makes one up. */
  const mapsUrl = /^https?:\/\//.test(B.mapsUrl || "") ? B.mapsUrl : "";
  const proof = typeof B.rating === "number" && B.rating >= 4.5 && mapsUrl
    ? `<a class="proof rise" style="--i:5" href="${esc(mapsUrl)}" target="_blank" rel="noopener"><span class="stars" aria-hidden="true">★★★★★</span> ${B.rating.toFixed(1)} on Google${B.reviews >= 5 ? ` from ${B.reviews} reviews` : ""}</a>`
    : "";
  const shots = (B.photos || []).length
    ? `<section class="wrap shots">${B.photos.map(p => `<figure><img src="${esc(p.src)}" alt="${esc(p.alt)}" loading="lazy"></figure>`).join("")}</section><p class="wrap shots-note">Example photos. Photos of your own jobs go here.</p>` : "";

  let removalAsked = false;
  if (preview) { try { removalAsked = !!localStorage.getItem("fq:removed:" + B.id); } catch (e) { /* storage is off: carry on */ } }
  const claimHref = preview ? siteUrl(B.claimUrl) : "", removeHref = preview ? siteUrl(B.removeUrl) : "";
  const claimLink = label => claimHref ? `<a class="claim" href="${esc(claimHref)}">${label}</a>` : "";
  const removeLink = removeHref ? `<a class="remove" href="${esc(removeHref)}">Remove this page</a>` : "";
  const strip = claimed ? ""
    : !preview ? `<div class="demo-strip">Demo preview made for ${esc(B.name)}. Not live. Prices shown are examples.</div>`
    : removalAsked ? `<div class="demo-strip preview" id="strip"><span>Removal requested. This page will be taken down at the next update.</span></div>`
    : `<div class="demo-strip preview" id="strip"><span>Preview made for ${esc(B.name)}${/\.$/.test(B.name) ? "" : "."} Not live yet. Prices are examples.</span> ${claimLink("Is this your business? Claim it")} ${removeLink}</div>`;
  const editStrip = editPreview ? `<div class="demo-strip edits" id="editStrip">Preview of unsaved changes. This is not the live page.</div>` : "";

  const call = `Call ${esc(B.phoneDisplay)}`, tel = `tel:${esc(B.phoneDial)}`;
  const actions = way !== "copy"
    ? `<a class="btn" id="send">${sendLabel}</a>
          <a class="btn line" href="${tel}">${call}</a>${mail ? `
          <a class="btn line" id="mail">Email this quote</a>` : ""}`
    : `${mail ? `<a class="btn" id="mail">Email this quote</a>
          ` : ""}<a class="btn${mail ? " line" : ""}" id="callBtn" href="${tel}">${call}</a>
          <button type="button" class="btn line" id="copy">Copy my quote</button>
          <p class="fine copied" id="copied" role="status"></p>`;
  const sendStep = way === "wa" ? ["Send it to us", "One tap sends your quote on WhatsApp. Add a photo if you can."]
    : way === "sms" ? ["Send it to us", "One tap texts your quote to us. Add a photo if you can."]
    : mail ? ["Send it to us", "One tap puts your quote in an email to us. Add a photo if you can."]
    : ["Call us with it", "Tell us your estimate when you call. You can also copy your quote and send it any way you like."];
  const closeAlt = way !== "copy" ? `<a class="alt" id="sendAlt">${usesWhatsApp ? "Or message us on WhatsApp" : "Or send us a text"}</a>`
    : mail ? `<a class="alt" id="sendAlt">Or email us your quote</a>` : "";
  const dockBtn = way !== "copy" ? `<a id="dockSend">${sendShort}</a>` : mail ? `<a id="dockSend">Email quote</a>` : `<a id="dockCall" href="${tel}">Call to book</a>`;
  const hours = B.hours ? `<p class="hours">Hours: ${esc(B.hours)}</p>` : "";
  const foot = preview
    ? `Preview page made for ${esc(B.name)}, ${esc(B.town)}${B.brand ? ` by ${esc(B.brand)}` : ""}. The prices are examples to show how the calculator works. They are not ${esc(B.name)}'s prices. ${removalAsked ? "Removal requested." : claimLink("Claim this page") + " " + removeLink}`
    : `${esc(B.name)}, ${esc(B.town)}. Online prices are estimates and are confirmed before work starts.`;
  const longHead = B.headline.some(l => l.length > 17);

  document.body.innerHTML = `
  ${editStrip}${strip}
  <header class="hero">
    <div class="wrap">
      <div class="top">
        <div class="brand">${esc(B.name)}</div>
        <a class="top-call" href="${tel}"><span>Call</span> ${esc(B.phoneDisplay)}</a>
      </div>
      <div class="hero-grid">
        <div>
          <h1${longHead ? ` class="long"` : ""}>${B.headline.map((l, i) => `<span class="rise" style="--i:${i};display:block">${esc(l)}</span>`).join("")}</h1>
          <p class="lede rise" style="--i:3">${esc(B.lede)}</p>
          ${proof}
        </div>
        <div class="stage">
          <div class="price-tag" id="tag"><small>${example ? "Example price so far" : "Your price so far"}</small><output id="tagPrice">${B.currency}0</output></div>
          ${G === "patio" ? patioHtml() : G === "van" ? vanSvg() : picHtml()}
        </div>
      </div>
    </div>
  </header>

  <main>
  <section class="calc" id="quote">
    <div class="wrap calc-grid">
      <div>
        <h2>${esc(B.calcTitle)}</h2>
        <p class="hint">${esc(B.calcHint)}</p>
        <div id="items">${B.items.map((it, i) => `
          <div class="item" id="row${i}">
            <div><b>${esc(it.label)}</b><span>${esc(it.hint)}, <span class="each">${exact(it.price)} ${esc(it.per || "each")}</span></span></div>
            <div class="step">
              <button type="button" data-i="${i}" data-d="-1" aria-label="Remove one ${esc(it.label)}">−</button>
              <output id="q${i}">0</output>
              <button type="button" data-i="${i}" data-d="1" aria-label="Add one ${esc(it.label)}">+</button>
            </div>
          </div>`).join("")}</div>
      </div>
      <aside>
        <div class="ticket">
          <h3>${example ? "Example estimate" : "Your estimate"}</h3>
          <div class="big" id="price" aria-live="polite">${B.currency}0</div>
          <p class="fine" id="note"></p>
          <ul class="lines" id="lines"></ul>
          ${actions}
        </div>
        <div class="owner" id="owner" hidden>
          <h3>Owner view (customers never see this)</h3>
          <label>Round-trip miles <input type="number" data-k="miles" min="0" step="1"></label>
          <label>Crew size <input type="number" data-k="crew" min="1" step="1"></label>
          <label>Labour per person-hour <input type="number" data-k="wage" min="0" step="0.5"></label>
          <label>Vehicle cost per mile <input type="number" data-k="perMile" min="0" step="0.05"></label>
          <label>Average speed (mph) <input type="number" data-k="speed" min="1" step="1"></label>
          <label>Overhead % of price <input type="number" data-k="overheadPct" min="0" step="1"></label>
          <label>Target margin % <input type="number" data-k="targetPct" min="0" step="1"></label>
          <table id="oTable"></table>
        </div>
      </aside>
    </div>
  </section>
  ${shots}
  <section class="services">
    <div class="wrap">
      <h2>${esc(B.servicesTitle)}</h2>
      ${B.services.map(([h, p]) => `<div class="svc"><h3>${esc(h)}</h3><p>${esc(p)}</p></div>`).join("")}
    </div>
  </section>
  <section class="how">
    <div class="wrap">
      <h2>How booking works</h2>
      <ol class="steps">
        <li><b>Get your price</b><span>Add what you need above. It takes under a minute.</span></li>
        <li><b>${sendStep[0]}</b><span>${sendStep[1]}</span></li>
        <li><b>We confirm and turn up</b><span>We agree the final price and a time before any work starts.</span></li>
      </ol>
    </div>
  </section>
  <section class="areas">
    <div class="wrap">
      <h2>Where we work</h2>
      <p>Based in ${esc(B.town)}. Not on the list? Ask us, we may still cover you.</p>
      <ul class="chips">${B.areas.map(a => `<li>${esc(a)}</li>`).join("")}</ul>
    </div>
  </section>
  </main>
  <div class="tape"></div>
  <section class="close">
    <div class="wrap">
      <p>Rather talk it through?</p>
      <a class="num" href="${tel}">${esc(B.phoneDisplay)}</a><br>
      ${closeAlt}${hours}
    </div>
  </section>
  <footer><div class="wrap">${foot}</div></footer>
  <div class="dock" id="dock"><div><small>${example ? "Example estimate" : "Your estimate"}</small><b id="dockPrice">${B.currency}0</b></div>${dockBtn}</div>`;

  /* ---------- sums ---------- */
  function calc() {
    const c = B.costs;
    let sum = 0, mins = 0, materials = 0, load = 0, count = 0;
    B.items.forEach((it, i) => { sum += qty[i] * it.price; mins += qty[i] * it.mins; materials += qty[i] * it.material; load += qty[i] * (it.load || 0); count += qty[i]; });
    sum = cents(sum);
    const any = qty.some(q => q > 0);
    const price = any ? Math.max(sum, B.minimumCharge) : 0;
    const hours = mins / 60 + (any ? c.miles / c.speed : 0);
    const labour = hours * c.crew * c.wage;
    const vehicle = any ? c.miles * c.perMile : 0;
    const overhead = price * c.overheadPct / 100;
    const cost = labour + materials + vehicle + overhead;
    const profit = price - cost;
    return { any, sum, price, hours, labour, materials, vehicle, overhead, cost, profit, margin: price > 0 ? profit / price : 0, load, count };
  }
  function quoteText(r) {
    const lines = B.items.map((it, i) => qty[i] ? `${qty[i]} x ${it.label}` : null).filter(Boolean);
    /* On an unclaimed preview the message must not pass an example off as the business's own price. */
    if (example) return r.any
      ? `Hi ${B.name}, I tried the preview website made for your business. With its example prices it came to ${exact(r.price)} for:\n- ${lines.join("\n- ")}\nCan you give me your real price?`
      : `Hi ${B.name}, I saw the preview website made for your business. Can you give me a price please?`;
    if (!r.any) return `Hi ${B.name}, I'd like a price please.`;
    return `Hi ${B.name}, I got an online estimate of ${exact(r.price)} for:\n- ${lines.join("\n- ")}\nCan you confirm and book me in?`;
  }
  function sendHref(r) {
    const t = encodeURIComponent(quoteText(r));
    return usesWhatsApp ? `https://wa.me/${B.whatsapp}?text=${t}` : `sms:${B.phoneDial}?&body=${t}`;
  }
  const mailHref = r => `mailto:${mail.replace(/%/g, "%25")}?subject=${encodeURIComponent("Quote request")}&body=${encodeURIComponent(quoteText(r))}`;

  function loadNote(r) {
    const l = r.load;
    if (G === "patio") return B.country === "US" ? `About ${Math.round(l * 100).toLocaleString("en-US")} sq ft to clean` : `About ${Math.round(l * 10)} m² to clean`;
    if (G === "van") {
      const v = B.country === "US" ? "truck" : "van";
      return l > 1.05 ? `About ${Math.ceil(l)} ${v} loads` : `About ${Math.round(l * 100)}% of a ${v}`;
    }
    const t = Array.isArray(B.tally) && B.tally.length === 2 ? B.tally : ["job", "jobs"];
    return `${r.count} ${r.count === 1 ? t[0] : t[1]} on your quote`;
  }

  let shown = 0, raf;
  function tween(to) {
    cancelAnimationFrame(raf);
    const from = shown, t0 = performance.now(), still = matchMedia("(prefers-reduced-motion:reduce)").matches;
    const tick = now => {
      const k = still ? 1 : Math.min(1, (now - t0) / 380), e = 1 - Math.pow(1 - k, 3);
      shown = from + (to - from) * e;
      const s = k < 1 ? money(shown) : exact(to);
      $("#price").textContent = s; $("#tagPrice").textContent = s; $("#dockPrice").textContent = s;
      if (k < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
  }

  function picture(r) {
    const note = $("#loadNote");
    note.textContent = r.any ? loadNote(r) : B.emptyNote;
    if (G === "patio") {
      const tiles = [...document.querySelectorAll("#patio i")];
      const n = Math.min(tiles.length, Math.round(r.load * 4));
      tiles.forEach((t, i) => t.classList.toggle("clean", i < n));
    } else if (G === "van") {
      const f = Math.min(1, r.load);
      $("#load").style.transform = `translateY(${(1 - f) * 96}px)`;
      const st = $(".stage"); st.classList.remove("loaded"); void st.offsetWidth; st.classList.add("loaded");
    } else {
      const pic = $("#pic"), f = !r.any ? 0 : Math.min(1, G !== "ticket" && r.load > 0 ? r.load : r.count / 5);
      pic.style.setProperty("--f", f.toFixed(3));
      pic.classList.toggle("done", f >= 1);
      pic.querySelectorAll(".ps").forEach(g => {
        const ps = g.querySelectorAll(".p"), n = r.any ? Math.max(1, Math.round(f * ps.length)) : 0;
        ps.forEach((p, i) => p.classList.toggle("on", i < n));
      });
    }
  }

  function render(first) {
    const r = calc();
    tween(r.price);
    $("#note").textContent = !r.any ? "Add something to see your price."
      : (r.sum < B.minimumCharge ? `Our minimum job is ${exact(B.minimumCharge)}. ` : "")
        + (example ? `Example prices only. ${B.name.length <= 40 ? B.name : "This business"} has not set these.` : "Estimate only. We confirm the final price before we start.");
    $("#lines").innerHTML = B.items.map((it, i) => qty[i] ? `<li><span>${qty[i]} × ${esc(it.label)}</span><span>${exact(cents(qty[i] * it.price))}</span></li>` : "").join("");
    B.items.forEach((_, i) => { $("#q" + i).textContent = qty[i]; $("#row" + i).classList.toggle("on", qty[i] > 0); });
    if (way !== "copy") { const href = sendHref(r); ["#send", "#dockSend", "#sendAlt"].forEach(s => { $(s).href = href; }); }
    if (mail) { const href = mailHref(r); (way === "copy" ? ["#mail", "#dockSend", "#sendAlt"] : ["#mail"]).forEach(s => { $(s).href = href; }); }
    $("#dock").classList.toggle("show", r.any);
    if (!first) { picture(r); const tag = $("#tag"); tag.classList.remove("bump"); void tag.offsetWidth; tag.classList.add("bump"); }
    if (!$("#owner").hidden) {
      const ok = r.margin * 100 >= B.costs.targetPct;
      $("#oTable").innerHTML = [
        ["Price charged", money(r.price)],
        [`Labour (${r.hours.toFixed(1)} h incl. driving)`, money(r.labour)],
        ["Materials / disposal", money(r.materials)],
        ["Vehicle", money(r.vehicle)],
        ["Overhead", money(r.overhead)],
        ["Total cost", money(r.cost)],
        ["Profit", money(r.profit)],
        ["Margin", r.any ? (r.margin * 100).toFixed(0) + "%" + (ok ? " ✓ on target" : " ✗ below target") : "-"]
      ].map(([a, b]) => `<tr><td>${a}</td><td>${b}</td></tr>`).join("");
    }
  }

  $("#items").addEventListener("click", e => {
    const b = e.target.closest("button"); if (!b) return;
    const i = +b.dataset.i, most = B.items[i].max > 0 && B.items[i].max <= 99 ? B.items[i].max : 20;
    qty[i] = Math.max(0, Math.min(most, qty[i] + +b.dataset.d)); render();
  });

  const copyBtn = $("#copy");
  if (copyBtn) copyBtn.addEventListener("click", () => {
    const t = quoteText(calc()), out = $("#copied");
    const done = ok => { out.textContent = ok ? "Copied. Paste it into a message or an email, or read it out when you call." : "Copy this:\n" + t; };
    const oldWay = () => {
      const ta = document.createElement("textarea");
      ta.value = t; ta.setAttribute("readonly", ""); ta.style.cssText = "position:fixed;left:-99em;top:0";
      document.body.appendChild(ta); ta.select();
      let ok = false; try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
      ta.remove(); done(ok);
    };
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(t).then(() => done(true), oldWay); else oldWay();
  });

  if (new URLSearchParams(location.search).get("owner") === "1") {
    $("#owner").hidden = false;
    document.querySelectorAll("#owner input").forEach(inp => {
      const k = inp.dataset.k; inp.value = B.costs[k];
      inp.addEventListener("input", () => { const v = parseFloat(inp.value); if (!isNaN(v) && v >= 0) { B.costs[k] = (k === "speed" || k === "crew") ? Math.max(1, v) : v; render(); } });
    });
  }
  render(true);
})();
