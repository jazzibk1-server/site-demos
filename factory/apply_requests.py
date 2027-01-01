#!/usr/bin/env python3
"""Stage 5 back office: turn owner requests and the subscriber list into factory/state/.

There is no server. Owners send requests from the claim, edit and remove pages as a POST to
config.request_endpoint, as a prefilled email or WhatsApp message, or as a code they paste into a reply.
The weekly session collects whatever arrived into a folder (default factory/data/inbox/, gitignored) and runs:

    python3 factory/apply_requests.py --requests factory/data/inbox --subscribers factory/data/subscribers.csv

then rebuilds the sites. Run it as often as you like: every step is idempotent.

Inputs
  --requests PATH     a file or a folder of files. Each file may hold JSON lines
                      {"type":"remove"|"claim"|"edit","id":...,"phone":...,"overrides":{...},"sale_id":...,
                       "email":...,"reply_to":...,"at":...}
                      and/or any text (a saved email, a WhatsApp export) containing request codes "FQ1.xxxx.yyyyyyyy".
  --subscribers PATH  CSV or JSON export of subscribers: id, site_id, email, status.
  --leads PATH        leads.jsonl (default factory/out/leads.jsonl when present): gives the phone for a removed id
                      and lets unknown ids be refused.
  --approve ID        let the waiting edit for a claimed site go live after you have checked it by hand.

What it writes (under --state, default factory/state/)
  suppress.txt        one Overture id or E.164 phone per line. Stage 2 rejects anything listed. Only ever grows.
  claimed.json        id -> {since, sale_id, email, status}. status is "active", "cancelled" or "removed".
  overrides/<id>.json the validated overrides for an ACTIVE claimed site, exactly what site.js gets as BIZ.overrides.
  pending/<id>.json   an edit that is valid but not trusted yet (see rule 3): {overrides, reply_to, at, why}.
  parked/<id>.json    the overrides of a site whose subscription ended, kept in case the owner comes back.
  waitlist.json       id -> {email, at}: owners who asked to be told when the plan opens.
  edit_log.json       id -> time of the newest edit handled, so re-reading an old inbox never rolls prices back.

Rules
  1. Removal always wins. A removed id goes into suppress.txt with its phone number, its overrides, pending edit
     and waitlist entry are deleted, and it can never be claimed or edited again. If it was claimed, the entry
     becomes {"status": "removed"} (email dropped) and the summary tells you to cancel and refund the sale.
  2. A site is claimed only by a sale: an active row in the subscriber export, or a "claim" request that carries a
     sale_id. A "claim" request with no sale_id is only a "tell me when it opens" note and goes to waitlist.json.
  3. Request codes are not signed (there is nowhere to keep a secret on a static site), so anyone could send an
     edit for any id. An edit therefore goes live only when the site is actively claimed AND the edit came from
     the email that claimed it (reply_to / the sender address). Every other valid edit waits in pending/ and is
     promoted automatically when a matching claim arrives, or by hand with --approve.
  4. A cancelled subscription returns the site to a preview: the strip, noindex and example prices come back and
     the owner's overrides move to parked/. It is NOT removed (the owner did not ask for that; removing is still
     one click) and its claimed.json entry stays with status "cancelled" so outreach can skip it. If they
     subscribe again the parked overrides are restored.
  5. Overrides are validated exactly as assets/owner.js validates them (same limits, same order, same error codes;
     tests/fixtures/override_cases.json is run against both).

Python standard library only.
"""
import argparse
import base64
import csv
import datetime
import json
import math
import os
import re
import sys
import unicodedata

# ------------------------------------------------------------------ shared rules (keep in step with assets/owner.js)

LIMITS = {
    "priceMax": 100000, "itemsMax": 20, "label": 60, "lede": 300,
    "headlineLines": 3, "headlineLine": 60, "areasMax": 10, "area": 40, "hours": 80, "email": 120,
}
KEYS = ["items", "minimumCharge", "areas", "headline", "lede", "hours", "email"]
ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{5,63}")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63})+")
PHONE_RE = re.compile(r"\+[1-9][0-9]{6,14}")
WS_RE = re.compile("[\t\n\x0b\x0c\r \u00a0]+")
CTRL_RE = re.compile("[\u0000-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]")
CODE_RE = re.compile(r"FQ1\.([A-Za-z0-9_\-\s]+)\.\s*((?:[0-9a-f]\s*){8})")

