#!/usr/bin/env python3
"""Stage 2: turn the raw Overture pull into a verified lead list.

Run:  python3 factory/verify.py [--state <folder>]
      state folder = --state, else $FQ_STATE_DIR, else factory/state
In:   factory/data/places_<release>.parquet (two releases), factory/data/phoneweb_<release>.parquet,
      factory/data/domain_hits.jsonl (optional, from factory/domain_check.py: {id, domain}),
      <state>/suppress.txt (optional: one Overture id or E.164 phone per line),
      <state>/webcheck.jsonl (optional: one web-check result per line, see WEB CHECK below)
Out:  factory/out/leads.jsonl     grade A and B leads (contract record, plus updated, web_checked, web_confirmed)
      factory/out/rejects.jsonl   every no-website row that did not make it, with the failed check and why
      factory/out/stats.json      counts at every step, per country, trade, check and grade; thresholds and reasons
      factory/out/sample_review.jsonl   seeded random sample (60 A + 40 B) for a human precision check
      factory/out/domain_candidates.jsonl   rows that pass the other hard checks: the input of domain_check.py

A candidate is a row of the newest release whose websites field is empty (or holds only a social / map /
directory link). Hard checks reject; soft checks grade: A = no soft check failed, B = exactly one, else rejected.

THRESHOLDS AND WHY (measured on releases 2026-11-18.0 -> 2026-12-16.0; numbers are in stats.json "evidence")
- CONF_MIN 0.40. Overture confidence is source-specific: Foursquare rows are a constant 0.77, registry rows
  (BrightQuery) sit at 0.50/0.55, Meta rows spread 0-1. The only break in the curve is near 0.4: Meta rows under it
  vanish from the next monthly release about twice as often (15% vs 8%), fewer of them existed a month earlier
  (about 75% vs 90%) and more of them share a phone with a record marked closed. Above 0.4 the curve is flat, so a
  habit cut at 0.8 would throw away most real rows (all Foursquare, most registry rows) for no measured gain.
- Rows with NO operating status (Meta rows without an activity signal, all Foursquare rows) pass `open` only with
  a sign of life: confidence >= CONF_MIN, or the same phone on a second source, or on a row that is marked open.
- A closed record anywhere on the same phone (either release) fails `open`.
- `no_website` looks past the empty websites field: website in the previous release, the same phone on ANY listing
  with a website (all categories, both releases), the same name in the same town with a website, a brand field, a
  chain-management feed (Uberall, Birdeye, DAC, AllThePlaces, RenderSEO: 98% of such rows matched a closed or
  website record), a name seen in CHAIN_TOWNS or more towns, a known franchise, or an email on a non-freemail domain.
- CHAIN_TOWNS 5: a name on 5+ different phones in 5+ different towns is a chain, a franchise or a listing network.
- Toll-free, premium and non-geographic numbers fail `has_phone`: they cannot be tied to a local sole trader and
  cannot take a text.
- `name_ok` (soft, added to the contract list): the name carries a word of its trade. A bare personal or fantasy
  name can still be grade B, but only when every other soft check passes.

THRESHOLDS IN ONE PLACE
  CONF_MIN 0.40 | CHAIN_TOWNS 5 (phones and towns) | CHAIN_DOMAIN_PHONES 4 | LOCALITY_MAX_KM 30 | town known when 3+
  pulled places share it | grade A = 0 soft checks failed, B = 1, rejected = 2 or more | sample seed 20270101.

MEASURED AGAINST THE WEB (independent check of 100 random leads, 2027-01-01: 35 US-A, 20 US-B, 20 UK-A, 25 UK-B)
  64 traceable on the web, 2 not a business of that kind, 34 with no web trace at all.
  13 of the 64 traceable DO have their own website (US 10 of 36, UK 3 of 28), plus 2 more among the rest: 15 of 100.
  Grade A was no better than grade B on this. So the empty websites field is wrong for roughly one lead in five
  that can be traced, and no rule on the Overture row alone separates them.
  8 of the 15 sites sit on the business name squashed together (with or without llc/ltd/the, "&" as "and",
  optional hyphens) + .com/.net (US) or .co.uk/.com/.uk (UK). That pattern is what factory/domain_check.py looks
  up; every id in its domain_hits.jsonl fails `no_website` with the reason "guessed_domain_resolves". While that
  file is missing verify.py runs as before and stats.json says the lookup has not been run.

WEB CHECK (<state>/webcheck.jsonl, one JSON object per line)
  {id, real, trading, own_website, own_website_url, trade_match, locality_match, note, checked}; values yes/no/unknown.
  own_website yes -> fails no_website; real no or trade_match no -> fails trade_ok; trading no -> fails open.
  A lead with a row gets web_checked true, and web_confirmed true when real is yes and own_website is no.
  Leads without a row stay in with web_checked false. The last row for an id wins.

Standard library + pyarrow (reading parquet) only; the row logic itself is pure Python and unit-tested.
"""
import json
import os
import random
import re
import sys
import time
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import geo  # noqa: E402

DATA = os.path.join(HERE, 'data')
OUT = os.path.join(HERE, 'out')
DOMAIN_HITS = os.path.join(DATA, 'domain_hits.jsonl')


def state_dir(arg=None):
    """Where suppress.txt and webcheck.jsonl live: the argument, else $FQ_STATE_DIR, else factory/state."""
    return arg or os.environ.get('FQ_STATE_DIR') or os.path.join(HERE, 'state')

CONF_MIN = 0.40
CHAIN_TOWNS = 5
CHAIN_DOMAIN_PHONES = 4          # a website domain on 4+ different phones is a multi-branch operator
LOCALITY_MAX_KM = 30.0           # listing point must sit within this of the town's median point
SAMPLE_SEED = 20270101
HARD = ['has_phone', 'open', 'no_website', 'trade_ok', 'not_suppressed', 'not_duplicate']
SOFT = ['confident', 'seen_twice', 'multi_source', 'locality_ok', 'name_ok']

# ---------------------------------------------------------------------------------------------- families
FALLBACK_TAX_TO_FAMILY = {
    'lawn_service': 'lawn', 'landscaping': 'lawn', 'gardener': 'lawn', 'tree_service': 'tree',
    'home_cleaning': 'clean', 'cleaning_service': 'clean', 'carpet_cleaning': 'carpet',
    'window_washing': 'windows', 'pressure_washing': 'wash', 'gutter_service': 'gutter',
    'junk_removal_and_hauling': 'clear', 'auto_detailing': 'detail', 'handyman': 'handyman', 'mover': 'move',
    'dog_walker': 'dogwalk', 'pet_sitting': 'dogwalk', 'pool_cleaning': 'pool', 'chimney_sweep': 'chimney',
    'pest_control_service': 'pest', 'snow_removal_service': 'snow', 'pet_waste_removal': 'petwaste',
    'holiday_decorating_service': 'lights', 'painting': 'paint',
}
try:                                               # stage 3 owns the real map; the fallback is used only without it
    from presets import TAX_TO_FAMILY as _PRESET_MAP
    TAX_TO_FAMILY = dict(_PRESET_MAP)
    FAMILY_SOURCE = 'presets.py'
except Exception:                                  # presets.py missing or not importable yet
    TAX_TO_FAMILY = dict(FALLBACK_TAX_TO_FAMILY)
    FAMILY_SOURCE = 'fallback'
# Loose or commercial categories: pulled as evidence, but a row becomes a lead only when its NAME names a family.
NAME_ONLY_TAX = {'janitorial_service', 'office_cleaning', 'air_duct_cleaning_service', 'solar_panel_cleaning',
                 'packing_service', 'furniture_assembly', 'tv_mounting', 'house_sitting',
                 'pool_and_hot_tub_service', 'chimney_service'}
COMMERCIAL_CLEAN_TAX = {'janitorial_service', 'office_cleaning'}

_THING_REMOVAL = re.compile(
    r'\b(junk|rubbish|waste|snow|tree|stump|pest|wasp|bee|graffiti|asbestos|debris|trash|garbage|leaf|weed|moss|ice|'
    r'wildlife|animal|dent|wallpaper|mold|mould|stain|scrap|hair|poop|gum|bird|rodent|mole|vermin|tattoo|artex|'
    r'popcorn|paint|oil|odou?r|lead)\s+removals?\b')
