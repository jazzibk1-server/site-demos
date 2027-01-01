#!/usr/bin/env python3
"""Stages 3 and 4: presets and the site builder. Run: python3 -m unittest tests.test_build  (or pytest tests/)

Every lead here is invented. Phones are 555-01xx (US) and Ofcom's reserved drama ranges (UK).
"""
import contextlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "factory"))
import build_sites  # noqa: E402
import presets  # noqa: E402

FIXTURE = os.path.join(ROOT, "tests", "fixtures", "leads.jsonl")
LAWN_US, JUNK_US, GARDEN_UK, WASH_UK, CLEAN_US = ("00000000-0000-4000-8000-00000000000%d" % n for n in range(1, 6))


def biz_of(page):
    """The object after 'window.BIZ = ', read the way the edit page reads it: strict JSON."""
    m = re.search(r"window\.BIZ = (\{.*\});\n</script>", page, re.S)
    assert m, "no BIZ block"
    return json.loads(m.group(1))


def lead(n, **kw):
    d = {"id": "00000000-0000-4000-a000-%012d" % n, "name": "Invented Lawn %d" % n, "country": "US",
         "tax": "lawn_service", "family": "lawn", "phone_e164": "+1937555%04d" % (100 + n % 100),
         "phone_display": "(937) 555-%04d" % (100 + n % 100), "phone_kind": "unknown", "locality": "Dayton",
         "region": "OH", "postcode": "45402", "lat": 39.7, "lon": -84.2, "areas": ["Dayton", "Kettering"],
         "email": None, "socials": [], "confidence": 0.9, "sources": ["a", "b"], "checks": {}, "grade": "A",
         "slug": "invented-lawn-%d" % n, "path": "us/oh/dayton/invented-lawn-%d" % n}
    d.update(kw)
    return d


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fq-build-")
        self.out = os.path.join(self.tmp, "dist")
        self.state = os.path.join(self.tmp, "state")
        os.makedirs(os.path.join(self.state, "overrides"))
        self.config = os.path.join(self.tmp, "config.json")
        with open(self.config, "w") as f:
            json.dump({"base_url": "", "brand": "FairQuote Sites"}, f)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_state(self, claimed=None, suppress="", overrides=None):
        with open(os.path.join(self.state, "claimed.json"), "w") as f:
            json.dump(claimed or {}, f)
        with open(os.path.join(self.state, "suppress.txt"), "w") as f:
            f.write(suppress)
        for sid, o in (overrides or {}).items():
            with open(os.path.join(self.state, "overrides", sid + ".json"), "w") as f:
                json.dump(o, f)

    def leads_file(self, rows):
        p = os.path.join(self.tmp, "leads.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            for r in rows:
                f.write((r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)) + "\n")
        return p

    def build(self, leads=FIXTURE, **kw):
        return build_sites.build(leads, self.out, self.state, self.config, quiet=True, **kw)

    def page(self, path):
        with open(os.path.join(self.out, path, "index.html"), encoding="utf-8") as f:
            return f.read()

    def index(self):
        with open(os.path.join(self.out, "index.json"), encoding="utf-8") as f:
            return json.load(f)


