(() => {
  const B = window.BIZ;
  const $ = (s, r = document) => r.querySelector(s);
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const money = n => B.currency + Math.round(n).toLocaleString(B.country === "US" ? "en-US" : "en-GB");
  const qty = B.items.map(() => 0);
  const isWash = B.trade === "wash";
  const usesWhatsApp = !!B.whatsapp;
  const sendLabel = usesWhatsApp ? "Send this quote on WhatsApp" : "Text us this quote";
  const sendShort = usesWhatsApp ? "WhatsApp quote" : "Text quote";

  document.documentElement.dataset.theme = B.theme || "";
  document.title = `${B.name} | ${B.town} | instant prices`;

  /* ---------- pictures drawn in code ---------- */
  function vanSvg() {
    const name = B.vanName || B.name;
    const fs = Math.max(11, Math.min(24, 300 / (name.length * 0.58)));
    return `
    <svg class="van drive" viewBox="0 0 560 250" role="img" aria-label="A van that fills up as you add items">
      <defs><clipPath id="bay"><rect x="34" y="84" width="302" height="96" rx="4"/></clipPath></defs>
      <rect x="20" y="36" width="330" height="160" rx="12" fill="#fff"/>
      <path d="M350 76h78c12 0 22 5 30 15l42 52c8 4 14 12 14 22v19c0 7-5 12-12 12H350z" fill="#fff"/>
      <path d="M368 92h56c7 0 13 3 17 9l30 40h-103z" fill="var(--brand-deep)" opacity=".85"/>
      <rect x="20" y="170" width="494" height="26" rx="6" fill="var(--ink)"/>
      <text x="185" y="68" text-anchor="middle" font-family="Bricolage,system-ui,sans-serif" font-weight="800" font-size="${fs}" fill="var(--ink)" letter-spacing="-.5">${esc(name)}</text>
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

  /* ---------- page ---------- */
  const proof = B.rating >= 4.5
    ? `<a class="proof rise" style="--i:5" href="${esc(B.mapsUrl)}" target="_blank" rel="noopener"><span class="stars" aria-hidden="true">★★★★★</span> ${B.rating.toFixed(1)} on Google${B.reviews >= 5 ? ` from ${B.reviews} reviews` : ""}</a>`
    : "";
  const shots = (B.photos || []).length
    ? `<section class="wrap shots">${B.photos.map(p => `<figure><img src="${esc(p.src)}" alt="${esc(p.alt)}" loading="lazy"></figure>`).join("")}</section><p class="wrap shots-note">Example photos. Photos of your own jobs go here.</p>` : "";

  document.body.innerHTML = `
  <div class="demo-strip">Demo preview made for ${esc(B.name)}. Not live. Prices shown are examples.</div>
  <header class="hero">
    <div class="wrap">
      <div class="top">
        <div class="brand">${esc(B.name)}</div>
        <a class="top-call" href="tel:${B.phoneDial}"><span>Call</span> ${esc(B.phoneDisplay)}</a>
      </div>
      <div class="hero-grid">
        <div>
          <h1>${B.headline.map((l, i) => `<span class="rise" style="--i:${i};display:block">${esc(l)}</span>`).join("")}</h1>
          <p class="lede rise" style="--i:3">${esc(B.lede)}</p>
          ${proof}
        </div>
        <div class="stage">
          <div class="price-tag" id="tag"><small>Your price so far</small><output id="tagPrice">${B.currency}0</output></div>
          ${isWash ? patioHtml() : vanSvg()}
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
            <div><b>${esc(it.label)}</b><span>${esc(it.hint)}, <span class="each">${money(it.price)} ${esc(it.per || "each")}</span></span></div>
            <div class="step">
              <button type="button" data-i="${i}" data-d="-1" aria-label="Remove one ${esc(it.label)}">−</button>
              <output id="q${i}">0</output>
              <button type="button" data-i="${i}" data-d="1" aria-label="Add one ${esc(it.label)}">+</button>
            </div>
          </div>`).join("")}</div>
      </div>
      <aside>
        <div class="ticket">
          <h3>Your estimate</h3>
          <div class="big" id="price" aria-live="polite">${B.currency}0</div>
          <p class="fine" id="note"></p>
          <ul class="lines" id="lines"></ul>
          <a class="btn" id="send">${sendLabel}</a>
          <a class="btn line" href="tel:${B.phoneDial}">Call ${esc(B.phoneDisplay)}</a>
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
        <li><b>Send it to us</b><span>${usesWhatsApp ? "One tap sends your quote on WhatsApp." : "One tap texts your quote to us."} Add a photo if you can.</span></li>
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
      <a class="num" href="tel:${B.phoneDial}">${esc(B.phoneDisplay)}</a><br>
      <a class="alt" id="sendAlt">${usesWhatsApp ? "Or message us on WhatsApp" : "Or send us a text"}</a>
    </div>
  </section>
  <footer><div class="wrap">${esc(B.name)}, ${esc(B.town)}. Online prices are estimates and are confirmed before work starts.</div></footer>
  <div class="dock" id="dock"><div><small>Your estimate</small><b id="dockPrice">${B.currency}0</b></div><a id="dockSend">${sendShort}</a></div>`;

  /* ---------- sums ---------- */
  function calc() {
    const c = B.costs;
    let sum = 0, mins = 0, materials = 0, load = 0;
    B.items.forEach((it, i) => { sum += qty[i] * it.price; mins += qty[i] * it.mins; materials += qty[i] * it.material; load += qty[i] * (it.load || 0); });
    const any = qty.some(q => q > 0);
    const price = any ? Math.max(sum, B.minimumCharge) : 0;
    const hours = mins / 60 + (any ? c.miles / c.speed : 0);
    const labour = hours * c.crew * c.wage;
    const vehicle = any ? c.miles * c.perMile : 0;
    const overhead = price * c.overheadPct / 100;
    const cost = labour + materials + vehicle + overhead;
    const profit = price - cost;
    return { any, sum, price, hours, labour, materials, vehicle, overhead, cost, profit, margin: price > 0 ? profit / price : 0, load };
  }
  function quoteText(r) {
    if (!r.any) return `Hi ${B.name}, I'd like a price please.`;
    const lines = B.items.map((it, i) => qty[i] ? `${qty[i]} x ${it.label}` : null).filter(Boolean);
    return `Hi ${B.name}, I got an online estimate of ${money(r.price)} for:\n- ${lines.join("\n- ")}\nCan you confirm and book me in?`;
  }
  function sendHref(r) {
    const t = encodeURIComponent(quoteText(r));
    return usesWhatsApp ? `https://wa.me/${B.whatsapp}?text=${t}` : `sms:${B.phoneDial}?&body=${t}`;
  }

  function loadNote(l) {
    if (isWash) return B.country === "US" ? `About ${Math.round(l * 100).toLocaleString("en-US")} sq ft to clean` : `About ${Math.round(l * 10)} m² to clean`;
    const v = B.country === "US" ? "truck" : "van";
    return l > 1.05 ? `About ${Math.ceil(l)} ${v} loads` : `About ${Math.round(l * 100)}% of a ${v}`;
  }

  let shown = 0, raf;
  function tween(to) {
    cancelAnimationFrame(raf);
    const from = shown, t0 = performance.now(), still = matchMedia("(prefers-reduced-motion:reduce)").matches;
    const tick = now => {
      const k = still ? 1 : Math.min(1, (now - t0) / 380), e = 1 - Math.pow(1 - k, 3);
      shown = from + (to - from) * e;
      const s = money(shown);
      $("#price").textContent = s; $("#tagPrice").textContent = s; $("#dockPrice").textContent = s;
      if (k < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
  }

  function picture(r) {
    const note = $("#loadNote");
    if (isWash) {
      const tiles = [...document.querySelectorAll("#patio i")];
      const n = Math.min(tiles.length, Math.round(r.load * 4));
      tiles.forEach((t, i) => t.classList.toggle("clean", i < n));
      note.textContent = r.any ? loadNote(r.load) : B.emptyNote;
    } else {
      const f = Math.min(1, r.load);
      $("#load").style.transform = `translateY(${(1 - f) * 96}px)`;
      note.textContent = r.any ? loadNote(r.load) : B.emptyNote;
      const st = $(".stage"); st.classList.remove("loaded"); void st.offsetWidth; st.classList.add("loaded");
    }
  }

  function render(first) {
    const r = calc();
    tween(r.price);
    $("#note").textContent = !r.any ? "Add something to see your price."
      : (r.sum < B.minimumCharge ? `Our minimum job is ${money(B.minimumCharge)}. ` : "") + "Estimate only. We confirm the final price before we start.";
    $("#lines").innerHTML = B.items.map((it, i) => qty[i] ? `<li><span>${qty[i]} × ${esc(it.label)}</span><span>${money(qty[i] * it.price)}</span></li>` : "").join("");
    B.items.forEach((_, i) => { $("#q" + i).textContent = qty[i]; $("#row" + i).classList.toggle("on", qty[i] > 0); });
    const href = sendHref(r);
    ["#send", "#dockSend", "#sendAlt"].forEach(s => { $(s).href = href; });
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
    const i = +b.dataset.i; qty[i] = Math.max(0, Math.min(20, qty[i] + +b.dataset.d)); render();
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