# A STRONG word can confirm the listed family or re-route the row to another family.
STRONG = {
    'petwaste': r'poop|scoop|pooper|doody|\b(pet|dog) waste|\bdoo\b',
    'gutter': r'gutter|eavestrough|downspout',
    'chimney': r'chimney|\bsweeps?\b|\bflue|\bsoot',
    'snow': r'snow ?(removal|plow|plough|clear|shovel|blow|manag|service|and ice|& ice)|\bplowing|gritting|'
            r'\bice (control|management)',
    'lights': r'(christmas|holiday|xmas|festive).*(light|decor)|light(s|ing)? (install|hang)',
    'carpet': r'carpet.*(clean|care|steam|fresh|restor)|(clean|steam|fresh).*carpet|\brugs? (clean|wash)|'
              r'chem-?dry|steam ?clean|upholstery clean|carpet (doctor|medic|master|magic|wizard)',
    'windows': r'(window|glass).*(clean|wash)|(clean|wash).*(window|glass)|squeegee|\bwfp\b|pure water|'
               r'reach (and|&) wash|\bwindow (man|lad|wizard|genie)',
    'wash': r'pressure|power ?wash|jet ?wash|soft ?wash|(driveway|patio|roof|render|exterior) clean',
    'pool': r'\bpools?\b|\bswim',
    'pest': r'\bpests?\b|extermin|termite|\bbugs?\b|rodent|mosquito|wildlife|vermin|critter|wasp|bedbug|fumigat|'
            r'\brats?\b|\bmoles?\b|\binsect|roach|pigeon|bird control|varmint',
    'tree': r'\btree|arbor|arbour|\barb\b|stump|\btimber ?fell|\bfelling',
    'clear': r'\bjunk|rubbish|\btrash|garbage|debris|\bhaul|clearance|clear ?outs?\b|clean ?outs?\b|'
             r'waste (removal|clearance|collection|disposal)|dump runs?\b',
    'detail': r'detail|valet|car care|(auto|car) spa|ceramic coat|auto ?clean|car clean|mobile wash|\bbuff',
    'move': r'\bmov(e|es|er|ers|ing)\b|removals\b|\bremoval (service|compan|firm|men|man|specialist)|relocat|'
            r'van lines|\bman (and|&|n|with) (a )?van|\bman ?van\b',
    'dogwalk': r'\bdogs?\b|\bpets?\b|\bpaws?\b|\bwalk|sitt(er|ers|ing)\b|canine|pooch|hound|\bk-?9\b|\bwag|\bpup|'
               r'\bcats?\b|doggy|doggie|\bmutt|woof|whisker|\bbark|furry|\bleash|petcare',
    'paint': r'paint|decorat|\bdecor\b|\bbrush|wallpaper|\bstain(ing)?\b|colou?r',
    'clean': r'clean|\bmaids?\b|housekeep|domestic|\bdust|spotless|sparkl|spick|\btid(y|ied|ier)|\bmops?\b|scrub|'
             r'\bshin(e|y|ing)\b|gleam|pristine|immaculate|sanitis|sanitiz|hygien|squeaky|helping hands?|'
             r'home ?help|\bsuds|sudz|bubbl|broom',
    'lawn': r'lawn|landscap|scap(e|es|ing|er|ers)\b|garden|\bmow|\bturf|grass|\byards?\b|hedge|groundcare|'
            r'grounds ?(care|maint|keep|man)|horticult|\bweed|\bsod\b|mulch|strimm|topiar|shrub|'
            r'green ?(keeper|finger|thumb)|plant(s|ing|scape|scapes)?\b|flower ?beds?',
    'handyman': r'handy|odd ?jobs?\b|jack of all|multi ?trade|honey ?do|\bmr\.? ?fix|flat ?pack',
}
# A WEAK word only confirms the listed family (never re-routes).
WEAK = {
    'lawn': r'maint|outdoors?\b|exteriors?\b|\bgrounds\b|\bgreen|\bacres?\b|seasons|\bnature|\bearth|\bterra\b|'
            r'meadow|\bleaf|\bleaves|bloom|blossom|\broots?\b|\beden\b|\boak|cedar|willow|\bfern|\bivy\b|'
            r'\bproperty (care|service)|\bland\b|\bcut\b|\btrim',
    'handyman': r'maint|propert|repair|\bfix|improvement|\bjobs?\b|\bdiy\b|assembl|install|\bmount|renovat|'
                r'\bhome (service|help|care)',
    'clean': r'\bfresh|\bspruce',
    'detail': r'polish|\bwax|showroom|\bshine|\bgloss',
    'tree': r'\bwood|forest|\blog(s|ging)?\b|\bbranch|\boak|\bcanopy|\bsaw',
    'move': r'transport|\bvan\b|\bvans\b|deliver',
    'dogwalk': r'animal|\bcritter|\bfur\b|\btails?\b|kitty|\bhome ?boarding',
    'paint': r'\bfinish|interior|exterior|\broller|emulsion|\bdecs\b',
    'pest': r'environmental|\bcontrol\b|\btrap',
    'chimney': r'\bstove|fireplace|\bfire\b',
    'wash': r'\bwash|exterior|\bjet\b|driveway|patio',
    'windows': r'\bwindows?\b|\bshine|\bclear|\bpane|sparkl|clean',
    'carpet': r'\bclean|\bsteam|upholstery|\bfloor care',
    'gutter': r'\bfascia|\broofline',
    'clear': r'\bremoval|\bclear',
    'snow': r'\bwinter|\bice\b',
    'petwaste': r'\bwaste|\byard',
    'lights': r'\blight|christmas|holiday|decor',
}
REROUTE_ORDER = ['petwaste', 'gutter', 'chimney', 'snow', 'lights', 'carpet', 'windows', 'wash', 'pool', 'pest',
                 'tree', 'clear', 'detail', 'move', 'dogwalk', 'paint', 'clean', 'lawn', 'handyman']
# When the listed family is the general one, a more specific word in the name wins ("... Carpet Cleaning").
SPECIFIC_OVER_GENERAL = {'clean': ['carpet', 'windows', 'gutter', 'wash', 'chimney'], 'lawn': [], 'handyman': []}
_DOMESTIC = re.compile(r'\b(house|home|homes|maids?|domestic|residential|housekeep\w*)\b')

# Not a visiting home-service business at all: shops, depots, institutions, other sectors. Rejects whatever else
# the name says.
HARD_OFF = re.compile(
    r'\b(suppl(y|ies|ier|iers)|wholesale|nurser(y|ies)|garden cent(re|er)|farms?|stores?|outlet|superstore|'
    r'rentals?|equipment|machinery|manufactur\w*|distribut\w*|schools?|academy|college|university|church|'
    r'ministr(y|ies)|association|society|clubs?|council|county|township|department|dept|museum|golf|cemeter\w*|'
    r'funeral\w*|apartments?|realty|real estate|estate agents?|lettings?|insurance|restaurant|cafe|coffee|pizza|'
    r'grill|bakery|hotel|motel|salon|barbers?|nails|beauty|tattoo|dental|dentist\w*|clinic|hospital|medical|'
    r'pharmacy|chiropract\w*|veterinar\w*|vets?|attorneys?|solicitors?|law (firm|office)s?|bank|accountan\w*|'
    r'daycare|day care|dealership|(auto|car|truck) sales|tires?|tyres?|towing|collision|body ?shop|transmission|'
    r'auto (repair|glass|parts)|laundr\w*|laundromat|dry clean\w*|warehouse|trucking|courier|packaging|pallets?|'
    r'scrap|salvage|lumber|builders merchants?|landfill|sanitation|wastewater|sewer|septic|portable toilets?|'
    r'asbestos|software|marketing|photograph\w*|printing|printers|paintball|billiards?|bowling|gym|fitness|'
    r'yoga|massage|therapy|foundation|charity|trust|library|fire (dept|department|station)|police|post office|'
    r'plant hire|skip hire|tool hire|van hire|car hire|self storage|mini storage|storage units?|products?|'
    r'greenhouses?|auto ?body|autobody|bodyworks?|small engines?|'
    r'(engine|appliance|phone|computer|shoe|watch|auto|mower|bike|cycle) repairs?|parking lots?|street sweep\w*|'
    r'sales|demo|test listing)\b')
_HIRE = re.compile(r'\bhire\b')
_MAN_VAN = re.compile(r'\bman (and|&|n|with) (a )?van|\bman ?van\b')
# Another trade: rejects only when the name has no word of a family we cover.
SOFT_OFF = re.compile(
    r'\b(roof\w*|plumb\w*|electric\w*|hvac|heating|cooling|air condition\w*|construction|builders?|building|'
    r'contractors?|contracting|concrete|masonry|mason|paving|pavers?|asphalt|tarmac|fenc(e|es|ing)|excavat\w*|'
    r'drywall|plaster\w*|floor\w*|til(e|es|ing|er|ers)|cabinet\w*|carpent\w*|joiner\w*|weld\w*|remodel\w*|'
    r'kitchens?|bath(room)?s?|glazing|glass|locksmiths?|garage doors?|doors?|framing|insulation|siding|solar|'
    r'irrigation|sprinklers?|upholster\w*|appliances?|scaffold\w*|demolition|drain\w*|groundworks?|surfacing|'
    r'brick\w*|stone\w*|driveways?|sealcoat\w*|sealer|signs?|wraps?|tint\w*|graphics|mechanic\w*|engines?|'
    r'car ?wash|hand ?wash|windows?|blinds|shutters|storage|logistics|freight|security|consult\w*|engineering|'
    r'designs?|architect\w*|surveyors?|restoration|remediation|welding|fabrication|steel|aluminium|aluminum|'
    r'upvc|conservator\w*|bedrooms?|furniture|antiques?|crafts?|boutique|gifts?|florists?|flowers|catering|'
    r'events?|entertainment|travel|taxis?|cabs?|training|trainer|kennels?|cattery|groom\w*|grooming|breeders?|'
    r'stables?|equestrian|livery|rescue|shelter|recycling|skips?|aggregates|topsoil|gravel|nursing|care home|'
    r'home care|healthcare|investments?|holdings|properties|property management|management|enterprises|'
    r'sprinkl\w*|ironing|carpets|rugs|refinish\w*|sandblast\w*|disposal|haulage|tipper|metals?|sweepers?|'
    r'sweeping|waste|turf ?grass|hydroseed\w*|auto ?care|automotive|coatings?)\b')
