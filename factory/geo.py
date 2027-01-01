"""Geography helpers for stage 2. No external geocoder: everything comes from the pulled Overture rows.

- clean_locality(): the listing's own town name, tidied ("HULL" -> "Hull"), never replaced by a bigger city.
- Gazetteer: one entry per (country, area, town) seen on pulled places, centred on the median point of those places.
  area = US state code, or the UK postcode area letters ("HU", "NP"), which keeps the two Newports apart.
- Gazetteer.nearby(): the closest other town names to a point, nearest first (the service-area chips).
Standard library only.
"""
import math
import re
from collections import Counter, defaultdict

EARTH_KM = 6371.0
CELL = 0.25                      # grid cell in degrees for the neighbour search
_SMALL = {'on', 'in', 'upon', 'under', 'le', 'la', 'de', 'by', 'the', 'of', 'next', 'cum', 'en', 'and', 'with', 'at',
          'sub', 'super', 'y', 'yr', 'del'}
_NOT_A_TOWN = {'uk', 'gb', 'usa', 'us', 'england', 'scotland', 'wales', 'northern ireland', 'united kingdom',
               'united states', 'great britain', 'n a', 'na', 'none', 'null', 'unknown', 'online', 'nationwide',
               'mobile', 'various', 'test'}
US_STATES = set('AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY '
                'NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY'.split())
# ISO 3166-2:GB codes seen in the data -> plain name. Unknown codes give "" (the contract allows that).
UK_REGIONS = {
    'ENG': 'England', 'SCT': 'Scotland', 'WLS': 'Wales', 'NIR': 'Northern Ireland', 'KEN': 'Kent', 'ESS': 'Essex',
    'SRY': 'Surrey', 'HAM': 'Hampshire', 'HRT': 'Hertfordshire', 'LAN': 'Lancashire', 'DEV': 'Devon',
    'WSX': 'West Sussex', 'ESX': 'East Sussex', 'BKM': 'Buckinghamshire', 'NYK': 'North Yorkshire',
    'SOM': 'Somerset', 'DBY': 'Derbyshire', 'DOR': 'Dorset', 'LIN': 'Lincolnshire', 'LEC': 'Leicestershire',
    'STS': 'Staffordshire', 'NTT': 'Nottinghamshire', 'GLS': 'Gloucestershire', 'WIL': 'Wiltshire',
    'CAM': 'Cambridgeshire', 'NFK': 'Norfolk', 'OXF': 'Oxfordshire', 'WOR': 'Worcestershire', 'SFK': 'Suffolk',
    'WAR': 'Warwickshire', 'DUR': 'County Durham', 'SHR': 'Shropshire', 'ERY': 'East Riding of Yorkshire',
    'BST': 'Bristol', 'CMA': 'Cumbria', 'FIF': 'Fife', 'NBL': 'Northumberland', 'ABD': 'Aberdeenshire',
    'HEF': 'Herefordshire', 'RFW': 'Renfrewshire', 'MLN': 'Midlothian', 'ANS': 'Angus', 'CRF': 'Cardiff',
    'FLN': 'Flintshire', 'IOW': 'Isle of Wight', 'VGL': 'Vale of Glamorgan', 'WRX': 'Wrexham', 'BFS': 'Belfast',
    'MON': 'Monmouthshire', 'WLN': 'West Lothian', 'HLD': 'Highland', 'CAY': 'Caerphilly', 'SWA': 'Swansea',
    'POW': 'Powys', 'WBK': 'West Berkshire', 'CWY': 'Conwy', 'DEN': 'Denbighshire', 'GWN': 'Gwynedd',
    'DGY': 'Dumfries and Galloway', 'CMN': 'Carmarthenshire', 'SCB': 'Scottish Borders', 'MAN': 'Manchester',
    'RCT': 'Rhondda Cynon Taf', 'NTL': 'Neath Port Talbot', 'LND': 'London', 'PEM': 'Pembrokeshire',
    'TOF': 'Torfaen', 'CON': 'Cornwall', 'ELN': 'East Lothian', 'NWP': 'Newport', 'BGE': 'Bridgend',
    'CGN': 'Ceredigion', 'AGY': 'Anglesey', 'NET': 'Newcastle upon Tyne', 'BIR': 'Birmingham',
    'NLK': 'North Lanarkshire', 'MTY': 'Merthyr Tydfil', 'LIV': 'Liverpool', 'DER': 'Derby',
    'NLN': 'North Lincolnshire', 'MIK': 'Milton Keynes', 'EDH': 'Edinburgh', 'PKN': 'Perth and Kinross',
    'CLK': 'Clackmannanshire', 'SLK': 'South Lanarkshire', 'BGW': 'Blaenau Gwent', 'PLY': 'Plymouth',
    'BAS': 'Bath and North East Somerset', 'NAY': 'North Ayrshire', 'DUD': 'Dudley', 'LDS': 'Leeds',
    'SGC': 'South Gloucestershire', 'SAY': 'South Ayrshire', 'WRT': 'Warrington', 'NGM': 'Nottingham',
    'EAY': 'East Ayrshire', 'CBF': 'Central Bedfordshire', 'SHF': 'Sheffield', 'NSM': 'North Somerset',
    'GLG': 'Glasgow',
}


