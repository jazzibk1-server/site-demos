#!/usr/bin/env python3
"""Guess each lead candidate's obvious web address and see whether it exists (DNS over HTTPS).

Why: a web check of 100 random leads found 15 with their own website, and 8 of those 15 sat on an address that is
just the business name squashed together: the name with or without llc/ltd/the, "&" written "and", optional
hyphens, plus .com/.net (US) or .co.uk/.com/.uk (UK). Overture simply did not list the site.

Run order:  python3 factory/verify.py        (writes factory/out/domain_candidates.jsonl: rows that pass the
                                              other hard checks)
            python3 factory/domain_check.py  (this script: looks the guesses up)
            python3 factory/verify.py        (rejects every id in domain_hits.jsonl: "guessed_domain_resolves")

In:   factory/out/domain_candidates.jsonl   one {id, name, country, name_count} per line
Out:  factory/data/domain_cache.jsonl       every definitive answer {domain, resolves, checked}; appended as it
                                            arrives, so a stopped run resumes where it left off
      factory/data/domain_hits.jsonl        {id, domain}: the first guess that resolves, one line per candidate
      factory/data/domain_check_meta.json   counts and date of the last complete run

Lookup: GET https://dns.google/resolve?name=<domain>&type=A (JSON). Status 0 with an A record = exists, status 3
(NXDOMAIN) or no A record = does not. Goes through HTTPS_PROXY with the CA bundle /root/.ccr/ca-bundle.crt when
present. Standard library only. No other resolver is tried: if dns.google cannot be reached the script says so,
exits with code 2 and writes NO hits file (a partial file would make verify.py think the lookup had run).

Which names are NOT guessed (a hit would say nothing about this business):
- the name part has fewer than MIN_LETTERS (6) letters;
- every word is a generic trade or filler word ("cleaning services", "the lawn care company"): that address
  belongs to somebody, almost never to this row;
- the same name is carried by two or more different phones in the pull (name_count >= 2): a namesake owns it.
What a hit means: the address exists. It may be a namesake in another town or a parked domain, so this check costs
some real leads; it is kept hard because a preview site offered to a business that already has one is the worse
error. stats.json reports how many rows it removes.
"""
import datetime
import json
import os
import re
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, 'data')
OUT = os.path.join(HERE, 'out')
CANDIDATES = os.path.join(OUT, 'domain_candidates.jsonl')
CACHE = os.path.join(DATA, 'domain_cache.jsonl')
HITS = os.path.join(DATA, 'domain_hits.jsonl')
META = os.path.join(DATA, 'domain_check_meta.json')
DOH_URL = 'https://dns.google/resolve'
CA_BUNDLE = '/root/.ccr/ca-bundle.crt'
PROBE_DOMAIN = 'example.com'                     # reserved name that always resolves: the reachability test
MIN_LETTERS = 6
TLDS = {'US': ('.com', '.net'), 'UK': ('.co.uk', '.com', '.uk'), 'GB': ('.co.uk', '.com', '.uk')}
LEGAL = {'llc', 'ltd', 'limited', 'inc', 'incorporated', 'co', 'corp', 'corporation', 'company', 'plc', 'llp', 'lp'}
MAX_FAILED_SHARE = 0.01                          # more unanswered lookups than this: no hits file, run again
THREADS = 32
# Words that make a name generic: a guess built only from these is skipped.
GENERIC = set('''a1 a an and the of for all any my your our best pro pros professional professionals quality
affordable premier elite perfect superior family local city town county national american british uk usa mr mrs
service services solutions company co group care clean cleaning cleaners cleaner cleans lawn lawns garden gardens
gardening gardener gardeners handyman pest control tree trees pool pools window windows carpet carpets painting
painters painter decorating decorators decorator landscaping landscapes landscape mobile detailing detail auto car
valeting valet removals removal moving movers pet pets dog dogs walking walker walkers sitting home house property
maintenance sweep chimney gutter gutters junk hauling pressure washing power wash general domestic commercial
residential green grass cutting man van handy helping hands express first choice number one top total complete
master masters expert experts plus more just'''.split())


class Blocked(Exception):
    """The resolver host cannot be reached at all (proxy refusal, no network)."""


class LookupFailed(Exception):
    """One lookup got no definitive answer after the retries."""