# Family-specific: the name says a neighbouring business, not the visiting service we price.
FAMILY_OFF_ALWAYS = {
    'paint': r'\b(auto|car|cars|body|bodywork|face|faces|canvas|sip|pottery|ceramics?|nail|powder|art|arts|artist|'
             r'artists|gallery|studio|murals?|striping|line marking|paints|spray ?booth|miniatures?|portraits?|'
             r'industrial|sandblast\w*|blasting|epoxy)\b',
    'pool': r'\b(hall|table|tables|billiard\w*|snooker|club|lessons?|instruct\w*|school|builders?|construction|'
            r'contractors?|plaster\w*|design|designs|install\w*|fenc\w*|covers?|leisure|centre|center|aquatic\w*|'
            r'custom|spas|patios?|decks?|renovat\w*|remodel\w*|community|village|association|hoa|municipal|public|'
            r'park|recreation|ymca|swimming pool)\b',
    'clean': r'\b(oven|ovens|dry|laundry|laundrette|car|cars|auto|vehicle|drain|drains|sewer|duct|ducts|vent|vents|'
             r'crime|biohazard|trauma|industrial|wheelie|bins?|aircraft|boat|marine|extract\w*|hood|hoods|'
             r'restoration|car ?wash|carwash|chimney|sweepers?)\b',
    'detail': r'\b(wrap|wraps|tint\w*|graphics|signs?|upholstery|collision|garage|tyres?|tires?|mechanic\w*|'
              r'sales|motors|accessor\w*|audio|dent|dents|bodyshop|body shop|respray\w*|car ?wash|hand ?wash)\b',
    'move': r'\b(u-?haul|truck rental|freight|courier\w*|towing|recovery|self storage|piano tun\w*)\b',
    'dogwalk': r'\b(groom\w*|kennels?|cattery|catteries|day ?care|creche|train(ing|er|ers)|behaviou?r\w*|rescue|'
               r'shelter|breed\w*|pet (shop|store|supplies|food|foods)|hotel|resort|cremat\w*|photo\w*|spa|'
               r'hydrotherapy|physio\w*|nutrition|boutique|bakery|treats|agility|(dog|pet) wash|horses?|equine|'
               r'stables?|ranch)\b',
    'tree': r'\b(christmas|xmas|family tree|tree ?house|surgery centre)\b',
    'lawn': r'\b(mower (repair|sales|centre|center)|lawn ?mowers?|mower(s)?( |$)|bowling|tennis|cemetery|'
            r'garden (rooms?|buildings?|furniture|sheds?|machinery|offices?)|sheds?|fencing only|aquatics?|'
            r'beer garden|gardens (hotel|inn|pub|restaurant|apartments))\b',
    'carpet': r'\b(fitt\w*|fitters?|install\w*|sales|warehouse|world|outlet|showroom|flooring|floors|mill|'
              r'carpets (and|&) (beds|blinds|curtains|floor\w*))\b',
    'windows': r'\b(install\w*|replac\w*|glazing|glaziers?|upvc|tint\w*|blinds?|shutters?|treatments?|'
               r'coverings?|frames?|film|screens?|repair\w*|manufactur\w*|doors?)\b',
    'chimney': r'\b(street|road|cottage|house|inn|pub)\b',
    'pest': r'\b(bug (shop|repair)|vw|beetle)\b',
    'handyman': r'', 'wash': r'\b(hoods?|fleet|truck wash|car ?wash)\b', 'gutter': r'\b(install\w*|seamless|manufactur\w*|roofing|roofers?)\b',
    'clear': r'\b(skips?|scrap|recycling|landfill|septic|sewage|wastewater|hazardous|chemical|clinical)\b',
    'snow': r'\b(ski|snowboard\w*|cones?|snowmobile\w*)\b', 'petwaste': r'', 'lights': r'',
}
# Unless one of these CORE words is present the FAMILY_OFF_ALWAYS hit stands; with one, the row is the service.
FAMILY_CORE = {
    'dogwalk': r'walk|sitt(er|ers|ing)\b|minding|pet care|petcare|visits?\b',
    'detail': r'detail|valet',
    'carpet': r'clean|steam|chem-?dry',
    'windows': r'clean|wash|squeegee|\bwfp\b',
    'pool': r'\b(clean\w*|service|services|care|maint\w*|tech\w*|repairs?)\b',
    'gutter': r'clean|clear|vac',
    'move': r'\bmov(e|er|ers|ing)\b|removals',
    'clean': r'\b(house|home|homes|maids?|domestic|residential|housekeep\w*)\b',
    'clear': r'junk|rubbish|clearance|house clear',
    'lawn': r'lawn ?care|landscap|gardening|gardeners?\b|garden (care|service|maint)|mowing|grass cut',
}
# For these families the bare trade noun is ambiguous (pool builder or public pool, gutter installer): without a
# service word the name does not confirm the trade (name_ok false), and a name-only category is not accepted.
NAME_OK_NEEDS = {'pool': r'\b(clean\w*|service|services|care|maint\w*|tech\w*|repairs?|guys?|man|pros?|doctor|leak)\b',
                 'gutter': r'clean|clear|vac|maint|unblock|repair|service'}
# The general word "cleaning" never pulls a row out of these specialist categories.
GENERAL_FAMILIES = {'clean', 'lawn', 'handyman'}
CLEAN_SPECIALISTS = {'windows', 'carpet', 'gutter', 'wash', 'chimney', 'pool', 'detail'}
_COMMERCIAL_CLEAN = re.compile(r'\b(commercial|office|offices|janitor\w*|contract|facilit\w*|industrial|'
                               r'building (services|maintenance)|support services|corporate)\b')
_RX = {}


def _rx(pattern):
    r = _RX.get(pattern)
    if r is None:
        r = _RX[pattern] = re.compile(pattern)
    return r


# ---------------------------------------------------------------------------------------------- websites, email
# Hosts that are NOT the business's own website: a row whose only "website" is one of these stays a candidate.
SOCIAL_HOSTS = {'facebook.com', 'm.facebook.com', 'fb.com', 'fb.me', 'instagram.com', 'twitter.com', 'x.com',
                'tiktok.com', 'youtube.com', 'youtu.be', 'linkedin.com', 'pinterest.com', 'nextdoor.com',
                'nextdoor.co.uk', 'wa.me', 'api.whatsapp.com', 'm.me', 'messenger.com', 'snapchat.com'}
MAP_DIR_HOSTS = {'google.com', 'google.co.uk', 'maps.google.com', 'g.page', 'g.co', 'goo.gl', 'maps.app.goo.gl',
                 'share.google', 'business.google.com', 'yelp.com', 'yelp.co.uk', 'yell.com', 'homeadvisor.com',
                 'angi.com', 'angieslist.com', 'thumbtack.com', 'checkatrade.com', 'bark.com', 'houzz.com',
                 'houzz.co.uk', 'mapquest.com', 'yellowpages.com', 'bbb.org', 'trustatrader.com', 'mybuilder.com',
                 'ratedpeople.com', 'freeindex.co.uk', 'manta.com', 'foursquare.com', 'porch.com', 'rover.com',
                 'care.com', 'taskrabbit.com', 'gumtree.com', 'craigslist.org', 'bing.com', 'apple.com',
                 'maps.apple.com', 'trustpilot.com', 'tripadvisor.com', 'tripadvisor.co.uk', 'thomsonlocal.com',
                 'scoot.co.uk', 'cylex-uk.co.uk', '192.com', 'yably.co.uk', 'birdeye.com', 'alignable.com'}
NOT_A_SITE = SOCIAL_HOSTS | MAP_DIR_HOSTS | {'', 'http', 'https', 'www', 'none', 'n', 'na', 'no'}
FREEMAIL = set('''gmail.com googlemail.com yahoo.com yahoo.co.uk yahoo.es yahoo.ca yahoo.fr ymail.com rocketmail.com
myyahoo.com hotmail.com hotmail.co.uk hotmail.fr hotmail.es live.com live.co.uk msn.com outlook.com outlook.es
aol.com aol.co.uk aim.com icloud.com me.com mac.com mail.com email.com usa.com usa.net gmx.com gmx.co.uk gmx.us
protonmail.com proton.me pm.me zoho.com yandex.com fastmail.com hushmail.com tutanota.com inbox.com workmail.com
comcast.net comcast.com att.net sbcglobal.net bellsouth.net verizon.net cox.net charter.net spectrum.net
earthlink.net mindspring.com juno.com netzero.com netzero.net netscape.net cs.com windstream.net frontier.com
frontiernet.net centurylink.net centurytel.net embarqmail.com q.com qwestoffice.net optonline.net optimum.net
roadrunner.com rr.com twc.com tds.net mchsi.com ptd.net suddenlink.net cableone.net wildblue.net hughes.net
insightbb.com atlanticbb.net zoominternet.net fuse.net myfairpoint.net consolidated.net pacbell.net snet.net
ameritech.net swbell.net prodigy.net bresnan.net hawaiiantel.net epbfi.com sover.net bex.net wowway.com rcn.com
metrocast.net midco.net cfl.rr.com btinternet.com btconnect.com btopenworld.com sky.com talktalk.net tiscali.co.uk
virginmedia.com virgin.net ntlworld.com blueyonder.co.uk o2.co.uk orange.net wanadoo.co.uk plus.com lineone.net
freeserve.co.uk supanet.com mail.ru wp.pl o2.pl interia.pl onet.pl web.de libero.it qq.com 163.com'''.split())
_FREEMAIL_LABELS = {'gmail', 'yahoo', 'hotmail', 'outlook', 'icloud', 'aol', 'live', 'googlemail', 'ymail'}
_TLDS2 = {'co.uk', 'org.uk', 'me.uk', 'ltd.uk', 'com.au', 'co.nz', 'com.mx', 'com.br'}
CHAIN_FEEDS = {'Uberall', 'Birdeye', 'DAC', 'AllThePlaces', 'RenderSEO'}
DERIVED_DATASETS = {'Overture'}                    # carries the confidence value, not an independent source

