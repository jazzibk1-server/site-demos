"""Rules of the outreach queue (stage 6). Every business here is invented; phones are 555-01xx.
Run: python3 -m pytest tests/test_outreach.py   (or python3 -m unittest tests/test_outreach.py)"""
import contextlib, csv, datetime, importlib.util, io, json, os, re, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("outreach", os.path.join(ROOT, "factory", "outreach.py"))
o = importlib.util.module_from_spec(spec)
spec.loader.exec_module(o)

FIXTURES = os.path.join(ROOT, "tests", "fixtures", "leads.jsonl")
TEMPLATES = o.load_templates(os.path.join(ROOT, "factory", "templates"))
DAY = datetime.date(2027, 1, 4)
CAPS = {"email": 30, "page": 20, "call": 20, "post": 20}
FB = "https://www.facebook.com/inventedpage"


def cfg(**over):
    """A fully set-up owner config; pass key="" to unset one."""
    c = {"base_url": "https://sites.example.com", "brand": "FairQuote Sites", "price": "19",
         "contact_email": "owner@example.net", "sender_name": "Sam Placeholder",
         "postal_address": "Example House, 1 Sample Road, Testville 00000, Pakistan", "uk_page_messages": False}
    c.update(over)
    return c


def lead(n=1, country="US", name=None, email=None, socials=(), grade="A", **over):
    us = country == "US"
    d = {"id": f"00000000-0000-4000-8000-{n:012d}", "name": name or f"Invented Trade {n}", "country": country,
         "phone_e164": ("+1937555" if us else "+441632555") + f"{100 + n:04d}"[-4:],
         "phone_display": f"(937) 555-{100 + n:04d}" if us else f"01632 555{100 + n:04d}",
         "phone_kind": "unknown" if us else "landline", "locality": "Dayton" if us else "Hull",
         "region": "OH" if us else "", "email": email, "socials": list(socials), "confidence": 0.9,
         "grade": grade, "path": ("us/oh/dayton" if us else "uk/hull") + f"/invented-trade-{n}"}
    d.update(over)
    return d


def queue(leads, config=None, caps=None, **kw):
    return o.build_queue(leads, config or cfg(), TEMPLATES, DAY, caps or CAPS, **kw)


def channel(l, config=None, screened=None):
    return o.choose_channel(l, config or cfg(), screened)["channel"]


class Detection(unittest.TestCase):
    def test_uk_company_names(self):
        for name in ("Demo Cleaning Ltd", "Demo Cleaning LTD.", "Demo Cleaning Limited", "Demo Gardens LLP",
                     "Demo Gardens L.L.P.", "Demo Waste plc", "Demo Cleaning Ltd (Hull)", "Demo Wash, Ltd"):
            self.assertTrue(o.is_uk_corporate(name), name)

    def test_uk_sole_trader_names(self):
        for name in ("Test Garden Services", "Limited Edition Cleaning", "Unlimited Sparkle", "Dave and Sons",
                     "Test & Co", "Test Partners LP", "Ltd Test Gardens", "Altd", ""):
            self.assertFalse(o.is_uk_corporate(name), name)

    def test_page_url(self):
        self.assertEqual(o.page_url([FB]), FB)
        self.assertEqual(o.page_url(["https://m.facebook.com/inventedpage"]), "https://m.facebook.com/inventedpage")
        self.assertEqual(o.page_url(["facebook.com/inventedpage"]), "https://facebook.com/inventedpage")
        self.assertEqual(o.page_url(["https://www.instagram.com/invented", FB]), FB)  # Facebook wins
        self.assertEqual(o.page_url(["https://www.instagram.com/invented"]), "https://www.instagram.com/invented")
        for bad in ("https://twitter.com/x", "https://www.facebook.com/groups/123", "https://www.facebook.com/",
                    "javascript:alert(1)", "https://facebook.com@evil.example/x", "https://notfacebook.com/x", 7):
            self.assertEqual(o.page_url([bad]), "", bad)
        self.assertEqual(o.page_url(None), "")

    def test_email_syntax(self):
        self.assertEqual(o.valid_email(" owner@example.com "), "owner@example.com")
        for bad in (None, "", "owner", "owner@example", "a b@example.com", "a@b..com", "x@example.com\nBcc: y@example.com"):
            self.assertEqual(o.valid_email(bad), "", bad)