# ---------------------------------------------------------------------------------------------- guesses
def name_tokens(name):
    s = (name or '').lower().replace('&', ' and ').replace('+', ' and ')
    s = s.replace("'", '').replace('\u2019', '')
    try:
        import unicodedata
        s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode('ascii')
    except Exception:
        pass
    return re.findall(r'[a-z0-9]+', s)


def _variants(tokens):
    """Token lists to try: as written, without the legal ending, without a leading 'the', without both."""
    out = []

    def add(t):
        if t and t not in out:
            out.append(t)
    add(tokens)
    core = list(tokens)
    while core and core[-1] in LEGAL:
        core = core[:-1]
    add(core)
    for t in (tokens, core):
        if t and t[0] == 'the':
            add(t[1:])
    return out


def is_generic(tokens):
    """True when nothing in the name is distinctive: every word is a trade or filler word (or one letter)."""
    words = [t for t in tokens if t not in LEGAL]
    return not words or all(t in GENERIC or len(t) <= 1 for t in words)


def guesses(name, country, name_count=1):
    """Ordered list of addresses to try for this business. Empty when a guess would be meaningless."""
    tokens = name_tokens(name)
    if not tokens or is_generic(tokens) or (name_count or 1) >= 2:
        return []
    out = []
    for toks in _variants(tokens):
        forms = [''.join(toks)]
        if len(toks) > 1:
            forms.append('-'.join(toks))
        for label in forms:
            if len(re.sub(r'[^a-z]', '', label)) < MIN_LETTERS or len(label) > 63:
                continue
            for tld in TLDS.get(country, ()):
                d = label + tld
                if d not in out:
                    out.append(d)
    return out


# ---------------------------------------------------------------------------------------------- resolver
def _opener():
    ctx = ssl.create_default_context()
    if os.path.exists(CA_BUNDLE):
        ctx.load_verify_locations(cafile=CA_BUNDLE)
    # ProxyHandler() with no argument reads HTTPS_PROXY / https_proxy from the environment
    return urllib.request.build_opener(urllib.request.ProxyHandler(), urllib.request.HTTPSHandler(context=ctx))


def _is_block(err):
    text = str(getattr(err, 'reason', err))
    code = getattr(err, 'code', None)
    return code in (403, 407) or 'Tunnel connection failed' in text or '403' in text or '407' in text


class DohResolver:
    """resolver(domain) -> True / False. Raises Blocked or LookupFailed."""

    def __init__(self, url=DOH_URL, retries=4, timeout=15, opener=None):
        self.url, self.retries, self.timeout = url, retries, timeout
        self._local = threading.local()
        self._opener = opener

    def _open(self, full):
        op = self._opener or getattr(self._local, 'op', None)
        if op is None:
            op = self._local.op = _opener()
        return op.open(urllib.request.Request(full, headers={'Accept': 'application/dns-json'}), timeout=self.timeout)

    def __call__(self, domain):
        full = self.url + '?' + urllib.parse.urlencode({'name': domain, 'type': 'A'})
        last = None
        for attempt in range(self.retries):
            try:
                with self._open(full) as resp:
                    data = json.loads(resp.read().decode('utf-8'))
                return parse_answer(data)
            except (urllib.error.URLError, OSError) as e:
                if _is_block(e):
                    raise Blocked(str(getattr(e, 'reason', e)))
                last = e
            except (ValueError, LookupFailed) as e:           # bad JSON, SERVFAIL: try again
                last = e
            time.sleep(0.5 * (2 ** attempt))
        raise LookupFailed('%s: %s' % (domain, last))


def parse_answer(data):
    """dns.google JSON -> True (has an A record) / False (does not exist). Other statuses are not definitive."""
    status = data.get('Status')
    if status == 3:
        return False
    if status != 0:
        raise LookupFailed('dns status %r' % status)
    return any(a.get('type') == 1 for a in (data.get('Answer') or []))


# ---------------------------------------------------------------------------------------------- run
def load_cache(path):
    cache = {}
    if os.path.exists(path):
        for line in open(path, encoding='utf-8'):
            try:
                row = json.loads(line)
                cache[row['domain']] = bool(row['resolves'])
            except (ValueError, KeyError):
                continue                                     # a half-written last line after a crash
    return cache