# Known franchises and national operators (public brand names). The data-driven chain rules catch most; this list
# covers branches that arrive with no website and a locally varied name.
KNOWN_CHAINS = [
    'merry maids', 'molly maid', 'maidpro', 'maid pro', 'the maids', 'two maids', 'maid brigade', 'maid right',
    'cleaning authority', 'servicemaster', 'service master', 'jani king', 'jan pro', 'coverall', 'anago',
    'vanguard cleaning', 'stratus building', 'office pride', 'city wide', 'chem dry', 'stanley steemer',
    'oxi fresh', 'zerorez', 'heavens best', 'sears', 'coit', 'fish window', 'window genie', 'window gang',
    'shine window', 'men in kilts', 'squeegee squad', 'trugreen', 'tru green', 'lawn doctor', 'weed man',
    'spring green', 'scotts lawn', 'naturalawn', 'lawn love', 'lawnstarter', 'us lawns', 'u s lawns', 'brightview',
    'yellowstone landscape', 'ruppert', 'landcare', 'grounds guys', 'davey tree', 'bartlett tree', 'savatree',
    'monster tree', 'terminix', 'orkin', 'rentokil', 'ehrlich', 'western exterminator', 'truly nolen', 'aptive',
    'arrow exterminators', 'massey services', 'hometeam pest', 'mosquito joe', 'mosquito squad',
    'mosquito authority', 'mosquito hero', 'critter control', 'got junk', 'college hunks', 'junk king', 'jdog',
    'junkluggers', 'two men and a truck', 'allied van', 'north american van', 'united van lines', 'mayflower',
    'atlas van', 'u haul', 'uhaul', 'pods', 'bekins', 'mr handyman', 'ace handyman', 'handyman connection',
    'handyman matters', 'handypro', 'certapro', 'five star painting', '360 painting', 'wow 1 day', 'fresh coat',
    'college pro', 'pinch a penny', 'leslies', 'asp americas swimming', 'pool scouts', 'poolwerx',
    'christmas decor', 'ziebart', 'maaco', 'tint world', 'detailxperts', 'mister car wash', 'leaffilter',
    'leafguard', 'gutter helmet', 'brothers that just do gutters', 'ned stevens', 'sparkle wash', 'rolling suds',
    'renew crew', 'fetch pet care', 'camp bow wow', 'dogtopia', 'doodycalls', 'pet butler', 'poop 911',
    'midtown chimney', 'time for you', 'maid2clean', 'bright and beautiful', 'dublcheck', 'minster cleaning',
    'ovenclean', 'ovenu', 'oven wizards', 'safeclean', 'rainbow international', 'cleaning doctor', 'greenthumb',
    'green thumb lawn', 'lawn master', 'lawnkeeper', 'eds garden', 'countrywide grounds', 'pickfords',
    'britannia removals', 'anyvan', 'anyjunk', 'clearabee', 'fantastic services', 'hire a hubby', 'handy squad',
    'barking mad', 'petpals', 'we love pets', 'wagging tails', 'dial a dog wash', 'chipsaway', 'autoglym',
    'poppies', 'myhome', 'well polished', 'selclene', 'home instead', 'walmart', 'home depot', 'lowes', 'cintas',
    'waste management', 'republic services', 'biffa', 'veolia', 'openworks', 'abm', 'iss facility', 'sodexo',
    'mitie', 'the grounds guys', 'superior lawn care of', 'nutri lawn', 'senske', 'ryan lawn', 'lawn squad',
    'mad science', 'budget blinds',
]
GENERIC_WORDS = set('''a1 a and the of for all any my your our best pro pros professional professionals quality
affordable premier elite perfect superior family local city town county national american british uk usa mr mrs
service services solutions company co group care clean cleaning cleaners cleaner cleans lawn lawns garden gardens
gardening gardener gardeners handyman pest control tree trees pool pools window windows carpet carpets painting
painters painter decorating decorators landscaping landscapes landscape mobile detailing detail auto car valeting
valet removals removal moving movers pet pets dog dogs walking walker walkers sitting home house property
maintenance sweep chimney gutter gutters junk hauling pressure washing power wash general domestic commercial
residential green grass cutting man van and handy helping hands'''.split())


def host_of(url):
    m = re.match(r'^\s*(?:[a-zA-Z][a-zA-Z0-9+.\-]*:/*)?(?:[^@/]*@)?([^/?#:\s]+)', url or '')
    h = (m.group(1) if m else '').lower().strip('.')
    return h[4:] if h.startswith('www.') else h


def is_real_site(url):
    h = host_of(url)
    if h in NOT_A_SITE or '.' not in h:
        return False
    return not any(h.endswith('.' + s) for s in SOCIAL_HOSTS | MAP_DIR_HOSTS)


def is_social(url):
    h = host_of(url)
    return h in SOCIAL_HOSTS or any(h.endswith('.' + s) for s in SOCIAL_HOSTS)


def domain_label(host):
    """'merrymaids.co.uk' -> 'merrymaids' (the registrable label)."""
    parts = host.split('.')
    if len(parts) >= 3 and '.'.join(parts[-2:]) in _TLDS2:
        return parts[-3]
    return parts[-2] if len(parts) >= 2 else host


def _near(a, b):
    """True when a and b differ by at most one edit (typo test for email providers)."""
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        return len(diff) == 1 or (len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]]
                                  and a[diff[1]] == b[diff[0]])
    s, l = (a, b) if len(a) < len(b) else (b, a)
    return any(l[:i] + l[i + 1:] == s for i in range(len(l)))


def classify_email(email):
    """-> (clean_email or None, kind) with kind in 'free' | 'typo' | 'own' | 'none'."""
    e = (email or '').strip().lower()
    m = re.match(r'^[a-z0-9._%+\-]+@([a-z0-9\-]+(?:\.[a-z0-9\-]+)+)$', e)
    if not m:
        return None, 'none'
    dom = m.group(1)
    if dom in FREEMAIL or dom.endswith('.rr.com'):
        return e, 'free'
    label = domain_label(dom)
    if label in _FREEMAIL_LABELS or any(_near(label, f) for f in ('gmail', 'yahoo', 'hotmail', 'outlook', 'icloud')):
        return None, 'typo'                         # gmail.con, gamil.com: a freemail address typed wrong
    return e, 'own'


# ---------------------------------------------------------------------------------------------- phones
_US_TOLL_FREE = {'800', '822', '833', '844', '855', '866', '877', '888'}
_UK_6 = {'13873', '15242', '15394', '15395', '15396', '16973', '16974', '16977', '17683', '17684', '17687',
         '19467', '19755', '19756'}


def norm_phone(raw, country):
    """-> dict(e164, display, kind, ok, reason). country is 'US' or 'GB'/'UK'. ok False = unusable for a lead."""
    d = re.sub(r'\D', '', raw or '')
    bad = {'e164': None, 'display': None, 'kind': 'unknown', 'ok': False, 'reason': 'invalid'}
    if not d:
        return dict(bad, reason='missing')
    if country == 'US':
        if len(d) == 11 and d[0] == '1':
            n = d[1:]
        elif len(d) == 10:
            n = d
        else:
            return bad
        if n[0] in '01' or n[3] in '01' or n[1:3] == '11' or n[4:6] == '11' and n[3] != '5':
            return bad
        out = {'e164': '+1' + n, 'display': '(%s) %s-%s' % (n[:3], n[3:6], n[6:]), 'kind': 'unknown', 'ok': True,
               'reason': ''}
        if n[:3] in _US_TOLL_FREE:
            return dict(out, ok=False, reason='toll_free')
        if n[:3] == '900' or n[3:6] == '976':
            return dict(out, ok=False, reason='premium')
        return out
    # United Kingdom
    if d.startswith('0044'):
        d = d[2:]
    if d.startswith('44'):
        n = d[2:]
        if n.startswith('0'):
            n = n[1:]
    elif d.startswith('0'):
        n = d[1:]
    else:
        return bad
    if not n or len(n) not in (9, 10):
        return bad
    e164 = '+44' + n
    if n[0] == '7':
        if len(n) != 10:
            return bad
        disp = '0%s %s' % (n[:4], n[4:])
        if n[1] in '0' or n[1] == '6':              # 070 personal numbers, 076 pagers: premium rate
            return {'e164': e164, 'display': disp, 'kind': 'unknown', 'ok': False, 'reason': 'premium'}
        return {'e164': e164, 'display': disp, 'kind': 'mobile', 'ok': True, 'reason': ''}
    if n[0] in '12':
        if n[0] == '2':
            if len(n) != 10:
                return bad
            disp = '0%s %s %s' % (n[:2], n[2:6], n[6:])
        elif len(n) == 10 and (n[1] == '1' or n[2] == '1'):
            disp = '0%s %s %s' % (n[:3], n[3:6], n[6:])
        elif n[:5] in _UK_6:
            disp = '0%s %s' % (n[:5], n[5:])
        else:
            disp = '0%s %s' % (n[:4], n[4:])
        return {'e164': e164, 'display': disp, 'kind': 'landline', 'ok': True, 'reason': ''}
    disp = '0%s %s %s' % (n[:3], n[3:6], n[6:])
    reason = {'8': 'freephone_or_service', '9': 'premium', '3': 'non_geographic', '5': 'non_geographic'}.get(
        n[0], 'invalid')
    return {'e164': e164, 'display': disp, 'kind': 'unknown', 'ok': False, 'reason': reason}


def canon_digits(digits):
    """Phone digits with no country hint (the phoneweb table) -> E.164 guess, or None."""
    d = str(digits)
    if len(d) == 11 and d[0] == '1':
        return '+' + d
    if d.startswith('44') and len(d) in (11, 12, 13):
        n = d[2:]
        return '+44' + (n[1:] if n.startswith('0') else n)
    if len(d) == 10 and d[0] in '23456789':
        return '+1' + d
    return None