class ChannelRules(unittest.TestCase):
    def test_us_email(self):
        c = o.choose_channel(lead(email="owner@example.com", socials=[FB]), cfg())
        self.assertEqual((c["channel"], c["to"]), ("email", "owner@example.com"))
        self.assertIn("CAN-SPAM", c["reason"])

    def test_us_bad_email_falls_back_to_page(self):
        c = o.choose_channel(lead(email="not an email", socials=[FB]), cfg())
        self.assertEqual((c["channel"], c["to"]), ("page", FB))
        self.assertIn("Never text", c["reason"])

    def test_us_instagram_page(self):
        self.assertEqual(channel(lead(socials=["https://www.instagram.com/invented"])), "page")

    def test_us_phone_only_is_a_hand_call(self):
        c = o.choose_channel(lead(), cfg())
        self.assertEqual((c["channel"], c["to"]), ("call", "(937) 555-0101"))
        for need in ("by hand", "never a text", "first no", "Post"):
            self.assertIn(need, c["reason"])

    def test_us_other_social_is_not_a_page(self):
        self.assertEqual(channel(lead(socials=["https://twitter.com/invented"])), "call")

    def test_uk_company_with_email(self):
        c = o.choose_channel(lead(country="UK", name="Demo Wash Ltd", email="hello@example.org"), cfg())
        self.assertEqual(c["channel"], "email")
        self.assertIn("PECR", c["reason"])

    def test_uk_company_without_email_is_post(self):
        self.assertEqual(channel(lead(country="UK", name="Demo Wash Ltd")), "post")
        self.assertEqual(channel(lead(country="UK", name="Demo Wash Ltd", socials=[FB])), "post")

    def test_uk_company_page_needs_the_setting(self):
        self.assertEqual(channel(lead(country="UK", name="Demo Wash Ltd", socials=[FB]), cfg(uk_page_messages=True)),
                         "page")

    def test_uk_sole_trader_is_never_emailed(self):
        for extra in ({}, {"uk_page_messages": True}):
            l = lead(country="UK", name="Test Garden Services", email="dave@example.com")
            self.assertEqual(channel(l, cfg(**extra)), "post")
        c = o.choose_channel(lead(country="UK", email="dave@example.com"), cfg())
        for need in ("sole trader", "PECR", "Post only"):
            self.assertIn(need, c["reason"])

    def test_uk_sole_trader_page_is_opt_in(self):
        l = lead(country="UK", name="Test Garden Services", email="dave@example.com", socials=[FB])
        self.assertEqual(channel(l), "post")
        c = o.choose_channel(l, cfg(uk_page_messages=True))
        self.assertEqual((c["channel"], c["to"]), ("page", FB))
        self.assertIn("cautious reading", c["reason"])
        self.assertIn("consent", c["reason"])

    def test_uk_call_only_after_screening(self):
        l = lead(country="UK")
        self.assertEqual(channel(l), "post")
        c = o.choose_channel(l, cfg(), {l["phone_e164"]: "2027-01-02"})
        self.assertEqual(c["channel"], "call")
        self.assertIn("TPS and CTPS on 2027-01-02", c["reason"])
        self.assertEqual(channel(l, cfg(), {"+4416325550199": "2027-01-02"}), "post")

    def test_screening_file_expires(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "uk_screened.txt")
            with open(p, "w") as f:
                f.write("# phone date\n+4416325550101 2027-01-02\n+4416325550102 2026-11-30\n+4416325550103\n"
                        "+4416325550104 2027-02-01\nnot-a-phone 2027-01-02\n")
            self.assertEqual(o.load_screened(p, DAY), {"+4416325550101": "2027-01-02"})
            self.assertEqual(o.load_screened(os.path.join(d, "missing.txt"), DAY), {})

    def test_other_country_is_not_contacted(self):
        self.assertIsNone(channel(lead(country="CA", email="owner@example.com")))
        rows, stats = queue([lead(country="CA", email="owner@example.com")], countries=("US", "UK", "CA"))
        self.assertEqual(rows, [])
        self.assertEqual(stats["CA"]["excluded"], {"no lawful channel": 1})

    def test_no_text_or_whatsapp_channel_exists(self):
        seen = set()
        for country in ("US", "UK"):
            for name in ("Test Trade", "Test Trade Ltd"):
                for email in (None, "owner@example.com"):
                    for socials in ([], [FB]):
                        for kind in ("mobile", "landline", "unknown"):
                            for flag in (False, True):
                                l = lead(country=country, name=name, email=email, socials=socials, phone_kind=kind)
                                seen.add(channel(l, cfg(uk_page_messages=flag), {l["phone_e164"]: "2027-01-02"}))
                                seen.add(channel(l, cfg(uk_page_messages=flag)))
        self.assertEqual(seen, {"email", "page", "call", "post"})


