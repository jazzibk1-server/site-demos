"""Tests for factory/apply_requests.py. Invented businesses and 555-01xx phone numbers only.

Run:  python3 -m unittest tests.test_apply     (or: python3 tests/test_apply.py, or pytest tests/test_apply.py)
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "factory"))
import apply_requests as A  # noqa: E402

LAWN = "00000000-0000-4000-8000-000000000001"     # Example Lawn Co., Dayton
JUNK = "00000000-0000-4000-8000-000000000002"     # Sample Junk Removal, Shreveport
CLEAN = "00000000-0000-4000-8000-000000000005"    # Placeholder Home Cleaning, Tulsa
LEADS = {LAWN: "+19375550142", JUNK: "+13185550155", CLEAN: "+19185550177"}
OWNER = "owner@example.com"
DAY1, DAY2, DAY3 = "2031-03-01", "2031-03-08", "2031-03-15"


def edit(site_id, overrides, at="2031-03-01T10:00:00.000Z", sender=None):
    r = {"type": "edit", "id": site_id, "at": at, "overrides": overrides}
    if sender:
        r["reply_to"] = sender
    return r


def sub(site_id, status="active", sale="sale_101", email=OWNER):
    return {"sale_id": sale, "site_id": site_id, "email": email, "status": status}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = os.path.join(self.tmp.name, "state")
        os.makedirs(self.dir)

    def run_once(self, requests=(), subscribers=(), today=DAY1, approve=(), leads=LEADS):
        state = A.State(self.dir)
        summary = A.apply(state, list(requests), list(subscribers), leads, today, approve)
        state.save()
        return summary

    def path(self, *parts):
        return os.path.join(self.dir, *parts)

    def read(self, *parts):
        with open(self.path(*parts), encoding="utf-8") as fh:
            return fh.read()

    def json(self, *parts):
        return json.loads(self.read(*parts))

    def suppressed(self):
        return self.read("suppress.txt").split()


class SharedRules(unittest.TestCase):
    def test_every_shared_case(self):
        with open(os.path.join(HERE, "fixtures", "override_cases.json"), encoding="utf-8") as fh:
            cases = json.load(fh)
        self.assertGreater(len(cases), 50)
        for c in cases:
            with self.subTest(c["name"]):
                if c["ok"]:
                    out = A.validate_overrides(c["in"], c["items"])
                    self.assertEqual(json.dumps(out), json.dumps(c["out"]))
                else:
                    with self.assertRaises(A.Invalid) as e:
                        A.validate_overrides(c["in"], c["items"])
                    self.assertEqual((e.exception.code, e.exception.field), (c["code"], c["field"]))

    def test_nan_and_infinity_are_not_prices(self):
        for v in (float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(A.Invalid):
                A.validate_overrides({"minimumCharge": v})

    def test_shard_matches_the_browser(self):
        # values printed by assets/owner.js lookupShard(); tests/flow.spec.js checks the same ids from its side
        self.assertEqual(A.lookup_shard(LAWN), "da2")
        self.assertEqual(A.lookup_shard(JUNK), "c0f")
        self.assertTrue(os.path.isfile(os.path.join(HERE, "fixtures", "lookup", A.lookup_shard(CLEAN) + ".json")))

    def test_code_made_in_the_browser_is_read_here(self):
        # made by owner.js: makeCode({type:"remove", id:"abc"})
        self.assertEqual(A.read_codes("FQ1.eyJ0eXBlIjoicmVtb3ZlIiwiaWQiOiJhYmMifQ.65212f15"), [{"type": "remove", "id": "abc"}])

    def test_code_round_trip_wrapped_and_quoted(self):
        payload = {"type": "edit", "id": JUNK, "at": "2031-03-01T10:00:00.000Z", "overrides": {"lede": "Caf\u00e9 clearances \u00a3"}}
        code = A.make_code(payload)
        self.assertEqual(A.read_codes("Hi,\nhere is my code " + code + " thanks"), [payload])
        wrapped = "\n".join("> " + code[i:i + 40] for i in range(0, len(code), 40))
        self.assertEqual(A.read_codes("On Monday they wrote:\n" + wrapped + "\n> bye"), [payload])

    def test_damaged_code_is_ignored(self):
        code = A.make_code({"type": "remove", "id": JUNK})
        body = code.split(".")[1]
        self.assertEqual(A.read_codes(code.replace(body, body[:-2] + ("AA" if body[-2:] != "AA" else "BB"))), [])
        self.assertEqual(A.read_codes(code[:-3]), [])
        self.assertEqual(A.read_codes("no code here"), [])


class Removal(Base):
    def test_remove_suppresses_id_and_phone(self):
        s = self.run_once([{"type": "remove", "id": JUNK, "at": "2031-03-01T09:00:00Z"}])
        self.assertEqual(s["removed"], [JUNK])
        self.assertEqual(self.suppressed(), [JUNK, "+13185550155"])

    def test_remove_is_idempotent_and_keeps_what_was_there(self):
        with open(self.path("suppress.txt"), "w", encoding="utf-8") as fh:
            fh.write("# asked by phone\n+19185550177\n")
        req = [{"type": "remove", "id": JUNK}, {"type": "remove", "id": JUNK, "phone": "+13185550155"}]
        self.run_once(req)
        first = self.read("suppress.txt")
        s = self.run_once(req, today=DAY2)
        self.assertEqual(self.read("suppress.txt"), first)
        self.assertEqual(s["removed"], [])
        self.assertEqual(first, "# asked by phone\n+19185550177\n%s\n+13185550155\n" % JUNK)

    def test_phone_from_the_request_when_leads_do_not_have_it(self):
        s = self.run_once([{"type": "remove", "id": "zz-unknown-0001", "phone": "+15555550199"}], leads={})
        self.assertEqual(self.suppressed(), ["zz-unknown-0001", "+15555550199"])
        self.assertEqual(s["phone_missing"], [])

    def test_missing_phone_is_flagged_and_a_bad_phone_is_not_written(self):
        s = self.run_once([{"type": "remove", "id": "zz-unknown-0002", "phone": "call me <b>now</b>"}], leads={})
        self.assertEqual(self.suppressed(), ["zz-unknown-0002"])
        self.assertEqual(s["phone_missing"], ["zz-unknown-0002"])
        self.assertTrue(any("zz-unknown-0002" in a for a in s["attention"]))

    def test_bad_ids_never_reach_the_file(self):
        s = self.run_once([{"type": "remove", "id": "../../etc/passwd"}, {"type": "remove", "id": "a b"},
                           {"type": "remove"}, {"type": "destroy", "id": JUNK}, {"type": "remove", "id": 7}])
        self.assertEqual(self.read("suppress.txt") if os.path.exists(self.path("suppress.txt")) else "", "")
        self.assertEqual(len(s["refused"]), 5)

    def test_removal_wins_whatever_the_order(self):
        reqs = [
            {"type": "remove", "id": JUNK, "at": "2031-03-01T08:00:00Z"},
            edit(JUNK, {"minimumCharge": 80}, at="2031-03-01T12:00:00Z", sender=OWNER),    # later than the removal
            {"type": "claim", "id": JUNK, "sale_id": "sale_9", "email": OWNER, "at": "2031-03-01T13:00:00Z"},
        ]
        s = self.run_once(reqs, subscribers=[sub(JUNK)])
        self.assertIn(JUNK, self.suppressed())
        self.assertEqual(self.json("claimed.json"), {})
        self.assertFalse(os.path.exists(self.path("overrides", JUNK + ".json")))
        self.assertFalse(os.path.exists(self.path("pending", JUNK + ".json")))
        self.assertEqual(s["claimed"], [])
        self.assertEqual(s["edits_live"], [])
        self.assertTrue(any("refund" in a for a in s["attention"]))

    def test_removing_a_claimed_site_clears_everything_and_asks_for_a_refund(self):
        self.run_once([edit(LAWN, {"minimumCharge": 55}, sender=OWNER)], subscribers=[sub(LAWN)])
        self.assertEqual(self.json("overrides", LAWN + ".json"), {"minimumCharge": 55})
        s = self.run_once([{"type": "remove", "id": LAWN}], today=DAY2)
        self.assertFalse(os.path.exists(self.path("overrides", LAWN + ".json")))
        self.assertEqual(self.json("claimed.json")[LAWN], {"since": DAY1, "sale_id": "sale_101", "status": "removed", "removed": DAY2})
        self.assertNotIn(OWNER, self.read("claimed.json"))
        self.assertTrue(any("sale_101" in a and "refund" in a for a in s["attention"]))
        # the export still lists the sale next week: the site stays removed, and the owner is reminded
        s = self.run_once([], subscribers=[sub(LAWN)], today=DAY3)
        self.assertEqual(self.json("claimed.json")[LAWN]["status"], "removed")
        self.assertEqual(s["claimed"], [])
        self.assertTrue(any("sale_101" in a for a in s["attention"]))

    def test_old_suppression_still_blocks_later_requests(self):
        self.run_once([{"type": "remove", "id": JUNK}])
        s = self.run_once([edit(JUNK, {"minimumCharge": 80}, sender=OWNER), {"type": "claim", "id": JUNK}], today=DAY2)
        self.assertEqual([x["id"] for x in s["edits_refused"]], [JUNK])
        self.assertEqual([x["id"] for x in s["refused"]], [JUNK])
        self.assertFalse(os.path.exists(self.path("pending", JUNK + ".json")))
        self.assertFalse(os.path.exists(self.path("waitlist.json")))


class Claims(Base):
    def test_active_subscriber_claims_the_site(self):
        s = self.run_once([], subscribers=[sub(LAWN)])
        self.assertEqual(s["claimed"], [LAWN])
        self.assertEqual(self.json("claimed.json"), {LAWN: {"since": DAY1, "sale_id": "sale_101", "email": OWNER, "status": "active"}})
        s = self.run_once([], subscribers=[sub(LAWN)], today=DAY2)     # next week: nothing new, "since" unchanged
        self.assertEqual(s["claimed"], [])
        self.assertEqual(self.json("claimed.json")[LAWN]["since"], DAY1)

    def test_cancelled_returns_to_preview_and_coming_back_restores_prices(self):
        self.run_once([edit(LAWN, {"items": [{"price": 48}]}, sender=OWNER)], subscribers=[sub(LAWN)])
        s = self.run_once([], subscribers=[sub(LAWN, status="cancelled")], today=DAY2)
        self.assertEqual(s["cancelled"], [LAWN])
        entry = self.json("claimed.json")[LAWN]
        self.assertEqual((entry["status"], entry["ended"]), ("cancelled", DAY2))
        self.assertNotIn(LAWN, self.suppressed() if os.path.exists(self.path("suppress.txt")) else [])
        self.assertFalse(os.path.exists(self.path("overrides", LAWN + ".json")))
        self.assertEqual(self.json("parked", LAWN + ".json"), {"items": [{"price": 48}]})
        s = self.run_once([], subscribers=[sub(LAWN, sale="sale_202")], today=DAY3)
        self.assertEqual(s["reactivated"], [LAWN])
        self.assertEqual(self.json("claimed.json")[LAWN], {"since": DAY3, "sale_id": "sale_202", "email": OWNER, "status": "active"})
        self.assertEqual(self.json("overrides", LAWN + ".json"), {"items": [{"price": 48}]})
        self.assertFalse(os.path.exists(self.path("parked", LAWN + ".json")))

    def test_still_paid_statuses_stay_claimed(self):
        self.run_once([], subscribers=[sub(LAWN)])
        s = self.run_once([], subscribers=[sub(LAWN, status="pending_cancellation")], today=DAY2)
        self.assertEqual(s["cancelled"], [])
        self.assertEqual(self.json("claimed.json")[LAWN]["status"], "active")

    def test_claim_request_needs_a_sale(self):
        s = self.run_once([{"type": "claim", "id": JUNK, "at": "2031-03-01T09:00:00Z", "email": "Someone@Example.org"}])
        self.assertEqual(s["claimed"], [])
        self.assertEqual(s["waitlist"], [JUNK])
        self.assertEqual(self.json("claimed.json"), {})
        self.assertEqual(self.json("waitlist.json"), {JUNK: {"email": "someone@example.org", "at": "2031-03-01T09:00:00Z"}})
        s = self.run_once([{"type": "claim", "id": JUNK, "sale_id": "sale_303", "email": OWNER}], today=DAY2)
        self.assertEqual(s["claimed"], [JUNK])
        self.assertEqual(self.json("claimed.json")[JUNK]["sale_id"], "sale_303")

    def test_sales_that_match_no_site_are_listed(self):
        s = self.run_once([], subscribers=[sub("", sale="sale_404"), sub("not-a-lead-000001", sale="sale_405"),
                                           sub("", status="cancelled", sale="sale_406")])
        self.assertEqual(s["unmatched_sales"], ["sale_404", "sale_405"])
        self.assertEqual(self.json("claimed.json"), {})


class Edits(Base):
    def test_edit_for_an_unclaimed_site_waits_then_goes_live_on_a_matching_claim(self):
        s = self.run_once([edit(JUNK, {"items": [{}, {"price": 60}], "areas": ["Shreveport", "Bossier City"]}, sender="Owner@Example.com")])
        self.assertEqual(s["edits_live"], [])
        self.assertEqual(s["edits_waiting"], [{"id": JUNK, "why": "site is not claimed"}])
        self.assertFalse(os.path.exists(self.path("overrides", JUNK + ".json")))
        self.assertEqual(self.json("pending", JUNK + ".json")["overrides"], {"items": [{}, {"price": 60}], "areas": ["Shreveport", "Bossier City"]})
        s = self.run_once([], subscribers=[sub(JUNK)], today=DAY2)
        self.assertEqual(s["edits_live"], [JUNK])
        self.assertEqual(self.json("overrides", JUNK + ".json"), {"items": [{}, {"price": 60}], "areas": ["Shreveport", "Bossier City"]})
        self.assertFalse(os.path.exists(self.path("pending", JUNK + ".json")))

    def test_edit_from_someone_else_waits_until_approved(self):
        self.run_once([], subscribers=[sub(LAWN)])
        s = self.run_once([edit(LAWN, {"lede": "Cheapest in town."}, sender="stranger@example.net")], today=DAY2)
        self.assertEqual(s["edits_waiting"], [{"id": LAWN, "why": "sender is not the email that claimed the site"}])
        self.assertFalse(os.path.exists(self.path("overrides", LAWN + ".json")))
        s = self.run_once([edit(LAWN, {"lede": "No sender."}, at="2031-03-09T10:00:00Z")], today=DAY2)
        self.assertEqual(s["edits_waiting"], [{"id": LAWN, "why": "no sender email to check against the claim"}])
        s = self.run_once([], today=DAY3, approve=[LAWN])
        self.assertEqual(s["edits_live"], [LAWN])
        self.assertEqual(self.json("overrides", LAWN + ".json"), {"lede": "No sender."})

    def test_approve_does_nothing_for_an_unclaimed_site(self):
        self.run_once([edit(JUNK, {"minimumCharge": 75})])
        s = self.run_once([], today=DAY2, approve=[JUNK, CLEAN])
        self.assertEqual(s["edits_live"], [])
        self.assertTrue(os.path.exists(self.path("pending", JUNK + ".json")))
        self.assertTrue(any(CLEAN in a for a in s["attention"]))

    def test_invalid_edit_is_refused_and_writes_nothing(self):
        s = self.run_once([edit(LAWN, {"lede": "<img src=x onerror=alert(1)>"}, sender=OWNER),
                           edit(JUNK, {"items": [{"price": 1e9}]}, sender=OWNER),
                           edit(CLEAN, "FREE MONEY", sender=OWNER)], subscribers=[sub(LAWN), sub(JUNK, sale="s2"), sub(CLEAN, sale="s3")])
        self.assertEqual(sorted(x["why"] for x in s["edits_refused"]), ["html at lede", "range at items[0].price", "type at overrides"])
        for kind in ("overrides", "pending"):
            self.assertFalse(os.path.exists(self.path(kind)) and os.listdir(self.path(kind)))

    def test_what_is_written_is_the_normalised_copy(self):
        self.run_once([edit(LAWN, {"lede": "  Tidy   lawns. ", "items": [{"price": 40.0}, None, {}], "hours": ""}, sender=OWNER)], subscribers=[sub(LAWN)])
        self.assertEqual(self.read("overrides", LAWN + ".json"),
                         '{\n  "items": [\n    {\n      "price": 40\n    }\n  ],\n  "lede": "Tidy lawns.",\n  "hours": ""\n}\n')

    def test_newest_edit_wins_and_an_old_inbox_never_rolls_back(self):
        old = edit(LAWN, {"minimumCharge": 40}, at="2031-03-01T10:00:00.000Z", sender=OWNER)
        new = edit(LAWN, {"minimumCharge": 65}, at="2031-03-02T10:00:00.000Z", sender=OWNER)
        self.run_once([new, old], subscribers=[sub(LAWN)])
        self.assertEqual(self.json("overrides", LAWN + ".json"), {"minimumCharge": 65})
        s = self.run_once([old], today=DAY2)          # the same old file read again next week
        self.assertEqual(s["edits_old"], [LAWN])
        self.assertEqual(self.json("overrides", LAWN + ".json"), {"minimumCharge": 65})
        self.run_once([new], today=DAY3)              # and the newest again: no change
        self.assertEqual(self.json("overrides", LAWN + ".json"), {"minimumCharge": 65})

    def test_empty_edit_puts_the_site_back_to_its_own_values(self):
        self.run_once([edit(LAWN, {"minimumCharge": 65}, sender=OWNER)], subscribers=[sub(LAWN)])
        self.run_once([edit(LAWN, {}, at="2031-03-05T10:00:00.000Z", sender=OWNER)], today=DAY2)
        self.assertFalse(os.path.exists(self.path("overrides", LAWN + ".json")))

    def test_unknown_id_is_refused_when_leads_are_known(self):
        s = self.run_once([edit("not-a-lead-000001", {"minimumCharge": 65}, sender=OWNER)])
        self.assertEqual(s["edits_refused"], [{"id": "not-a-lead-000001", "why": "id is not in leads"}])
        self.assertFalse(os.path.exists(self.path("pending")))


class Files(Base):
    def test_reads_json_lines_codes_in_text_and_json_arrays(self):
        inbox = os.path.join(self.tmp.name, "inbox")
        os.makedirs(inbox)
        with open(os.path.join(inbox, "01-endpoint.jsonl"), "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "remove", "id": JUNK, "code": A.make_code({"type": "remove", "id": JUNK})}) + "\n")
            fh.write("{broken json\n\n")
        with open(os.path.join(inbox, "02-email.txt"), "w", encoding="utf-8") as fh:
            fh.write("From: owner@example.com\nSubject: My prices: Example Lawn Co.\n\nHere are my changes.\n\n"
                     "Change code (please leave this line in):\n" + A.make_code(edit(LAWN, {"minimumCharge": 50})) + "\n\nSent from my phone\n")
        with open(os.path.join(inbox, "03-batch.json"), "w", encoding="utf-8") as fh:
            json.dump([{"type": "claim", "id": CLEAN}, "junk"], fh)
        with open(os.path.join(inbox, ".hidden"), "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "remove", "id": LAWN}))
        reqs, problems = A.read_requests(inbox)
        self.assertEqual([(r["type"], r["id"]) for r in reqs], [("remove", JUNK), ("edit", LAWN), ("claim", CLEAN)])
        self.assertEqual(len(problems), 2)
        self.assertEqual(A.read_requests(os.path.join(inbox, "nope"))[1], [os.path.join(inbox, "nope") + ": not found"])

    def test_reads_subscriber_csv_and_json(self):
        csv_path = os.path.join(self.tmp.name, "subs.csv")
        with open(csv_path, "w", encoding="utf-8") as fh:
            fh.write("ID,Site_ID,Email,Status\nsale_1,%s,owner@example.com,alive\nsale_2,,buyer@example.org,cancelled\n" % LAWN)
        self.assertEqual(A.read_subscribers(csv_path), [
            {"sale_id": "sale_1", "site_id": LAWN, "email": "owner@example.com", "status": "alive"},
            {"sale_id": "sale_2", "site_id": "", "email": "buyer@example.org", "status": "cancelled"}])
        json_path = os.path.join(self.tmp.name, "subs.json")
        with open(json_path, "w", encoding="utf-8") as fh:
            json.dump({"subscribers": [{"id": "sale_3", "url_params": {"site_id": JUNK}, "purchase_email": "o@example.com", "ended_at": "2031-02-01"},
                                       {"id": 77, "site_id": CLEAN, "email": "c@example.com"}]}, fh)
        self.assertEqual(A.read_subscribers(json_path), [
            {"sale_id": "sale_3", "site_id": JUNK, "email": "o@example.com", "status": "cancelled"},
            {"sale_id": "77", "site_id": CLEAN, "email": "c@example.com", "status": "active"}])

    def test_command_line_end_to_end(self):
        inbox = os.path.join(self.tmp.name, "inbox.jsonl")
        subs = os.path.join(self.tmp.name, "subs.csv")
        with open(inbox, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "remove", "id": JUNK, "at": "2031-03-01T09:00:00Z"}) + "\n")
            fh.write(A.make_code(edit(LAWN, {"minimumCharge": 50}, sender=OWNER)) + "\n")
        with open(subs, "w", encoding="utf-8") as fh:
            fh.write("id,site_id,email,status\nsale_1,%s,%s,active\n" % (LAWN, OWNER))
        args = ["--requests", inbox, "--subscribers", subs, "--leads", os.path.join(HERE, "fixtures", "leads.jsonl"),
                "--state", self.dir, "--today", DAY1]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(A.main(args + ["--dry-run"]), 0)
        self.assertEqual(os.listdir(self.dir), [])
        self.assertIn("dry run", out.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(A.main(args), 0)
        text = out.getvalue()
        self.assertIn("Removed and suppressed:   1", text)
        self.assertIn("Newly claimed:            1", text)
        self.assertIn("Edits now live:           1", text)
        self.assertNotIn(OWNER, text)                      # the summary never prints an email address
        self.assertEqual(self.suppressed(), [JUNK, "+13185550155"])
        self.assertEqual(self.json("overrides", LAWN + ".json"), {"minimumCharge": 50})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(A.main(args + ["--json"]), 0)       # run it again: same state, nothing new
        again = json.loads(out.getvalue())
        self.assertEqual((again["removed"], again["claimed"], again["edits_live"]), ([], [], []))
        self.assertEqual(self.suppressed(), [JUNK, "+13185550155"])
        self.assertEqual(self.json("overrides", LAWN + ".json"), {"minimumCharge": 50})


if __name__ == "__main__":
    unittest.main()
