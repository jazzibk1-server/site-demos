"""Tests for factory/domain_check.py. Invented names only; no network: the resolver is a fake."""
import json
import os
import sys
import tempfile
import unittest
import urllib.error

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'factory'))
import domain_check as dc  # noqa: E402


class FakeResolver:
    def __init__(self, existing=(), fail=(), blocked=False):
        self.existing, self.fail, self.blocked = set(existing) | {dc.PROBE_DOMAIN}, set(fail), blocked
        self.calls = []

    def __call__(self, domain):
        self.calls.append(domain)
        if self.blocked:
            raise dc.Blocked('Tunnel connection failed: 403 Forbidden')
        if domain in self.fail:
            raise dc.LookupFailed(domain)
        return domain in self.existing


class Guesses(unittest.TestCase):
    def test_us_forms(self):
        g = dc.guesses('Zyxo & Sons Lawn Care LLC', 'US')
        self.assertEqual(g[:4], ['zyxoandsonslawncarellc.com', 'zyxoandsonslawncarellc.net',
                                 'zyxo-and-sons-lawn-care-llc.com', 'zyxo-and-sons-lawn-care-llc.net'])
        self.assertIn('zyxoandsonslawncare.com', g)
        self.assertIn('zyxo-and-sons-lawn-care.net', g)
        self.assertTrue(all(d.endswith(('.com', '.net')) for d in g))
        self.assertEqual(len(g), len(set(g)))

    def test_uk_forms(self):
        g = dc.guesses("The Zyxo Gardener's Ltd", 'UK')
        for d in ('thezyxogardenersltd.co.uk', 'zyxogardeners.co.uk', 'zyxogardeners.com', 'zyxogardeners.uk',
                  'zyxo-gardeners.co.uk', 'thezyxogardeners.uk'):
            self.assertIn(d, g)
        self.assertFalse(any(d.endswith('.net') for d in g))
        self.assertEqual(dc.guesses('Zyxo Gardeners', 'GB'), dc.guesses('Zyxo Gardeners', 'UK'))

    def test_skips(self):
        self.assertEqual(dc.guesses('Cleaning Services', 'UK'), [])            # generic words only
        self.assertEqual(dc.guesses('The Lawn Care Company LLC', 'US'), [])
        self.assertEqual(dc.guesses('Zyx', 'US'), [])                          # under 6 letters
        self.assertEqual(dc.guesses('A1 24 7', 'US'), [])
        self.assertEqual(dc.guesses('', 'US'), [])
        self.assertEqual(dc.guesses('Zyxo Lawn Care', 'US', name_count=2), [])  # a namesake exists in the pull
        self.assertEqual(dc.guesses('Zyxo Lawn Care', 'FR'), [])
        self.assertTrue(dc.guesses('Zyxo Lawn Care', 'US'))
        self.assertNotIn('zyx.com', dc.guesses('Zyx LLC', 'US'))               # short core dropped, long form kept
        self.assertIn('zyxllc.com', dc.guesses('Zyx LLC', 'US'))

    def test_parse_answer(self):
        self.assertTrue(dc.parse_answer({'Status': 0, 'Answer': [{'type': 5, 'data': 'x.'}, {'type': 1, 'data': '192.0.2.1'}]}))
        self.assertFalse(dc.parse_answer({'Status': 0, 'Answer': [{'type': 5, 'data': 'x.'}]}))
        self.assertFalse(dc.parse_answer({'Status': 0}))
        self.assertFalse(dc.parse_answer({'Status': 3}))
        with self.assertRaises(dc.LookupFailed):
            dc.parse_answer({'Status': 2})