class PresetTests(unittest.TestCase):
    def test_shape_of_every_preset(self):
        self.assertTrue(presets.check())

    def test_every_family_in_both_countries(self):
        wanted = {"lawn", "tree", "clean", "carpet", "windows", "wash", "gutter", "clear", "detail", "handyman", "move",
                  "dogwalk", "pool", "chimney", "pest", "snow", "petwaste", "lights", "paint"}
        self.assertEqual(set(presets.FAMILIES), wanted)
        for fam in wanted:
            self.assertEqual(presets.PRESETS[(fam, "US")]["currency"], "$")
            self.assertEqual(presets.PRESETS[(fam, "UK")]["currency"], "£")

    def test_taxonomy_map(self):
        t = presets.TAX_TO_FAMILY
        self.assertEqual((t["lawn_service"], t["landscaping"], t["gardener"]), ("lawn",) * 3)
        self.assertEqual((t["home_cleaning"], t["cleaning_service"]), ("clean", "clean"))
        self.assertEqual((t["dog_walker"], t["pet_sitting"]), ("dogwalk", "dogwalk"))
        self.assertEqual(t["junk_removal_and_hauling"], "clear")
        self.assertEqual(t["holiday_decorating_service"], "lights")
        self.assertEqual(len(t), 23)
        self.assertTrue(set(t.values()) <= set(presets.FAMILIES))

    def test_all_marked_as_examples(self):
        self.assertTrue(all(p["examplePrices"] is True for p in presets.PRESETS.values()))

    def test_build_py_families_are_reused_unchanged(self):
        self.assertEqual(len(presets.BUILD_PRESET), 5)
        for key, theirs in presets.BUILD_PRESET.items():
            ours = presets.PRESETS[key]
            for k in ("items", "minimumCharge", "headline", "costs", "services", "calcTitle", "calcHint", "emptyNote"):
                self.assertEqual(ours[k], theirs[k], (key, k))
            wording = "book by WhatsApp or phone" if key[1] == "UK" else "book by text or phone"
            self.assertEqual(ours["lede"].replace("{book}", wording), theirs["lede"])

    def test_uk_and_us_wording_stay_apart(self):
        uk = json.dumps([p for (f, c), p in presets.PRESETS.items() if c == "UK"], ensure_ascii=False)
        for us_word in ("sq ft", "yard", "Yard", "truck", "couch", "color", "apartment", "$", "story"):
            self.assertNotIn(us_word, uk, us_word)
        us = json.dumps([p for (f, c), p in presets.PRESETS.items() if c == "US"], ensure_ascii=False)
        for uk_word in ("£", "colour", "tyre", " m²", "skirting", "ortnight", "rubbish"):
            self.assertNotIn(uk_word, us, uk_word)

    def test_lawn_has_its_own_picture_and_no_paving_wording(self):
        for c in ("US", "UK"):
            p = presets.PRESETS[("lawn", c)]
            self.assertEqual(p["graphic"], "lawn")
            self.assertNotIn("to clean", json.dumps(p))