def load_candidates(path):
    rows = []
    for line in open(path, encoding='utf-8'):
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def check(candidates, resolver, cache_path=CACHE, hits_path=HITS, meta_path=META, threads=THREADS, today=None,
          log=print):
    """Look up every guess not already cached, then write the hits. Returns the meta dict.
    Raises Blocked when the resolver is unreachable (nothing but the cache is written)."""
    today = today or datetime.date.today().isoformat()
    cache = load_cache(cache_path)
    per_row = [(c['id'], guesses(c.get('name'), c.get('country'), c.get('name_count', 1))) for c in candidates]
    wanted = []
    seen = set()
    for _, gs in per_row:
        for d in gs:
            if d not in cache and d not in seen:
                seen.add(d)
                wanted.append(d)
    skipped = sum(1 for _, gs in per_row if not gs)
    log('domain_check: %d candidates, %d skipped (short, generic or shared name), %d guesses, %d already cached, '
        '%d to look up' % (len(per_row), skipped, sum(len(g) for _, g in per_row),
                           sum(1 for _, g in per_row for d in g if d in cache), len(wanted)))
    if wanted:                                               # reachability first: fail fast and plainly
        try:
            if resolver(PROBE_DOMAIN) is not True:
                raise Blocked('the resolver says %s does not exist: its answers cannot be trusted' % PROBE_DOMAIN)
        except LookupFailed as e:
            raise Blocked(str(e))
    failed = []
    blocked = []
    lock = threading.Lock()
    os.makedirs(os.path.dirname(cache_path) or '.', exist_ok=True)
    t0 = time.time()
    with open(cache_path, 'a', encoding='utf-8') as cf:
        def one(domain):
            if blocked:
                return
            try:
                ans = resolver(domain)
            except Blocked as e:
                blocked.append(str(e))
                return
            except LookupFailed:
                with lock:
                    failed.append(domain)
                return
            with lock:
                cache[domain] = ans
                cf.write(json.dumps({'domain': domain, 'resolves': ans, 'checked': today}) + '\n')
                if len(cache) % 2000 == 0:
                    cf.flush()
                    log('  %d answers, %.0fs' % (len(cache), time.time() - t0))
        if wanted:
            with ThreadPoolExecutor(max(1, threads)) as ex:
                list(ex.map(one, wanted))
    if blocked:
        raise Blocked(blocked[0])
    if wanted and len(failed) > MAX_FAILED_SHARE * len(wanted):
        raise LookupFailed('%d of %d lookups got no answer; answers so far are cached, run again to resume'
                           % (len(failed), len(wanted)))
    hits = []
    for rid, gs in per_row:
        for d in gs:
            if cache.get(d):
                hits.append({'id': rid, 'domain': d})
                break
    tmp = hits_path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        for h in hits:
            f.write(json.dumps(h) + '\n')
    os.replace(tmp, hits_path)
    meta = {'checked': today, 'candidates': len(per_row), 'skipped_generic_or_short_or_shared': skipped,
            'looked_up_now': len(wanted), 'unanswered': len(failed), 'domains_in_cache': len(cache),
            'hits': len(hits), 'resolver': DOH_URL}
    if meta_path:
        json.dump(meta, open(meta_path, 'w'), indent=1)
    log('domain_check: %d of %d candidates have a guessed address that exists -> %s'
        % (len(hits), len(per_row), hits_path))
    return meta


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not os.path.exists(CANDIDATES):
        print('domain_check: %s is missing. Run python3 factory/verify.py first.' % CANDIDATES)
        return 1
    threads = THREADS
    for a in argv:
        if a.startswith('--threads='):
            threads = int(a.split('=', 1)[1])
    try:
        check(load_candidates(CANDIDATES), DohResolver(), threads=threads)
    except Blocked as e:
        print('domain_check: CANNOT REACH dns.google from this machine (%s).' % e)
        print('domain_check: no lookups were made and NO hits file was written. Ask for the host dns.google to be '
              'allowed, then run this script again. verify.py keeps working without it and says so in stats.json.')
        return 2
    except LookupFailed as e:
        print('domain_check: stopped, %s. No hits file was written.' % e)
        return 3
    return 0


if __name__ == '__main__':
    sys.exit(main())