ACTIVE_STATUSES = {"active", "alive", "paid", "trialing", "pending_cancellation", "pending_failure", "past_due"}
ENDED_STATUSES = {"cancelled", "canceled", "ended", "expired", "failed_payment", "fixed_subscription_period_ended",
                  "refunded", "chargedback", "dead", "inactive"}


class Invalid(ValueError):
    """A value that breaks a rule. code and field match what owner.js returns."""

    def __init__(self, code, field=""):
        super().__init__("%s:%s" % (code, field) if field else code)
        self.code = code
        self.field = field


def fnv1a(s):
    """FNV-1a, 32 bit, over the UTF-8 bytes."""
    h = 0x811C9DC5
    for b in str(s).encode("utf-8"):
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return h


def lookup_shard(site_id):
    """Name of the lookup shard for an id: dist/lookup/<shard>.json, 4096 shards. The builder imports this."""
    return "%03x" % (fnv1a(site_id) & 0xFFF)


def check_text(v, max_len, allow_empty):
    if not isinstance(v, str):
        raise Invalid("type")
    if any(0xD800 <= ord(c) <= 0xDFFF for c in v):
        raise Invalid("chars")
    s = WS_RE.sub(" ", unicodedata.normalize("NFC", v)).strip(" ")
    if CTRL_RE.search(s):
        raise Invalid("chars")
    if "<" in s or ">" in s:
        raise Invalid("html")
    if "://" in s or "www." in s.lower():
        raise Invalid("link")
    if not s and not allow_empty:
        raise Invalid("empty")
    if len(s) > max_len:
        raise Invalid("long")
    return s


def check_price(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise Invalid("type")
    if v < 0 or v > LIMITS["priceMax"]:
        raise Invalid("range")
    cents = math.floor(v * 100 + 0.5)
    if abs(v * 100 - cents) > 1e-6:
        raise Invalid("decimals")
    return cents // 100 if cents % 100 == 0 else cents / 100


def check_email(v, allow_empty):
    s = check_text(v, LIMITS["email"], True)
    if not s:
        if allow_empty:
            return ""
        raise Invalid("empty")
    if not EMAIL_RE.fullmatch(s):
        raise Invalid("email")
    return s


def _at(field, fn, *args):
    try:
        return fn(*args)
    except Invalid as e:
        raise Invalid(e.code, field) from None


def validate_overrides(o, item_count=None):
    """Return a normalised copy of an overrides object, or raise Invalid(code, field)."""
    if not isinstance(o, dict):
        raise Invalid("type", "overrides")
    for k in sorted(o):
        if k not in KEYS:
            raise Invalid("unknown_key", k)
    out = {}
    if "items" in o:
        cap = min(item_count, LIMITS["itemsMax"]) if isinstance(item_count, int) else LIMITS["itemsMax"]
        if not isinstance(o["items"], list):
            raise Invalid("type", "items")
        if len(o["items"]) > cap:
            raise Invalid("count", "items")
        items = []
        for i, it in enumerate(o["items"]):
            row = {}
            if it is None:
                items.append(row)
                continue
            if not isinstance(it, dict):
                raise Invalid("type", "items[%d]" % i)
            for k in sorted(it):
                if k not in ("label", "price"):
                    raise Invalid("unknown_key", "items[%d].%s" % (i, k))
            if "label" in it:
                row["label"] = _at("items[%d].label" % i, check_text, it["label"], LIMITS["label"], False)
            if "price" in it:
                row["price"] = _at("items[%d].price" % i, check_price, it["price"])
            items.append(row)
        while items and not items[-1]:
            items.pop()
        if items:
            out["items"] = items
    if "minimumCharge" in o:
        out["minimumCharge"] = _at("minimumCharge", check_price, o["minimumCharge"])
    for key, each_max, lo, hi in (("areas", LIMITS["area"], 1, LIMITS["areasMax"]),
                                  ("headline", LIMITS["headlineLine"], 1, LIMITS["headlineLines"])):
        if key in o:
            if not isinstance(o[key], list):
                raise Invalid("type", key)
            if not lo <= len(o[key]) <= hi:
                raise Invalid("count", key)
            out[key] = [_at("%s[%d]" % (key, i), check_text, v, each_max, False) for i, v in enumerate(o[key])]
    if "lede" in o:
        out["lede"] = _at("lede", check_text, o["lede"], LIMITS["lede"], False)
    if "hours" in o:
        out["hours"] = _at("hours", check_text, o["hours"], LIMITS["hours"], True)
    if "email" in o:
        out["email"] = _at("email", check_email, o["email"], True)
    return out


def make_code(payload):
    """The same FQ1 code the pages make. The 8 hex digits are a checksum, not a signature."""
    body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("ascii")).decode("ascii").rstrip("=")
    return "FQ1.%s.%08x" % (body, fnv1a(body))