class BuildFixtureTests(Case):
    def test_builds_every_fixture_lead(self):
        self.write_state()
        s = self.build()
        self.assertEqual((s["read"], s["built"], s["claimed"]), (5, 5, 0))
        self.assertEqual(sum(s["skipped"].values()), 0)
        for p in ("us/oh/dayton/example-lawn-co", "us/la/shreveport/sample-junk-removal", "uk/hull/test-garden-services",
                  "uk/doncaster/demo-exterior-cleaning", "us/ok/tulsa/placeholder-home-cleaning"):
            self.assertTrue(os.path.exists(os.path.join(self.out, p, "index.html")), p)
        self.assertLess(s["bytes_per_site"], 4500)

    def test_page_head(self):
        self.write_state()
        self.build()
        page = self.page("us/oh/dayton/example-lawn-co")
        self.assertIn('<meta name="robots" content="noindex">', page)
        self.assertIn("<title>Example Lawn Co. | Dayton, OH</title>", page)
        self.assertIn('<meta property="og:title" content="Example Lawn Co. — your new website is ready to look at">', page)
        self.assertRegex(page, r'<meta property="og:description" content="[^"]*Prices are examples\.">')
        self.assertRegex(page, r'<meta name="description" content="[^"]*Not live yet[^"]*">')
        # four folders deep, so four steps back to the shared files
        self.assertRegex(page, r'<link rel="stylesheet" href="\.\./\.\./\.\./\.\./assets/site\.css\?v=[0-9a-f]{8}">')
        self.assertRegex(page, r'<script src="\.\./\.\./\.\./\.\./assets/site\.js\?v=[0-9a-f]{8}"></script>')
        self.assertRegex(self.page("uk/hull/test-garden-services"), r'href="\.\./\.\./\.\./assets/site\.css')
        self.assertNotIn("preload", page)            # preloading the fonts is what logged errors from file://
        self.assertNotRegex(page, r'(href|src)="/')  # nothing tied to the domain root

    def test_biz_data(self):
        self.write_state()
        self.build()
        b = biz_of(self.page("us/oh/dayton/example-lawn-co"))
        self.assertEqual((b["id"], b["path"], b["claimed"]), (LAWN_US, "us/oh/dayton/example-lawn-co", False))
        self.assertEqual((b["name"], b["town"], b["country"], b["trade"]), ("Example Lawn Co.", "Dayton, OH", "US", "lawn"))
        self.assertEqual((b["phoneDisplay"], b["phoneDial"], b["whatsapp"]), ("(937) 555-0142", "+19375550142", None))
        self.assertEqual(b["areas"], ["Dayton", "Kettering", "Oakwood", "Riverside", "Huber Heights", "Trotwood"])
        self.assertEqual(b["claimUrl"], "claim/?id=" + LAWN_US)
        self.assertEqual(b["removeUrl"], "remove/?id=" + LAWN_US)
        self.assertEqual((b["graphic"], b["examplePrices"], b["currency"]), ("lawn", True, "$"))
        self.assertEqual(b["lede"], "Lawn mowing and yard care in Dayton. Build your price below, then book by text or phone.")
        self.assertIn(b["theme"], presets.THEMES["lawn"])
        for k in ("items", "minimumCharge", "headline", "costs", "services", "calcTitle"):
            self.assertIn(k, b)
        self.assertNotIn("photos", b)               # no lawn photos exist, so no photo band
        junk = biz_of(self.page("us/la/shreveport/sample-junk-removal"))
        self.assertEqual(len(junk["photos"]), 3)
        for ph in junk["photos"]:
            self.assertTrue(ph["src"].startswith("../../../../assets/img/"))
            self.assertTrue(os.path.exists(os.path.join(self.out, "assets", "img", os.path.basename(ph["src"]))))

    def test_phone_kinds(self):
        self.write_state()
        self.build()
        mobile = biz_of(self.page("uk/hull/test-garden-services"))
        self.assertEqual((mobile["phoneKind"], mobile["whatsapp"]), ("mobile", "447700900123"))
        self.assertIn("book by WhatsApp or phone", mobile["lede"])
        land = biz_of(self.page("uk/doncaster/demo-exterior-cleaning"))
        self.assertEqual((land["phoneKind"], land["whatsapp"]), ("landline", None))
        self.assertTrue(land["lede"].endswith("then call to book."))
        self.assertNotIn("WhatsApp", json.dumps(land))
        us = biz_of(self.page("us/ok/tulsa/placeholder-home-cleaning"))
        self.assertEqual((us["phoneKind"], us["whatsapp"]), ("unknown", None))
        self.assertIn("book by text or phone", us["lede"])

    def test_never_an_address_a_rating_or_an_unclaimed_email(self):
        self.write_state()
        self.build()
        for row in self.index():
            page = self.page(row["path"])
            b = biz_of(page)
            for k in ("rating", "reviews", "mapsUrl", "email", "postcode", "lat", "lon", "address", "socials"):
                self.assertNotIn(k, b, k)
            for private in ("45402", "71101", "HU8 8PT", "DN1 1AA", "74103", "owner@example.com", "hello@example.org",
                            "facebook.com", "39.7589"):
                self.assertNotIn(private, page, private)
            self.assertTrue(b["examplePrices"])

    def test_index_lookup_config_and_shared_files(self):
        self.write_state()
        self.build()
        idx = self.index()
        self.assertEqual(len(idx), 5)
        self.assertEqual(set(idx[0]), {"id", "name", "path", "family", "country", "locality", "grade"})
        self.assertEqual(idx[3], {"id": WASH_UK, "name": "Demo Exterior Cleaning Ltd", "path": "uk/doncaster/demo-exterior-cleaning",
                                  "family": "wash", "country": "UK", "locality": "Doncaster", "grade": "B"})
        for row in idx:
            shard = build_sites.fnv_shard(row["id"])
            self.assertRegex(shard, r"^[0-9a-f]{3}$")
            with open(os.path.join(self.out, "lookup", shard + ".json"), encoding="utf-8") as f:
                got = json.load(f)[row["id"]]
            self.assertEqual(set(got), {"name", "path", "locality", "region", "country"})
            self.assertEqual((got["name"], got["path"]), (row["name"], row["path"]))
        with open(os.path.join(self.out, "config.json")) as a, open(self.config) as b:
            self.assertEqual(a.read(), b.read())     # copied unchanged
        for f in ("assets/site.js", "assets/site.css", "assets/fonts/bricolage.woff2"):
            self.assertTrue(os.path.exists(os.path.join(self.out, f)), f)
        for folder in ("claim", "edit", "remove"):
            self.assertEqual(os.path.isdir(os.path.join(ROOT, folder)), os.path.isdir(os.path.join(self.out, folder)), folder)

    def test_shard_rule(self):
        # FNV-1a 32 bit, low 12 bits. Known answers: "" -> 0x811c9dc5, "a" -> 0xe40c292c
        self.assertEqual(build_sites.fnv_shard(""), "dc5")
        self.assertEqual(build_sites.fnv_shard("a"), "92c")
        self.assertEqual(build_sites.lookup_shard(LAWN_US), build_sites.fnv_shard(LAWN_US))