# ---------------------------------------------------------------------------------------------- names
_SUFFIX = {'llc', 'inc', 'ltd', 'limited', 'co', 'corp', 'corporation', 'company', 'plc', 'llp', 'lp', 'the'}
_KEEP_UPPER = {'LLC', 'LLP', 'LP', 'USA', 'UK', 'II', 'III', 'IV', 'DFW', 'NYC', 'LA', 'DC', 'NW', 'NE', 'SW', 'SE'}


def clean_name(raw):
    """Tidy a listing name. Case is changed only when the whole name is in capitals; nothing is invented."""
    s = re.sub(r'\s+', ' ', (raw or '')).strip(' \t-,;:|')
    letters = [c for c in s if c.isalpha()]
    if len(letters) >= 4 and all(c.isupper() for c in letters):
        words = []
        for w in s.split(' '):
            core = re.sub(r'[^A-Za-z]', '', w)
            if any(ch.isdigit() for ch in w) or w in _KEEP_UPPER or (len(core) <= 3 and not re.search(r'[AEIOUY]', core)):
                words.append(w)                      # A1, J&K, LLC, DJB stay as typed
            elif core in ('INC', 'LTD', 'CO', 'CORP'):
                words.append(w.capitalize())
            else:
                words.append('-'.join(p[:1].upper() + p[1:].lower() for p in w.split('-')))
        s = ' '.join(words)
        s = re.sub(r"'S\b", "'s", s)
    return s


def name_key(name):
    s = (name or '').lower().replace('&', ' and ').replace("'", '').replace('\u2019', '')
    toks = [t for t in re.findall(r'[a-z0-9]+', s) if t not in _SUFFIX]
    return ' '.join(toks)


def slugify(s, max_len=60):
    s = (s or '').lower().replace('&', ' and ').replace("'", '').replace('\u2019', '')
    try:
        import unicodedata
        s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode('ascii')
    except Exception:
        pass
    s = re.sub(r'[^a-z0-9]+', '-', s).strip('-')
    if len(s) > max_len:
        s = s[:max_len].rsplit('-', 1)[0] if '-' in s[:max_len] else s[:max_len]
    return s or 'business'


def name_families(name):
    """Families whose STRONG words appear in the name, in re-route priority order."""
    low = (name or '').lower()
    low_move = _THING_REMOVAL.sub(' ', low)
    out = []
    for fam in REROUTE_ORDER:
        if _rx(STRONG[fam]).search(low_move if fam == 'move' else low):
            out.append(fam)
    return out


def _family_off(fam, low):
    pat = FAMILY_OFF_ALWAYS.get(fam)
    if not pat:
        return None
    m = _rx(pat).search(low)
    if not m:
        return None
    core = FAMILY_CORE.get(fam)
    if core and _rx(core).search(low):
        return None
    return m.group(0).strip()


def route_trade(tax, name, tax_to_family=None):
    """Decide the preset family from the category and the name.
    -> dict(family, ok, reason, name_ok, rerouted). ok False = reject (trade_ok)."""
    t2f = TAX_TO_FAMILY if tax_to_family is None else tax_to_family
    valid = set(t2f.values())
    low = re.sub(r'\s+', ' ', (name or '').lower()).strip()
    res = {'family': t2f.get(tax), 'ok': False, 'reason': '', 'name_ok': False, 'rerouted': False}
    if len(re.findall(r'[a-z]', low)) < 3:
        return dict(res, reason='no_usable_name')
    low_h = _MAN_VAN.sub('manvan', low).replace('manvan hire', 'manvan')
    m = HARD_OFF.search(low_h)
    if m:
        return dict(res, reason='not_a_home_service:' + m.group(0))
    if _HIRE.search(low_h):
        return dict(res, reason='not_a_home_service:hire')
    fams = [f for f in name_families(low) if f in valid]
    base = t2f.get(tax)
    strict = base is None or tax in NAME_ONLY_TAX
    fam = None
    if tax in COMMERCIAL_CLEAN_TAX:
        specific = [f for f in fams if f != 'clean']
        if _DOMESTIC.search(low) and 'clean' in valid:
            fam = 'clean'
        elif specific:
            fam = specific[0]
        else:
            return dict(res, family=None, reason='commercial_cleaning_category')
    elif base in fams and not strict:
        fam = base
        for spec in SPECIFIC_OVER_GENERAL.get(base, []):
            if spec in fams and not _DOMESTIC.search(low):
                fam = spec
                break
    elif fams and fams[0] == 'clean' and base in CLEAN_SPECIALISTS and not strict:
        fam = base                                   # "... Cleaning Services" listed as window washing stays there
    elif fams and fams[0] in GENERAL_FAMILIES and not strict and WEAK.get(base) and _rx(WEAK[base]).search(low):
        fam = base                                   # a general word does not outvote the listed trade's own hint
    elif fams:
        fam = fams[0]
    if fam is not None:
        off = _family_off(fam, low)
        if off:
            return dict(res, family=fam, reason='other_business:' + off)
        if fam == 'clean' and _COMMERCIAL_CLEAN.search(low) and not _DOMESTIC.search(low):
            return dict(res, family=fam, reason='commercial_cleaning_name')
        need = NAME_OK_NEEDS.get(fam)
        named = not need or bool(_rx(need).search(low))
        if not named and (strict or fam != base):
            return dict(res, family=fam, reason='trade_word_without_service_word')
        return dict(res, family=fam, ok=True, name_ok=named, rerouted=(fam != base),
                    reason=('rerouted:%s>%s' % (base, fam)) if fam != base else '')
    if strict:
        return dict(res, family=None, reason='category_needs_trade_word')
    off = _family_off(base, low)
    if off:
        return dict(res, reason='other_business:' + off)
    if base == 'clean' and _COMMERCIAL_CLEAN.search(low):
        return dict(res, reason='commercial_cleaning_name')
    weak = WEAK.get(base)
    if weak and _rx(weak).search(low):
        return dict(res, ok=True, name_ok=True)
    m = SOFT_OFF.search(low)
    if m:
        return dict(res, reason='other_trade:' + m.group(0))
    return dict(res, ok=True, name_ok=False)          # bare personal or fantasy name: soft fail only


def _squash(s):
    return re.sub(r'[^a-z0-9]', '', (s or '').lower())


def generic_only(tokens):
    return all(t in GENERIC_WORDS or len(t) <= 1 for t in tokens)


def _strip_generic(stem):
    s = stem
    for w in sorted(GENERIC_WORDS, key=lambda x: (-len(x), x)):
        if len(w) >= 3:
            s = s.replace(w, '')
    return s


_KNOWN_CHAIN_RX = re.compile(r'(?:^| )(' + '|'.join(re.escape(c) for c in sorted(KNOWN_CHAINS, key=len, reverse=True))
                             + r')(?: |$)')


# ---------------------------------------------------------------------------------------------- evidence
F_WEB, F_CLOSED, F_OPEN, F_OLD, F_NEW, F_WEB_ANY = 1, 2, 4, 8, 16, 32


def base_sources(datasets):
    return sorted({d for d in (datasets or []) if d and d not in DERIVED_DATASETS})


class Evidence:
    """Everything learned from ALL pulled rows (with and without a website, both releases) that a candidate is
    checked against. Built in one streaming pass; rows are plain dicts so tests can feed invented ones."""

    def __init__(self):
        self.phone = {}                    # e164 -> [flags, set(sources), set(ids in newest release)]
        self.old_ids = {}                  # id -> flags in the previous release
        self.nameloc_web = set()           # (country, name_key, loc_key) that has a website somewhere
        self._name_first = {}              # name_key -> (phone, town) first seen
        self.name_multi = {}               # name_key -> [set(phones), set(towns)]
        self.domain_phones = defaultdict(set)
        self.gaz = geo.Gazetteer(min_places=3)
        self.chain_names = set()
        self.chain_prefixes = []
        self.chain_stems = []
        self.counts = Counter()

    def add_row(self, r, newest):
        country = r.get('country')
        sites = [u for u in (r.get('websites') or []) if is_real_site(u)]
        flags = (F_NEW if newest else F_OLD) | (F_WEB if sites else 0)
        st = r.get('operating_status')
        if st in ('permanently_closed', 'temporarily_closed'):
            flags |= F_CLOSED
        elif st == 'open':
            flags |= F_OPEN
        srcs = base_sources(r.get('src_datasets'))
        e164s = []
        for raw in (r.get('phones') or []):
            p = norm_phone(raw, country)
            if p['e164']:
                e164s.append(p['e164'])
                rec = self.phone.get(p['e164'])
                if rec is None:
                    rec = self.phone[p['e164']] = [0, set(), set()]
                rec[0] |= flags
                rec[1].update(srcs)
                if newest:
                    rec[2].add(r['id'])
        nk = name_key(r.get('name'))
        lk = geo.loc_key(geo.clean_locality(r.get('locality')))
        if sites and nk and lk:
            self.nameloc_web.add((country, nk, lk))
        if not newest:
            self.old_ids[r['id']] = flags
            return
        self.counts[('pulled', country)] += 1
        if sites:
            self.counts[('with_website', country)] += 1
        ph0 = e164s[0] if e164s else None
        if nk and ph0:
            multi = self.name_multi.get(nk)
            if multi is not None:
                multi[0].add(ph0)
                multi[1].add(lk)
            else:
                first = self._name_first.get(nk)
                if first is None:
                    self._name_first[nk] = (ph0, lk)
                elif first != (ph0, lk):
                    self.name_multi[nk] = [{first[0], ph0}, {first[1], lk}]
        if ph0:
            for u in sites:
                self.domain_phones[host_of(u)].add(ph0)
        self.gaz.add(country, geo.area_of(country, r.get('region'), r.get('postcode')), r.get('locality'),
                     r.get('lat'), r.get('lon'))

    def add_phoneweb(self, digits, domain):
        """A place of ANY category with this phone has a website on `domain`."""
        h = (domain or '').lower()
        if h.startswith('www.'):
            h = h[4:]
        if h in NOT_A_SITE or '.' not in h or any(h.endswith('.' + s) for s in SOCIAL_HOSTS | MAP_DIR_HOSTS):
            return
        e = canon_digits(digits)
        if e:
            rec = self.phone.get(e)
            if rec is None:
                rec = self.phone[e] = [0, set(), set()]
            rec[0] |= F_WEB_ANY

    def finalize(self):
        self.gaz.finalize()
        for nk, (phones, towns) in self.name_multi.items():
            if len(phones) >= CHAIN_TOWNS and len(towns) >= CHAIN_TOWNS:
                self.chain_names.add(nk)
                toks = nk.split()
                if len(phones) >= 8 and not generic_only(toks) and (len(toks) >= 2 or len(nk) >= 6):
                    self.chain_prefixes.append(nk + ' ')
        for host, phones in self.domain_phones.items():
            if len(phones) >= CHAIN_DOMAIN_PHONES:
                stem = _squash(domain_label(host))
                if len(stem) >= 7 and len(_strip_generic(stem)) >= 3:
                    self.chain_stems.append(stem)
        self.chain_prefixes = tuple(sorted(set(self.chain_prefixes)))
        self.chain_stems = sorted(set(self.chain_stems), key=len, reverse=True)
        self._stem_rx = re.compile('|'.join(re.escape(s) for s in self.chain_stems)) if self.chain_stems else None
        self._name_first.clear()
        self.domain_phones.clear()
        return self

    def chain_reason(self, name):
        nk = name_key(name)
        if not nk:
            return ''
        m = _KNOWN_CHAIN_RX.search(nk)
        if m:
            return 'known_chain'
        if nk in self.chain_names:
            return 'name_in_%d+_towns' % CHAIN_TOWNS
        if nk.startswith(self.chain_prefixes) if self.chain_prefixes else False:
            return 'chain_name_prefix'
        if self._stem_rx is not None and self._stem_rx.search(_squash(nk)):
            return 'chain_domain_name'
        return ''


