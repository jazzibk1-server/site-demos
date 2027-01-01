#!/usr/bin/env python3
"""Stage 4: build one preview site per verified lead.

    python3 factory/build_sites.py                      # factory/out/leads.jsonl -> dist/
    python3 factory/build_sites.py --leads tests/fixtures/leads.jsonl --out /tmp/dist
    python3 factory/build_sites.py --only-grade A --country US --limit 500

Reads   leads.jsonl (stage 2), factory/config.json, photos.json, factory/presets.py, and from the state folder
        (--state, else $FQ_STATE_DIR, else factory/state): claimed.json, suppress.txt, overrides/<id>.json
Writes  <out>/<path>/index.html   one small page per lead: title, description, link-preview tags, the BIZ JSON
        <out>/assets/ claim/ edit/ remove/   copied from the repo (the last three only if they exist)
        <out>/index.json          [{id,name,path,family,country,locality,grade}]  for tools, never linked
        <out>/lookup/<3 hex>.json {id: {name,path,locality,region,country}}       for the claim/edit/remove pages
        <out>/config.json         factory/config.json, unchanged

<out> always mirrors this run: a page built by an earlier run that this run does not build (suppressed since,
removed, filtered out by an option) is deleted.

What a page may show comes only from the lead's name, phone, town and nearby place names, plus the trade preset.
It never shows a street address or postcode, never a rating (leads carry none), and its prices are the preset's
examples, labelled as examples until an owner claims the page. An unclaimed page is noindex and carries a claim
link and a remove link.
"""
import argparse
import html
import json
import os
import re
import shutil
import sys
import time
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import presets  # noqa: E402

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{5,63}$")
PATH_RE = re.compile(r"^(us|uk)(/[a-z0-9][a-z0-9-]*)+$")
PHONE_RE = re.compile(r"^\+[1-9][0-9]{6,14}$")
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63})+$")
CTRL_RE = re.compile(r"[\u0000-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]")
WS_RE = re.compile(r"\s+")
SKIP_REASONS = ("suppressed", "removed", "unknown_family", "invalid", "duplicate", "filtered")


def fnv_shard(site_id):
    """FNV-1a 32-bit of the UTF-8 id, low 12 bits, three lower-case hex digits."""
    h = 0x811C9DC5
    for b in site_id.encode("utf-8"):
        h ^= b
        h = (h * 0x01000193) & 0xFFFFFFFF
    return format(h & 0xFFF, "03x")


try:  # stage 5 owns the rule; the copy above is the agreed fallback and must stay identical
    from apply_requests import lookup_shard as _their_shard
    lookup_shard = _their_shard if _their_shard("00000000-0000-4000-8000-000000000001") == \
        fnv_shard("00000000-0000-4000-8000-000000000001") else fnv_shard
except Exception:
    lookup_shard = fnv_shard


def clean(v, limit):
    """One line of plain text, or "" if it is not text."""
    if not isinstance(v, str):
        return ""
    return WS_RE.sub(" ", CTRL_RE.sub(" ", v)).strip()[:limit]