class Blocking(unittest.TestCase):
    LEADS = [lead(1, email="owner@example.com"), lead(2, socials=[FB]), lead(3),
             lead(4, country="UK", name="Demo Wash Ltd", email="hello@example.org"), lead(5, country="UK")]

    def by_channel(self, rows):
        return {r["id"][-1]: (r["channel"], r["status"], r["sendable"]) for r in rows}

    def test_all_set(self):
        rows, stats = queue(self.LEADS)
        self.assertEqual(self.by_channel(rows), {
            "1": ("email", "ready", "yes"), "2": ("page", "ready", "yes"), "3": ("call", "ready", "yes"),
            "4": ("email", "ready", "yes"), "5": ("post", "costs_money", "no")})
        self.assertEqual(stats["US"]["sendable"], {"email": 1, "page": 1, "call": 1, "post": 0})
        self.assertEqual(stats["UK"]["sendable"], {"email": 1, "page": 0, "call": 0, "post": 0})
        self.assertEqual(stats["UK"]["costs_money"], 1)
        self.assertIn("costs money, owner decides", [r for r in rows if r["channel"] == "post"][0]["note"])

    def test_email_blocked_without_address_or_reply_email(self):
        for missing in ({"postal_address": ""}, {"contact_email": ""}, {"postal_address": "", "contact_email": ""}):
            rows, stats = queue(self.LEADS, cfg(**missing))
            got = self.by_channel(rows)
            self.assertEqual(got["1"], ("email", "blocked", "no"), missing)
            self.assertEqual(got["4"], ("email", "blocked", "no"), missing)
            self.assertEqual(got["2"], ("page", "ready", "yes"))
            self.assertEqual(got["3"], ("call", "ready", "yes"))
            self.assertEqual(stats["US"]["queued"]["email"], 1)       # produced...
            self.assertEqual(stats["US"]["sendable"]["email"], 0)     # ...but not counted as sendable
            self.assertEqual(stats["US"]["blocked"] + stats["UK"]["blocked"], 2)
            for r in rows:
                if r["channel"] == "email":
                    self.assertEqual(r["note"], "blocked until address and reply email are set")

    def test_everything_blocked_without_base_url(self):
        rows, stats = queue(self.LEADS, cfg(base_url=""))
        self.assertEqual({r["status"] for r in rows}, {"blocked"})
        self.assertEqual(sum(sum(s["sendable"].values()) for s in stats.values()), 0)
        self.assertTrue(all("base_url" in r["note"] and r["preview_url"] == "" for r in rows))

    def test_config_loading_degrades(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "config.json")
            with open(p, "w") as f:
                json.dump({"base_url": "sites.example.com/", "contact_email": "nope", "price_month_usd": 19,
                           "uk_page_messages": "yes"}, f)
            c = o.load_config(p)
            self.assertEqual((c["base_url"], c["contact_email"], c["price"], c["uk_page_messages"]),
                             ("", "", "19", False))
            with open(p, "w") as f:
                json.dump({"base_url": "https://sites.example.com/", "uk_page_messages": True}, f)
            c = o.load_config(p)
            self.assertEqual((c["base_url"], c["uk_page_messages"]), ("https://sites.example.com", True))
        committed = o.load_config(os.path.join(ROOT, "factory", "config.json"))
        self.assertFalse(committed["uk_page_messages"])


class Exclusions(unittest.TestCase):
    def test_suppressed_by_id_and_by_phone(self):
        a, b, c = lead(1), lead(2), lead(3)
        rows, stats = queue([a, b, c], suppress={a["id"], b["phone_e164"]})
        self.assertEqual([r["id"] for r in rows], [c["id"]])
        self.assertEqual(stats["US"]["excluded"], {"suppressed": 2})

    def test_suppress_file_format(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "suppress.txt")
            with open(p, "w") as f:
                f.write("\n# note\n00000000-0000-4000-8000-00000000000A\n+1 (937) 555-0102\n")
            self.assertEqual(o.load_suppress(p), {"00000000-0000-4000-8000-00000000000a", "+19375550102"})
            self.assertEqual(o.load_suppress(os.path.join(d, "none.txt")), set())

    def test_claimed_in_every_shape(self):
        a, b = lead(1), lead(2)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "claimed.json")
            for shape in ({a["id"]: {"since": "2027-01-01"}}, [a["id"]], [{"id": a["id"]}]):
                with open(p, "w") as f:
                    json.dump(shape, f)
                rows, stats = queue([a, b], claimed=o.load_claimed(p))
                self.assertEqual([r["id"] for r in rows], [b["id"]])
                self.assertEqual(stats["US"]["excluded"], {"claimed": 1})
            self.assertEqual(o.load_claimed(os.path.join(d, "none.json")), set())

    def test_contacted_are_never_queued_again(self):
        a, b = lead(1), lead(2)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "contacted.jsonl")
            with open(p, "w") as f:
                f.write(json.dumps({"id": a["id"], "date": "2027-01-02", "channel": "call", "template": "call_1"}) + "\n")
            rows, stats = queue([a, b], contacted=o.load_contacted(p))
        self.assertEqual([r["id"] for r in rows], [b["id"]])
        self.assertEqual(stats["US"]["excluded"], {"already contacted": 1})

    def test_shared_contact_point_is_not_contacted_twice(self):
        a = lead(1, email="shared@example.com")
        b = lead(2, email="Shared@example.com")
        c = lead(3, socials=[FB])
        d = lead(4, socials=[FB.replace("www.", "WWW.")])
        rows, _ = queue([a, b, c, d])
        self.assertEqual(sorted(r["id"] for r in rows), [a["id"], c["id"]])
        rows, _ = queue([a, b, c, d], contacted={a["id"]}, claimed={c["id"]})
        self.assertEqual(rows, [])
        rows, _ = queue([a, a])
        self.assertEqual(len(rows), 1)

    def test_bad_records_are_left_out(self):
        bad = [lead(1, path="../../etc"), lead(2, id="x y"), lead(3, name="  "), lead(4, grade="C"),
               lead(5, path="US/Upper")]
        rows, stats = queue(bad)
        self.assertEqual(rows, [])
        self.assertEqual(stats["US"]["excluded"], {"bad record": 5})

    def test_only_built_sites_when_the_index_is_known(self):
        a, b = lead(1), lead(2)
        rows, stats = queue([a, b], built={a["id"]})
        self.assertEqual([r["id"] for r in rows], [a["id"]])
        self.assertEqual(stats["US"]["excluded"], {"site not built yet": 1})