# ---------------------------------------------------------------------------------------------- per-row checks
def _jsonl(path):
    for line in open(path, encoding='utf-8'):
        line = line.strip()
        if line:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get('id'):
                yield row


def load_domain_hits(path=DOMAIN_HITS):
    """{id: domain} from domain_check.py, or None when the lookup has not been run."""
    if not os.path.exists(path):
        return None
    return {row['id']: row.get('domain', '') for row in _jsonl(path)}


def load_webcheck(path=None):
    """{id: row} from <state>/webcheck.jsonl ({} when there is no file). The last row for an id wins."""
    path = path or os.path.join(state_dir(), 'webcheck.jsonl')
    if not os.path.exists(path):
        return {}
    return {row['id']: row for row in _jsonl(path)}


def newest_source_date(r):
    """ISO date of the newest source record (the derived 'Overture' confidence entry is not a source)."""
    times = r.get('src_update_times') or []
    sets = r.get('src_datasets') or []
    best = ''
    for i, t in enumerate(times):
        d = str(t or '')[:10]
        if not re.match(r'^\d{4}-\d{2}-\d{2}$', d):
            continue
        if i < len(sets) and sets[i] in DERIVED_DATASETS:
            continue
        best = max(best, d)
    if not best:
        ok = [str(t)[:10] for t in times if re.match(r'^\d{4}-\d{2}-\d{2}', str(t or ''))]
        best = max(ok) if ok else ''
    return best


def load_suppress(path=None):
    path = path or os.path.join(state_dir(), 'suppress.txt')
    out = set()
    if os.path.exists(path):
        for line in open(path, encoding='utf-8'):
            s = line.split('#')[0].strip()
            if s:
                out.add(s)
    return out


def evaluate(r, ev, suppress=frozenset(), tax_to_family=None, domain_hits=None, webcheck=None):
    """All checks for one candidate row except not_duplicate (decided across rows). Returns a work record."""
    country = r.get('country')
    checks = {k: True for k in HARD + SOFT}
    why = {}
    name = clean_name(r.get('name'))
    # phone
    phone = None
    reasons = []
    for raw in (r.get('phones') or []):
        p = norm_phone(raw, country)
        if p['ok']:
            phone = p
            break
        reasons.append(p['reason'])
    if phone is None:
        checks['has_phone'] = False
        why['has_phone'] = reasons[0] if reasons else 'missing'
    e164 = phone['e164'] if phone else None
    rec = ev.phone.get(e164, [0, set(), set()]) if e164 else [0, set(), set()]
    pflags, psrcs = rec[0], rec[1]
    srcs = base_sources(r.get('src_datasets'))
    all_srcs = set(srcs) | set(psrcs)
    conf = r.get('confidence') or 0.0
    status = r.get('operating_status')
    old = ev.old_ids.get(r.get('id'))
    # open
    if status in ('permanently_closed', 'temporarily_closed'):
        checks['open'], why['open'] = False, status
    elif pflags & F_CLOSED:
        checks['open'], why['open'] = False, 'closed_record_on_same_phone'
    elif status != 'open':
        real_srcs = all_srcs - {'Overture-signals'}
        if not (conf >= CONF_MIN or len(real_srcs) >= 2 or (pflags & F_OPEN)):
            checks['open'], why['open'] = False, 'no_status_and_no_sign_of_life'
    # no_website
    sites = [u for u in (r.get('websites') or []) if is_real_site(u)]
    email, ekind = None, 'none'
    for e in (r.get('emails') or []):
        email, ekind = classify_email(e)
        if ekind != 'none':
            break
    nk = name_key(name)
    locality = geo.clean_locality(r.get('locality'))
    lk = geo.loc_key(locality)
    nw = ''
    if sites:
        nw = 'website_on_listing'
    elif old is not None and old & F_WEB:
        nw = 'website_in_previous_release'
    elif pflags & F_WEB:
        nw = 'same_phone_has_website'
    elif pflags & F_WEB_ANY:
        nw = 'same_phone_has_website_other_category'
    elif r.get('brand_name') or r.get('brand_wikidata'):
        nw = 'brand_field'
    elif set(srcs) & CHAIN_FEEDS:
        nw = 'chain_listing_feed'
    elif ekind == 'own':
        nw = 'email_on_own_domain'
    elif len(nk) >= 5 and lk and (country, nk, lk) in ev.nameloc_web:
        nw = 'same_name_and_town_has_website'
    else:
        nw = ev.chain_reason(name)
    if nw:
        checks['no_website'], why['no_website'] = False, nw
    # trade
    route = route_trade(r.get('tax'), name, tax_to_family)
    if not route['ok']:
        checks['trade_ok'], why['trade_ok'] = False, route['reason']
    checks['name_ok'] = bool(route['name_ok'])
    if route['ok'] and not route['name_ok']:
        why['name_ok'] = 'no_trade_word_in_name'
    # suppression
    if r.get('id') in suppress or (e164 and e164 in suppress):
        checks['not_suppressed'], why['not_suppressed'] = False, 'on_suppress_list'
    # soft
    if conf < CONF_MIN:
        checks['confident'], why['confident'] = False, 'confidence_%.2f_under_%.2f' % (conf, CONF_MIN)
    if not (old is not None or (pflags & F_OLD)):
        checks['seen_twice'], why['seen_twice'] = False, 'not_in_previous_release'
    socials = [u for u in (r.get('socials') or []) if u] + [u for u in (r.get('websites') or []) if is_social(u)]
    if not (len(all_srcs) >= 2 or socials):
        checks['multi_source'], why['multi_source'] = False, 'single_source_no_social'
    # locality
    lat, lon = r.get('lat'), r.get('lon')
    area = geo.area_of(country, r.get('region'), r.get('postcode'))
    loc_fatal = ''
    if not locality or lat is None or lon is None:
        checks['locality_ok'], why['locality_ok'] = False, 'no_usable_town'
        loc_fatal = 'no_usable_town'
    else:
        if country == 'US' and not area:
            area = ev.gaz.find_area(country, locality, lat, lon)
            if not area:
                loc_fatal = 'no_state'
        ent = ev.gaz.get(country, area, locality)
        if loc_fatal:
            checks['locality_ok'], why['locality_ok'] = False, loc_fatal
        elif geo.loc_key(locality) in geo.NOT_TOWNS:
            checks['locality_ok'], why['locality_ok'] = False, 'county_not_town'
        elif ent is None:
            checks['locality_ok'], why['locality_ok'] = False, 'town_not_seen_on_other_places'
        elif geo.haversine_km(lat, lon, ent[1], ent[2]) > LOCALITY_MAX_KM:
            checks['locality_ok'], why['locality_ok'] = False, 'point_far_from_town'
        else:
            locality = ent[0]                        # the common spelling of this town in the data
    # rows that pass the hard checks so far are what domain_check.py looks up
    lookup = all(checks[k] for k in ('has_phone', 'open', 'no_website', 'trade_ok', 'not_suppressed'))
    if domain_hits and checks['no_website'] and r.get('id') in domain_hits:
        checks['no_website'], why['no_website'] = False, 'guessed_domain_resolves'
    web = webcheck.get(r.get('id')) if webcheck else None
    if web:                                          # a person looked this one up: that outranks every rule above
        if web.get('own_website') == 'yes':
            checks['no_website'], why['no_website'] = False, 'web_check_found_website'
        if web.get('real') == 'no' or web.get('trade_match') == 'no':
            checks['trade_ok'], why['trade_ok'] = False, 'web_check_not_this_business'
        if web.get('trading') == 'no':
            checks['open'], why['open'] = False, 'web_check_not_trading'
    return {'web': web, 'lookup': lookup, 'row': r, 'name': name, 'phone': phone, 'checks': checks, 'why': why, 'family': route['family'],
            'rerouted': route['rerouted'], 'email': email if ekind == 'free' else None, 'socials': socials,
            'locality': locality, 'area': area, 'loc_fatal': loc_fatal, 'name_key': nk, 'loc_key': lk,
            'sources': sorted(all_srcs), 'conf': conf, 'in_prev': old is not None or bool(pflags & F_OLD)}


