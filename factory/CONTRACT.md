# FairQuote Sites factory: how the parts fit

Goal: check every service business that open map data lists with no website, prove which are real, open and
truly without one, and build each of those a quote-first preview site the owner can claim for $19 a month.

Rules for everyone working here
- Spend no money. Sign up for nothing. Contact no business.
- Lead data (names, phones, emails, check results) lives only in `factory/data/`, `factory/out/` and `dist/`, all
  gitignored. The only real business rows committed are the published preview pages (`us/`, `uk/`, `lookup/`).
  Never paste real rows into docs or test fixtures. Tests use invented rows (phone 555-01xx).
- Never present an example price as the business's own price. Unclaimed sites keep the preview strip,
  `noindex`, a claim link and a remove link. Never show a street address (for sole traders it is a home).
- `python3 build.py` (the 20 hand-made demos) must keep working unchanged.
- Python 3 standard library plus pyarrow and duckdb only. Browser code is plain JS, no build step.

## Stages and files (one owner each)

| Stage | Files | Input | Output |
|---|---|---|---|
| 1 pull | `factory/pull_overture.py` | Overture Maps places (two latest releases) | `factory/data/places_<release>.parquet` |
| 2 verify | `factory/verify.py`, `factory/geo.py`, `tests/test_verify.py` | stage 1 | `factory/out/leads.jsonl`, `factory/out/rejects.jsonl`, `factory/out/stats.json` |
| 3 presets | `factory/presets.py` | `build.py` PRESET, fairquote-kits `trades.py` | `PRESETS`, `TAX_TO_FAMILY` |
| 4 build | `factory/build_sites.py`, `assets/site.js`, `assets/site.css`, `tests/test_build.py`, `tests/site.spec.js` | leads.jsonl, presets, `factory/state/` | `dist/` |
| 5 owner flow | `claim/`, `edit/`, `remove/`, `assets/owner.js`, `factory/apply_requests.py`, `factory/state/`, `tests/flow.spec.js` | requests | `factory/state/claimed.json`, `factory/state/suppress.txt`, `factory/state/overrides/<id>.json` |
| 6 outreach | `factory/outreach.py`, `factory/templates/`, `tests/test_outreach.py` | leads.jsonl, state | `factory/out/queue/<date>-<country>.csv` and `.html` |
| docs | `FACTORY.md` | | how to run, the weekly routine |

`factory/config.json` (committed, placeholders until the owner fills them):
`{"base_url": "", "brand": "FairQuote Sites", "price_month_usd": 19, "checkout_url": "", "contact_email": "",
  "postal_address": "", "request_endpoint": "", "whatsapp": ""}`
Every feature must degrade cleanly while a value is empty (for example the claim page says the plan opens soon).

## Lead record (`factory/out/leads.jsonl`, one JSON object per line)

```
id            Overture place id (stable key everywhere)
name          business name, cleaned (title case fixed only when ALL CAPS; nothing invented)
country       "US" or "UK"
tax           Overture taxonomy.primary
family        preset family from TAX_TO_FAMILY (e.g. "lawn", "clear", "wash", "clean", "detail")
phone_e164    "+1937555xxxx"
phone_display national format, e.g. "(937) 555-0142" / "01482 555014"
phone_kind    "mobile" | "landline" | "unknown"   (US numbers are "unknown": cannot tell)
locality      town or city from the listing address, cleaned ("HULL" -> "Hull")
region        US state code or UK county/area if known, else ""
postcode      listing postcode / ZIP (used only for geography, never shown)
lat, lon
areas         5-8 nearby place names for the service-area chips, nearest first, starting with locality
email         listing email or null
socials       list of URLs (may be empty)
confidence    Overture confidence 0-1
sources       list of Overture source dataset names for this row
checks        object of booleans, one per check below
grade         "A" (all checks pass) | "B" (real and open, one soft check failed) ; rejects go to rejects.jsonl
slug          url-safe name, unique inside its town
path          "us/oh/dayton/<slug>" or "uk/hull/<slug>"   (lower case, no trailing slash)
```

Checks (stage 2 decides exact thresholds and documents them in FACTORY.md; hard = reject when false):
`has_phone` hard, `open` hard (operating status not closed), `not_duplicate` hard (one site per phone),
`no_website` hard (no website in either release, no brand/chain, email domain is not the business's own domain),
`trade_ok` hard (name is not plainly another trade or a non-business), `not_suppressed` hard
(`factory/state/suppress.txt`: one Overture id or E.164 phone per line),
`confident` soft (confidence threshold), `seen_twice` soft (present in both releases),
`multi_source` soft (two or more source datasets or a social profile), `locality_ok` soft.

## Site data (`window.BIZ` in each `dist/<path>/index.html`)

Same shape `build.py` writes today, plus:
`id`, `path`, `claimed` (false for previews), `claimUrl`, `removeUrl` (root-relative to the claim and remove pages
with `?id=<id>`), `phoneKind`, and no `rating`/`reviews`/`mapsUrl` unless real ones exist (never invented).
`site.js` applies owner overrides when `window.BIZ.overrides` is set or when the URL hash is `#o=<base64url JSON>`
(edit preview). Overrides may change only: `items[i].price`, `items[i].label`, `minimumCharge`, `areas`,
`headline`, `lede`, `hours`, `email`. A claimed site (`claimed: true`) has no preview strip and no `noindex`.

`dist/` layout: `dist/assets/` (shared), `dist/claim/`, `dist/edit/`, `dist/remove/`, `dist/<path>/index.html`,
`dist/index.json` (array of `{id,name,path,family,country,locality,grade}` for tools; never linked publicly).

## Additions agreed while building

- Config also takes `sender_name`, `uk_page_messages` (default false), `removal_days` (default 2), `update_days` (default 7).
  The builder copies `factory/config.json` to `dist/config.json` unchanged.
- Lead records may carry `updated` (ISO date of the newest source record); consumers must work without it.
- State also holds `factory/state/contacted.jsonl` (id, date, channel, template) and `factory/state/uk_screened.txt`.
- Remove link is `<base_url>/remove/?id=<id>`, claim link `<base_url>/claim/?id=<id>`; every preview shows both.
- Overrides are one object, every key optional:
  `{"items":[{"label":"..","price":35},{}], "minimumCharge":70, "areas":[..], "headline":["..",".."], "lede":"..", "hours":"..", "email":".."}`.
  `items` is aligned by index with `BIZ.items`; `{}` means unchanged. The `#o=` hash is base64url (no padding) of ASCII JSON.
- Lookup shards: `dist/lookup/<3 hex>.json`, 3 hex = low 12 bits of FNV-1a 32-bit of the id; each file is
  `{"<id>": {"name","path","locality","region","country"}}`.
- `window.BIZ = {...};` in each page is strict JSON so the edit page can read it.
- A site is claimed only when `claimed.json[id].status == "active"`; overrides apply only to active claimed sites.
- The remove page sets `localStorage["fq:removed:<id>"]`; the preview strip then shows "Removal requested".
- Soft check `name_ok` (the name carries a trade word) makes 11 checks. `family` comes from the lead record, since
  names can re-route a listing to another family. Leads carry `web_checked` and `web_confirmed` when a web-check row exists.
- `factory/data/domain_hits.jsonl` (from `factory/domain_check.py`) fails `no_website` with reason `guessed_domain_resolves`.
- Publishing: `factory/publish.py` copies `dist/us`, `dist/uk`, `dist/lookup` and `dist/config.json` to the
  repository root, which GitHub Pages serves from `main`. Those are the only real business rows in the repository.