class CapsAndOrder(unittest.TestCase):
    def test_each_cap(self):
        leads = [lead(n, email=f"o{n}@example.com") for n in range(1, 6)]
        leads += [lead(n, socials=[f"{FB}{n}"]) for n in range(6, 11)]
        leads += [lead(n) for n in range(11, 16)]
        leads += [lead(n, country="UK") for n in range(16, 21)]
        rows, stats = queue(leads, caps={"email": 2, "page": 3, "call": 1, "post": 4})
        count = lambda ch: sum(r["channel"] == ch for r in rows)
        self.assertEqual([count(c) for c in o.CHANNELS], [2, 3, 1, 4])
        self.assertEqual(stats["US"]["eligible"], {"email": 5, "page": 5, "call": 5, "post": 0})
        self.assertEqual(stats["UK"]["eligible"]["post"], 5)
        rows, _ = queue(leads, caps={"email": 0, "page": 0, "call": 0, "post": 0})
        self.assertEqual(rows, [])

    def test_email_cap_is_for_the_whole_day_across_countries(self):
        leads = [lead(n, email=f"o{n}@example.com") for n in range(1, 4)]
        leads += [lead(n, country="UK", name=f"Demo {n} Ltd", email=f"c{n}@example.org") for n in range(4, 7)]
        rows, _ = queue(leads, caps={"email": 4, "page": 0, "call": 0, "post": 0})
        self.assertEqual(len(rows), 4)
        self.assertEqual({r["channel"] for r in rows}, {"email"})

    def test_best_leads_first(self):
        leads = [lead(1, grade="B", email="b@example.com", updated="2026-12-30"),
                 lead(2, grade="A", confidence=0.7),
                 lead(3, grade="A", email="old@example.com", updated="2025-01-01"),
                 lead(4, grade="A", email="new@example.com", updated="2026-12-01T10:00:00Z"),
                 lead(5, grade="A", email="undated@example.com"),
                 lead(6, grade="A", confidence=0.95)]
        self.assertEqual([l["id"][-1] for l in sorted(leads, key=o.rank_key)], ["4", "3", "5", "6", "2", "1"])
        rows, _ = queue(leads, caps={"email": 2, "page": 0, "call": 1, "post": 0})
        self.assertEqual([r["id"][-1] for r in rows], ["4", "3", "6"])
        self.assertEqual([r["rank"] for r in rows], [1, 2, 3])

    def test_warm_up_ramp(self):
        start = datetime.date(2027, 1, 4)
        cap = lambda days, c=30: o.email_cap_for(start + datetime.timedelta(days=days), c, start)
        self.assertEqual([cap(0), cap(6), cap(7), cap(13), cap(14), cap(20), cap(21), cap(400)],
                         [10, 10, 15, 15, 20, 20, 30, 30])
        self.assertEqual(cap(-1), 0)
        self.assertEqual(cap(3, 5), 5)
        self.assertEqual(o.email_cap_for(start, 30, None), 30)