def read_codes(text):
    """Every valid request code found in a piece of text (an email, a chat export). Damaged codes are skipped."""
    text = re.sub(r"(?m)^[>\s]+", "", text)
    found = []
    for m in CODE_RE.finditer(text):
        body = re.sub(r"\s+", "", m.group(1))
        if "%08x" % fnv1a(body) != re.sub(r"\s+", "", m.group(2)):
            continue
        try:
            o = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            continue
        if isinstance(o, dict):
            found.append(o)
    return found


# ------------------------------------------------------------------ reading the inputs

def read_requests(path):
    """Return (requests, problems) from a file or a folder. A problem is a short string for the summary."""
    files = []
    if os.path.isdir(path):
        files = [os.path.join(path, n) for n in sorted(os.listdir(path))
                 if not n.startswith(".") and os.path.isfile(os.path.join(path, n))]
    elif os.path.isfile(path):
        files = [path]
    else:
        return [], ["%s: not found" % path]
    requests, problems = [], []
    for f in files:
        name = os.path.basename(f)
        try:
            with open(f, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError as e:
            problems.append("%s: %s" % (name, e))
            continue
        whole = None
        if text.lstrip().startswith("["):
            try:
                whole = json.loads(text)
            except ValueError:
                whole = None
        if isinstance(whole, list):
            for n, o in enumerate(whole, 1):
                if isinstance(o, dict):
                    requests.append(o)
                else:
                    problems.append("%s item %d: not a request object" % (name, n))
            continue
        loose = []
        for n, line in enumerate(text.splitlines(), 1):
            if line.lstrip().startswith("{"):
                try:
                    o = json.loads(line)
                except ValueError:
                    problems.append("%s line %d: not valid JSON" % (name, n))
                    continue
                if isinstance(o, dict):
                    requests.append(o)
            else:
                loose.append(line)
        requests.extend(read_codes("\n".join(loose)))
    return requests, problems


def _first(row, *names):
    for n in names:
        v = row.get(n)
        if isinstance(v, (str, int)) and not isinstance(v, bool) and str(v).strip():
            return str(v).strip()
    return ""


def read_subscribers(path):
    """Rows of {sale_id, site_id, email, status} from a CSV or JSON export. Column names are matched loosely."""
    with open(path, encoding="utf-8-sig", newline="") as fh:
        text = fh.read()
    rows = []
    if text.lstrip()[:1] in ("[", "{"):
        data = json.loads(text)
        if isinstance(data, dict):
            data = next((data[k] for k in ("subscribers", "subscriptions", "sales", "data") if isinstance(data.get(k), list)), [])
        rows = [r for r in data if isinstance(r, dict)]
    else:
        for r in csv.DictReader(text.splitlines()):
            rows.append({(k or "").strip().lower().replace(" ", "_"): v for k, v in r.items()})
    out = []
    for r in rows:
        site_id = _first(r, "site_id")
        for nest in ("url_params", "custom_fields"):
            if not site_id and isinstance(r.get(nest), dict):
                site_id = _first(r[nest], "site_id")
        status = _first(r, "status", "subscription_status").lower()
        if not status:
            status = "cancelled" if (r.get("ended_at") or r.get("cancelled_at") or r.get("cancelled") is True) else "active"
        out.append({"sale_id": _first(r, "id", "sale_id", "subscription_id"), "site_id": site_id,
                    "email": _first(r, "email", "purchase_email", "user_email"), "status": status})
    return out


def read_leads(path):
    """id -> E.164 phone, from leads.jsonl."""
    leads = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if isinstance(o, dict) and isinstance(o.get("id"), str):
                leads[o["id"]] = o.get("phone_e164") if isinstance(o.get("phone_e164"), str) else ""
    return leads


# ------------------------------------------------------------------ state on disk

def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def _dump(obj, sort=True):
    return json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=sort) + "\n"


