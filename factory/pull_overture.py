#!/usr/bin/env python3
"""Stage 1: pull every small home-service place in the US and GB from the two latest Overture Maps releases.

Run:  python3 factory/pull_overture.py            (skips a release whose parquet already exists)
      python3 factory/pull_overture.py --force    (pull again)
      python3 factory/pull_overture.py 2026-12-16.0 2026-11-18.0   (explicit releases, newest first)

Output (gitignored, holds real business rows):
  factory/data/places_<release>.parquet     every row (with AND without website) of the trades in TRADES
  factory/data/phoneweb_<release>.parquet   (phone, domain, tax) of places in ANY category that carry a website
                                            and share a phone with a pulled trade row. Stage 2 uses it to catch
                                            "no website" rows whose phone has a website on another listing.
  factory/data/pull_meta.json               releases, row counts, timings

Method: anonymous S3 through the HTTPS proxy with pyarrow (duckdb httpfs is blocked); row groups are pruned by
their bbox statistics to the US (lower 48, Alaska, Hawaii) and GB boxes; only the needed columns are read; rows are
flattened with duckdb on the in-memory arrow tables. Nothing else is downloaded. Standard library + pyarrow + duckdb.
"""
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, 'data')
BUCKET = 'overturemaps-us-west-2'
KNOWN_RELEASES = ['2026-12-16.0', '2026-11-18.0']          # fallback when the bucket listing fails

# taxonomy.primary values pulled. Rule: a small trade that comes to the home (or the car on the drive), where the
# job is standard enough that a price can be worked out on a web page from a few taps (size, count, frequency).
TRADES = [
    # lawn and garden
    'lawn_service', 'landscaping', 'gardener',
    'tree_service',
    # cleaning
    'home_cleaning', 'cleaning_service', 'carpet_cleaning', 'window_washing', 'pressure_washing', 'gutter_service',
    'solar_panel_cleaning', 'air_duct_cleaning_service',
    # clearing and moving
    'junk_removal_and_hauling', 'mover', 'packing_service',
    # vehicles at home
    'auto_detailing',
    # odd jobs
    'handyman', 'furniture_assembly', 'tv_mounting',
    # pets
    'dog_walker', 'pet_sitting', 'pet_waste_removal', 'house_sitting',
    # pool, chimney, pest, snow, lights, paint
    'pool_cleaning', 'pool_and_hot_tub_service', 'chimney_sweep', 'chimney_service', 'pest_control_service',
    'snow_removal_service', 'holiday_decorating_service', 'painting',
    # pulled for evidence only (B2B contract cleaning); stage 2 keeps them out of the lead list unless the
    # name shows domestic work. Kept here so duplicates and "has a website elsewhere" are caught across them.
    'janitorial_service', 'office_cleaning',
]
# Looked at in notes/overture_all_categories.csv and left out, with the reason:
EXCLUDED = {
    'contractor / home_service / building_contractor': 'catch-all buckets, not one trade; no preset can price them',
    'roofing, paving_contractor, fence_and_gate_sales_service, masonry_concrete, flooring_contractor, tiling, '
    'plasterer, drywall_service, carpenter, windows_installation, insulation_installation, kitchen/bathroom '
    'remodeling, excavation_service, demolition_service': 'project work priced after a site visit, not instantly',
    'plumbing, electrician, hvac_service, appliance_repair_service, garage_door_service, key_and_locksmith, '
    'septic_service': 'call-out and diagnosis trades; price depends on the fault, and licensing differs',
    'irrigation_service, artificial_turf, landscape_architect, interior_design': 'design or install projects',
    'car_wash, dry_cleaning, laundromat, pet_groomer, pet_boarding': 'fixed premises (a shop), not a home visit',
    'industrial_cleaning_service, b2b_cleaning_and_waste_management, damage_restoration': 'commercial / insurance',
    'dumpster_rental, recycling_center, junkyard, garbage_collection_service': 'depots and utilities',
    'firewood, lawn_mower_repair_service, knife_sharpening, personal_assistant, pet_care_service': 'too few rows '
    'or too mixed to be worth a preset',
    'all *_store categories': 'shops',
}

# Row-group pruning boxes (xmin, ymin, xmax, ymax). Rows are then filtered on the address country.
BOXES = [(-125.5, 24.0, -66.5, 49.6),      # lower 48
         (-170.0, 51.0, -129.5, 71.6),     # Alaska (main body; the far Aleutians past 170W are skipped)
         (-160.5, 18.8, -154.6, 22.4),     # Hawaii
         (-8.8, 49.8, 1.9, 61.0)]          # Great Britain and Northern Ireland
COUNTRIES = ('US', 'GB')

COLS = ['id', 'confidence', 'websites', 'emails', 'socials', 'phones', 'brand.wikidata', 'brand.names.primary',
        'addresses.list.element.freeform', 'addresses.list.element.locality', 'addresses.list.element.postcode',
        'addresses.list.element.region', 'addresses.list.element.country', 'names.primary',
        'sources.list.element.property', 'sources.list.element.dataset', 'sources.list.element.record_id',
        'sources.list.element.update_time', 'sources.list.element.confidence', 'operating_status', 'basic_category',
        'taxonomy.primary', 'taxonomy.alternates', 'version', 'bbox.xmin', 'bbox.ymin']