# County and nation names that turn up in the locality field: never offered as a service-area chip.
NOT_TOWNS = {k.lower() for k in '''Kent|Essex|Surrey|Hampshire|Hertfordshire|Lancashire|Devon|West Sussex|East Sussex|
Buckinghamshire|North Yorkshire|Somerset|Derbyshire|Dorset|Lincolnshire|Leicestershire|Staffordshire|Nottinghamshire|
Gloucestershire|Wiltshire|Cambridgeshire|Norfolk|Oxfordshire|Worcestershire|Suffolk|Warwickshire|County Durham|
Shropshire|East Riding of Yorkshire|Cumbria|Fife|Northumberland|Aberdeenshire|Herefordshire|Renfrewshire|Midlothian|
Angus|Flintshire|Isle of Wight|Vale of Glamorgan|Monmouthshire|West Lothian|Highland|Powys|West Berkshire|
Denbighshire|Gwynedd|Dumfries and Galloway|Carmarthenshire|Scottish Borders|Rhondda Cynon Taf|Pembrokeshire|
Cornwall|East Lothian|Ceredigion|Anglesey|North Lanarkshire|South Lanarkshire|Perth and Kinross|Clackmannanshire|
Blaenau Gwent|North Ayrshire|South Ayrshire|East Ayrshire|Central Bedfordshire|North Somerset|South Gloucestershire|
North Lincolnshire|Bath and North East Somerset|England|Scotland|Wales|Northern Ireland|Berkshire|Bedfordshire|
Cheshire|Northamptonshire|Yorkshire|West Yorkshire|South Yorkshire|West Midlands|Greater Manchester|Merseyside|
Tyne and Wear|Middlesex|Sussex|Rutland|Cleveland|Humberside|Avon|Glamorgan|Greater London|East Yorkshire|
Ayrshire|Lanarkshire|Cambs|Lancs|Herts|Notts|Hants|Wilts|Beds|Bucks|Northants|Lincs|Staffs|Worcs'''.replace(
    '\n', '').split('|')}


def haversine_km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * EARTH_KM * math.asin(min(1.0, math.sqrt(a)))


def _cap_word(w, first):
    lw = w.lower()
    if not first and lw in _SMALL:
        return lw
    if lw.startswith('mc') and len(lw) > 3:
        return 'Mc' + lw[2:].capitalize()
    if "'" in lw:                                   # King's Lynn, O'Fallon
        head, _, tail = lw.partition("'")
        return head.capitalize() + "'" + (tail if len(tail) <= 1 else tail.capitalize())
    return lw.capitalize()


def smart_title(s):
    """Title case for a town name that arrived ALL CAPS or all lower case."""
    out = []
    for i, word in enumerate(s.split(' ')):
        parts = word.split('-')
        out.append('-'.join(_cap_word(p, i == 0 and j == 0) for j, p in enumerate(parts)))
    return ' '.join(out)


def clean_locality(raw):
    """Listing locality -> display town name, or '' when it is not usable as a town."""
    if not raw:
        return ''
    s = re.sub(r'\s+', ' ', str(raw)).strip(' ,.;:-')
    s = s.split(',')[0].strip()                     # "Dayton, OH" -> "Dayton"
    s = s.replace('\u2019', "'")
    if not s or len(s) < 2 or len(s) > 40:
        return ''
    if re.search(r'\d', s) or not re.match(r"^[A-Za-z\u00C0-\u024F][A-Za-z\u00C0-\u024F .'\-]*$", s):
        return ''
    letters = [c for c in s if c.isalpha()]
    if len(letters) < 2:
        return ''
    if s.isupper() or s.islower():
        s = smart_title(s)
    if loc_key(s) in _NOT_A_TOWN:
        return ''
    return s


def loc_key(s):
    return ' '.join(re.findall(r'[a-z0-9]+', (s or '').lower().replace("'", '')))