class Check(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cache = os.path.join(self.tmp, 'cache.jsonl')
        self.hits = os.path.join(self.tmp, 'hits.jsonl')
        self.meta = os.path.join(self.tmp, 'meta.json')
        self.cands = [{'id': 'a', 'name': 'Zyxo Lawn Care', 'country': 'US', 'name_count': 1},
                      {'id': 'b', 'name': 'Qwerto Gardens Ltd', 'country': 'UK', 'name_count': 1},
                      {'id': 'c', 'name': 'Cleaning Services', 'country': 'UK', 'name_count': 1},
                      {'id': 'd', 'name': 'Plonko Tree Care', 'country': 'US', 'name_count': 3}]

    def run_check(self, resolver, **kw):
        return dc.check(self.cands, resolver, self.cache, self.hits, self.meta, threads=4, today='2027-01-01',
                        log=lambda *a: None, **kw)

    def hit_rows(self):
        return [json.loads(l) for l in open(self.hits)]

    def test_hits_and_cache(self):
        r = FakeResolver(existing={'zyxo-lawn-care.net', 'qwertogardens.co.uk', 'cleaningservices.co.uk',
                                   'plonkotreecare.com'})
        meta = self.run_check(r)
        self.assertEqual(self.hit_rows(), [{'id': 'a', 'domain': 'zyxo-lawn-care.net'},
                                           {'id': 'b', 'domain': 'qwertogardens.co.uk'}])
        self.assertEqual((meta['hits'], meta['candidates'], meta['skipped_generic_or_short_or_shared']), (2, 4, 2))
        self.assertNotIn('cleaningservices.co.uk', r.calls)                    # generic name never looked up
        self.assertNotIn('plonkotreecare.com', r.calls)                        # shared name never looked up
        cached = [json.loads(l) for l in open(self.cache)]
        self.assertEqual(len(cached), len(set(r.calls)) - 1)                   # every guess once; the probe is not cached
        self.assertTrue(all(set(c) == {'domain', 'resolves', 'checked'} for c in cached))
        # second run: everything comes from the cache, no lookups at all, same hits
        r2 = FakeResolver(blocked=True)
        self.run_check(r2)
        self.assertEqual(r2.calls, [])
        self.assertEqual(len(self.hit_rows()), 2)

    def test_resume_only_looks_up_the_rest(self):
        with open(self.cache, 'w') as f:
            f.write(json.dumps({'domain': 'zyxolawncare.com', 'resolves': True, 'checked': '2026-12-01'}) + '\n')
            f.write('{"domain": "half-written')                                 # crash mid-line: ignored
        r = FakeResolver()
        self.run_check(r)
        self.assertNotIn('zyxolawncare.com', r.calls)
        self.assertEqual(self.hit_rows(), [{'id': 'a', 'domain': 'zyxolawncare.com'}])

    def test_blocked_writes_no_hits(self):
        with self.assertRaises(dc.Blocked):
            self.run_check(FakeResolver(blocked=True))
        self.assertFalse(os.path.exists(self.hits))
        self.assertFalse(os.path.exists(self.meta))

    def test_too_many_failures_writes_no_hits_but_keeps_cache(self):
        r = FakeResolver(existing={'zyxolawncare.com'}, fail={'qwertogardens.co.uk', 'qwertogardens.com'})
        with self.assertRaises(dc.LookupFailed):
            self.run_check(r)
        self.assertFalse(os.path.exists(self.hits))
        self.assertIn('zyxolawncare.com', dc.load_cache(self.cache))
        self.assertNotIn('qwertogardens.co.uk', dc.load_cache(self.cache))     # unanswered: asked again next run

    def test_main_reports_block_and_exits_non_zero(self):
        old = (dc.CANDIDATES, dc.CACHE, dc.HITS, dc.META, dc.DohResolver)
        cand = os.path.join(self.tmp, 'cands.jsonl')
        with open(cand, 'w') as f:
            for c in self.cands:
                f.write(json.dumps(c) + '\n')
        try:
            dc.CANDIDATES, dc.CACHE, dc.HITS, dc.META = cand, self.cache, self.hits, self.meta
            orig_check = dc.check
            dc.DohResolver = lambda: FakeResolver(blocked=True)
            dc.check = lambda c, r, threads=1: orig_check(c, r, self.cache, self.hits, self.meta, threads=threads,
                                                          log=lambda *a: None)
            self.assertEqual(dc.main([]), 2)
            self.assertFalse(os.path.exists(self.hits))
            dc.CANDIDATES = os.path.join(self.tmp, 'missing.jsonl')
            self.assertEqual(dc.main([]), 1)
        finally:
            dc.CANDIDATES, dc.CACHE, dc.HITS, dc.META, dc.DohResolver = old
            dc.check = orig_check


class Doh(unittest.TestCase):
    class Opener:
        def __init__(self, script):
            self.script, self.urls = list(script), []

        def open(self, req, timeout=None):
            self.urls.append(req.full_url)
            item = self.script.pop(0)
            if isinstance(item, Exception):
                raise item
            import io

            class R(io.BytesIO):
                def __enter__(s):
                    return s

                def __exit__(s, *a):
                    return False
            return R(json.dumps(item).encode())

    def test_query_and_retry(self):
        op = self.Opener([OSError('connection reset'), {'Status': 0, 'Answer': [{'type': 1, 'data': '192.0.2.1'}]}])
        r = dc.DohResolver(opener=op, retries=3)
        import time as _t
        real, _t.sleep = _t.sleep, lambda s: None
        try:
            self.assertTrue(r('zyxolawncare.com'))
        finally:
            _t.sleep = real
        self.assertEqual(op.urls[0], 'https://dns.google/resolve?name=zyxolawncare.com&type=A')
        self.assertEqual(len(op.urls), 2)

    def test_proxy_403_is_blocked_at_once(self):
        op = self.Opener([urllib.error.URLError(OSError('Tunnel connection failed: 403 Forbidden'))])
        with self.assertRaises(dc.Blocked):
            dc.DohResolver(opener=op)('zyxolawncare.com')
        self.assertEqual(len(op.urls), 1)                                       # no retry against a refusal

    def test_nxdomain(self):
        self.assertFalse(dc.DohResolver(opener=self.Opener([{'Status': 3}]))('nope-zyxo.com'))


if __name__ == '__main__':
    unittest.main()