class FilterTests(Case):
    def test_suppress_by_id_and_by_phone(self):
        self.write_state(suppress="# taken down on request\n%s\n+44 1482 555014\n" % LAWN_US)
        s = self.build()
        self.assertEqual((s["built"], s["skipped"]["suppressed"]), (3, 2))
        self.assertFalse(os.path.exists(os.path.join(self.out, "us/oh/dayton/example-lawn-co")))
        self.assertFalse(os.path.exists(os.path.join(self.out, "uk/doncaster/demo-exterior-cleaning")))
        self.assertNotIn(LAWN_US, json.dumps(self.index()))

    def test_a_suppressed_site_is_deleted_on_the_next_build(self):
        self.write_state()
        self.build()
        self.assertTrue(os.path.exists(os.path.join(self.out, "us/oh/dayton/example-lawn-co/index.html")))
        self.write_state(suppress=LAWN_US + "\n")
        s = self.build()
        self.assertEqual(s["stale_removed"], 1)
        self.assertFalse(os.path.exists(os.path.join(self.out, "us/oh")))      # empty folders go too
        self.assertTrue(os.path.exists(os.path.join(self.out, "us/ok/tulsa/placeholder-home-cleaning/index.html")))
        self.assertFalse(os.path.exists(os.path.join(self.out, "lookup", build_sites.fnv_shard(LAWN_US) + ".json")))

    def test_removed_claim_is_not_built(self):
        self.write_state(claimed={JUNK_US: {"status": "removed"}})
        s = self.build()
        self.assertEqual((s["built"], s["skipped"]["removed"]), (4, 1))

    def test_unknown_family_is_counted_not_built(self):
        self.write_state()
        s = self.build(self.leads_file([lead(1), lead(2, family="plumber", tax="plumbing"), lead(3, family=None, tax="locksmith"),
                                        lead(4, family=None, tax="tree_service")]))
        self.assertEqual((s["built"], s["skipped"]["unknown_family"]), (2, 2))
        self.assertEqual(s["unknown_families"], {"plumber": 1, "locksmith": 1})
        self.assertEqual(biz_of(self.page("us/oh/dayton/invented-lawn-4"))["trade"], "tree")   # family from the taxonomy name

    def test_options(self):
        self.write_state()
        self.assertEqual(self.build(only_grade="A")["built"], 3)
        self.assertEqual(sorted(r["grade"] for r in self.index()), ["A"] * 3)
        s = self.build(country="UK")
        self.assertEqual((s["built"], s["skipped"]["filtered"]), (2, 3))
        self.assertFalse(os.path.exists(os.path.join(self.out, "us")))         # dist mirrors the run
        self.assertEqual(self.build(limit=1)["built"], 1)
        self.assertEqual(self.build(country="US", only_grade="A", limit=10)["built"], 2)

    def test_command_line(self):
        self.write_state()
        said, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(err):
            rc = build_sites.main(["--leads", FIXTURE, "--out", self.out, "--state", self.state, "--config", self.config,
                                   "--only-grade", "B", "--country", "US", "--limit", "5"])
            missing = build_sites.main(["--leads", os.path.join(self.tmp, "missing.jsonl"), "--out", self.out])
        self.assertEqual((rc, missing), (0, 2))
        self.assertEqual([r["name"] for r in self.index()], ["Sample Junk Removal"])
        for word in ("leads read      5", "sites built     1", "skipped         4 filtered", "page bytes", "seconds"):
            self.assertIn(word, said.getvalue())
        self.assertIn("No leads file", err.getvalue())

    def test_state_folder_order_argument_then_environment_then_default(self):
        self.write_state(suppress=LAWN_US + "\n")
        other = os.path.join(self.tmp, "other-state")
        os.makedirs(other)
        old = os.environ.get("FQ_STATE_DIR")
        try:
            os.environ["FQ_STATE_DIR"] = self.state
            self.assertEqual(build_sites.state_folder(None), self.state)
            self.assertEqual(build_sites.state_folder(other), other)
            s = build_sites.build(FIXTURE, self.out, None, self.config, quiet=True)     # environment
            self.assertEqual(s["skipped"]["suppressed"], 1)
            s = build_sites.build(FIXTURE, self.out, other, self.config, quiet=True)    # argument wins
            self.assertEqual(s["skipped"]["suppressed"], 0)
            del os.environ["FQ_STATE_DIR"]
            self.assertEqual(build_sites.state_folder(None), os.path.join(ROOT, "factory", "state"))
        finally:
            if old is None:
                os.environ.pop("FQ_STATE_DIR", None)
            else:
                os.environ["FQ_STATE_DIR"] = old

    def test_bad_rows_are_skipped_and_cannot_write_outside_dist(self):
        self.write_state()
        rows = [lead(1),
                "not json at all",
                lead(2, path="../../escape"),
                lead(3, path="us/oh/../../../escape"),
                lead(4, path="/etc/fq-test"),
                lead(5, path="assets/site.js"),             # must start with the country
                lead(6, path="uk/hull/wrong-country"),
                lead(7, phone_e164="937-555-0107"),
                lead(8, name="   "),
                lead(9, id="x"),
                lead(10, country="FR", path="fr/paris/x"),
                lead(11, locality=""),
                lead(1),                                    # same id twice
                lead(12, path="us/oh/dayton/invented-lawn-1")]   # same path twice
        s = self.build(self.leads_file(rows))
        self.assertEqual((s["read"], s["built"]), (14, 1))
        self.assertEqual((s["skipped"]["invalid"], s["skipped"]["duplicate"]), (11, 2))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "escape")))
        self.assertEqual(sorted(os.listdir(self.out)), sorted(["assets", "config.json", "index.json", "lookup", "us"]
                         + [d for d in ("claim", "edit", "remove") if os.path.isdir(os.path.join(ROOT, d))]))

    def test_hostile_name_cannot_break_out_of_the_page(self):
        self.write_state()
        nasty = 'Evil </script><script>alert(1)</script> & "Sons" <!-- x'
        self.build(self.leads_file([lead(1, name=nasty, locality='Day"ton<b>', areas=["</script>"])]))
        page = self.page("us/oh/dayton/invented-lawn-1")
        self.assertEqual(page.count("<script"), 2)
        self.assertEqual(page.count("</script>"), 2)
        self.assertNotIn("<", page.split("window.BIZ = ")[1].split(";\n</script>")[0])   # no "<" at all inside the data
        self.assertNotIn("<!--", page)
        self.assertNotIn("<b>", page)
        self.assertIn("<title>Evil &lt;/script&gt;&lt;script&gt;alert(1)&lt;/script&gt; &amp; &quot;Sons&quot; &lt;!-- x | Day&quot;ton&lt;b&gt;, OH</title>", page)
        self.assertEqual(biz_of(page)["name"], nasty)    # still strict JSON, value intact; site.js escapes it on the way out
        self.assertEqual(biz_of(page)["areas"], ["</script>"])

    def test_a_rating_is_shown_only_when_the_lead_has_a_real_one(self):
        self.write_state()
        self.build(self.leads_file([lead(1), lead(2, rating=4.8, reviews=31, maps_url="https://maps.example/x"),
                                    lead(3, rating="5", reviews=None)]))
        self.assertNotIn("rating", biz_of(self.page("us/oh/dayton/invented-lawn-1")))
        self.assertNotIn("rating", biz_of(self.page("us/oh/dayton/invented-lawn-3")))
        b = biz_of(self.page("us/oh/dayton/invented-lawn-2"))
        self.assertEqual((b["rating"], b["reviews"], b["mapsUrl"]), (4.8, 31, "https://maps.example/x"))