class Messages(unittest.TestCase):
    SAMPLES = [lead(1, name="Example Lawn Co.", email="owner@example.com"),
               lead(2, name="A Rather Long Invented Pressure Washing Name", email="owner@example.com"),
               lead(3, country="UK", name="Demo Exterior Cleaning Ltd", email="hello@example.org")]

    def rendered(self, ch):
        for tpl in TEMPLATES[ch]:
            for l in self.SAMPLES:
                yield tpl[0], l, o.render(tpl, l, cfg())

    def test_variant_counts(self):
        self.assertEqual({c: len(TEMPLATES[c]) for c in o.CHANNELS}, {"email": 3, "page": 3, "call": 1, "post": 1})

    def test_word_limits(self):
        for name, l, (_, subject, body) in self.rendered("email"):
            self.assertLess(o.words(body), 100, name)   # room for the line naming the jobs priced
            self.assertLess(o.words(subject) - o.words(l["name"]), 11, name)   # a short subject around the name
        for name, _, (_, _, body) in self.rendered("page"):
            self.assertLess(o.words(body), 60, name)
        for name, _, (_, _, body) in self.rendered("post"):
            self.assertLess(o.words(body), 100, name)

    def test_call_script_is_about_thirty_seconds(self):
        for name, _, (_, _, body) in self.rendered("call"):
            spoken = " ".join(ln for ln in body.splitlines() if ln and not ln.startswith("["))
            self.assertLess(o.words(spoken), 90, name)      # 30 to 35 seconds at a calm 150 to 170 words a minute
            self.assertIn("sales call", spoken)
            self.assertIn("never contact you again", body)

    def test_every_message_says_the_required_things(self):
        for ch in o.CHANNELS:
            for name, l, (_, subject, body) in self.rendered(ch):
                text = body.lower()
                self.assertIn("sam placeholder from fairquote sites", text, name)         # who is writing
                self.assertIn(l["name"].lower(), (subject + " " + body).lower(), name)
                self.assertRegex(text, r"did not ask|without being asked|nobody asked|unasked", name)
                self.assertRegex(text, r"\bfree\b", name)
                self.assertRegex(text, r"\bexamples?\b", name)
                price = "us$19 a month" if l["country"] == "UK" else "$19 a month"
                self.assertIn(price, text, name)
                self.assertIn("one click", text, name)
                self.assertRegex(text, r"never (contact|message|hear)", name)
                self.assertIn(f"https://sites.example.com/{l['path']}/", body, name)
                if ch in ("email", "page"):
                    self.assertIn(f"https://sites.example.com/remove/?id={l['id']}", body, name)
                else:
                    self.assertIn("remove link", text, name)
                self.assertNotRegex(subject + body, r"[{}]", name)                         # nothing left unfilled

    def test_email_has_the_can_spam_block(self):
        for name, _, (_, subject, body) in self.rendered("email"):
            self.assertIn("Example House, 1 Sample Road, Testville 00000, Pakistan", body, name)
            self.assertIn("owner@example.net", body, name)
            self.assertIn("dvertisement", body, name)
            self.assertTrue(subject, name)

    def test_nothing_deceptive(self):
        for ch in o.CHANNELS:
            for name, _, (_, subject, body) in self.rendered(ch):
                self.assertNotRegex(subject, r"(?i)^\s*(re|fw|fwd)\s*:", name)
                self.assertIsNone(o.URGENCY.search(subject + " " + body), name)
                self.assertNotRegex(body, r"(?i)\b(sms|whatsapp)\b", name)
                self.assertNotRegex(body, r"(?i)i am a customer|as a customer|i was looking for|your prices are", name)

    def test_template_checker_catches_each_fault(self):
        name, subject, body = TEMPLATES["email"][0]
        self.assertEqual(o.template_problems("email", subject, body), [])
        faults = [("Re: your website", body), ("FWD: hello", body), ("", body),
                  (subject, body.replace("{remove_url}", "")), (subject, body.replace("{postal_address}", "")),
                  (subject, body.replace("{contact_email}", "")), (subject, body.replace("{who}", "A friend")),
                  (subject, body.replace("examples", "real")), (subject, body.replace("{price} a month", "cheap")),
                  (subject, body.replace("free", "open")), (subject, body.replace("You did not ask for this: ", "")),
                  (subject, body.replace("never contact", "rarely contact")),
                  (subject, body.replace("Advertisement from", "From")),
                  (subject, body + "\nLast chance, act now!"), (subject + " - offer expires Friday", body)]
        for s, b in faults:
            self.assertTrue(o.template_problems("email", s, b), (s, b[-40:]))
        self.assertTrue(o.template_problems("post", "", TEMPLATES["post"][0][2].replace("remove link", "button")))

    def test_bad_template_folder_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                o.load_templates(d)
            with open(os.path.join(d, "email_1.txt"), "w") as f:
                f.write("Subject: Re: hello\n\nBuy now")
            with self.assertRaises(ValueError):
                o.load_templates(d)

    def test_same_lead_always_gets_the_same_variant(self):
        picks = {o.pick_template(TEMPLATES, "email", lead(n)["id"])[0] for n in range(1, 40)}
        self.assertEqual(picks, {"email_1", "email_2", "email_3"})
        self.assertEqual(o.pick_template(TEMPLATES, "email", "abc"), o.pick_template(TEMPLATES, "email", "abc"))

    def test_placeholders_when_config_is_empty(self):
        empty = cfg(base_url="", contact_email="", postal_address="", sender_name="")
        _, _, body = o.render(TEMPLATES["email"][0], lead(1), empty)
        for marker in ("[preview link: set base_url]", "[your postal address]", "[your reply email]",
                       "This is FairQuote Sites."):
            self.assertIn(marker, body)

    def test_odd_names_cannot_break_a_message(self):
        l = lead(1, name="Test {who}\n{0} & Sons", email="owner@example.com")
        _, subject, body = o.render(TEMPLATES["email"][0], l, cfg())
        self.assertIn("Test {who} {0} & Sons", body)
        self.assertNotIn("\n", subject)


