#!/usr/bin/env python3
"""Stage 6: the outreach queue. Prepares messages for the owner to send by hand. Sends nothing.

  python3 factory/outreach.py [--date YYYY-MM-DD] [--email-cap 30] [--page-cap 20] [--call-cap 20] [--post-cap 20]
  python3 factory/outreach.py mark <exported marks file>

Writes factory/out/queue/<date>-<country>.csv and .html (gitignored). This file imports no network
module on purpose: the owner sends every message personally, one at a time.
"""
import argparse, csv, datetime, glob, hashlib, html, io, json, os, re, sys
from urllib.parse import quote, urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
CHANNELS = ("email", "page", "call", "post")
LABEL = {"email": "Email", "page": "Page message", "call": "Call by hand", "post": "Post"}
BLOCK_EMAIL = "blocked until address and reply email are set"
BLOCK_BASE = "blocked until base_url is set (there is no preview link to send yet)"
COSTS = "costs money, owner decides"
WARMUP = (10, 15, 20)          # emails a day in weeks 1, 2 and 3 of a new inbox; the cap applies after that
SCREEN_DAYS = 28               # a TPS/CTPS screening is good for 28 days

ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,80}$")
PHONE_RE = re.compile(r"^\+[1-9]\d{6,14}$")
PATH_RE = re.compile(r"^[a-z0-9][a-z0-9/_-]{0,200}$")
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$")
# UK law puts the company designator at the end of the name, so only look there. "Limited Edition
# Cleaning" is a sole trader; a company whose listing drops the "Ltd" is treated as one too (the safe side).
CORP_RE = re.compile(r"(?:^|[\s,])(ltd|limited|llp|plc|cyf|cyfyngedig)$", re.I)
PAGE_HOSTS = {"facebook.com": "Facebook", "fb.com": "Facebook", "instagram.com": "Instagram"}


# ---------- small helpers ----------

def clean(s, limit=120):
    """One line of plain text: no control characters, no runs of spaces."""
    s = re.sub(r"[\x00-\x1f\x7f]+", " ", str(s or ""))
    return re.sub(r"\s+", " ", s).strip()[:limit]


def valid_email(s):
    s = (s or "").strip() if isinstance(s, str) else ""
    return s if len(s) <= 254 and EMAIL_RE.match(s) and ".." not in s else ""


def is_uk_corporate(name):
    """True when the name ends in Ltd, Limited, LLP or PLC (dots and a trailing bracket ignored)."""
    n = clean(name)
    n = re.sub(r"\s*\([^()]*\)\s*$", "", n)           # "Demo Cleaning Ltd (Hull)"
    n = re.sub(r"(?<=\b[A-Za-z])\.(?=[A-Za-z]\b|\s|$)", "", n)  # "L.L.P." -> "LLP"
    n = n.rstrip(" .,;:")
    return bool(CORP_RE.search(n))


def page_url(socials):
    """The business's Facebook page, else its Instagram page, else ''. Groups and odd links are ignored."""
    found = {}
    for u in socials or []:
        if not isinstance(u, str):
            continue
        try:
            p = urlsplit(u.strip() if "://" in u else "https://" + u.strip())
        except ValueError:
            continue
        host = (p.hostname or "").lower()
        for pre in ("www.", "m.", "en-gb.", "web."):
            if host.startswith(pre):
                host = host[len(pre):]
        kind = PAGE_HOSTS.get(host)
        path = p.path.strip("/")
        if p.scheme not in ("http", "https") or not kind or not path or path.lower().startswith(("groups/", "events/", "sharer")):
            continue
        found.setdefault(kind, "https://" + p.netloc.lower() + p.path + ("?" + p.query if p.query else ""))
    return found.get("Facebook") or found.get("Instagram") or ""


def words(text):
    return len(text.split())