FLATTEN_SQL = """
select id, names."primary" as name, taxonomy."primary" as tax, basic_category,
       taxonomy.alternates as tax_alternates, confidence,
       coalesce(websites, []) as websites, coalesce(socials, []) as socials, coalesce(emails, []) as emails,
       coalesce(phones, []) as phones, brand.names."primary" as brand_name, brand.wikidata as brand_wikidata,
       addresses[1].freeform as freeform, addresses[1].locality as locality, addresses[1].region as region,
       addresses[1].postcode as postcode, addresses[1].country as country, operating_status,
       list_transform(coalesce(sources, []), lambda x: x.dataset) as src_datasets,
       list_transform(coalesce(sources, []), lambda x: x.property) as src_properties,
       list_transform(coalesce(sources, []), lambda x: x.record_id) as src_record_ids,
       list_transform(coalesce(sources, []), lambda x: x.update_time) as src_update_times,
       list_transform(coalesce(sources, []), lambda x: x.confidence) as src_confidences,
       bbox.xmin as lon, bbox.ymin as lat, version
from tb where addresses[1].country in {countries} and taxonomy."primary" in {trades}
"""
# every (phone, website domain) pair of any category: joined to the trade phones at the end
PHONEWEB_SQL = """
select cast(nullif(regexp_replace(ph, '[^0-9]', '', 'g'), '') as bigint) as phone,
       lower(regexp_extract(websites[1], '^(?:[a-zA-Z]+://)?(?:www\\.)?([^/?#:]+)', 1)) as domain,
       taxonomy."primary" as tax
from (select unnest(phones) as ph, websites, taxonomy from tb
      where addresses[1].country in {countries} and len(coalesce(websites, [])) > 0 and len(coalesce(phones, [])) > 0)
where length(regexp_replace(ph, '[^0-9]', '', 'g')) between 7 and 15
"""


def make_fs():
    import pyarrow.fs as pafs
    kw = dict(anonymous=True, region='us-west-2')
    proxy = os.environ.get('HTTPS_PROXY') or os.environ.get('https_proxy')
    if proxy:
        p = urlparse(proxy)
        kw['proxy_options'] = {'scheme': p.scheme, 'host': p.hostname, 'port': p.port}
        ca = '/root/.ccr/ca-bundle.crt'
        if os.path.exists(ca):
            kw['tls_ca_file_path'] = ca
    return pafs.S3FileSystem(**kw)


def latest_releases(fs, n=2):
    """Newest n releases in the bucket that have a places theme. Falls back to KNOWN_RELEASES."""
    import pyarrow.fs as pafs
    try:
        rels = sorted((f.base_name for f in fs.get_file_info(pafs.FileSelector(f'{BUCKET}/release/'))
                       if f.type == pafs.FileType.Directory), reverse=True)
        out = []
        for r in rels:
            info = fs.get_file_info(f'{BUCKET}/release/{r}/theme=places/type=place')
            if info.type == pafs.FileType.Directory:
                out.append(r)
            if len(out) == n:
                return out
    except Exception as e:                                       # listing blocked: use the known pair
        print('release listing failed, using known releases:', repr(e)[:120], flush=True)
    return KNOWN_RELEASES[:n]


def sql_list(values):
    return '(' + ','.join("'" + v.replace("'", "''") + "'" for v in values) + ')'