def clean_price(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v < 0 or v > 100000:
        return None
    v = round(float(v), 2)
    return int(v) if v == int(v) else v


def owner_text(v, limit):
    """Text an owner typed: no markup, no links. None means "not usable"."""
    if not isinstance(v, str):
        return None
    s = clean(v, 10000)
    if "<" in s or ">" in s or "://" in s or "www." in s.lower():
        return None
    return s[:limit]


def clean_overrides(o, item_count):
    """Keep only the keys an owner may change, each checked. Mirrors applyOverrides() in assets/site.js."""
    out = {}
    if not isinstance(o, dict):
        return out
    if isinstance(o.get("items"), list):
        items = []
        for x in o["items"][:item_count]:
            row = {}
            if isinstance(x, dict):
                p, label = clean_price(x.get("price")), owner_text(x.get("label"), 60)
                if p is not None:
                    row["price"] = p
                if label:
                    row["label"] = label
            items.append(row)
        while items and not items[-1]:
            items.pop()
        if items:
            out["items"] = items
    if "minimumCharge" in o:
        p = clean_price(o["minimumCharge"])
        if p is not None:
            out["minimumCharge"] = p
    for key, most, limit in (("areas", 10, 40), ("headline", 3, 60)):
        if isinstance(o.get(key), list):
            vals = [t for t in (owner_text(x, limit) for x in o[key][:most]) if t]
            if vals:
                out[key] = vals
    t = owner_text(o.get("lede"), 300)
    if t:
        out["lede"] = t
    t = owner_text(o.get("hours"), 80)
    if t is not None:
        out["hours"] = t
    t = owner_text(o.get("email"), 120)
    if t == "" or (t and EMAIL_RE.match(t)):
        out["email"] = t
    return out


def state_folder(arg=None):
    """Where claimed.json, suppress.txt and overrides/ live: the argument, else $FQ_STATE_DIR, else factory/state.
    State holds owner emails and phone numbers, so in production it sits outside this repository."""
    return arg or os.environ.get("FQ_STATE_DIR") or os.path.join(HERE, "state")


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def load_state(state_dir):
    """-> (active claims {id: record}, ids marked removed, suppressed ids and phones)."""
    raw = read_json(os.path.join(state_dir, "claimed.json"), {})
    active, removed = {}, set()
    if isinstance(raw, dict):
        for k, v in raw.items():
            status = v.get("status") if isinstance(v, dict) else None
            if status == "active":
                active[k] = v
            elif status == "removed":
                removed.add(k)
    suppress = set()
    try:
        with open(os.path.join(state_dir, "suppress.txt"), encoding="utf-8") as f:
            for line in f:
                line = line.split("#", 1)[0].strip()
                if line:
                    suppress.add(line)
                    suppress.add(re.sub(r"[\s().-]", "", line))   # a phone typed with spaces still matches
    except OSError:
        pass
    return active, removed, suppress


def script_json(obj):
    """Strict, compact JSON that is also safe inside <script>."""
    s = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    return s.replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


PAGE = """<!DOCTYPE html>
<html lang="%(lang)s">
<head>
<meta charset="utf-8">
%(robots)s<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%(title)s</title>
<meta name="description" content="%(desc)s">
<meta property="og:type" content="website">
<meta property="og:title" content="%(og_title)s">
<meta property="og:description" content="%(og_desc)s">
%(og_url)s<link rel="stylesheet" href="%(rel)sassets/site.css%(v)s">
</head>
<body>
<noscript>%(noscript)s</noscript>
<script>
window.BIZ = %(biz)s;
</script>
<script src="%(rel)sassets/site.js%(v)s"></script>
</body>
</html>
"""


class Builder:
    def __init__(self, out, state_dir, config, photos=None):
        self.out = out
        self.state_dir = state_dir
        self.config = config if isinstance(config, dict) else {}
        self.base_url = clean(self.config.get("base_url"), 300).rstrip("/")
        if not re.match(r"^https?://", self.base_url):
            self.base_url = ""
        self.brand = clean(self.config.get("brand"), 60)
        self.active, self.removed, self.suppress = load_state(state_dir)
        self.photos = photos or {}
        self.fragments = {}      # (family, country, way) -> (preset part of the BIZ JSON, lede template)
        self.made_dirs = set()
        self.seen_ids, self.seen_paths = set(), set()
        self.index, self.lookup = [], {}
        self.skipped = dict.fromkeys(SKIP_REASONS, 0)
        self.unknown = {}
        self.built = self.claimed = self.bytes = 0
        self.version = ""

    # ---- the trade preset, serialised once per (family, country, way of booking) ----
    def fragment(self, family, country, way):
        key = (family, country, way)
        if key not in self.fragments:
            p = dict(presets.PRESETS[(family, country)])
            lede = p.pop("lede")
            self.fragments[key] = (script_json(p)[1:], lede.replace("{book}", presets.BOOK[way]))
        return self.fragments[key]

    def photos_for(self, family, rel):
        out = []
        for ph in self.photos.get(family, []):
            m = re.search(r"assets/img/[A-Za-z0-9._-]+$", str(ph.get("src", "")))
            if m and os.path.exists(os.path.join(ROOT, m.group(0))):
                out.append({"src": rel + m.group(0), "alt": clean(ph.get("alt"), 160)})
        return out

    def skip(self, reason, detail=None):
        self.skipped[reason] += 1
        if reason == "unknown_family":
            self.unknown[detail] = self.unknown.get(detail, 0) + 1
        return None

    def add(self, lead):
        """Build one lead. Returns its path, or None if it was skipped (and counted)."""
        if not isinstance(lead, dict):
            return self.skip("invalid")
        sid = lead.get("id")
        path = lead.get("path")
        phone = lead.get("phone_e164")
        country = {"GB": "UK"}.get(lead.get("country"), lead.get("country"))
        name = clean(lead.get("name"), 120)
        locality = clean(lead.get("locality"), 80)
        if not (isinstance(sid, str) and ID_RE.match(sid) and isinstance(phone, str) and PHONE_RE.match(phone)
                and name and locality and country in ("US", "UK")
                and isinstance(path, str) and len(path) <= 200 and PATH_RE.match(path)
                and path.startswith(country.lower() + "/")):
            return self.skip("invalid")
        if sid in self.suppress or phone in self.suppress:
            return self.skip("suppressed")
        if sid in self.removed:
            return self.skip("removed")
        family = lead.get("family") or presets.TAX_TO_FAMILY.get(lead.get("tax"))
        if (family, country) not in presets.PRESETS:
            return self.skip("unknown_family", str(family or lead.get("tax") or "none")[:40])
        if sid in self.seen_ids or path in self.seen_paths:
            return self.skip("duplicate")
        self.seen_ids.add(sid)
        self.seen_paths.add(path)

        claim = self.active.get(sid)
        claimed = claim is not None
        kind = lead.get("phone_kind") if lead.get("phone_kind") in ("mobile", "landline") else "unknown"
        way = "sms" if country == "US" else "wa" if kind == "mobile" else "call"
        region = clean(lead.get("region"), 80)
        town = "%s, %s" % (locality, region) if country == "US" and re.match(r"^[A-Z]{2}$", region) else locality
        display = clean(lead.get("phone_display"), 30) or phone
        areas = [a for a in (clean(x, 40) for x in (lead.get("areas") or [])[:8] if isinstance(x, str)) if a] or [locality]
        depth = path.count("/") + 1
        rel = "../" * depth
        frag, lede = self.fragment(family, country, way)
        themes = presets.THEMES[family]

        biz = {
            "id": sid, "path": path, "claimed": claimed,
            "name": name, "town": town, "country": country, "trade": family,
            "theme": themes[zlib.crc32(sid.encode("utf-8")) % len(themes)],
            "phoneDisplay": display, "phoneDial": phone, "phoneKind": kind,
            "whatsapp": phone[1:] if way == "wa" else None,
            "areas": areas,
            "claimUrl": "claim/?id=" + sid, "removeUrl": "remove/?id=" + sid,
            "lede": lede.replace("{town}", locality),
        }
        if self.brand:
            biz["brand"] = self.brand
        # A rating is shown only if the lead record carries a real one (stage 2 has none today).
        if isinstance(lead.get("rating"), (int, float)) and isinstance(lead.get("reviews"), int) \
                and isinstance(lead.get("maps_url"), str) and lead["maps_url"].startswith("https://"):
            biz.update(rating=lead["rating"], reviews=lead["reviews"], mapsUrl=lead["maps_url"])
        photos = self.photos_for(family, rel)
        if photos:
            biz["photos"] = photos
        if claimed:
            email = clean(lead.get("email"), 120)
            if EMAIL_RE.match(email):
                biz["email"] = email
            over = clean_overrides(read_json(os.path.join(self.state_dir, "overrides", sid + ".json"), None),
                                   len(presets.PRESETS[(family, country)]["items"]))
            if over:
                biz["overrides"] = over
            self.claimed += 1

        e_name, e_town = html.escape(name, quote=True), html.escape(town, quote=True)
        if claimed:
            desc = og_desc = "%s, %s. Get an instant price online." % (e_name, e_town)
            og_title = "%s | %s" % (e_name, e_town)
            noscript = "%s, %s. Call %s." % (e_name, e_town, html.escape(display))
        else:
            desc = "Preview website made for %s, %s. Not live yet. Prices are examples." % (e_name, e_town)
            og_title = "%s — your new website is ready to look at" % e_name
            og_desc = ("A preview site with an instant quote calculator, made for %s in %s. "
                       "Not live yet. Prices are examples." % (e_name, html.escape(locality, quote=True)))
            noscript = "Preview page made for %s, %s. Not live yet. Prices are examples." % (e_name, e_town)
        url = "%s/%s/" % (self.base_url, path) if self.base_url else ""
        page = PAGE % dict(
            lang="en-US" if country == "US" else "en-GB",
            robots="" if claimed else '<meta name="robots" content="noindex">\n',
            title="%s | %s" % (e_name, e_town), desc=desc, og_title=og_title, og_desc=og_desc,
            og_url=('<meta property="og:url" content="%s">\n' % html.escape(url, quote=True) if url else "")
                   + ('<link rel="canonical" href="%s">\n' % html.escape(url, quote=True) if url and claimed else ""),
            rel=rel, v=self.version, noscript=noscript,
            biz=script_json(biz)[:-1] + "," + frag)

        folder = os.path.join(self.out, path)
        if folder not in self.made_dirs:
            os.makedirs(folder, exist_ok=True)
            self.made_dirs.add(folder)
        data = page.encode("utf-8")
        with open(os.path.join(folder, "index.html"), "wb") as f:
            f.write(data)
        self.bytes += len(data)
        self.built += 1
        self.index.append({"id": sid, "name": name, "path": path, "family": family, "country": country,
                           "locality": locality, "grade": lead.get("grade") if lead.get("grade") in ("A", "B") else ""})
        self.lookup.setdefault(lookup_shard(sid), {})[sid] = {
            "name": name, "path": path, "locality": locality, "region": region, "country": country}
        return path


def copy_shared(out):
    """assets/ and the owner pages. Returns the bytes copied and a short version tag for cache busting."""
    total, tag = 0, 0
    for name in ("assets", "claim", "edit", "remove"):
        src = os.path.join(ROOT, name)
        if not os.path.isdir(src):
            continue
        shutil.copytree(src, os.path.join(out, name), dirs_exist_ok=True)
        for base, _, files in os.walk(src):
            for fn in files:
                p = os.path.join(base, fn)
                total += os.path.getsize(p)
                if name == "assets" and fn in ("site.js", "site.css"):
                    with open(p, "rb") as f:
                        tag = zlib.crc32(f.read(), tag)
    return total, "?v=%08x" % tag


def remove_stale(out, keep):
    """Delete pages an earlier run wrote that this run did not."""
    old = read_json(os.path.join(out, "index.json"), [])
    gone = 0
    for row in old if isinstance(old, list) else []:
        p = row.get("path") if isinstance(row, dict) else None
        if not isinstance(p, str) or p in keep or not PATH_RE.match(p):
            continue
        folder = os.path.join(out, p)
        try:
            os.remove(os.path.join(folder, "index.html"))
            gone += 1
        except OSError:
            continue
        while folder != out:               # drop folders left empty, up to <out>
            try:
                os.rmdir(folder)
            except OSError:
                break
            folder = os.path.dirname(folder)
    return gone


def write_lookup(out, lookup):
    folder = os.path.join(out, "lookup")
    os.makedirs(folder, exist_ok=True)
    for fn in os.listdir(folder):
        if fn.endswith(".json") and fn[:-5] not in lookup:
            os.remove(os.path.join(folder, fn))
    for shard, rows in lookup.items():
        with open(os.path.join(folder, shard + ".json"), "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False, separators=(",", ":"))


def sample_leads():
    """One invented lead per family and country, for looking at every preset. Phones are from reserved ranges."""
    tax_for = {}
    for tax, fam in presets.TAX_TO_FAMILY.items():
        tax_for.setdefault(fam, tax)
    rows = []
    for n, fam in enumerate(presets.FAMILIES):
        for country in ("US", "UK"):
            k = n * 2 + (country == "UK")
            us = country == "US"
            kind = "unknown" if us else ("landline" if n % 2 else "mobile")
            slug = "sample-%s" % fam
            rows.append({
                "id": "00000000-0000-4000-9000-%012d" % (k + 1),
                "name": "Sample %s %s" % (fam.title(), "Co." if us else "Ltd"),
                "country": country, "tax": tax_for[fam], "family": fam,
                "phone_e164": "+1937555%04d" % (100 + k) if us else ("+441632960%03d" % k if kind == "landline" else "+447700900%03d" % k),
                "phone_display": "(937) 555-%04d" % (100 + k) if us else ("01632 960%03d" % k if kind == "landline" else "07700 900%03d" % k),
                "phone_kind": kind,
                "locality": "Dayton" if us else "Hull", "region": "OH" if us else "East Riding of Yorkshire",
                "postcode": "", "lat": 0, "lon": 0,
                "areas": ["Dayton", "Kettering", "Oakwood", "Riverside", "Huber Heights", "Trotwood"] if us
                else ["Hull", "Hessle", "Cottingham", "Anlaby", "Willerby", "Hedon"],
                "email": None, "socials": [], "confidence": 0.9, "sources": ["sample"], "checks": {}, "grade": "A",
                "slug": slug, "path": ("us/oh/dayton/" if us else "uk/hull/") + slug,
            })
    return rows


def build(leads_path, out, state_dir=None, config_path=None, only_grade=None, country=None, limit=None, quiet=False):
    """Build every lead in leads_path into out. Returns a dict of counts."""
    t0 = time.time()
    presets.check()
    state_dir = state_folder(state_dir)
    config_path = config_path or os.path.join(HERE, "config.json")
    os.makedirs(out, exist_ok=True)
    b = Builder(out, state_dir, read_json(config_path, {}), read_json(os.path.join(ROOT, "photos.json"), {}))
    shared_bytes, b.version = copy_shared(out)
    read = 0
    with open(leads_path, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            read += 1
            try:
                lead = json.loads(line)
            except ValueError:
                b.skip("invalid")
                continue
            if limit is not None and b.built >= limit:
                b.skip("filtered")
                continue
            if isinstance(lead, dict) and ((only_grade and lead.get("grade") != only_grade)
                                           or (country and {"GB": "UK"}.get(lead.get("country"), lead.get("country")) != country)):
                b.skip("filtered")
                continue
            b.add(lead)
    stale = remove_stale(out, b.seen_paths)
    with open(os.path.join(out, "index.json"), "w", encoding="utf-8") as f:
        json.dump(b.index, f, ensure_ascii=False, separators=(",", ":"))
    write_lookup(out, b.lookup)
    if os.path.exists(config_path):
        shutil.copyfile(config_path, os.path.join(out, "config.json"))
    stats = {
        "read": read, "built": b.built, "claimed": b.claimed, "skipped": dict(b.skipped),
        "unknown_families": dict(b.unknown), "stale_removed": stale,
        "page_bytes": b.bytes, "bytes_per_site": round(b.bytes / b.built) if b.built else 0,
        "shared_bytes": shared_bytes, "seconds": round(time.time() - t0, 2), "out": out,
    }
    if not quiet:
        print("leads read      %d" % read)
        print("sites built     %d  (%d claimed, %d previews)" % (b.built, b.claimed, b.built - b.claimed))
        for reason in SKIP_REASONS:
            if b.skipped[reason]:
                extra = ""
                if reason == "unknown_family":
                    extra = "  (" + ", ".join("%s %d" % kv for kv in sorted(b.unknown.items(), key=lambda kv: -kv[1])[:8]) + ")"
                print("skipped         %d %s%s" % (b.skipped[reason], reason, extra))
        if stale:
            print("stale removed   %d" % stale)
        print("page bytes      %d total, %d per site" % (b.bytes, stats["bytes_per_site"]))
        print("shared bytes    %d (assets and owner pages, copied once)" % shared_bytes)
        print("seconds         %.2f" % stats["seconds"])
        print("output          %s" % out)
    return stats


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build one preview site per verified lead.")
    ap.add_argument("--leads", default=os.path.join(HERE, "out", "leads.jsonl"), help="leads.jsonl from stage 2")
    ap.add_argument("--out", default=os.path.join(ROOT, "dist"), help="output folder (default dist/)")
    ap.add_argument("--state", help="folder with claimed.json, suppress.txt, overrides/ "
                    "(default: $FQ_STATE_DIR, else factory/state)")
    ap.add_argument("--config", default=os.path.join(HERE, "config.json"))
    ap.add_argument("--only-grade", choices=["A", "B"], help="build only leads of this grade")
    ap.add_argument("--country", choices=["US", "UK"], help="build only this country")
    ap.add_argument("--limit", type=int, help="stop after building this many sites")
    ap.add_argument("--no-samples", action="store_true",
                    help="leave out the invented sample sites (they are added only to the default leads file)")
    ap.add_argument("--make-samples", metavar="FILE",
                    help="write one invented lead per family and country to FILE, then exit")
    a = ap.parse_args(argv)
    if a.make_samples:
        rows = sample_leads()
        with open(a.make_samples, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print("%d sample leads written to %s" % (len(rows), a.make_samples))
        return 0
    if not os.path.exists(a.leads):
        print("No leads file at %s. Run stage 2 first, or pass --leads." % a.leads, file=sys.stderr)
        return 2
    default_leads = ap.get_default("leads")
    if os.path.abspath(a.leads) == os.path.abspath(default_leads) and not a.no_samples:
        # The live build also carries one invented sample site per trade and country, for the product page.
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as tmp:
            with open(a.leads, encoding="utf-8") as f:
                for line in f:
                    tmp.write(line if line.endswith("\n") else line + "\n")
            for r in sample_leads():
                tmp.write(json.dumps(r, ensure_ascii=False) + "\n")
        try:
            build(tmp.name, a.out, a.state, a.config, a.only_grade, a.country, a.limit)
        finally:
            os.unlink(tmp.name)
        return 0
    build(a.leads, a.out, a.state, a.config, a.only_grade, a.country, a.limit)
    return 0


if __name__ == "__main__":
    sys.exit(main())