class ClaimedTests(Case):
    def test_only_an_active_claim_counts(self):
        self.write_state(claimed={LAWN_US: {"status": "active"}, CLEAN_US: {"status": "cancelled"}, GARDEN_UK: True},
                         overrides={LAWN_US: {"items": [{"price": 50}]}, CLEAN_US: {"items": [{"price": 1}]}})
        s = self.build()
        self.assertEqual((s["built"], s["claimed"]), (5, 1))
        page = self.page("us/oh/dayton/example-lawn-co")
        self.assertNotIn("noindex", page)
        self.assertNotIn("ready to look at", page)
        self.assertIn('<meta property="og:title" content="Example Lawn Co. | Dayton, OH">', page)
        b = biz_of(page)
        self.assertTrue(b["claimed"])
        self.assertEqual(b["email"], "owner@example.com")          # a claimed site may offer "Email this quote"
        self.assertEqual(b["overrides"], {"items": [{"price": 50}]})
        for path in ("us/ok/tulsa/placeholder-home-cleaning", "uk/hull/test-garden-services"):
            self.assertIn("noindex", self.page(path))
            self.assertFalse(biz_of(self.page(path))["claimed"])
            self.assertNotIn("overrides", biz_of(self.page(path)))   # overrides apply to active claims only

    def test_overrides_are_cleaned(self):
        dirty = {"items": [{"price": 52.5, "label": "Small lawn, weekly"}, {}, {"price": -4}, {"price": 1e9}, {"label": "<b>x</b>"},
                           {"price": "70"}, {"price": 10}, {"price": 10}],
                 "minimumCharge": 45, "areas": ["Dayton", "", 7, "Oakwood" * 20, "see www.example.com"],
                 "headline": ["Lawns done", "right."], "lede": "We mow.\nEvery week.", "hours": "Mon to Sat, 8am to 6pm",
                 "email": "new.owner@example.com", "name": "Hijack", "phoneDial": "+19005550199", "claimed": False,
                 "costs": {"wage": 0}, "theme": "x"}
        self.write_state(claimed={LAWN_US: {"status": "active"}}, overrides={LAWN_US: dirty})
        self.build()
        b = biz_of(self.page("us/oh/dayton/example-lawn-co"))
        o = b["overrides"]
        self.assertEqual(set(o), {"items", "minimumCharge", "areas", "headline", "lede", "hours", "email"})
        self.assertEqual(o["items"], [{"price": 52.5, "label": "Small lawn, weekly"}])   # six items in the preset; bad rows drop out
        self.assertEqual(o["minimumCharge"], 45)
        self.assertEqual(o["areas"], ["Dayton", ("Oakwood" * 20)[:40]])
        self.assertEqual(o["lede"], "We mow. Every week.")
        self.assertEqual(o["email"], "new.owner@example.com")
        self.assertEqual((b["name"], b["phoneDial"], b["claimed"]), ("Example Lawn Co.", "+19375550142", True))

    def test_override_helpers(self):
        c = build_sites.clean_overrides
        self.assertEqual(c(None, 5), {})
        self.assertEqual(c([], 5), {})
        self.assertEqual(c({"hours": "", "email": ""}, 5), {"hours": "", "email": ""})     # "" means none
        self.assertEqual(c({"email": "not-an-email", "hours": 5, "minimumCharge": True, "lede": "go to http://x.example"}, 5), {})
        self.assertEqual(c({"items": [{}, {}, {"price": 3}]}, 2), {})                      # past the end: ignored
        self.assertEqual(c({"items": [{"price": float("nan")}, {"price": float("inf")}, {"price": 100000}]}, 5),
                         {"items": [{}, {}, {"price": 100000}]})
        self.assertEqual(c({"headline": ["a", "b", "c", "d"]}, 5), {"headline": ["a", "b", "c"]})

    def test_base_url_adds_absolute_link_tags(self):
        with open(self.config, "w") as f:
            json.dump({"base_url": "https://sites.example/", "brand": "FairQuote Sites"}, f)
        self.write_state(claimed={LAWN_US: {"status": "active"}})
        self.build()
        self.assertIn('<meta property="og:url" content="https://sites.example/us/oh/dayton/example-lawn-co/">', self.page("us/oh/dayton/example-lawn-co"))
        self.assertIn('<link rel="canonical" href="https://sites.example/us/oh/dayton/example-lawn-co/">', self.page("us/oh/dayton/example-lawn-co"))
        self.assertNotIn("canonical", self.page("uk/hull/test-garden-services"))


class SampleAndSpeedTests(Case):
    def test_sample_leads_cover_every_preset(self):
        rows = build_sites.sample_leads()
        self.assertEqual({(r["family"], r["country"]) for r in rows}, set(presets.PRESETS))
        self.assertEqual({r["phone_kind"] for r in rows}, {"unknown", "mobile", "landline"})
        for r in rows:
            self.assertRegex(r["phone_e164"], r"^\+(193755501\d\d|447700900\d{3}|441632960\d{3})$")   # reserved ranges only
        self.write_state()
        s = self.build(self.leads_file(rows))
        self.assertEqual((s["built"], sum(s["skipped"].values())), (len(presets.PRESETS), 0))

    def test_ten_thousand_leads_in_a_few_seconds(self):
        self.write_state()
        fams = presets.FAMILIES
        rows = [lead(n, family=fams[n % len(fams)], path="us/oh/town-%d/invented-%d" % (n % 300, n)) for n in range(10000)]
        t = time.time()
        s = self.build(self.leads_file(rows))
        self.assertEqual(s["built"], 10000)
        self.assertLess(time.time() - t, 20)       # 100,000 must stay well under a minute


if __name__ == "__main__":
    unittest.main()