def _rank(w):
    r = w['row']
    return (r.get('operating_status') == 'open', w['checks']['name_ok'], round(w['conf'], 2), len(w['sources']),
            bool(w['email']), bool(w['socials']), len(w['name']), r.get('id') or '')


def dedupe(works):
    """Among rows that passed the other hard checks keep one per phone, then one per name+town.
    The keeper inherits the email and social links of its same-phone duplicates."""
    by_phone = defaultdict(list)
    for w in works:
        by_phone[w['phone']['e164']].append(w)
    keep = []
    for e164, grp in by_phone.items():
        grp.sort(key=_rank, reverse=True)
        k = grp[0]
        for d in grp[1:]:
            d['checks']['not_duplicate'] = False
            d['why']['not_duplicate'] = 'same_phone_as:' + (k['row'].get('id') or '')
            if not k['email'] and d['email']:
                k['email'] = d['email']
            for u in d['socials']:
                if u not in k['socials']:
                    k['socials'].append(u)
        keep.append(k)
    by_name = defaultdict(list)
    out = []
    for w in keep:
        if len(w['name_key']) >= 5 and w['loc_key']:
            by_name[(w['row'].get('country'), w['name_key'], w['loc_key'])].append(w)
        else:
            out.append(w)
    for grp in by_name.values():
        grp.sort(key=_rank, reverse=True)
        out.append(grp[0])
        for d in grp[1:]:
            d['checks']['not_duplicate'] = False
            d['why']['not_duplicate'] = 'same_name_and_town_as:' + (grp[0]['row'].get('id') or '')
    return out


def lead_record(w, gaz):
    r = w['row']
    country = 'UK' if r.get('country') == 'GB' else 'US'
    lat, lon = r.get('lat'), r.get('lon')
    region = w['area'] if country == 'US' else geo.uk_region(r.get('region'))
    soft_failed = [k for k in SOFT if not w['checks'][k]]
    return {
        'id': r.get('id'), 'name': w['name'], 'country': country, 'tax': r.get('tax'), 'family': w['family'],
        'phone_e164': w['phone']['e164'], 'phone_display': w['phone']['display'], 'phone_kind': w['phone']['kind'],
        'locality': w['locality'], 'region': region, 'postcode': (r.get('postcode') or '').strip(),
        'lat': round(lat, 6), 'lon': round(lon, 6),
        'areas': geo.build_areas(gaz, r.get('country'), w['locality'], lat, lon),
        'email': w['email'], 'socials': w['socials'][:5], 'confidence': round(w['conf'], 3),
        'sources': w['sources'], 'checks': dict(w['checks']), 'grade': 'A' if not soft_failed else 'B',
        'updated': newest_source_date(r), 'web_checked': bool(w.get('web')),
        'web_confirmed': bool(w.get('web')) and w['web'].get('real') == 'yes' and w['web'].get('own_website') == 'no',
    }


def assign_paths(leads):
    """slug unique inside its town folder; path 'us/oh/dayton/<slug>' or 'uk/hull/<slug>'."""
    used = defaultdict(set)
    for L in sorted(leads, key=lambda x: (x['country'], x['region'] if x['country'] == 'US' else '',
                                          x['locality'].lower(), x['grade'], x['id'])):
        town = slugify(L['locality'], 40)
        prefix = 'us/%s/%s' % (L['region'].lower(), town) if L['country'] == 'US' else 'uk/%s' % town
        base = slugify(L['name'])
        slug, n = base, 1
        while slug in used[prefix]:
            n += 1
            slug = '%s-%d' % (base, n)
        used[prefix].add(slug)
        L['slug'] = slug
        L['path'] = prefix + '/' + slug
    return leads


def reject_record(w, failed):
    r = w['row']
    return {'id': r.get('id'), 'name': w['name'], 'country': 'UK' if r.get('country') == 'GB' else 'US',
            'tax': r.get('tax'), 'family': w['family'], 'phone_e164': w['phone']['e164'] if w['phone'] else None,
            'locality': w['locality'], 'confidence': round(w['conf'], 3), 'sources': w['sources'],
            'failed': failed, 'why': w['why'].get(failed.split(':')[0], '') if not failed.startswith('soft') else
            '; '.join(w['why'].get(k, k) for k in SOFT if not w['checks'][k]),
            'all_failed': [k for k in HARD + SOFT if not w['checks'][k]], 'checks': dict(w['checks']), 'grade': 'R'}


def verify_rows(new_rows, old_rows=(), phoneweb=(), suppress=frozenset(), tax_to_family=None, domain_hits=None,
                webcheck=None, lookup_out=None):
    """Full stage 2 on plain dict rows. new_rows/old_rows: iterables of flat place rows (newest / previous
    release); phoneweb: iterable of (phone_digits, domain); domain_hits: {id: domain} or None when the lookup has
    not been run; webcheck: {id: web-check row}; lookup_out: list that receives {id, name, country, name_count}
    for every row passing the other hard checks. Returns (leads, rejects, stats)."""
    t2f = TAX_TO_FAMILY if tax_to_family is None else tax_to_family
    ev = Evidence()
    cands = []
    per_trade = defaultdict(Counter)
    for r in new_rows:
        ev.add_row(r, True)
        cc = 'UK' if r.get('country') == 'GB' else 'US'
        per_trade[(cc, r.get('tax'))]['pulled'] += 1
        if not any(is_real_site(u) for u in (r.get('websites') or [])):
            cands.append(r)
            per_trade[(cc, r.get('tax'))]['no_website_field'] += 1
    n_old = Counter()
    for r in old_rows:
        ev.add_row(r, False)
        n_old[r.get('country')] += 1
    for digits, domain in phoneweb:
        ev.add_phoneweb(digits, domain)
    ev.finalize()

    cc_of = lambda w: 'UK' if w['row'].get('country') == 'GB' else 'US'
    funnel = [('pulled_newest_release', Counter({('UK' if c == 'GB' else 'US'): n for (k, c), n in ev.counts.items()
                                                 if k == 'pulled'})),
              ('no_website_field', Counter('UK' if r.get('country') == 'GB' else 'US' for r in cands))]
    works = [evaluate(r, ev, suppress, t2f, domain_hits, webcheck) for r in cands]
    if lookup_out is not None:
        for w in works:
            if w['lookup']:
                multi = ev.name_multi.get(w['name_key'])
                lookup_out.append({'id': w['row'].get('id'), 'name': w['name'], 'country': cc_of(w),
                                   'name_count': len(multi[0]) if multi else 1})
    web_rows = [w for w in works if w['web']]
    web_rejected = Counter()
    for w in web_rows:
        for k in ('open', 'no_website', 'trade_ok'):
            if str(w['why'].get(k, '')).startswith('web_check_'):
                web_rejected[w['why'][k]] += 1
    n_domain = Counter(cc_of(w) for w in works if w['why'].get('no_website') == 'guessed_domain_resolves')
    fail_counts = defaultdict(Counter)
    for w in works:
        for k in HARD + SOFT:
            if not w['checks'][k]:
                fail_counts[k][(cc_of(w), w['why'].get(k, '').split(':')[0])] += 1
    rejects = []
    alive = works
    for chk in ['has_phone', 'open', 'no_website', 'trade_ok', 'not_suppressed']:
        nxt = []
        for w in alive:
            if w['checks'][chk]:
                nxt.append(w)
            else:
                rejects.append(reject_record(w, chk))
        alive = nxt
        funnel.append((chk, Counter(cc_of(w) for w in alive)))
    kept = dedupe(alive)
    for w in alive:
        if not w['checks']['not_duplicate']:
            fail_counts['not_duplicate'][(cc_of(w), w['why']['not_duplicate'].split(':')[0])] += 1
            rejects.append(reject_record(w, 'not_duplicate'))
    funnel.append(('not_duplicate', Counter(cc_of(w) for w in kept)))
    leads, graded = [], []
    for w in kept:
        if w['loc_fatal'] or not w['family'] or w['family'] not in set(t2f.values()):
            rejects.append(reject_record(w, 'locality_ok' if w['loc_fatal'] else 'trade_ok'))
            continue
        graded.append(w)
    funnel.append(('usable_town_and_family', Counter(cc_of(w) for w in graded)))
    soft_combo = Counter()
    for w in graded:
        bad = [k for k in SOFT if not w['checks'][k]]
        if len(bad) >= 2:
            soft_combo[(cc_of(w), '+'.join(bad))] += 1
            rejects.append(reject_record(w, 'soft:' + '+'.join(bad)))
        else:
            leads.append(lead_record(w, ev.gaz))
    assign_paths(leads)
    funnel.append(('graded_A_or_B', Counter(L['country'] for L in leads)))

    grades = defaultdict(Counter)
    b_reason = defaultdict(Counter)
    fam = defaultdict(Counter)
    avail = defaultdict(Counter)
    for L in leads:
        c, g = L['country'], L['grade']
        grades[g][c] += 1
        per_trade[(c, L['tax'])][g] += 1
        fam[(c, L['family'])][g] += 1
        if g == 'B':
            b_reason[c][[k for k in SOFT if not L['checks'][k]][0]] += 1
        for scope in (c, c + '_' + g, 'all'):
            a = avail[scope]
            a['leads'] += 1
            a['email'] += bool(L['email'])
            a['social'] += bool(L['socials'])
            a['email_or_social'] += bool(L['email'] or L['socials'])
            a['mobile'] += L['phone_kind'] == 'mobile'
            a['landline'] += L['phone_kind'] == 'landline'
    for r in rejects:
        per_trade[(r['country'], r['tax'])]['rejected'] += 1

    def pct(a):
        n = a['leads'] or 1
        return dict(a, **{'pct_' + k: round(100.0 * a[k] / n, 1) for k in ('email', 'social', 'email_or_social',
                                                                           'mobile')})
    stats = {
        'family_map': FAMILY_SOURCE,
        'thresholds': {'CONF_MIN': CONF_MIN, 'CHAIN_TOWNS': CHAIN_TOWNS, 'CHAIN_DOMAIN_PHONES': CHAIN_DOMAIN_PHONES,
                       'LOCALITY_MAX_KM': LOCALITY_MAX_KM, 'why': 'see the docstring of factory/verify.py'},
        'checks': {'hard': HARD, 'soft': SOFT, 'grade': 'A = no soft check failed; B = exactly one; else rejected'},
        'previous_release_rows': {('UK' if c == 'GB' else 'US'): n for c, n in n_old.items()},
        'funnel': [{'step': s, 'US': c.get('US', 0), 'UK': c.get('UK', 0), 'total': c.get('US', 0) + c.get('UK', 0)}
                   for s, c in funnel],
        'check_failures_independent': {k: {'US': sum(n for (c, _), n in v.items() if c == 'US'),
                                           'UK': sum(n for (c, _), n in v.items() if c == 'UK'),
                                           'by_reason': {'%s %s' % (c, why): n for (c, why), n in sorted(
                                               v.items(), key=lambda kv: -kv[1])}}
                                       for k, v in fail_counts.items()},
        'soft_rejects_two_or_more': {'%s %s' % k: n for k, n in soft_combo.most_common()},
        'grades': {g: {'US': c.get('US', 0), 'UK': c.get('UK', 0), 'total': sum(c.values())}
                   for g, c in sorted(grades.items())},
        'grade_B_failed_check': {c: dict(v) for c, v in b_reason.items()},
        'rejected_total': len(rejects),
        'per_trade': {'%s %s' % k: dict(v) for k, v in sorted(per_trade.items(), key=lambda kv: (kv[0][0], str(kv[0][1])))},
        'per_family': {'%s %s' % k: dict(v) for k, v in sorted(fam.items())},
        'availability': {k: pct(v) for k, v in sorted(avail.items())},
        'domain_lookup': {
            'run': domain_hits is not None, 'ids_in_hits_file': len(domain_hits or {}),
            'rows_failing_no_website': {'US': n_domain.get('US', 0), 'UK': n_domain.get('UK', 0)},
            'note': ('guessed-address lookup applied' if domain_hits is not None else
                     'NOT RUN: factory/data/domain_hits.jsonl is missing (run factory/domain_check.py once the '
                     'host dns.google is allowed). Expect roughly half of the leads that do have a website to '
                     'be caught by it.')},
        'web_check': {
            'rows_in_file': len(webcheck or {}), 'rows_matching_a_candidate': len(web_rows),
            'rejected_by_reason': dict(web_rejected),
            'rows_rejected': sum(1 for w in web_rows if any(str(w['why'].get(k, '')).startswith('web_check_')
                                                            for k in ('open', 'no_website', 'trade_ok'))),
            'leads_web_checked': sum(1 for L in leads if L['web_checked']),
            'leads_web_confirmed': sum(1 for L in leads if L['web_confirmed'])},
        'chains_learned': {'names_in_many_towns': len(ev.chain_names), 'name_prefixes': len(ev.chain_prefixes),
                           'website_domain_stems': len(ev.chain_stems)},
        'towns_in_gazetteer': len(ev.gaz.entries),
    }
    return leads, rejects, stats