def pull_release(fs, release, workers=12, limit_tasks=None):
    import duckdb
    import pyarrow as pa
    import pyarrow.fs as pafs
    import pyarrow.parquet as pq
    t0 = time.time()
    prefix = f'{BUCKET}/release/{release}/theme=places/type=place/'
    files = sorted(f.path for f in fs.get_file_info(pafs.FileSelector(prefix)) if f.path.endswith('.parquet'))
    metas = {}

    def meta(f):
        metas[f] = pq.ParquetFile(f, filesystem=fs).metadata

    with ThreadPoolExecutor(16) as ex:
        list(ex.map(meta, files))
    total_rows = sum(m.num_rows for m in metas.values())
    tasks, cand_rows = [], 0
    for f in files:
        m = metas[f]
        names = [m.row_group(0).column(i).path_in_schema for i in range(m.row_group(0).num_columns)]
        ix = {n: names.index('bbox.' + n) for n in ('xmin', 'ymin', 'xmax', 'ymax')}   # column order differs by release
        sel = []
        for r in range(m.num_row_groups):
            g = m.row_group(r)
            s = {n: g.column(i).statistics for n, i in ix.items()}
            x0, y0, x1, y1 = s['xmin'].min, s['ymin'].min, s['xmax'].max, s['ymax'].max
            if any(x0 <= b[2] and x1 >= b[0] and y0 <= b[3] and y1 >= b[1] for b in BOXES):
                sel.append(r)
                cand_rows += g.num_rows
        tasks += [(f, sel[i:i + 6]) for i in range(0, len(sel), 6)]
    print(f'[{release}] {len(files)} files, {total_rows:,} rows worldwide, {cand_rows:,} candidate rows in '
          f'{len(tasks)} tasks (metadata {time.time() - t0:.1f}s)', flush=True)

    if limit_tasks:
        tasks = tasks[:limit_tasks]
    flatten = FLATTEN_SQL.format(countries=sql_list(COUNTRIES), trades=sql_list(TRADES))
    phoneweb = PHONEWEB_SQL.format(countries=sql_list(COUNTRIES))
    lock = threading.Lock()
    places, pw, rows_read = [], [], [0]

    def work(task):
        f, rgs = task
        last = None
        for attempt in range(4):
            try:
                tb = pq.ParquetFile(f, filesystem=fs, metadata=metas[f], pre_buffer=True).read_row_groups(
                    rgs, columns=COLS, use_threads=False)
                con = duckdb.connect()
                con.execute('SET threads=1')
                con.register('tb', tb)
                a = con.sql(flatten).to_arrow_table()
                b = con.sql(phoneweb).to_arrow_table()
                con.close()
                with lock:
                    places.append(a)
                    pw.append(b)
                    rows_read[0] += tb.num_rows
                return
            except (OSError, IOError) as e:                      # network hiccup: retry the task
                last = e
                time.sleep(1.5 * (attempt + 1))
        raise last

    failed = 0
    with ThreadPoolExecutor(workers) as ex:
        futs = [ex.submit(work, t) for t in tasks]
        for i, fu in enumerate(as_completed(futs)):
            try:
                fu.result()
            except Exception as e:
                failed += 1
                print('TASK FAILED', repr(e)[:200], flush=True)
            if i % 100 == 0:
                print(f'[{release}] task {i}/{len(tasks)} {time.time() - t0:.0f}s', flush=True)
    if failed:
        raise SystemExit(f'{failed} of {len(tasks)} tasks failed for {release}: not writing a partial file')

    con = duckdb.connect()
    P = pa.concat_tables(places)
    W = pa.concat_tables(pw)
    con.register('P', P)
    con.register('W', W)
    out = os.path.join(DATA, f'places_{release}.parquet')
    con.execute(f"copy (select * from P order by country, region, locality, name) to '{out}.tmp' "
                f"(format parquet, compression zstd)")
    os.replace(out + '.tmp', out)
    outw = os.path.join(DATA, f'phoneweb_{release}.parquet')
    con.execute(f"""copy (select distinct phone, domain, tax from W where phone in
        (select cast(nullif(regexp_replace(unnest(phones), '[^0-9]', '', 'g'), '') as bigint) from P
         where length(regexp_replace(array_to_string(phones, ''), '[^0-9]', '', 'g')) between 7 and 15
               or len(phones) > 1)) to '{outw}.tmp' (format parquet, compression zstd)""")
    os.replace(outw + '.tmp', outw)
    per_country = dict(con.execute("select country, count(*) from P group by 1").fetchall())
    noweb = dict(con.execute("select country, count(*) from P where len(websites)=0 group by 1").fetchall())
    n_pw = con.execute(f"select count(*) from read_parquet('{outw}')").fetchone()[0]
    el = time.time() - t0
    print(f'[{release}] read {rows_read[0]:,} rows, kept {P.num_rows:,} trade rows {per_country}, '
          f'no website {noweb}, phone-web pairs {n_pw:,}; {el:.0f}s', flush=True)
    return {'release': release, 'rows_worldwide': total_rows, 'rows_read': rows_read[0], 'trade_rows': P.num_rows,
            'per_country': per_country, 'no_website': noweb, 'phoneweb_pairs': n_pw, 'seconds': round(el, 1)}


def main(argv):
    t0 = time.time()
    force = '--force' in argv
    rels = [a for a in argv if not a.startswith('--')]
    os.makedirs(DATA, exist_ok=True)
    meta_path = os.path.join(DATA, 'pull_meta.json')
    meta = {}
    if os.path.exists(meta_path):
        try:
            meta = json.load(open(meta_path))
        except ValueError:
            meta = {}
    fs = make_fs()
    if not rels:
        rels = latest_releases(fs)
    print('releases (newest first):', rels, flush=True)
    pulls = meta.get('pulls', {})
    for r in rels:
        have = all(os.path.exists(os.path.join(DATA, f'{k}_{r}.parquet')) for k in ('places', 'phoneweb'))
        if have and not force:
            print(f'[{r}] already pulled (use --force to pull again)', flush=True)
            continue
        pulls[r] = pull_release(fs, r)
    meta = {'releases': rels, 'trades': TRADES, 'excluded': EXCLUDED, 'boxes': BOXES, 'pulls': pulls,
            'pulled_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}
    json.dump(meta, open(meta_path, 'w'), indent=1)
    print(f'pull_overture done in {time.time() - t0:.0f}s', flush=True)


if __name__ == '__main__':
    main(sys.argv[1:])