class Output(unittest.TestCase):
    def run_cli(self, d, *extra, config=None, leads=FIXTURES):
        p = os.path.join(d, "config.json")
        if config is not None:
            with open(p, "w") as f:
                json.dump(config, f)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = o.main(["--date", "2027-01-04", "--leads", leads, "--state", os.path.join(d, "state"),
                           "--out", os.path.join(d, "q"), "--config", p, "--index", os.path.join(d, "index.json"),
                           *extra])
        return code, out.getvalue()

    def read(self, d, country, date="2027-01-04"):
        with open(os.path.join(d, "q", f"{date}-{country}.csv"), newline="") as f:
            return list(csv.DictReader(f))

    def sendable(self, d):
        rows = self.read(d, "US") + self.read(d, "UK")
        return sum(r["sendable"] == "yes" for r in rows), len(rows)

    FULL = {"base_url": "https://sites.example.com", "contact_email": "owner@example.net", "price_month_usd": 19,
            "postal_address": "Example House, 1 Sample Road, Testville 00000, Pakistan", "sender_name": "Sam Placeholder"}

    def test_fixture_share_sendable_in_each_config_state(self):
        with open(os.path.join(ROOT, "factory", "config.json")) as f:
            committed = json.load(f)
        states = [(committed, (0, 5)),                                                   # as committed
                  ({"base_url": "https://sites.example.com"}, (2, 5)),                   # two hand calls
                  (self.FULL, (4, 5)),                                                   # plus two emails
                  (dict(self.FULL, uk_page_messages=True), (5, 5))]                      # plus one UK page message
        for config, want in states:
            if config is committed and (committed.get("base_url") or committed.get("contact_email")):
                continue        # the owner has filled the real config in: that state no longer exists
            with tempfile.TemporaryDirectory() as d:
                code, _ = self.run_cli(d, config=config)
                self.assertEqual(code, 0)
                self.assertEqual(self.sendable(d), want, config)

    def test_fixture_channels(self):
        with tempfile.TemporaryDirectory() as d:
            self.run_cli(d, config=self.FULL)
            got = {r["name"]: (r["channel"], r["status"]) for r in self.read(d, "US") + self.read(d, "UK")}
        self.assertEqual(got, {"Example Lawn Co.": ("email", "ready"), "Sample Junk Removal": ("call", "ready"),
                               "Placeholder Home Cleaning": ("call", "ready"),
                               "Test Garden Services": ("post", "costs_money"),
                               "Demo Exterior Cleaning Ltd": ("email", "ready")})

    def test_flag_turns_on_uk_page_messages(self):
        with tempfile.TemporaryDirectory() as d:
            self.run_cli(d, "--uk-page-messages", config=self.FULL)
            self.assertEqual({r["channel"] for r in self.read(d, "UK")}, {"email", "page"})

    def test_html_page(self):
        with tempfile.TemporaryDirectory() as d:
            leads = os.path.join(d, "leads.jsonl")
            rows = [lead(1, name='<script>alert(1)</script> & "Sons"', email="owner@example.com"),
                    lead(2, socials=[FB]), lead(3), lead(4, country="UK")]
            with open(leads, "w") as f:
                f.write("\n".join(json.dumps(r) for r in rows) + "\nnot json\n")
            code, text = self.run_cli(d, config=self.FULL, leads=leads)
            self.assertEqual(code, 0)
            self.assertIn("3 ready to send by hand (email 1, page 1, call 1)", text)
            with open(os.path.join(d, "q", "2027-01-04-US.html")) as f:
                page = f.read()
            with open(os.path.join(d, "q", "2027-01-04-UK.html")) as f:
                uk = f.read()
            with open(os.path.join(d, "q", "2027-01-04-summary.json")) as f:
                summary = json.load(f)
        self.assertNotIn("<script>alert(1)", page)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt; &amp; &quot;Sons&quot;", page)
        self.assertEqual(page.count("<article "), 3)
        self.assertEqual(page.count('data-act="contacted"'), 3)
        self.assertEqual(page.count('data-act="refused"'), 3)
        self.assertGreaterEqual(page.count("data-copy="), 5)
        self.assertIn('href="mailto:owner@example.com?subject=', page)
        self.assertIn("%0D%0A", page)
        self.assertIn(f'href="{FB}"', page)
        self.assertIn('href="tel:+19375550103"', page)
        self.assertIn("https://sites.example.com/us/oh/dayton/invented-trade-1/", page)
        self.assertIn("Nothing on this page sends anything", page)
        self.assertIn("localStorage", page)
        self.assertIn("outreach.py mark", page)
        self.assertIn("Or send a postcard (costs money, owner decides)", page)
        self.assertIn("dist/index.json was not found", page)
        for outside in ("<script src", "<link", "<img", "@import", "fetch(", "XMLHttpRequest", "sendBeacon"):
            self.assertNotIn(outside, page)                     # self-contained, and it cannot phone home
        self.assertIn("Costs money, owner decides.", uk)
        self.assertIn("The street address is not in the data", uk)
        self.assertEqual(summary["countries"]["US"]["sendable"], {"email": 1, "page": 1, "call": 1, "post": 0})

    def test_blocked_rows_offer_no_way_to_send(self):
        with tempfile.TemporaryDirectory() as d:
            self.run_cli(d, config={"base_url": "https://sites.example.com"})
            with open(os.path.join(d, "q", "2027-01-04-US.html")) as f:
                page = f.read()
        blocked = [a for a in page.split("<article ")[1:] if "st-blocked" in a.split(">")[0]]
        self.assertEqual(len(blocked), 1)
        self.assertIn("Blocked until address and reply email are set.", blocked[0])
        self.assertNotIn("mailto:", blocked[0])
        self.assertNotIn("data-act=", blocked[0].split("</article>")[0])
        self.assertIn("Email rows are blocked until address and reply email are set", page)

    def test_empty_country_still_gets_a_page(self):
        with tempfile.TemporaryDirectory() as d:
            self.run_cli(d, "--countries", "UK", "--post-cap", "0", "--email-cap", "0", config=self.FULL)
            self.assertEqual(self.read(d, "UK"), [])
            self.assertFalse(os.path.exists(os.path.join(d, "q", "2027-01-04-US.csv")))
            with open(os.path.join(d, "q", "2027-01-04-UK.html")) as f:
                self.assertIn("Nobody to contact in this country today", f.read())

    def test_missing_leads_file(self):
        with tempfile.TemporaryDirectory() as d:
            code, text = self.run_cli(d, config=self.FULL, leads=os.path.join(d, "none.jsonl"))
        self.assertEqual(code, 2)
        self.assertIn("verify.py", text)

    def test_same_input_same_output(self):
        with tempfile.TemporaryDirectory() as d:
            self.run_cli(d, config=self.FULL)
            first = {n: open(os.path.join(d, "q", n), "rb").read() for n in sorted(os.listdir(os.path.join(d, "q")))}
            self.run_cli(d, config=self.FULL)
            again = {n: open(os.path.join(d, "q", n), "rb").read() for n in sorted(os.listdir(os.path.join(d, "q")))}
        self.assertEqual(first, again)
        self.assertEqual(sorted(first), ["2027-01-04-UK.csv", "2027-01-04-UK.html", "2027-01-04-US.csv",
                                         "2027-01-04-US.html", "2027-01-04-summary.json"])

    def test_index_limits_the_queue_to_built_sites(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "index.json"), "w") as f:
                json.dump([{"id": "00000000-0000-4000-8000-000000000001", "path": "us/oh/dayton/example-lawn-co"}], f)
            _, text = self.run_cli(d, config=self.FULL)
            self.assertEqual([r["name"] for r in self.read(d, "US")], ["Example Lawn Co."])
            self.assertEqual(self.read(d, "UK"), [])
            self.assertIn("site not built yet", text)
            self.assertNotIn("was not found", text)

    def test_spreadsheet_formulas_are_defused(self):
        self.assertEqual(o.csv_safe("=HYPERLINK(1)"), "'=HYPERLINK(1)")
        self.assertEqual(o.csv_safe("+19375550101"), "'+19375550101")
        self.assertEqual(o.csv_safe("@cmd"), "'@cmd")
        self.assertEqual(o.csv_safe("Plain Name"), "Plain Name")
        with tempfile.TemporaryDirectory() as d:
            leads = os.path.join(d, "leads.jsonl")
            with open(leads, "w") as f:
                f.write(json.dumps(lead(1, name="=cmd|' /C calc'!A0")) + "\n")
            self.run_cli(d, config=self.FULL, leads=leads)
            self.assertEqual(self.read(d, "US")[0]["name"], "'=cmd|' /C calc'!A0")

    def test_mark_then_requeue(self):
        with tempfile.TemporaryDirectory() as d:
            self.run_cli(d, config=self.FULL)
            marks = os.path.join(d, "marks.json")
            entries = [
                {"id": "00000000-0000-4000-8000-000000000001", "date": "2027-01-04", "channel": "email",
                 "template": "email_3", "outcome": "contacted", "phone": "+19375550142"},
                {"id": "00000000-0000-4000-8000-000000000002", "date": "2027-01-04", "channel": "call",
                 "template": "call_1", "outcome": "refused", "phone": ""},
                {"id": "bad id!", "date": "2027-01-04", "channel": "call", "template": "call_1", "outcome": "contacted"},
                {"id": "00000000-0000-4000-8000-000000000005", "date": "soon", "channel": "call",
                 "template": "call_1", "outcome": "contacted"},
                {"id": "00000000-0000-4000-8000-000000000005", "date": "2027-01-04", "channel": "sms",
                 "template": "call_1", "outcome": "contacted"},
                "junk"]
            with open(marks, "w") as f:
                json.dump({"fairquote_outreach_marks": 1, "exported": "2027-01-04", "entries": entries}, f)
            state = os.path.join(d, "state")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = o.main(["mark", marks, "--state", state, "--leads", FIXTURES])
            self.assertEqual(code, 0)
            self.assertIn("Recorded 2 contacted, 2 lines added to suppress.txt, 0 already recorded, 4 unreadable",
                          out.getvalue())
            with open(os.path.join(state, "contacted.jsonl")) as f:
                log = [json.loads(ln) for ln in f]
            self.assertEqual(log, [
                {"id": "00000000-0000-4000-8000-000000000001", "date": "2027-01-04", "channel": "email",
                 "template": "email_3"},
                {"id": "00000000-0000-4000-8000-000000000002", "date": "2027-01-04", "channel": "call",
                 "template": "call_1"}])
            with open(os.path.join(state, "suppress.txt")) as f:       # the refusal: id and phone, from the leads file
                self.assertEqual(f.read().split(), ["00000000-0000-4000-8000-000000000002", "+13185550155"])
            with contextlib.redirect_stdout(io.StringIO()) as again:   # importing twice changes nothing
                o.main(["mark", marks, "--state", state, "--leads", FIXTURES])
            self.assertIn("Recorded 0 contacted, 0 lines added to suppress.txt, 2 already recorded", again.getvalue())
            with open(os.path.join(state, "contacted.jsonl")) as f:
                self.assertEqual(len(f.readlines()), 2)
            _, text = self.run_cli(d, "--date", "2027-01-05", config=self.FULL)
            self.assertEqual([r["name"] for r in self.read(d, "US", "2027-01-05")], ["Placeholder Home Cleaning"])
            self.assertEqual(self.read(d, "US", "2027-01-05")[0]["queued_before"], "2027-01-04")
            self.assertIn("1 already contacted", text)
            self.assertIn("1 suppressed", text)

    def test_mark_appends_to_existing_state_without_a_trailing_newline(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "suppress.txt"), "w") as f:
                f.write("+19375550199")
            marks = os.path.join(d, "marks.json")
            with open(marks, "w") as f:
                json.dump([{"id": "00000000-0000-4000-8000-000000000009", "date": "2027-01-04", "channel": "call",
                            "template": "call_1", "outcome": "refused", "phone": "+19375550109"}], f)
            with contextlib.redirect_stdout(io.StringIO()):
                o.main(["mark", marks, "--state", d, "--leads", os.path.join(d, "none.jsonl")])
            with open(os.path.join(d, "suppress.txt")) as f:
                self.assertEqual(f.read(), "+19375550199\n00000000-0000-4000-8000-000000000009\n+19375550109\n")

    def test_mark_rejects_a_file_with_no_marks(self):
        with tempfile.TemporaryDirectory() as d:
            marks = os.path.join(d, "marks.json")
            with open(marks, "w") as f:
                json.dump({"hello": 1}, f)
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(o.main(["mark", marks, "--state", d]), 2)
            self.assertFalse(os.path.exists(os.path.join(d, "contacted.jsonl")))


class SendsNothing(unittest.TestCase):
    def test_no_network_code(self):
        with open(os.path.join(ROOT, "factory", "outreach.py")) as f:
            src = f.read()
        imports = set(re.findall(r"^(?:import|from)\s+([^\n]+)", src, re.M))
        self.assertEqual(imports, {"argparse, csv, datetime, glob, hashlib, html, io, json, os, re, sys",
                                   "urllib.parse import quote, urlsplit"})
        for word in ("smtplib", "socket", "urlopen", "requests", "subprocess", "http.client", "webbrowser",
                     "os.system", "twilio", "sendmail"):
            self.assertNotIn(word, src)

    def test_fixtures_and_tests_hold_only_invented_numbers(self):
        with open(FIXTURES) as f:
            for ln in f:
                phone = json.loads(ln)["phone_e164"]
                self.assertRegex(phone, r"^(\+1\d{3}55501\d\d|\+44\d{4}5550\d\d|\+447700900\d{3})$")


if __name__ == "__main__":
    unittest.main()