def _load_json(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            o = json.load(fh)
        return o if isinstance(o, type(default)) else default
    except (OSError, ValueError):
        return default


class State:
    def __init__(self, folder):
        self.dir = folder
        self.suppress_lines = []
        try:
            with open(self._p("suppress.txt"), encoding="utf-8") as fh:
                self.suppress_lines = [ln.rstrip("\n") for ln in fh]
        except OSError:
            pass
        self.suppressed = {ln.strip() for ln in self.suppress_lines if ln.strip() and not ln.lstrip().startswith("#")}
        self.claimed = _load_json(self._p("claimed.json"), {})
        self.waitlist = _load_json(self._p("waitlist.json"), {})
        self.edit_log = _load_json(self._p("edit_log.json"), {})
        self.files = {}      # relative path -> text to write, or None to delete
        self.dirty = set()

    def _p(self, *parts):
        return os.path.join(self.dir, *parts)

    def suppress(self, value):
        if value in self.suppressed:
            return False
        self.suppressed.add(value)
        self.suppress_lines.append(value)
        self.dirty.add("suppress")
        return True

    def get(self, kind, site_id):
        rel = os.path.join(kind, site_id + ".json")
        if rel in self.files:
            return json.loads(self.files[rel]) if self.files[rel] is not None else None
        return _load_json(self._p(rel), {}) if os.path.isfile(self._p(rel)) else None

    def put(self, kind, site_id, obj):
        self.files[os.path.join(kind, site_id + ".json")] = _dump(obj, sort=False)

    def drop(self, kind, site_id):
        had = self.get(kind, site_id) is not None
        self.files[os.path.join(kind, site_id + ".json")] = None
        return had

    def ids(self, kind):
        seen = set()
        try:
            seen = {n[:-5] for n in os.listdir(self._p(kind)) if n.endswith(".json")}
        except OSError:
            pass
        for rel, text in self.files.items():
            k, n = os.path.split(rel)
            if k == kind:
                (seen.add if text is not None else seen.discard)(n[:-5])
        return sorted(seen)

    def save(self):
        if "suppress" in self.dirty:
            _write(self._p("suppress.txt"), "".join(ln + "\n" for ln in self.suppress_lines))
        _write(self._p("claimed.json"), _dump(self.claimed))
        for name, obj in (("waitlist.json", self.waitlist), ("edit_log.json", self.edit_log)):
            if obj or os.path.isfile(self._p(name)):
                _write(self._p(name), _dump(obj))
        for rel, text in self.files.items():
            if text is None:
                try:
                    os.remove(self._p(rel))
                except OSError:
                    pass
            else:
                _write(self._p(rel), text)


# ------------------------------------------------------------------ the run

def _email(v):
    try:
        return check_email(v, True).lower() if isinstance(v, str) else ""
    except Invalid:
        return ""


def apply(state, requests=(), subscribers=(), leads=None, today=None, approve=()):
    """Apply everything to a State (in memory; call state.save() afterwards). Returns the summary dict."""
    today = today or datetime.date.today().isoformat()
    s = {k: [] for k in ("removed", "phone_missing", "claimed", "reactivated", "cancelled", "edits_live",
                         "edits_waiting", "edits_refused", "edits_old", "waitlist", "unmatched_sales",
                         "refused", "attention")}
    s["requests_read"] = len(requests)
    s["subscribers_read"] = len(subscribers)

    good = []
    for r in requests:
        kind, site_id = r.get("type"), r.get("id")
        if kind not in ("remove", "claim", "edit"):
            s["refused"].append({"id": str(site_id)[:64], "why": "unknown request type"})
        elif not isinstance(site_id, str) or not ID_RE.fullmatch(site_id):
            s["refused"].append({"id": str(site_id)[:64], "why": "id is not a valid site id"})
        else:
            good.append(r)
    good.sort(key=lambda r: r["at"] if isinstance(r.get("at"), str) else "")

    # 1. removals first: they win over everything else in this run and every later one
    for r in good:
        if r["type"] != "remove":
            continue
        site_id = r["id"]
        if state.suppress(site_id):
            s["removed"].append(site_id)
        phones = [p for p in (r.get("phone"), (leads or {}).get(site_id)) if isinstance(p, str) and PHONE_RE.fullmatch(p)]
        for p in phones:
            state.suppress(p)
        if not phones and site_id not in s["phone_missing"]:
            s["phone_missing"].append(site_id)

    def known(site_id):
        return leads is None or site_id in leads

    def activate(site_id, sale_id, email):
        entry = state.claimed.get(site_id)
        if isinstance(entry, dict) and entry.get("status") == "active":
            entry["sale_id"] = sale_id or entry.get("sale_id", "")
            entry["email"] = email or entry.get("email", "")
            return
        came_back = isinstance(entry, dict) and entry.get("status") == "cancelled"
        state.claimed[site_id] = {"since": today, "sale_id": sale_id, "email": email, "status": "active"}
        parked = state.get("parked", site_id)
        if parked is not None:
            state.put("overrides", site_id, parked)
            state.drop("parked", site_id)
        s["reactivated" if came_back else "claimed"].append(site_id)

    # 2. the subscriber list decides who is claimed
    by_site = {}
    for row in subscribers:
        site_id = row.get("site_id", "")
        if not ID_RE.fullmatch(site_id) or not known(site_id):
            if row.get("status") in ACTIVE_STATUSES:
                s["unmatched_sales"].append(row.get("sale_id") or "(no sale id)")
            continue
        by_site.setdefault(site_id, []).append(row)
    for site_id, rows in sorted(by_site.items()):
        live = [r for r in rows if r["status"] in ACTIVE_STATUSES]
        ended = [r for r in rows if r["status"] in ENDED_STATUSES]
        if site_id in state.suppressed:
            for r in live:
                s["attention"].append("Sale %s is still paying for removed site %s: cancel it and refund the owner."
                                      % (r["sale_id"] or "(no sale id)", site_id))
            continue
        if live:
            activate(site_id, live[-1]["sale_id"], _email(live[-1]["email"]))
        elif ended:
            entry = state.claimed.get(site_id)
            if isinstance(entry, dict) and entry.get("status") == "active":
                entry["status"] = "cancelled"
                entry["ended"] = today
                current = state.get("overrides", site_id)
                if current is not None:
                    state.put("parked", site_id, current)
                    state.drop("overrides", site_id)
                s["cancelled"].append(site_id)
        else:
            s["attention"].append("Site %s: subscriber status %r is not one this script knows; left as it was."
                                  % (site_id, rows[-1]["status"]))

    # 3. claim requests: a sale claims the site, anything else is only "tell me when it opens"
    for r in good:
        if r["type"] != "claim":
            continue
        site_id = r["id"]
        if site_id in state.suppressed:
            s["refused"].append({"id": site_id, "why": "claim for a removed site"})
        elif not known(site_id):
            s["refused"].append({"id": site_id, "why": "claim for an id that is not in leads"})
        elif isinstance(r.get("sale_id"), str) and r["sale_id"].strip():
            activate(site_id, r["sale_id"].strip()[:80], _email(r.get("email")))
        else:
            state.waitlist[site_id] = {"email": _email(r.get("email") or r.get("reply_to")),
                                       "at": r["at"] if isinstance(r.get("at"), str) else today}
            if site_id not in s["waitlist"]:
                s["waitlist"].append(site_id)

    # 4. edits, oldest first so the newest one is what stays. Every valid edit is parked in pending/ first.
    for r in good:
        if r["type"] != "edit":
            continue
        site_id = r["id"]
        dated = isinstance(r.get("at"), str) and bool(r["at"])
        when = r["at"] if dated else today
        if site_id in state.suppressed:
            s["edits_refused"].append({"id": site_id, "why": "site has been removed"})
            continue
        if not known(site_id):
            s["edits_refused"].append({"id": site_id, "why": "id is not in leads"})
            continue
        try:
            clean = validate_overrides(r.get("overrides"))
        except Invalid as e:
            s["edits_refused"].append({"id": site_id, "why": "%s at %s" % (e.code, e.field or "?")})
            continue
        last = str(state.edit_log.get(site_id, ""))
        if dated and when == last:
            continue                                # this very edit was handled in an earlier run
        if when < last:
            s["edits_old"].append(site_id)
            continue
        state.edit_log[site_id] = when
        sender = _email(r.get("reply_to") or r.get("email") or r.get("from"))
        state.put("pending", site_id, {"overrides": clean, "reply_to": sender, "at": when})

    # 5. a waiting edit goes live when the site is actively claimed and the edit came from the claiming email,
    #    or when the owner of FairQuote has checked it and passed --approve
    def distrust(site_id, sender):
        entry = state.claimed.get(site_id)
        if not isinstance(entry, dict) or entry.get("status") != "active":
            return "site is not claimed"
        if site_id in approve:
            return ""
        if not sender:
            return "no sender email to check against the claim"
        if sender != (entry.get("email") or "").lower():
            return "sender is not the email that claimed the site"
        return ""

    for site_id in approve:
        if state.get("pending", site_id) is None:
            s["attention"].append("--approve %s: there is no waiting edit for that id." % site_id)
    for site_id in state.ids("pending"):
        if site_id in state.suppressed:
            continue
        waiting = state.get("pending", site_id) or {}
        why = distrust(site_id, str(waiting.get("reply_to") or "").lower())
        if why:
            if waiting.get("why") != why:
                waiting["why"] = why
                state.put("pending", site_id, waiting)
            s["edits_waiting"].append({"id": site_id, "why": why})
            continue
        state.drop("pending", site_id)
        try:
            clean = validate_overrides(waiting.get("overrides"))
        except Invalid as e:
            s["edits_refused"].append({"id": site_id, "why": "%s at %s" % (e.code, e.field or "?")})
            continue
        if clean:
            state.put("overrides", site_id, clean)
        else:
            state.drop("overrides", site_id)   # an empty edit means "back to the site's own values"
        s["edits_live"].append(site_id)

    # 6. removal wins: sweep every suppressed id, whenever it was suppressed
    for site_id in sorted(v for v in state.suppressed if ID_RE.fullmatch(v)):
        for kind in ("overrides", "pending", "parked"):
            if state.get(kind, site_id) is not None:
                state.drop(kind, site_id)
        state.waitlist.pop(site_id, None)
        state.edit_log.pop(site_id, None)
        entry = state.claimed.get(site_id)
        if isinstance(entry, dict) and entry.get("status") != "removed":
            if entry.get("status") == "active":
                s["attention"].append("Removed site %s was claimed: cancel sale %s and refund the owner."
                                      % (site_id, entry.get("sale_id") or "(no sale id)"))
            state.claimed[site_id] = {"since": entry.get("since", ""), "sale_id": entry.get("sale_id", ""),
                                      "status": "removed", "removed": today}
    for key in ("claimed", "reactivated", "edits_live", "waitlist"):
        s[key] = [i for i in s[key] if i not in state.suppressed]
    s["edits_waiting"] = [x for x in s["edits_waiting"] if x["id"] not in state.suppressed]
    for site_id in s["phone_missing"]:
        s["attention"].append("Removed site %s: no phone number found. Add its +E.164 number to suppress.txt by hand."
                              % site_id)
    return s


def summary_text(s):
    def ids(key):
        v = s[key]
        return "%d%s" % (len(v), (" (" + ", ".join(x if isinstance(x, str) else x["id"] for x in v) + ")") if v else "")
    lines = [
        "Requests read: %d    Subscriber rows read: %d" % (s["requests_read"], s["subscribers_read"]),
        "Removed and suppressed:   " + ids("removed"),
        "Newly claimed:            " + ids("claimed"),
        "Claimed again:            " + ids("reactivated"),
        "Cancelled, back to preview: " + ids("cancelled"),
        "Edits now live:           " + ids("edits_live"),
        "Edits waiting:            " + ids("edits_waiting"),
        "Edits refused:            " + ids("edits_refused"),
        "Edits older than one already handled: " + ids("edits_old"),
        "Asked to be told when the plan opens: " + ids("waitlist"),
        "Active sales with no matching site:   %d%s" % (len(s["unmatched_sales"]),
                                                       (" (" + ", ".join(s["unmatched_sales"]) + ")") if s["unmatched_sales"] else ""),
    ]
    for x in s["edits_waiting"]:
        lines.append("  waiting %s: %s (check it, then --approve %s)" % (x["id"], x["why"], x["id"]))
    for x in s["edits_refused"] + s["refused"]:
        lines.append("  refused %s: %s" % (x["id"], x["why"]))
    if s["attention"]:
        lines.append("NEEDS YOU:")
        lines.extend("  - " + a for a in s["attention"])
    return "\n".join(lines)


def main(argv=None):
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser(description="Apply owner requests and the subscriber list to factory/state/.")
    ap.add_argument("--requests", action="append", default=[], help="file or folder of requests (repeatable)")
    ap.add_argument("--subscribers", help="CSV or JSON export: id, site_id, email, status")
    ap.add_argument("--leads", help="leads.jsonl (default factory/out/leads.jsonl if it exists)")
    ap.add_argument("--state", default=os.environ.get("FQ_STATE_DIR") or os.path.join(here, "state"),
                    help="state folder (default $FQ_STATE_DIR, else factory/state)")
    ap.add_argument("--approve", action="append", default=[], metavar="ID", help="let this claimed site's waiting edit go live")
    ap.add_argument("--today", help="YYYY-MM-DD, for tests")
    ap.add_argument("--dry-run", action="store_true", help="print the summary and write nothing")
    ap.add_argument("--json", action="store_true", help="print the summary as JSON")
    a = ap.parse_args(argv)

    paths = a.requests
    default_inbox = os.path.join(here, "data", "inbox")
    if not paths and os.path.isdir(default_inbox):
        paths = [default_inbox]
    requests, problems = [], []
    for p in paths:
        got, bad = read_requests(p)
        requests.extend(got)
        problems.extend(bad)
    try:
        subscribers = read_subscribers(a.subscribers) if a.subscribers else []
    except (OSError, ValueError) as e:
        print("Cannot read subscribers file: %s" % e, file=sys.stderr)
        return 2
    leads_path = a.leads or os.path.join(here, "out", "leads.jsonl")
    leads = None
    if os.path.isfile(leads_path):
        leads = read_leads(leads_path)
    elif a.leads:
        print("Cannot read leads file: %s" % a.leads, file=sys.stderr)
        return 2

    state = State(a.state)
    s = apply(state, requests, subscribers, leads, a.today, a.approve)
    s["attention"] = ["Could not read: " + p for p in problems] + s["attention"]
    if leads is None:
        s["attention"].append("No leads.jsonl found: ids could not be checked and phones for removals could not be looked up.")
    if not a.dry_run:
        state.save()
    print(json.dumps(s, indent=2) if a.json else summary_text(s))
    if a.dry_run:
        print("(dry run: nothing written)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