def read_lines(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [ln.strip() for ln in f if ln.strip() and not ln.lstrip().startswith("#")]


# ---------- config, state, templates ----------

def load_config(path):
    cfg = {}
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
    base = clean(cfg.get("base_url"), 300).rstrip("/")
    if not re.match(r"^https?://[^\s/]+", base):
        base = ""
    price = cfg.get("price_month_usd", 19)
    return {
        "base_url": base,
        "brand": clean(cfg.get("brand")) or "FairQuote Sites",
        "price": f"{price:g}" if isinstance(price, (int, float)) else clean(price),
        "contact_email": valid_email(cfg.get("contact_email")),
        "postal_address": clean(cfg.get("postal_address"), 200),
        "sender_name": clean(cfg.get("sender_name"), 60),
        "uk_page_messages": cfg.get("uk_page_messages") is True,
    }


def load_suppress(path):
    out = set()
    for ln in read_lines(path):
        out.add(re.sub(r"[\s()-]", "", ln) if ln.startswith("+") else ln.lower())
    return out


def load_claimed(path):
    """claimed.json is a dict keyed by id, or a list of ids, or a list of {"id": ...}."""
    if not os.path.exists(path):
        return set()
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    items = data.keys() if isinstance(data, dict) else data
    return {str(x.get("id") if isinstance(x, dict) else x).lower() for x in items}


def load_contacted(path):
    out = set()
    for ln in read_lines(path):
        try:
            out.add(str(json.loads(ln)["id"]).lower())
        except (ValueError, KeyError, TypeError):
            print(f"warning: unreadable line in {path}: {ln[:60]}", file=sys.stderr)
    return out


def load_screened(path, date):
    """UK numbers the owner has had screened against TPS and CTPS: '<+44...> <YYYY-MM-DD>' per line.
    A line with no date, or a date older than 28 days (or in the future), does not count."""
    out = {}
    for ln in read_lines(path):
        bits = ln.split()
        try:
            day = datetime.date.fromisoformat(bits[1])
        except (IndexError, ValueError):
            continue
        if PHONE_RE.match(bits[0]) and 0 <= (date - day).days <= SCREEN_DAYS:
            out[bits[0]] = day.isoformat()
    return out


def load_leads(path):
    leads = []
    with open(path, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if ln:
                try:
                    rec = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(rec, dict):
                    leads.append(rec)
    return leads


URGENCY = re.compile(r"urgent|last chance|act now|limited time|today only|expire|hurry|final notice|"
                     r"don'?t miss|only \d+ (left|spots)|!!|asap|deadline", re.I)
MUST_SAY = {
    "who is writing": re.compile(r"\{who\}"),
    "the business by name": re.compile(r"\{name\}"),
    "the preview link": re.compile(r"\{preview_url\}"),
    "built without being asked": re.compile(r"did not ask|without being asked|nobody asked|unasked", re.I),
    "free to look at": re.compile(r"\bfree\b", re.I),
    "the price to keep it": re.compile(r"\{price\} a month"),
    "prices are examples": re.compile(r"\bexamples?\b", re.I),
    "one-click removal": re.compile(r"one click", re.I),
    "never contacted again": re.compile(r"never (contact|message|hear)", re.I),
}
LIMITS = {"email": 90, "page": 50}     # words, checked on the rendered message in the tests


def template_problems(channel, subject, body):
    """Every rule a message must keep. An empty list means the template may be used."""
    bad = [f"does not say {what}" for what, rx in MUST_SAY.items() if not rx.search(body)]
    if channel in ("email", "page") and "{remove_url}" not in body:
        bad.append("has no remove link")
    if channel in ("call", "post") and not re.search(r"remove link", body, re.I):
        bad.append("does not point to the remove link")
    if channel == "email":
        if not subject:
            bad.append("has no Subject line")
        if re.match(r"\s*(re|fw|fwd)\s*:", subject, re.I):
            bad.append("subject pretends to be a reply")
        for need in ("{postal_address}", "{contact_email}"):
            if need not in body:
                bad.append(f"is missing {need}")
        if not re.search(r"advertisement", body, re.I):
            bad.append("does not say it is an advertisement")
    if URGENCY.search(subject + " " + body):
        bad.append("uses urgency wording")
    return bad


def load_templates(folder):
    """{channel: [(name, subject, body)]} from <channel>_<n>.txt. Refuses a template that breaks a rule."""
    out = {c: [] for c in CHANNELS}
    for path in sorted(glob.glob(os.path.join(folder, "*.txt"))):
        name = os.path.basename(path)[:-4]
        channel = name.split("_")[0]
        if channel not in out:
            continue
        with open(path, encoding="utf-8") as f:
            text = f.read().strip()
        subject = ""
        if channel == "email" and text.lower().startswith("subject:"):
            first, _, text = text.partition("\n")
            subject, text = first[8:].strip(), text.strip()
        bad = template_problems(channel, subject, text)
        if bad:
            raise ValueError(f"template {name} {'; '.join(bad)}")
        out[channel].append((name, subject, text))
    missing = [c for c in CHANNELS if not out[c]]
    if missing:
        raise ValueError(f"no template for: {', '.join(missing)} in {folder}")
    return out


# ---------- the rules ----------

def choose_channel(lead, cfg, screened=None):
    """The one lawful way to reach this lead, with the reason in one line. Never text, never WhatsApp.
    Returns {"channel": email|page|call|post|None, "reason": str, "to": str}."""
    country = lead.get("country")
    email = valid_email(lead.get("email"))
    page = page_url(lead.get("socials"))
    phone = lead.get("phone_e164") or ""
    shown = clean(lead.get("phone_display")) or phone

    def pick(channel, reason, to=""):
        return {"channel": channel, "reason": reason, "to": to}

    if country == "US":
        if email:
            return pick("email", "US business with a listed email: CAN-SPAM allows a cold business email with a "
                        "truthful subject, your postal address and a working opt-out.", email)
        if page:
            return pick("page", "US business with no email but a business page: one message by hand from your own "
                        "page or profile. Never text (TCPA needs consent).", page)
        return pick("call", "US business, phone only: ring the business line by hand (no autodialler, no recording, "
                    "never a text) and stop at the first no. Post is the other lawful route.", shown)

    if country == "UK":
        corporate = is_uk_corporate(lead.get("name"))
        if corporate and email:
            return pick("email", "UK name ends in Ltd, Limited, LLP or PLC: a corporate subscriber under PECR, so an "
                        "email that says who you are and offers an opt-out is allowed.", email)
        if page and cfg.get("uk_page_messages"):
            return pick("page", "UK page message, sent because uk_page_messages is on. The cautious reading of PECR "
                        "treats direct messages as electronic mail needing consent: your decision, keep it to a few.",
                        page)
        if phone in (screened or {}):
            return pick("call", f"UK number you screened against TPS and CTPS on {screened[phone]} (good for 28 "
                        "days): one live call by hand, stop at the first no. Never text or WhatsApp.", shown)
        if corporate:
            return pick("post", "UK company with no listed email; page messages are off and calls need paid TPS/CTPS "
                        "screening, so post is the only route left.")
        return pick("post", "UK sole trader or partnership (no Ltd, LLP or PLC in the name): PECR needs consent for "
                    "email, text, WhatsApp and, read cautiously, page messages; calls need paid TPS/CTPS "
                    "screening. Post only.")

    return pick(None, "No rules are written for this country, so nobody there is contacted.")


def blockers(channel, cfg):
    """(status, note). status: ready | blocked | costs_money. Only 'ready' rows count as sendable."""
    notes = []
    if not cfg["base_url"]:
        notes.append(BLOCK_BASE)
    missing = not cfg["postal_address"] or not cfg["contact_email"]
    if channel == "email" and missing:
        notes.append(BLOCK_EMAIL)
    if channel == "post":
        if missing:
            notes.append("a postcard also needs your reply email and postal address")
        return ("blocked" if not cfg["base_url"] else "costs_money"), "; ".join([COSTS] + notes)
    return ("blocked" if notes else "ready"), "; ".join(notes)


def rank_key(lead):
    """Best first: grade A, has an email, most recently updated, most confident."""
    try:
        updated = datetime.date.fromisoformat(str(lead.get("updated") or "")[:10]).toordinal()
    except ValueError:
        updated = 0
    conf = lead.get("confidence") if isinstance(lead.get("confidence"), (int, float)) else 0
    return (lead.get("grade") != "A", not valid_email(lead.get("email")), -updated, -conf, str(lead.get("id")))


def email_cap_for(date, cap, start):
    """A new inbox warms up: 10, 15, 20 a day in its first three weeks, then the cap."""
    if not start:
        return cap
    days = (date - start).days
    if days < 0:
        return 0
    return min(cap, WARMUP[days // 7]) if days // 7 < len(WARMUP) else cap


# What each trade's calculator prices, in words an owner would use. Kept in step with the items in presets.py.
DETAIL = {
    "lawn": "mowing for small, medium and large lawns, plus edging",
    "tree": "tree trimming by size and small tree removal",
    "clean": "home cleans by number of bedrooms, plus a deep clean add-on",
    "carpet": "carpet cleaning by the room, plus stairs, hallways and sofas",
    "windows": "window cleaning by the window, inside and out, plus screens",
    "wash": "driveways, patios, decks and house siding",
    "gutter": "gutter cleaning for one-story and two-story homes, plus downspout unclogs",
    "clear": "pickups from a single item up to a half truck load",
    "detail": "a wash and wax, an interior detail and a full detail",
    "handyman": "handyman time, half days and full days, plus jobs like a TV wall mount",
    "move": "moves from a single item up to a full truck",
    "dogwalk": "30 and 60 minute walks, extra dogs and drop-in visits",
    "pool": "weekly service, one-time cleans and green pool recovery",
    "chimney": "chimney sweeps, safety inspections and dryer vent cleaning",
    "pest": "one-time treatments, quarterly visits and wasp nest removal",
    "snow": "driveways by size, walkways and steps, and salt",
    "petwaste": "weekly visits for one or two dogs and every-other-week visits",
    "lights": "roofline lights by story, pathway lights and tree wraps",
    "paint": "bedrooms, living rooms, ceilings and trim",
}


def detail_for(lead):
    """The jobs this lead's calculator prices. US leads get the written phrase; others read the preset itself."""
    fam = lead.get("family") or ""
    if lead.get("country") == "US" and fam in DETAIL:
        return DETAIL[fam]
    try:
        from presets import PRESETS
        names = [clean(i.get("name"), 40).lower() for i in PRESETS[(fam, lead.get("country"))]["items"][:3]]
        names = [n for n in names if n]
        if len(names) >= 2:
            return ", ".join(names[:-1]) + " and " + names[-1]
    except Exception:
        pass
    return "the jobs you do most"


def render(template, lead, cfg):
    """(template name, subject, body) filled in for one lead."""
    name, subject, body = template
    base = cfg["base_url"]
    who = f"{cfg['sender_name']} from {cfg['brand']}" if cfg["sender_name"] else cfg["brand"]
    values = {
        "name": clean(lead.get("name")),
        "locality": clean(lead.get("locality")) or "your area",
        "preview_url": f"{base}/{lead['path']}/" if base else "[preview link: set base_url]",
        "remove_url": f"{base}/remove/?id={quote(str(lead['id']), safe='')}" if base else "[remove link: set base_url]",
        "price": ("US$" if lead.get("country") == "UK" else "$") + cfg["price"],
        "who": who,
        "detail": detail_for(lead),
        "brand": cfg["brand"],
        "contact_email": cfg["contact_email"] or "[your reply email]",
        "postal_address": cfg["postal_address"] or "[your postal address]",
    }
    return name, clean(subject.format_map(values), 200), body.format_map(values)


def pick_template(templates, channel, lead_id):
    """The same lead always gets the same variant, so replies can be compared by template."""
    options = templates[channel]
    return options[int(hashlib.sha256(str(lead_id).encode()).hexdigest()[:8], 16) % len(options)]


def build_queue(leads, cfg, templates, date, caps, suppress=(), claimed=(), contacted=(), screened=None,
                built=None, earlier=None, countries=("US", "UK")):
    """Returns (rows, stats). Caps are for the whole day across countries: one owner, one inbox."""
    suppress, claimed, contacted = set(suppress), set(claimed), set(contacted)
    stats = {c: {"leads": 0, "excluded": {}, "eligible": dict.fromkeys(CHANNELS, 0),
                 "queued": dict.fromkeys(CHANNELS, 0), "sendable": dict.fromkeys(CHANNELS, 0),
                 "blocked": 0, "costs_money": 0} for c in countries}

    def points(lead):
        return {p for p in (lead.get("phone_e164"), valid_email(lead.get("email")).lower(),
                            page_url(lead.get("socials")).lower()) if p}

    off = suppress | claimed | contacted
    used = set()                       # contact points of anyone already reached, claimed or suppressed
    for lead in leads:
        if str(lead.get("id")).lower() in off:
            used |= points(lead)

    rows, seen = [], set()
    for lead in sorted(leads, key=rank_key):
        country = lead.get("country")
        if country not in stats:
            continue
        st = stats[country]
        st["leads"] += 1
        lid = str(lead.get("id") or "")
        phone = lead.get("phone_e164") or ""

        def skip(why):
            st["excluded"][why] = st["excluded"].get(why, 0) + 1

        if not ID_RE.match(lid) or not PATH_RE.match(str(lead.get("path") or "")) or not clean(lead.get("name")) \
                or lead.get("grade") not in ("A", "B"):
            skip("bad record"); continue
        if lid.lower() in suppress or phone in suppress:
            skip("suppressed"); continue
        if lid.lower() in claimed:
            skip("claimed"); continue
        if lid.lower() in contacted:
            skip("already contacted"); continue
        mine = points(lead)
        if lid in seen or mine & used:
            skip("shares a phone, email or page with someone already handled"); continue
        if built is not None and lid not in built:
            skip("site not built yet"); continue
        choice = choose_channel(lead, cfg, screened)
        channel = choice["channel"]
        if not channel:
            skip("no lawful channel"); continue
        st["eligible"][channel] += 1
        if sum(s["queued"][channel] for s in stats.values()) >= caps.get(channel, 0):
            continue
        seen.add(lid)
        used |= mine
        status, note = blockers(channel, cfg)
        tname, subject, body = render(pick_template(templates, channel, lid), lead, cfg)
        alt = ""
        if country == "US" and channel == "call":
            alt = render(pick_template(templates, "post", lid), lead, cfg)[2]
        st["queued"][channel] += 1
        st["blocked"] += status == "blocked"
        st["costs_money"] += status == "costs_money"
        st["sendable"][channel] += status == "ready"
        rows.append({
            "date": date.isoformat(), "country": country, "rank": sum(st["queued"].values()),
            "id": lid, "name": clean(lead.get("name")), "locality": clean(lead.get("locality")),
            "region": clean(lead.get("region")), "grade": lead.get("grade"), "channel": channel,
            "status": status, "sendable": "yes" if status == "ready" else "no", "reason": choice["reason"],
            "note": note, "preview_url": f"{cfg['base_url']}/{lead['path']}/" if cfg["base_url"] else "",
            "to": choice["to"], "template": tname, "subject": subject, "body": body,
            "queued_before": (earlier or {}).get(lid, ""), "phone_e164": phone if PHONE_RE.match(phone) else "",
            "alt_post": alt,
        })
    return rows, stats


# ---------- output ----------

CSV_FIELDS = ["date", "country", "rank", "id", "name", "locality", "region", "grade", "channel", "status",
              "sendable", "reason", "note", "preview_url", "to", "template", "subject", "body", "queued_before"]


def csv_safe(v):
    """Spreadsheets run cells that start with = + - @ as formulas; a leading apostrophe stops that."""
    v = str(v)
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


def write_csv(path, rows):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(CSV_FIELDS)
    for r in rows:
        w.writerow([csv_safe(r[k]) for k in CSV_FIELDS])
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(buf.getvalue())


def earlier_queue_ids(out_dir, date, country):
    """{id: date} for leads in an earlier day's queue: a nudge to import marks before contacting again."""
    out = {}
    for path in sorted(glob.glob(os.path.join(out_dir, f"*-{country}.csv"))):
        day = os.path.basename(path)[:10]
        if day >= date.isoformat():
            continue
        with open(path, encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                if r.get("id"):
                    out[r["id"].lstrip("'")] = day
    return out


def mailto(to, subject, body):
    return (f"mailto:{quote(to, safe='@')}?subject={quote(subject, safe='')}"
            f"&body={quote(body.replace(chr(10), chr(13) + chr(10)), safe='')}")


def row_html(r, n):
    e = html.escape
    ready = r["status"] != "blocked"
    town = ", ".join(x for x in (r["locality"], r["region"]) if x)
    out = [f'<article class="row ch-{r["channel"]} st-{r["status"]}" data-id="{e(r["id"])}" '
           f'data-channel="{r["channel"]}" data-template="{e(r["template"])}" data-phone="{e(r["phone_e164"])}">',
           f'<header><h2>{e(r["name"])}</h2><p class="town">{e(town)} · grade {e(str(r["grade"]))}</p></header>']
    if r["preview_url"]:
        out.append(f'<p class="link"><a href="{e(r["preview_url"])}" target="_blank" rel="noopener noreferrer">'
                   f'{e(r["preview_url"])}</a></p>')
    else:
        out.append('<p class="link none">No preview link yet: base_url is empty.</p>')
    out.append(f'<p class="why"><span class="badge">{LABEL[r["channel"]]}</span> {e(r["reason"])}</p>')
    if r["note"]:
        out.append(f'<p class="flag">{e(r["note"][0].upper() + r["note"][1:])}.</p>')
    if r["queued_before"]:
        out.append(f'<p class="flag soft">Also in the queue of {e(r["queued_before"])}. Contact only if you did not '
                   f'already; import your marks first.</p>')
    if r["channel"] == "email":
        out.append(f'<p class="to">To <span id="t{n}">{e(r["to"])}</span> '
                   f'<button type="button" data-copy="t{n}">Copy</button></p>'
                   f'<p class="subject"><b>Subject</b> <span id="s{n}">{e(r["subject"])}</span> '
                   f'<button type="button" data-copy="s{n}">Copy</button></p>')
    title = {"call": "Call script", "post": "Postcard text"}.get(r["channel"], "Message")
    out.append(f'<div class="msgbox"><div class="msghead"><b>{title}</b> '
               f'<button type="button" data-copy="b{n}">Copy</button></div>'
               f'<pre class="msg" id="b{n}">{e(r["body"])}</pre></div>')
    if r["alt_post"]:
        out.append(f'<details><summary>Or send a postcard ({COSTS})</summary><div class="msgbox"><div class="msghead">'
                   f'<b>Postcard text</b> <button type="button" data-copy="p{n}">Copy</button></div>'
                   f'<pre class="msg" id="p{n}">{e(r["alt_post"])}</pre></div></details>')
    acts = []
    if ready and r["channel"] == "email":
        acts.append(f'<a class="btn go" href="{e(mailto(r["to"], r["subject"], r["body"]))}">Open email draft</a>')
    if ready and r["channel"] == "page":
        acts.append(f'<a class="btn go" href="{e(r["to"])}" target="_blank" rel="noopener noreferrer">'
                    f'Open their page</a>')
    if ready and r["channel"] == "call" and r["phone_e164"]:
        acts.append(f'<a class="btn go" href="tel:{e(r["phone_e164"])}">Ring {e(r["to"])}</a>')
    if r["channel"] == "post":
        acts.append('<span class="hint">The street address is not in the data: take it from their public listing.</span>')
    if ready:
        acts.append('<button type="button" class="btn mark" data-act="contacted">Mark contacted</button>'
                    '<button type="button" class="btn no" data-act="refused">They said no</button>')
    out.append(f'<div class="acts">{"".join(acts)}</div></article>')
    return "\n".join(out)


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>Outreach queue __COUNTRY__ __DATE__</title>
<style>
:root{--bg:#f6f5f1;--card:#fff;--ink:#1c1b18;--dim:#625f57;--line:#dedad0;--go:#1f5f4a;--warn:#8a3b12;--warnbg:#fbeee4;--done:#e9f1ec}
@media (prefers-color-scheme:dark){:root{--bg:#161614;--card:#21201d;--ink:#eceae4;--dim:#a5a196;--line:#3a3833;--go:#7fcfb0;--warn:#f0a77c;--warnbg:#3a2418;--done:#1d2b25}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
.wrap{max-width:46rem;margin:0 auto;padding:1rem}
h1{font-size:1.35rem;margin:.2rem 0}h2{font-size:1.1rem;margin:0}
p{margin:.45rem 0}.dim,.town,.hint{color:var(--dim);font-size:.9rem}
.top{position:sticky;top:0;background:var(--bg);border-bottom:1px solid var(--line);padding:.5rem 0;z-index:2}
.bar{display:flex;flex-wrap:wrap;gap:.4rem;align-items:center}
button,.btn{font:inherit;font-size:.9rem;border:1px solid var(--line);background:var(--card);color:var(--ink);border-radius:.5rem;padding:.45rem .7rem;min-height:2.4rem;cursor:pointer;text-decoration:none;display:inline-flex;align-items:center}
button[data-copy]{min-height:1.8rem;padding:.1rem .5rem;font-size:.8rem}
button[aria-pressed=true],.btn.go{border-color:var(--go);color:var(--go);font-weight:600}
.btn.no{color:var(--warn)}
.row{background:var(--card);border:1px solid var(--line);border-radius:.75rem;padding:.9rem;margin:.8rem 0}
.row.is-contacted,.row.is-refused{background:var(--done)}
.row.is-contacted .msgbox,.row.is-refused .msgbox,.row.is-contacted .why,.row.is-refused .why{display:none}
.row.st-blocked .msg{opacity:.6}
.badge{display:inline-block;border:1px solid var(--go);color:var(--go);border-radius:1rem;padding:0 .55rem;font-size:.8rem;font-weight:600}
.flag{background:var(--warnbg);color:var(--warn);border-radius:.4rem;padding:.35rem .55rem;font-size:.9rem}
.link a{color:var(--go);word-break:break-all}
.msgbox{border:1px solid var(--line);border-radius:.5rem;margin:.5rem 0}
.msghead{display:flex;justify-content:space-between;align-items:center;padding:.3rem .55rem;border-bottom:1px solid var(--line);font-size:.85rem}
.msg{margin:0;padding:.55rem;white-space:pre-wrap;word-break:break-word;font:inherit;font-size:.95rem}
.acts{display:flex;flex-wrap:wrap;gap:.4rem;align-items:center;margin-top:.5rem}
textarea{width:100%;min-height:7rem;font:13px/1.4 ui-monospace,Menlo,Consolas,monospace;background:var(--card);color:var(--ink);border:1px solid var(--line);border-radius:.5rem;padding:.5rem}
code{font-size:.85rem;word-break:break-all}
[hidden]{display:none!important}
</style></head><body><div class="wrap">
<h1>Outreach queue: __COUNTRY__, __DATE__</h1>
<p><b>Nothing on this page sends anything.</b> You send each message yourself, one at a time, then press
Mark contacted. If anyone says no, press They said no: they are never contacted again.</p>
<p class="dim">__SUMMARY__</p>
__BANNERS__
<div class="top"><div class="bar" id="filters">__FILTERS__<button type="button" id="hide" aria-pressed="false">Hide done</button></div>
<p class="dim" id="progress"></p></div>
<main>
__ROWS__
</main>
<section class="row" id="handback">
<h2>Hand your marks back</h2>
<p>Export, then give the file to the weekly session or run
<code>python3 factory/outreach.py mark &lt;file&gt;</code>. Until that is done, the next queue can list the same people again.</p>
<div class="acts"><button type="button" class="btn go" id="export">Export marks</button>
<button type="button" class="btn" data-copy="dump">Copy as text</button></div>
<p class="dim" id="storenote"></p>
<textarea id="dump" readonly aria-label="Exported marks"></textarea>
</section>
<details class="row"><summary>The rules this queue follows</summary>
<p>US: email is allowed with a truthful subject, your postal address and an opt-out (CAN-SPAM). Never text. Calls are by hand to the business line only.</p>
<p>UK: sole traders and partnerships get no email, text, WhatsApp or page message without consent (PECR); companies (Ltd, LLP, PLC) may be emailed with an opt-out. Calls need TPS and CTPS screening first. Post is lawful for all and costs money.</p>
<p>Everyone: one message, no follow-up, and removal always wins.</p></details>
</div>
<script type="application/json" id="meta">__META__</script>
<script>
(function(){
var KEY='fq-outreach-marks-v1',meta=JSON.parse(document.getElementById('meta').textContent),marks={},stored=true;
try{marks=JSON.parse(localStorage.getItem(KEY)||'{}')||{}}catch(e){stored=false}
function save(){try{localStorage.setItem(KEY,JSON.stringify(marks))}catch(e){stored=false}
 document.getElementById('storenote').textContent=stored?'Marks are kept in this browser until you export them.':'This browser is not keeping marks: export before you close the page.'}
function today(){var d=new Date();return d.getFullYear()+'-'+('0'+(d.getMonth()+1)).slice(-2)+'-'+('0'+d.getDate()).slice(-2)}
var rows=[].slice.call(document.querySelectorAll('article.row')),filter='all',hide=false;
function payload(){var ids=Object.keys(marks).sort(),out=[];
 ids.forEach(function(id){var m=marks[id];out.push({id:id,date:m.date,channel:m.channel,template:m.template,outcome:m.outcome,phone:m.phone||''})});
 return JSON.stringify({fairquote_outreach_marks:1,exported:today(),entries:out},null,1)}
function paint(){var done=0,can=0;
 rows.forEach(function(r){var m=marks[r.dataset.id],b=r.querySelectorAll('[data-act]');
  r.classList.toggle('is-contacted',!!m&&m.outcome==='contacted');r.classList.toggle('is-refused',!!m&&m.outcome==='refused');
  if(b.length){can++;if(m)done++}
  for(var i=0;i<b.length;i++){var on=!!m&&m.outcome===b[i].dataset.act;b[i].setAttribute('aria-pressed',on?'true':'false');
   b[i].textContent=b[i].dataset.act==='contacted'?(on?'Contacted (undo)':'Mark contacted'):(on?'Said no (undo)':'They said no')}
  r.hidden=(filter!=='all'&&r.dataset.channel!==filter)||(hide&&!!m)});
 document.getElementById('progress').textContent=done+' of '+can+' marked on this page. '+Object.keys(marks).length+' marks waiting to be exported.';
 document.getElementById('dump').value=payload()}
function copy(text,btn){function ok(){var t=btn.textContent;btn.textContent='Copied';setTimeout(function(){btn.textContent=t},1200)}
 function old(){var a=document.createElement('textarea');a.value=text;a.style.position='fixed';a.style.opacity='0';document.body.appendChild(a);a.select();
  try{document.execCommand('copy');ok()}catch(e){}document.body.removeChild(a)}
 if(navigator.clipboard&&window.isSecureContext){navigator.clipboard.writeText(text).then(ok,old)}else{old()}}
document.addEventListener('click',function(ev){var t=ev.target;if(!t||!t.getAttribute)return;
 if(t.hasAttribute('data-copy')){var src=document.getElementById(t.getAttribute('data-copy'));copy('value' in src?src.value:src.textContent,t);return}
 if(t.hasAttribute('data-act')){var r=t.closest('article.row'),id=r.dataset.id,act=t.dataset.act;
  if(marks[id]&&marks[id].outcome===act){delete marks[id]}
  else{marks[id]={date:today(),channel:r.dataset.channel,template:r.dataset.template,outcome:act,phone:r.dataset.phone}}
  save();paint();return}
 if(t.hasAttribute('data-filter')){filter=t.getAttribute('data-filter');
  [].forEach.call(document.querySelectorAll('[data-filter]'),function(b){b.setAttribute('aria-pressed',b===t?'true':'false')});paint();return}
 if(t.id==='hide'){hide=!hide;t.setAttribute('aria-pressed',hide?'true':'false');paint();return}
 if(t.id==='export'){var a=document.createElement('a');a.href=URL.createObjectURL(new Blob([payload()],{type:'application/json'}));
  a.download='contacted-'+today()+'-'+meta.country+'.json';document.body.appendChild(a);a.click();document.body.removeChild(a)}});
save();paint();
})();
</script></body></html>
"""


def summary_line(st):
    q, s = st["queued"], st["sendable"]
    ready = sum(s.values())
    parts = [f"{ready} ready to send by hand (email {s['email']}, page {s['page']}, call {s['call']})"]
    if st["blocked"]:
        parts.append(f"{st['blocked']} blocked")
    if q["post"]:
        parts.append(f"{q['post']} postcard{'' if q['post'] == 1 else 's'} prepared ({COSTS})")
    waiting = sum(st["eligible"].values()) - sum(q.values())
    parts.append(f"{waiting} more waiting behind today's caps")
    return "; ".join(parts) + "."


def write_html(path, rows, st, country, date, cfg, notes=()):
    e = html.escape
    banners = [f'<p class="flag">{e(n)}</p>' for n in notes]
    if not rows:
        banners.append('<p class="flag soft">Nobody to contact in this country today.</p>')
    filters = ['<button type="button" data-filter="all" aria-pressed="true">All</button>']
    filters += [f'<button type="button" data-filter="{c}" aria-pressed="false">{LABEL[c]} {st["queued"][c]}</button>'
                for c in CHANNELS if st["queued"][c]]
    meta = json.dumps({"date": date.isoformat(), "country": country}).replace("<", "\\u003c")
    page = (PAGE.replace("__COUNTRY__", e(country)).replace("__DATE__", date.isoformat())
            .replace("__SUMMARY__", e(summary_line(st))).replace("__BANNERS__", "\n".join(banners))
            .replace("__FILTERS__", "".join(filters)).replace("__META__", meta)
            .replace("__ROWS__", "\n".join(row_html(r, i) for i, r in enumerate(rows))))
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)


def config_notes(cfg):
    notes = []
    if not cfg["base_url"]:
        notes.append("base_url is empty in factory/config.json: every row is " + BLOCK_BASE + ".")
    if not cfg["postal_address"] or not cfg["contact_email"]:
        notes.append("Email rows are " + BLOCK_EMAIL + " (postal_address and contact_email in factory/config.json).")
    if not cfg["sender_name"]:
        notes.append("sender_name is not set: messages are signed with the brand only. Add your own name.")
    return notes


# ---------- commands ----------

def cmd_queue(argv):
    ap = argparse.ArgumentParser(prog="outreach.py", description="Prepare today's outreach queue. Sends nothing.")
    ap.add_argument("--date", type=datetime.date.fromisoformat, default=datetime.date.today())
    ap.add_argument("--leads", default=os.path.join(HERE, "out", "leads.jsonl"))
    ap.add_argument("--state", default=os.environ.get("FQ_STATE_DIR") or os.path.join(HERE, "state"))
    ap.add_argument("--config", default=os.path.join(HERE, "config.json"))
    ap.add_argument("--templates", default=os.path.join(HERE, "templates"))
    ap.add_argument("--out", default=os.path.join(HERE, "out", "queue"))
    ap.add_argument("--index", default=os.path.join(HERE, os.pardir, "dist", "index.json"),
                    help="dist/index.json: when it exists, only leads with a built site are queued")
    ap.add_argument("--countries", default="US,UK")
    ap.add_argument("--email-cap", type=int, default=30)
    ap.add_argument("--page-cap", type=int, default=20)
    ap.add_argument("--call-cap", type=int, default=20)
    ap.add_argument("--post-cap", type=int, default=20, help="postcards to prepare (they cost money; owner decides)")
    ap.add_argument("--email-start", type=datetime.date.fromisoformat, default=None,
                    help="first day the inbox sent cold email: caps email at 10, 15, 20 a day for three weeks")
    ap.add_argument("--uk-page-messages", action="store_true",
                    help="allow hand-sent page messages to UK businesses (off by default; see FACTORY.md)")
    a = ap.parse_args(argv)

    if not os.path.exists(a.leads):
        print(f"No leads file at {a.leads}. Run factory/verify.py first.", file=sys.stderr)
        return 2
    cfg = load_config(a.config)
    cfg["uk_page_messages"] = cfg["uk_page_messages"] or a.uk_page_messages
    templates = load_templates(a.templates)
    countries = tuple(c.strip().upper() for c in a.countries.split(",") if c.strip())
    caps = {"email": email_cap_for(a.date, max(a.email_cap, 0), a.email_start), "page": max(a.page_cap, 0),
            "call": max(a.call_cap, 0), "post": max(a.post_cap, 0)}
    built, notes = None, config_notes(cfg)
    if os.path.exists(a.index):
        with open(a.index, encoding="utf-8") as f:
            built = {str(x.get("id")) for x in json.load(f) if isinstance(x, dict)}
    else:
        notes.append("dist/index.json was not found, so nobody checked that each preview site is built. "
                     "Open a link before you send it.")
    os.makedirs(a.out, exist_ok=True)
    earlier = {}
    for c in countries:
        earlier.update(earlier_queue_ids(a.out, a.date, c))
    rows, stats = build_queue(
        load_leads(a.leads), cfg, templates, a.date, caps,
        suppress=load_suppress(os.path.join(a.state, "suppress.txt")),
        claimed=load_claimed(os.path.join(a.state, "claimed.json")),
        contacted=load_contacted(os.path.join(a.state, "contacted.jsonl")),
        screened=load_screened(os.path.join(a.state, "uk_screened.txt"), a.date),
        built=built, earlier=earlier, countries=countries)
    for c in countries:
        mine = [r for r in rows if r["country"] == c]
        stem = os.path.join(a.out, f"{a.date.isoformat()}-{c}")
        write_csv(stem + ".csv", mine)
        write_html(stem + ".html", mine, stats[c], c, a.date, cfg, notes)
        print(f"{c}: {summary_line(stats[c])}")
        if stats[c]["excluded"]:
            print("   left out: " + ", ".join(f"{n} {why}" for why, n in sorted(stats[c]["excluded"].items())))
        print(f"   {stem}.html")
    for n in notes:
        print("note: " + n)
    with open(os.path.join(a.out, f"{a.date.isoformat()}-summary.json"), "w", encoding="utf-8") as f:
        json.dump({"date": a.date.isoformat(), "caps": caps, "countries": stats, "notes": notes}, f, indent=1)
    return 0


def cmd_mark(argv):
    ap = argparse.ArgumentParser(prog="outreach.py mark",
                                 description="Record the owner's exported marks in contacted.jsonl and suppress.txt.")
    ap.add_argument("file")
    ap.add_argument("--state", default=os.environ.get("FQ_STATE_DIR") or os.path.join(HERE, "state"))
    ap.add_argument("--leads", default=os.path.join(HERE, "out", "leads.jsonl"))
    a = ap.parse_args(argv)
    with open(a.file, encoding="utf-8") as f:
        data = json.load(f)
    entries = data.get("entries") if isinstance(data, dict) else data
    if not isinstance(entries, list):
        print("That file has no list of marks.", file=sys.stderr)
        return 2
    phones = {}
    if os.path.exists(a.leads):
        phones = {str(l.get("id")): l.get("phone_e164") for l in load_leads(a.leads)}
    os.makedirs(a.state, exist_ok=True)
    log_path, sup_path = os.path.join(a.state, "contacted.jsonl"), os.path.join(a.state, "suppress.txt")
    known, suppress = load_contacted(log_path), load_suppress(sup_path)
    new_log, new_sup, bad, dup = [], [], 0, 0
    for en in entries:
        ok = isinstance(en, dict) and ID_RE.match(str(en.get("id") or "")) and en.get("channel") in CHANNELS \
            and re.match(r"^[a-z0-9_]{1,40}$", str(en.get("template") or "")) \
            and en.get("outcome") in ("contacted", "refused")
        try:
            day = datetime.date.fromisoformat(str(en.get("date"))).isoformat() if ok else ""
        except ValueError:
            ok = False
        if not ok:
            bad += 1
            continue
        lid = str(en["id"])
        if en["outcome"] == "refused":
            phone = phones.get(lid) or en.get("phone") or ""
            for item in (lid, phone if PHONE_RE.match(str(phone)) else ""):
                if item and item.lower() not in suppress:
                    suppress.add(item.lower())
                    new_sup.append(item)
        if lid.lower() in known:
            dup += 1
            continue
        known.add(lid.lower())
        new_log.append(json.dumps({"id": lid, "date": day, "channel": en["channel"], "template": en["template"]}))
    for path, lines in ((log_path, new_log), (sup_path, new_sup)):
        if lines:
            head = ""
            if os.path.exists(path) and os.path.getsize(path):
                with open(path, encoding="utf-8") as f:
                    head = "" if f.read().endswith("\n") else "\n"
            with open(path, "a", encoding="utf-8") as f:
                f.write(head + "\n".join(lines) + "\n")
    print(f"Recorded {len(new_log)} contacted, {len(new_sup)} lines added to suppress.txt, "
          f"{dup} already recorded, {bad} unreadable.")
    if new_sup:
        print("Someone said no: run verify.py and build_sites.py again and publish, so their page comes down.")
    return 1 if bad and not new_log and not new_sup and not dup else 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv and argv[0] == "mark":
        return cmd_mark(argv[1:])
    return cmd_queue(argv[1:] if argv and argv[0] == "queue" else argv)


if __name__ == "__main__":
    sys.exit(main())
