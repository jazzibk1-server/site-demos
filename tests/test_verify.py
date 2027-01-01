"""Tests for factory/verify.py and factory/geo.py. Every row here is invented: names are made up, US phones use
the fictional 555-01xx block, UK phones use Ofcom's reserved drama ranges (07700 900xxx, 01632 960xxx)."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'factory'))
import geo  # noqa: E402
import verify as v  # noqa: E402

T2F = dict(v.FALLBACK_TAX_TO_FAMILY)
TOWNS = {  # invented town names on a small grid
    ('US', 'Alphaville'): (39.700, -84.200), ('US', 'Betatown'): (39.750, -84.150),
    ('US', 'Gammaburg'): (39.800, -84.100), ('US', 'Deltaford'): (39.650, -84.300),
    ('US', 'Epsilon Falls'): (39.900, -84.000), ('US', 'Zetaport'): (39.600, -84.400),
    ('US', 'Farawayton'): (44.000, -90.000),
    ('GB', 'Northwick'): (53.750, -0.350), ('GB', 'Southwick'): (53.700, -0.400),
    ('GB', 'Eastwick'): (53.760, -0.250), ('GB', 'Westwick'): (53.740, -0.480),
    ('GB', 'Midwick'): (53.800, -0.420), ('GB', 'Overwick'): (53.650, -0.300),
}
_n = [0]


def row(name, tax='landscaping', town='Alphaville', country='US', phone='auto', status='open', conf=0.9,
        sources=('meta', 'Overture', 'Overture-signals'), websites=(), socials=(), emails=(), brand=None,
        rid=None, locality=None, region='auto', postcode='auto'):
    _n[0] += 1
    lat, lon = TOWNS[(country, town)]
    if phone == 'auto':
        phone = ('+1937555%04d' % (100 + _n[0] % 100)) if country == 'US' else ('+447700900%03d' % (_n[0] % 1000))
    return {
        'id': rid or 'id-%04d' % _n[0], 'name': name, 'tax': tax, 'confidence': conf, 'websites': list(websites),
        'socials': list(socials), 'emails': list(emails), 'phones': [phone] if phone else [], 'brand_name': brand,
        'brand_wikidata': None, 'freeform': '12 Invented Street', 'locality': locality or town,
        'region': ('US-OH' if country == 'US' else None) if region == 'auto' else region,
        'postcode': ('45400' if country == 'US' else 'HU5 3QA') if postcode == 'auto' else postcode,
        'country': country, 'operating_status': status, 'src_datasets': list(sources),
        'src_update_times': ['2026-12-01T00:00:00Z'] * len(sources), 'lon': lon + 0.001 * (_n[0] % 5),
        'lat': lat + 0.001 * (_n[0] % 7),
    }


def filler():
    """Three ordinary listings with websites in every town, so each town is known to the gazetteer."""
    out = []
    for (country, town) in TOWNS:
        for i in range(3):
            out.append(row('Filler %s Shop %d' % (town, i), tax='painting', town=town, country=country,
                           websites=['https://filler-%s-%d.example' % (geo.loc_key(town).replace(' ', ''), i)],
                           phone=('+1937555%04d' % (9000 + len(out))) if country == 'US'
                           else ('+441632960%03d' % len(out))))
    return out


def run(new, old=None, phoneweb=(), suppress=frozenset()):
    new = filler() + new
    old = [dict(r) for r in new] if old is None else old
    leads, rejects, stats = v.verify_rows(new, old, phoneweb, suppress, T2F)
    return {L['id']: L for L in leads}, {R['id']: R for R in rejects}, stats


class Phones(unittest.TestCase):
    def test_us(self):
        p = v.norm_phone('+19375550142', 'US')
        self.assertEqual((p['e164'], p['display'], p['kind'], p['ok']), ('+19375550142', '(937) 555-0142', 'unknown', True))
        self.assertEqual(v.norm_phone('(937) 555-0142', 'US')['e164'], '+19375550142')
        self.assertEqual(v.norm_phone('+18005550142', 'US')['reason'], 'toll_free')
        self.assertFalse(v.norm_phone('+19005550142', 'US')['ok'])
        self.assertFalse(v.norm_phone('+1937555014', 'US')['ok'])
        self.assertFalse(v.norm_phone('+10375550142', 'US')['ok'])
        self.assertEqual(v.norm_phone(None, 'US')['reason'], 'missing')

    def test_uk(self):
        m = v.norm_phone('+447700900123', 'GB')
        self.assertEqual((m['e164'], m['display'], m['kind'], m['ok']), ('+447700900123', '07700 900123', 'mobile', True))
        l = v.norm_phone('01632 960014', 'GB')
        self.assertEqual((l['e164'], l['display'], l['kind']), ('+441632960014', '01632 960014', 'landline'))
        self.assertEqual(v.norm_phone('+442079460123', 'GB')['display'], '020 7946 0123')
        self.assertEqual(v.norm_phone('+441134960123', 'GB')['display'], '0113 496 0123')
        for bad in ('+448001111111', '+449098790000', '+448451234567', '+447012345678', '+443001234567',
                    '+19375550142', '+44770090012'):
            self.assertFalse(v.norm_phone(bad, 'GB')['ok'], bad)

    def test_canon_digits(self):
        self.assertEqual(v.canon_digits(19375550142), '+19375550142')
        self.assertEqual(v.canon_digits('9375550142'), '+19375550142')
        self.assertEqual(v.canon_digits('447700900123'), '+447700900123')


class Text(unittest.TestCase):
    def test_names(self):
        self.assertEqual(v.clean_name('  EXAMPLE LAWN CARE LLC '), 'Example Lawn Care LLC')
        self.assertEqual(v.clean_name('Example lawn care'), 'Example lawn care')      # mixed case: untouched
        self.assertEqual(v.clean_name("SAM'S A1 MOWING"), "Sam's A1 Mowing")
        self.assertEqual(v.name_key('The Example Lawn Care, LLC'), 'example lawn care')
        self.assertEqual(v.slugify("Sam's Lawn & Garden Care"), 'sams-lawn-and-garden-care')
        self.assertEqual(v.slugify('!!!'), 'business')

    def test_locality(self):
        self.assertEqual(geo.clean_locality('HULL'), 'Hull')
        self.assertEqual(geo.clean_locality('STOKE-ON-TRENT'), 'Stoke-on-Trent')
        self.assertEqual(geo.clean_locality('NEWCASTLE UPON TYNE'), 'Newcastle upon Tyne')
        self.assertEqual(geo.clean_locality('Dayton, OH'), 'Dayton')
        self.assertEqual(geo.clean_locality('Berkeley Twp'), 'Berkeley Twp')
        for bad in (None, '', '45402', 'UK', 'X', 'HU5 3QA'):
            self.assertEqual(geo.clean_locality(bad), '', bad)
        self.assertEqual(geo.us_state('US-OH'), 'OH')
        self.assertEqual(geo.us_state('OH'), 'OH')
        self.assertEqual(geo.us_state('GB-ENG'), '')
        self.assertEqual(geo.uk_region('GB-KEN'), 'Kent')
        self.assertEqual(geo.uk_postcode_area('HU5 3QA'), 'HU')

    def test_email(self):
        self.assertEqual(v.classify_email('Sam@Gmail.com'), ('sam@gmail.com', 'free'))
        self.assertEqual(v.classify_email('sam@btinternet.com')[1], 'free')
        self.assertEqual(v.classify_email('sam@gmail.con'), (None, 'typo'))
        self.assertEqual(v.classify_email('sam@gamil.com')[1], 'typo')
        self.assertEqual(v.classify_email('info@examplelawncare.example')[1], 'own')
        self.assertEqual(v.classify_email('not an email')[1], 'none')

    def test_sites(self):
        self.assertTrue(v.is_real_site('https://www.examplelawncare.example/contact'))
        self.assertFalse(v.is_real_site('https://www.facebook.com/examplelawn'))
        self.assertFalse(v.is_real_site('https://maps.app.goo.gl/abc'))
        self.assertFalse(v.is_real_site(''))
        self.assertTrue(v.is_social('http://instagram.com/examplelawn'))
        self.assertEqual(v.domain_label('examplemaids.co.uk'), 'examplemaids')


class Routing(unittest.TestCase):
    def r(self, tax, name):
        return v.route_trade(tax, name, T2F)

    def test_keeps_family(self):
        self.assertEqual(self.r('landscaping', 'Example Lawn Care')['family'], 'lawn')
        self.assertTrue(self.r('gardener', 'Oak Property Maintenance')['name_ok'])

    def test_reroutes_by_name(self):
        self.assertEqual(self.r('gardener', 'Example Tree Service')['family'], 'tree')
        self.assertEqual(self.r('gardener', 'Example Snow Removal')['family'], 'snow')
        self.assertEqual(self.r('cleaning_service', 'Example Carpet Cleaning')['family'], 'carpet')
        self.assertEqual(self.r('junk_removal_and_hauling', 'Example Removals')['family'], 'move')
        self.assertEqual(self.r('handyman', 'Example Painting')['family'], 'paint')
        self.assertEqual(self.r('window_washing', 'Example Cleaning Services')['family'], 'windows')

    def test_rejects_other_business(self):
        for tax, name in (('gardener', 'Example Self Storage'), ('gardener', 'Example Landscape Supply'),
                          ('gardener', 'Example Garden Centre'), ('landscaping', 'Example Roofing'),
                          ('painting', 'Example Auto Body'), ('dog_walker', 'Example Dog Grooming'),
                          ('cleaning_service', 'Example Office Cleaning'), ('carpet_cleaning', 'Example Carpets'),
                          ('pool_cleaning', 'Example Pool Hall'), ('home_cleaning', 'Example Ironing Services'),
                          ('janitorial_service', 'Example Janitorial'), ('furniture_assembly', 'Example Upholstery'),
                          ('landscaping', '12')):
            self.assertFalse(self.r(tax, name)['ok'], name)

    def test_name_only_categories(self):
        self.assertEqual(self.r('janitorial_service', 'Example Home Maids')['family'], 'clean')
        self.assertTrue(self.r('pool_and_hot_tub_service', 'Example Pool Service')['ok'])
        self.assertFalse(self.r('pool_and_hot_tub_service', 'Example Pools')['ok'])

    def test_bare_name_is_soft(self):
        res = self.r('gardener', 'J Example')
        self.assertTrue(res['ok'])
        self.assertFalse(res['name_ok'])
        self.assertFalse(self.r('pool_cleaning', 'Example Pools')['name_ok'])

    def test_man_and_van(self):
        self.assertEqual(self.r('mover', 'Example Man and Van Hire')['family'], 'move')
        self.assertFalse(self.r('mover', 'Example Van Hire')['ok'])


class EndToEnd(unittest.TestCase):
    def test_grade_a(self):
        good = row('Example Lawn Care', socials=['https://www.facebook.com/examplelawncare'],
                   emails=['owner@gmail.com'])
        leads, rejects, stats = run([good])
        L = leads[good['id']]
        self.assertEqual(L['grade'], 'A')
        self.assertTrue(all(L['checks'].values()))
        self.assertEqual((L['country'], L['family'], L['region'], L['locality']), ('US', 'lawn', 'OH', 'Alphaville'))
        self.assertEqual(L['phone_kind'], 'unknown')
        self.assertTrue(L['phone_e164'].startswith('+1937555'))
        self.assertEqual(L['path'], 'us/oh/alphaville/example-lawn-care')
        self.assertEqual(L['email'], 'owner@gmail.com')
        self.assertEqual(L['areas'][0], 'Alphaville')
        self.assertEqual(L['areas'][1], 'Betatown')                   # nearest first
        self.assertTrue(5 <= len(L['areas']) <= 8)
        self.assertNotIn('Farawayton', L['areas'])
        self.assertEqual(sorted(L['sources']), ['Overture-signals', 'meta'])
        for key in ('id', 'name', 'country', 'tax', 'family', 'phone_e164', 'phone_display', 'phone_kind', 'locality',
                    'region', 'postcode', 'lat', 'lon', 'areas', 'email', 'socials', 'confidence', 'sources',
                    'checks', 'grade', 'slug', 'path'):
            self.assertIn(key, L)
        self.assertNotIn('Invented Street', json.dumps(L))            # street address never leaves stage 2
        self.assertNotIn('freeform', L)

    def test_uk_mobile_and_caps(self):
        uk = row('EXAMPLE GARDEN SERVICES', tax='gardener', town='Northwick', country='GB', locality='NORTHWICK',
                 sources=('BrightQuery', 'Overture'), phone='+447700900777')
        leads, rejects, _ = run([uk])
        L = leads[uk['id']]
        self.assertEqual((L['country'], L['locality'], L['name']), ('UK', 'Northwick', 'Example Garden Services'))
        self.assertEqual((L['phone_kind'], L['phone_display']), ('mobile', '07700 900777'))
        self.assertEqual(L['grade'], 'B')                              # single source, no social profile
        self.assertFalse(L['checks']['multi_source'])
        self.assertEqual(L['path'], 'uk/northwick/example-garden-services')

    def test_hard_rejects(self):
        closed = row('Example Mowing One', status='permanently_closed')
        nophone = row('Example Mowing Two', phone=None)
        tollfree = row('Example Mowing Three', phone='+18005550199')
        branded = row('Example Mowing Four', brand='Example Brand')
        owndomain = row('Example Mowing Five', emails=['hello@examplemowingfive.example'])
        chainfeed = row('Example Mowing Six', sources=('Uberall', 'Overture'))
        nosign = row('Example Mowing Seven', status=None, conf=0.2, sources=('meta', 'Overture'),
                     socials=['https://facebook.com/x7'])
        storage = row('Example Self Storage', tax='gardener')
        leads, rejects, _ = run([closed, nophone, tollfree, branded, owndomain, chainfeed, nosign, storage])
        self.assertEqual(rejects[closed['id']]['failed'], 'open')
        self.assertEqual(rejects[nophone['id']]['failed'], 'has_phone')
        self.assertEqual(rejects[tollfree['id']]['why'], 'toll_free')
        self.assertEqual(rejects[branded['id']]['why'], 'brand_field')
        self.assertEqual(rejects[owndomain['id']]['why'], 'email_on_own_domain')
        self.assertEqual(rejects[chainfeed['id']]['why'], 'chain_listing_feed')
        self.assertEqual(rejects[nosign['id']]['why'], 'no_status_and_no_sign_of_life')
        self.assertEqual(rejects[storage['id']]['failed'], 'trade_ok')
        self.assertFalse(set(leads) & {closed['id'], nophone['id'], tollfree['id'], branded['id'], owndomain['id'],
                                       chainfeed['id'], nosign['id'], storage['id']})

    def test_no_status_with_sign_of_life_passes(self):
        ok = row('Example Hedge Cutting', status=None, conf=0.6, sources=('meta', 'Overture'),
                 socials=['https://facebook.com/examplehedge'])
        leads, _, _ = run([ok])
        self.assertEqual(leads[ok['id']]['grade'], 'A')

    def test_hidden_websites(self):
        a = row('Example Yard Care', phone='+19375550111')
        a_site = row('Example Yard Care Inc', phone='+19375550111', websites=['https://exampleyardcare.example'],
                     tax='contractor')
        b = row('Example Grass Cutting', phone='+19375550112')
        b_old = dict(b, websites=['http://examplegrass.example'])
        c = row('Example Turf Care', phone='+19375550113')
        d = row('Example Weed Pulling', phone='+19375550114', websites=['https://www.facebook.com/exampleweed'])
        e = row('Example Mulch Spreading', phone='+19375550115')
        e_twin = row('Example Mulch Spreading', phone='+19375550116', websites=['https://examplemulch.example'])
        new = [a, a_site, b, c, d, e, e_twin]
        old = filler() + [dict(r) for r in (a, a_site, b_old, c, d, e, e_twin)]
        leads, rejects, _ = run(new, old=old, phoneweb=[(19375550113, 'exampleturf.example'),
                                                        (19375550114, 'facebook.com')])
        self.assertEqual(rejects[a['id']]['why'], 'same_phone_has_website')
        self.assertEqual(rejects[b['id']]['why'], 'website_in_previous_release')
        self.assertEqual(rejects[c['id']]['why'], 'same_phone_has_website_other_category')
        self.assertEqual(rejects[e['id']]['why'], 'same_name_and_town_has_website')
        self.assertIn(d['id'], leads)                                  # a Facebook page is not a website
        self.assertIn('https://www.facebook.com/exampleweed', leads[d['id']]['socials'])
        self.assertNotIn(a_site['id'], leads)
        self.assertNotIn(a_site['id'], rejects)                        # rows with a website are not candidates

    def test_chain_by_repeated_name(self):
        towns = ['Alphaville', 'Betatown', 'Gammaburg', 'Deltaford', 'Epsilon Falls']
        branches = [row('Zyxo Green Lawn Pros', town=t) for t in towns]
        prefix = row('Zyxo Green Lawn Pros of Zetaport', town='Zetaport')
        branches += [row('Zyxo Green Lawn Pros', town=t) for t in ('Zetaport', 'Farawayton', 'Alphaville')]
        leads, rejects, _ = run(branches + [prefix])
        for b in branches:
            self.assertEqual(rejects[b['id']]['failed'], 'no_website')
        self.assertEqual(rejects[prefix['id']]['why'], 'chain_name_prefix')

    def test_known_chain_and_suppress(self):
        chain = row('Merry Maids of Alphaville', tax='home_cleaning')
        s1 = row('Example Leaf Raking')
        s2 = row('Example Lawn Edging', phone='+19375550177')
        keep = row('Example Lawn Seeding')
        leads, rejects, _ = run([chain, s1, s2, keep], suppress={s1['id'], '+19375550177'})
        self.assertEqual(rejects[chain['id']]['why'], 'known_chain')
        self.assertEqual(rejects[s1['id']]['failed'], 'not_suppressed')
        self.assertEqual(rejects[s2['id']]['failed'], 'not_suppressed')
        self.assertIn(keep['id'], leads)

    def test_duplicates(self):
        a = row('Example Lawn Mowing', phone='+19375550120', conf=0.95, emails=[])
        b = row('Example Lawn Mowing LLC', phone='+19375550120', conf=0.5, emails=['mow@yahoo.com'],
                sources=('BrightQuery', 'Overture'))
        c = row('Example Garden Tidy', phone='+19375550121')
        d = row('Example Garden Tidy', phone='+19375550122', conf=0.5)
        leads, rejects, _ = run([a, b, c, d])
        self.assertIn(a['id'], leads)
        self.assertEqual(rejects[b['id']]['failed'], 'not_duplicate')
        self.assertEqual(leads[a['id']]['email'], 'mow@yahoo.com')     # keeper inherits the duplicate's email
        self.assertIn('BrightQuery', leads[a['id']]['sources'])
        self.assertIn(c['id'], leads)
        self.assertTrue(rejects[d['id']]['why'].startswith('same_name_and_town_as:'))
        phones = [L['phone_e164'] for L in leads.values()]
        self.assertEqual(len(phones), len(set(phones)))

    def test_soft_checks_and_grades(self):
        new_only = row('Example Lawn Aeration', socials=['https://facebook.com/aer'])          # not in old release
        lowconf = row('Example Lawn Feeding', conf=0.3, socials=['https://facebook.com/feed'])
        person = row('J Q Example', tax='gardener', socials=['https://facebook.com/jq'])
        person_weak = row('K R Example', tax='gardener', sources=('BrightQuery', 'Overture'))
        two_soft = row('Example Lawn Rolling', conf=0.3, sources=('BrightQuery', 'Overture'))
        odd_town = row('Example Lawn Scarifying', locality='Nowhereham', socials=['https://facebook.com/sc'])
        rows = [new_only, lowconf, person, person_weak, two_soft, odd_town]
        old = filler() + [dict(r) for r in rows if r is not new_only]
        leads, rejects, stats = run(rows, old=old)
        self.assertEqual(leads[new_only['id']]['grade'], 'B')
        self.assertFalse(leads[new_only['id']]['checks']['seen_twice'])
        self.assertEqual(leads[lowconf['id']]['grade'], 'B')
        self.assertFalse(leads[lowconf['id']]['checks']['confident'])
        self.assertEqual(leads[person['id']]['grade'], 'B')            # bare name: allowed when all else is strong
        self.assertFalse(leads[person['id']]['checks']['name_ok'])
        self.assertTrue(rejects[person_weak['id']]['failed'].startswith('soft:'))
        self.assertTrue(rejects[two_soft['id']]['failed'].startswith('soft:'))
        self.assertEqual(leads[odd_town['id']]['grade'], 'B')
        self.assertFalse(leads[odd_town['id']]['checks']['locality_ok'])
        self.assertEqual(leads[odd_town['id']]['locality'], 'Nowhereham')   # never swapped for a nearby city
        self.assertEqual(stats['grades']['B']['US'], 4)
        steps = [f['step'] for f in stats['funnel']]
        self.assertEqual(steps[:3], ['pulled_newest_release', 'no_website_field', 'has_phone'])
        totals = [f['total'] for f in stats['funnel']]
        self.assertEqual(totals, sorted(totals, reverse=True))          # a funnel only narrows

    def test_no_usable_town_is_rejected(self):
        r = row('Example Lawn Dethatching', locality='45402')
        leads, rejects, _ = run([r])
        self.assertEqual(rejects[r['id']]['failed'], 'locality_ok')

    def test_reroute_and_unique_slugs(self):
        t = row('Example Tree Service', tax='gardener')
        a = row('Example Pressure Washing', tax='pressure_washing', town='Betatown', phone='+19375550130')
        b = row('Example Pressure Washing', tax='pressure_washing', town='Betatown', phone='+19375550131',
                locality='BETATOWN', rid='zz-last')
        leads, rejects, _ = run([t, a, b])
        self.assertEqual((leads[t['id']]['tax'], leads[t['id']]['family']), ('gardener', 'tree'))
        got = sorted(L['path'] for L in leads.values() if L['family'] == 'wash')
        self.assertEqual(len(got), 1)                                   # same name + town: one site
        paths = [L['path'] for L in leads.values()]
        self.assertEqual(len(paths), len(set(paths)))

    def test_paths_unique_for_similar_names(self):
        a = {'id': 'a', 'name': 'Example & Sons', 'country': 'US', 'region': 'OH', 'locality': 'Alphaville', 'grade': 'A'}
        b = {'id': 'b', 'name': 'Example and Sons', 'country': 'US', 'region': 'OH', 'locality': 'Alphaville', 'grade': 'B'}
        c = {'id': 'c', 'name': 'Example & Sons', 'country': 'UK', 'region': '', 'locality': 'Northwick', 'grade': 'A'}
        v.assign_paths([a, b, c])
        self.assertEqual(a['path'], 'us/oh/alphaville/example-and-sons')
        self.assertEqual(b['path'], 'us/oh/alphaville/example-and-sons-2')
        self.assertEqual(c['path'], 'uk/northwick/example-and-sons')

    def test_sample_is_seeded(self):
        leads = [{'id': 'x%03d' % i, 'grade': 'A' if i % 2 else 'B'} for i in range(300)]
        s1, s2 = v.draw_sample(leads), v.draw_sample(list(reversed(leads)))
        self.assertEqual([L['id'] for L in s1], [L['id'] for L in s2])
        self.assertEqual(sum(L['grade'] == 'A' for L in s1), 60)
        self.assertEqual(sum(L['grade'] == 'B' for L in s1), 40)


class WebEvidence(unittest.TestCase):
    def test_guessed_domain_hit_rejects(self):
        a = row('Example Lawn Striping')
        b = row('Example Lawn Levelling')
        new = filler() + [a, b]
        old = [dict(r) for r in new]
        lookup = []
        leads, rejects, stats = v.verify_rows(new, old, (), frozenset(), T2F, domain_hits=None, lookup_out=lookup)
        self.assertEqual({L['id'] for L in leads}, {a['id'], b['id']})
        self.assertFalse(stats['domain_lookup']['run'])
        self.assertIn('NOT RUN', stats['domain_lookup']['note'])
        self.assertEqual(sorted(c['id'] for c in lookup), sorted([a['id'], b['id']]))
        self.assertEqual(set(lookup[0]), {'id', 'name', 'country', 'name_count'})
        lookup2 = []
        leads, rejects, stats = v.verify_rows(new, old, (), frozenset(), T2F,
                                              domain_hits={a['id']: 'examplelawnstriping.example'}, lookup_out=lookup2)
        self.assertEqual([L['id'] for L in leads], [b['id']])
        rej = {R['id']: R for R in rejects}[a['id']]
        self.assertEqual((rej['failed'], rej['why']), ('no_website', 'guessed_domain_resolves'))
        self.assertTrue(stats['domain_lookup']['run'])
        self.assertEqual(stats['domain_lookup']['rows_failing_no_website']['US'], 1)
        self.assertEqual(len(lookup2), 2)                               # a hit row stays a lookup candidate

    def test_webcheck_rules_and_flags(self):
        site = row('Example Lawn One')
        fake = row('Example Lawn Two')
        wrong = row('Example Lawn Three')
        shut = row('Example Lawn Four')
        good = row('Example Lawn Five')
        vague = row('Example Lawn Six')
        none = row('Example Lawn Seven')

        def wc(r, **kw):
            base = {'id': r['id'], 'real': 'yes', 'trading': 'unknown', 'own_website': 'no', 'own_website_url': '',
                    'trade_match': 'yes', 'locality_match': 'yes', 'note': '', 'checked': '2027-01-01'}
            base.update(kw)
            return base
        web = {r['id']: w for r, w in (
            (site, wc(site, own_website='yes', own_website_url='https://example-one.example')),
            (fake, wc(fake, real='no')), (wrong, wc(wrong, trade_match='no')), (shut, wc(shut, trading='no')),
            (good, wc(good)), (vague, wc(vague, real='unknown', own_website='unknown')))}
        new = filler() + [site, fake, wrong, shut, good, vague, none]
        leads, rejects, stats = v.verify_rows(new, [dict(r) for r in new], (), frozenset(), T2F, webcheck=web)
        leads = {L['id']: L for L in leads}
        rej = {R['id']: R for R in rejects}
        self.assertEqual((rej[site['id']]['failed'], rej[site['id']]['why']), ('no_website', 'web_check_found_website'))
        self.assertEqual((rej[fake['id']]['failed'], rej[fake['id']]['why']), ('trade_ok', 'web_check_not_this_business'))
        self.assertEqual(rej[wrong['id']]['failed'], 'trade_ok')
        self.assertEqual((rej[shut['id']]['failed'], rej[shut['id']]['why']), ('open', 'web_check_not_trading'))
        self.assertEqual((leads[good['id']]['web_checked'], leads[good['id']]['web_confirmed']), (True, True))
        self.assertEqual((leads[vague['id']]['web_checked'], leads[vague['id']]['web_confirmed']), (True, False))
        self.assertEqual((leads[none['id']]['web_checked'], leads[none['id']]['web_confirmed']), (False, False))
        w = stats['web_check']
        self.assertEqual((w['rows_in_file'], w['rows_rejected'], w['leads_web_checked'], w['leads_web_confirmed']),
                         (6, 4, 2, 1))

    def test_updated_is_newest_real_source_date(self):
        r = row('Example Lawn Eight', sources=('meta', 'Overture', 'Overture-signals'))
        r['src_update_times'] = ['2026-10-12T00:00:00.000Z', '2026-12-11T15:27:28Z', '2026-11-07T12:59:50Z']
        self.assertEqual(v.newest_source_date(r), '2026-11-07')          # the 'Overture' build date is not a source
        new = filler() + [r]
        leads, _, _ = v.verify_rows(new, [dict(x) for x in new], (), frozenset(), T2F)
        self.assertEqual({L['id']: L for L in leads}[r['id']]['updated'], '2026-11-07')
        self.assertEqual(v.newest_source_date({'src_update_times': [], 'src_datasets': []}), '')
        self.assertEqual(v.newest_source_date({'src_update_times': ['2026-12-11T00:00:00Z'], 'src_datasets': ['Overture']}),
                         '2026-12-11')

    def test_state_files(self):
        import tempfile
        d = tempfile.mkdtemp()
        self.assertEqual(v.load_webcheck(os.path.join(d, 'webcheck.jsonl')), {})
        self.assertIsNone(v.load_domain_hits(os.path.join(d, 'domain_hits.jsonl')))
        with open(os.path.join(d, 'webcheck.jsonl'), 'w') as f:
            f.write(json.dumps({'id': 'x', 'real': 'unknown'}) + '\n\nnot json\n')
            f.write(json.dumps({'id': 'x', 'real': 'yes'}) + '\n')
        self.assertEqual(v.load_webcheck(os.path.join(d, 'webcheck.jsonl')), {'x': {'id': 'x', 'real': 'yes'}})
        with open(os.path.join(d, 'domain_hits.jsonl'), 'w') as f:
            f.write(json.dumps({'id': 'y', 'domain': 'examplelawn.example'}) + '\n')
        self.assertEqual(v.load_domain_hits(os.path.join(d, 'domain_hits.jsonl')), {'y': 'examplelawn.example'})
        with open(os.path.join(d, 'suppress.txt'), 'w') as f:
            f.write('# comment\nid-1\n+19375550188  # phone\n')
        self.assertEqual(v.load_suppress(os.path.join(d, 'suppress.txt')), {'id-1', '+19375550188'})
        old = os.environ.get('FQ_STATE_DIR')
        try:
            os.environ['FQ_STATE_DIR'] = d
            self.assertEqual(v.state_dir(), d)
            self.assertEqual(v.state_dir('/somewhere/else'), '/somewhere/else')
            self.assertEqual(v.load_suppress(), {'id-1', '+19375550188'})
            del os.environ['FQ_STATE_DIR']
            self.assertTrue(v.state_dir().endswith(os.path.join('factory', 'state')))
        finally:
            if old is not None:
                os.environ['FQ_STATE_DIR'] = old


class Geo(unittest.TestCase):
    def test_gazetteer(self):
        g = geo.Gazetteer(min_places=3)
        for (country, town), (lat, lon) in TOWNS.items():
            for i in range(3):
                g.add(country, 'OH' if country == 'US' else 'HU', town.upper(), lat + i * 0.001, lon)
        g.add('US', 'OH', 'Lonelyville', 39.71, -84.21)                 # one place only: not a known town
        g.finalize()
        self.assertEqual(g.get('US', 'OH', 'alphaville')[0], 'Alphaville')
        self.assertIsNone(g.get('US', 'OH', 'Lonelyville'))
        near = g.nearby('US', 39.70, -84.20, exclude_name='Alphaville', n=3, max_km=40)
        self.assertEqual(near[0], 'Betatown')
        self.assertNotIn('Alphaville', near)
        self.assertNotIn('Northwick', near)                             # other country never mixes in
        self.assertEqual(g.find_area('US', 'Alphaville', 39.70, -84.20), 'OH')
        self.assertAlmostEqual(geo.haversine_km(0, 0, 0, 1), 111.19, places=1)


if __name__ == '__main__':
    unittest.main()