# ---------------------------------------------------------------------------------------------- file runner
ROW_COLS = ['id', 'name', 'tax', 'confidence', 'websites', 'socials', 'emails', 'phones', 'brand_name',
            'brand_wikidata', 'locality', 'region', 'postcode', 'country', 'operating_status', 'src_datasets',
            'src_update_times', 'lon', 'lat']
OLD_COLS = ['id', 'name', 'websites', 'phones', 'locality', 'country', 'operating_status', 'src_datasets']


def iter_parquet(path, columns):
    import pyarrow.parquet as pq
    for batch in pq.ParquetFile(path).iter_batches(batch_size=40000, columns=columns):
        for row in batch.to_pylist():
            yield row


def find_releases(data_dir=DATA):
    rels = sorted((f[len('places_'):-len('.parquet')] for f in os.listdir(data_dir)
                   if f.startswith('places_') and f.endswith('.parquet')), reverse=True)
    if not rels:
        raise SystemExit('no factory/data/places_<release>.parquet: run factory/pull_overture.py first')
    return rels[0], (rels[1] if len(rels) > 1 else None)


def draw_sample(leads, n_a=60, n_b=40, seed=SAMPLE_SEED):
    rng = random.Random(seed)
    out = []
    for g, n in (('A', n_a), ('B', n_b)):
        pool = sorted((L for L in leads if L['grade'] == g), key=lambda L: L['id'])
        out += rng.sample(pool, min(n, len(pool)))
    return out


def main(argv=None):
    t0 = time.time()
    argv = sys.argv[1:] if argv is None else argv
    st = None
    for i, a in enumerate(argv):
        if a == '--state' and i + 1 < len(argv):
            st = argv[i + 1]
        elif a.startswith('--state='):
            st = a.split('=', 1)[1]
    st = state_dir(st)
    new_rel, old_rel = find_releases()
    print('verify: newest release %s, previous %s, family map from %s, state %s'
          % (new_rel, old_rel, FAMILY_SOURCE, st), flush=True)
    os.makedirs(OUT, exist_ok=True)
    domain_hits = load_domain_hits()
    webcheck = load_webcheck(os.path.join(st, 'webcheck.jsonl'))
    if domain_hits is None:
        print('verify: guessed-address lookup NOT run (no factory/data/domain_hits.jsonl); continuing without it',
              flush=True)

    def phoneweb():
        for rel in (new_rel, old_rel):
            p = os.path.join(DATA, 'phoneweb_%s.parquet' % rel) if rel else None
            if p and os.path.exists(p):
                for row in iter_parquet(p, ['phone', 'domain']):
                    yield row['phone'], row['domain']

    new_rows = iter_parquet(os.path.join(DATA, 'places_%s.parquet' % new_rel), ROW_COLS)
    old_rows = iter_parquet(os.path.join(DATA, 'places_%s.parquet' % old_rel), OLD_COLS) if old_rel else ()
    lookup = []
    leads, rejects, stats = verify_rows(new_rows, old_rows, phoneweb(), load_suppress(os.path.join(st, 'suppress.txt')),
                                        domain_hits=domain_hits, webcheck=webcheck, lookup_out=lookup)
    t1 = time.time()
    with open(os.path.join(OUT, 'domain_candidates.jsonl'), 'w', encoding='utf-8') as f:
        for c in lookup:
            f.write(json.dumps(c, ensure_ascii=False) + '\n')
    leads.sort(key=lambda L: L['path'])
    with open(os.path.join(OUT, 'leads.jsonl'), 'w', encoding='utf-8') as f:
        for L in leads:
            f.write(json.dumps(L, ensure_ascii=False) + '\n')
    with open(os.path.join(OUT, 'rejects.jsonl'), 'w', encoding='utf-8') as f:
        for R in rejects:
            f.write(json.dumps(R, ensure_ascii=False) + '\n')
    with open(os.path.join(OUT, 'sample_review.jsonl'), 'w', encoding='utf-8') as f:
        for L in draw_sample(leads):
            f.write(json.dumps(L, ensure_ascii=False) + '\n')
    stats.update({'releases': {'newest': new_rel, 'previous': old_rel},
                  'generated_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                  'seconds': {'verify': round(t1 - t0, 1), 'total': round(time.time() - t0, 1)},
                  'sample': {'file': 'factory/out/sample_review.jsonl', 'seed': SAMPLE_SEED, 'A': 60, 'B': 40}})
    review = os.path.join(OUT, 'precision_review.json')
    if os.path.exists(review):                       # hand review of the seeded sample, kept across runs
        try:
            stats['precision_review'] = json.load(open(review))
        except ValueError:
            pass
    json.dump(stats, open(os.path.join(OUT, 'stats.json'), 'w'), indent=1, ensure_ascii=False)
    for row in stats['funnel']:
        print('  %-24s US %7d   UK %7d   total %7d' % (row['step'], row['US'], row['UK'], row['total']))
    for g, c in stats['grades'].items():
        print('  grade %s: US %d, UK %d' % (g, c['US'], c['UK']))
    wc = stats['web_check']
    print('  web check: %d rows, %d rejected, %d leads checked, %d confirmed; guessed-address lookup %s'
          % (wc['rows_in_file'], wc['rows_rejected'], wc['leads_web_checked'], wc['leads_web_confirmed'],
             ('removed %d' % sum(stats['domain_lookup']['rows_failing_no_website'].values()))
             if stats['domain_lookup']['run'] else 'not run'))
    print('verify done in %.0fs: %d leads, %d rejects -> %s' % (time.time() - t0, len(leads), len(rejects), OUT),
          flush=True)


if __name__ == '__main__':
    main()