def us_state(region):
    """'US-OH' or 'OH' -> 'OH'; anything else -> ''."""
    if not region:
        return ''
    r = str(region).upper().strip()
    if r.startswith('US-'):
        r = r[3:]
    return r if r in US_STATES else ''


def uk_region(region):
    if not region:
        return ''
    r = str(region).upper().strip()
    if r.startswith('GB-'):
        r = r[3:]
    return UK_REGIONS.get(r, '')


def uk_postcode_area(postcode):
    """'HU5 3QA' -> 'HU'. '' when the postcode does not look British."""
    m = re.match(r'^\s*([A-Za-z]{1,2})\d', postcode or '')
    return m.group(1).upper() if m else ''


def area_of(country, region, postcode):
    return us_state(region) if country == 'US' else uk_postcode_area(postcode)


def _median(v):
    v = sorted(v)
    n = len(v)
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2.0


class Gazetteer:
    """Town centres learned from the pulled places themselves."""
    MAX_SPREAD_KM = 25.0          # a "town" whose places sit further apart than this is a bad label, dropped

    def __init__(self, min_places=3):
        self.min_places = min_places
        self._pts = defaultdict(list)
        self._names = defaultdict(Counter)
        self.entries = {}         # key -> (name, lat, lon, n)
        self._grid = defaultdict(list)

    def add(self, country, area, locality_raw, lat, lon):
        name = clean_locality(locality_raw)
        if not name or lat is None or lon is None:
            return
        key = (country, area or '', loc_key(name))
        self._pts[key].append((lat, lon))
        self._names[key][name] += 1

    def finalize(self):
        for key, pts in self._pts.items():
            if len(pts) < self.min_places:
                continue
            lat, lon = _median([p[0] for p in pts]), _median([p[1] for p in pts])
            spread = _median([haversine_km(lat, lon, p[0], p[1]) for p in pts])
            if spread > self.MAX_SPREAD_KM:
                continue
            name = self._names[key].most_common(1)[0][0]
            self.entries[key] = (name, lat, lon, len(pts))
            self._grid[(key[0], int(math.floor(lat / CELL)), int(math.floor(lon / CELL)))].append(key)
        self._pts.clear()
        self._names.clear()
        return self

    def get(self, country, area, locality):
        return self.entries.get((country, area or '', loc_key(locality)))

    def find_area(self, country, locality, lat, lon, max_km=50.0):
        """Area code (US state) of the closest entry with this town name: fills a missing state."""
        lk, best = loc_key(locality), None
        for key, (name, la, lo, n) in self._near(country, lat, lon, max_km):
            if key[2] == lk and key[1]:
                d = haversine_km(lat, lon, la, lo)
                if d <= max_km and (best is None or d < best[0]):
                    best = (d, key[1])
        return best[1] if best else ''

    def _near(self, country, lat, lon, max_km):
        dlat = max_km / 111.0
        dlon = max_km / (111.0 * max(0.2, math.cos(math.radians(lat))))
        for gy in range(int(math.floor((lat - dlat) / CELL)), int(math.floor((lat + dlat) / CELL)) + 1):
            for gx in range(int(math.floor((lon - dlon) / CELL)), int(math.floor((lon + dlon) / CELL)) + 1):
                for key in self._grid.get((country, gy, gx), ()):
                    yield key, self.entries[key]

    def nearby(self, country, lat, lon, exclude_name='', n=7, max_km=40.0, min_places=3):
        """Up to n other town names within max_km of the point, nearest first."""
        seen = {loc_key(exclude_name)}
        cand = []
        for key, (name, la, lo, cnt) in self._near(country, lat, lon, max_km):
            if cnt < min_places:
                continue
            d = haversine_km(lat, lon, la, lo)
            if d <= max_km:
                cand.append((d, name, key[2]))
        cand.sort()
        out = []
        for d, name, lk in cand:
            if lk in seen or lk in NOT_TOWNS:
                continue
            seen.add(lk)
            out.append(name)
            if len(out) == n:
                break
        return out


def build_areas(gaz, country, locality, lat, lon):
    """Service-area chips: the listing's own town first, then the nearest other towns (5 to 8 names in all)."""
    base = 40.0 if country == 'US' else 25.0
    names = []
    for factor in (1, 3, 8):                             # thin countryside: look further until 4 neighbours
        names = gaz.nearby(country, lat, lon, exclude_name=locality, n=7, max_km=base * factor)
        if len(names) >= 4:
            break
    return [locality] + names
