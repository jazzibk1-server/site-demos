# FairQuote Sites factory

The factory finds small service businesses (lawn care, cleaning, detailing, pressure washing, junk removal
and similar) in the US and UK that open map data lists with a phone number and no website. It checks each
one is real and open, builds it a free preview website with an instant quote calculator, and prepares one
honest message offering it to the owner for $19 a month. The 20 hand-made demos (`python3 build.py`) are
separate and keep working unchanged.

The software builds pages and prepares messages. It never sends anything. The owner sends every message
personally, one at a time.

`factory/CONTRACT.md` is the technical contract between the stages. This file is how to run it.

## One-time setup (the owner's part)

Fill these into `factory/config.json`. Everything runs while they are empty, but nothing can be sent.

| Key | What to put | Until it is set |
|---|---|---|
| `base_url` | The address the sites are published at, starting `https://` | Every queue row is blocked: there is no link to send |
| `contact_email` | Your own reply address. Use one you read daily | Email rows are blocked |
| `postal_address` | A real postal address where you receive mail (US law requires it in every email) | Email rows are blocked |
| `sender_name` | Your own name, so each message says who is writing | Messages are signed with the brand only |
| `checkout_url` | Set: the published $19 a month membership on Gumroad | If emptied, the claim page says the plan opens soon |
| `request_endpoint` | Optional: a free form endpoint for claim, edit and remove requests | Requests fall back to email |
| `uk_page_messages` | Leave `false` unless you accept the risk described under Outreach rules | No UK page messages |

Also decide:

1. **Where to host.** GitHub Pages serves the `main` branch of this repository. The built preview pages
   (`us/`, `uk/`, `lookup/`) are committed there so they are live. The empty `.nojekyll` file at the root tells
   GitHub to serve the files as they are.
2. **Your inbox.** Set up SPF, DKIM and DMARC on the sending domain. A new inbox starts at 10 emails a day
   and reaches about 30 a day after three to four weeks. Pass `--email-start <first sending day>` and the
   queue follows that ramp. Stop and rethink if spam complaints pass 0.3%.
3. **Post and calls.** Postcards cost about $0.62 to $0.91 each through a print-and-mail service, and
   international calls may cost money. The queue prepares both, and you decide whether to spend.

## The pipeline, in order

```
python3 factory/pull_overture.py        # 1 pull: the two latest Overture Maps releases
python3 factory/verify.py               # 2 verify: real, open, no website -> factory/out/leads.jsonl
python3 factory/build_sites.py          # 4 build: one preview site per lead -> dist/
python3 factory/apply_requests.py ...   # 5 owner flow: removals, claims, edits -> factory/state/
python3 factory/outreach.py ...         # 6 outreach: today's queue -> factory/out/queue/
```

(Stage 3 is `factory/presets.py`, a module the build imports: trade presets and example prices.)

**1 pull.** Reads every US and GB place in 33 home-service categories from the two newest Overture Maps
releases (free, open data) into `factory/data/`. About 4 minutes. Needs `pyarrow` and `duckdb`.

**2 verify.** Applies the checks in `factory/CONTRACT.md` and writes `factory/out/leads.jsonl` (grade A: no soft
check failed; grade B: exactly one), `rejects.jsonl` and `stats.json`. About 90 seconds. The thresholds and the
reasons for them are in the docstring of `factory/verify.py`. Two extra inputs tighten the no-website check:
`python3 factory/domain_check.py` (looks up web addresses made from each business name; needs the host
`dns.google` to be reachable) and `<state>/webcheck.jsonl` (results of looking leads up on the web by hand or by
an automated session). See "What the web check found" below.

**3 presets.** 19 trade families, each in a US and a UK version, with example prices marked as examples.
US examples come from the FairQuote kits where that trade exists. UK examples are round numbers and unchecked.

**4 build.** Writes one small page per lead into `dist/` (about 3 KB each), plus the shared files, the claim,
edit and remove pages, `dist/config.json` and `dist/lookup/`. All leads build in under 10 seconds. `dist/` mirrors
each run, so a suppressed or filtered business loses its page at the next build. The default build also adds one invented sample site per
trade and country (`sample-lawn` and so on), which the product page at the site root shows. `--no-samples` leaves
them out.

**5 owner flow.** Owners act on `claim/`, `edit/` and `remove/`. A request reaches you by `request_endpoint` if
set, else a prefilled email, else a code the owner sends back. `apply_requests.py` applies them to the state
folder: removal always wins; an edit goes live only for an active claim from the claiming email, others wait
in `pending/` until `--approve ID`; a cancelled subscription returns the site to preview.

**6 outreach.**

```
python3 factory/outreach.py --date 2027-01-04 --email-cap 30 --page-cap 20 --call-cap 20 --post-cap 20
python3 factory/outreach.py mark contacted-2027-01-04-US.json
```

- Writes `factory/out/queue/<date>-US.csv`, `-US.html`, `-UK.csv`, `-UK.html` and `<date>-summary.json`
  (all gitignored). Open the HTML on a phone or laptop. Each row shows the business, town, preview link,
  the channel and why it is allowed, and the ready message with Copy buttons. Email rows have a button
  that opens a draft in your mail app. You still press send yourself.
- Caps are for the whole day across both countries (one owner, one inbox). Best leads come first: grade A,
  has an email, most recently updated.
- Left out every time: anyone in `factory/state/suppress.txt`, `claimed.json` or `contacted.jsonl`, anyone
  sharing a phone, email or page with one of those, and (when `dist/index.json` exists) anyone whose site
  is not built.
- After sending, press **Mark contacted** on the row. If anyone says no, press **They said no**. Then
  **Export marks** and hand the file back. `outreach.py mark <file>` adds the contacted to
  `factory/state/contacted.jsonl` (id, date, channel, template) and adds every refusal to `suppress.txt`.
  Until the marks are imported, the next queue can list the same people, flagged "also in the queue of".
- Messages come from `factory/templates/` (three email variants, three page variants, one call script, one
  postcard). A lead always gets the same variant, and the variant is logged, so replies can be compared.
  A template that drops a required statement, or uses a "Re:" subject or urgency wording, is refused.
- UK calls stay off unless `factory/state/uk_screened.txt` lists the number with the date you had it
  screened against TPS and CTPS (`+44... 2027-01-02`, one per line). A screening counts for 28 days.

## Emails with a picture

For an email batch, after the queue is written:

1. `node factory/make_posters.js batch.json` draws one poster per business (its own preview on a phone) into
   `posters/<id>.jpg`. `batch.json` is a list of `{id, name, path}`. Commit and push `posters/` so they are live.
2. `python3 factory/email_html.py QUEUE.csv --out emails.json --config <private config> --hold <state>/email_hold.txt`
   writes each email as HTML with its poster under the preview link. The words are the same as the plain text.
3. Read every email before it is sent. Hold back any whose trade or email address does not fit the business by
   adding its id to `email_hold.txt`. Then record what was sent with `outreach.py mark`.

Keep to the warm-up: 10 emails a day in the first week, 15 in the second, 20 in the third. Before each batch,
check the inbox for replies, removal requests and bounces, and Gumroad for new members.

## Where the state lives

The state folder holds owner emails, phone numbers on the never-contact list and the contact log. This
repository is public, so `factory/state/` is gitignored. The real state lives in the private repository
`fairquote-leads` (folder `state/`), beside the verified leads, the lookup results and each day's queue. Clone it
next to this one and point every command at it with `export FQ_STATE_DIR=/path/to/fairquote-leads/state` (or
`--state`). Its README says which file goes back where. After each run, copy the new leads and queue there and commit. Removal requests are promised within
`removal_days` (7 in `factory/config.json`): run the routine at least that often.

## Weekly routine (for an automated session)

Follow these steps in order. Change nothing outside this repository, spend nothing, contact nobody.

1. **Removals first.** Apply every removal request before anything else (`factory/apply_requests.py`).
   Import any marks file the owner handed back (`factory/outreach.py mark <file>`), which also records
   refusals. Removal wins over every other request for the same business.
2. **Claims and edits.** Apply claims and owner edits. A claimed site loses the preview strip and `noindex`.
3. **Refresh and rebuild.** Run pull (when a new Overture release exists), verify and build. Run the tests:
   `python3 -m pytest tests/` and `python3 build.py`. If anything fails, fix it or revert.
4. **Publish.** The live site is the `main` branch of this repository, served by GitHub Pages at
   `https://jazzibk1-server.github.io/site-demos/` (the owner chose this on 1 January 2027). Run
   `python3 factory/publish.py`: it replaces `us/`, `uk/`, `lookup/` and `config.json` at the repository root
   with the fresh build. Commit those and push `main`. Check that a removed business's page is gone.
5. **Web-check, then make the queue.** Look up the next leads due for contact on the web (name and town, then
   the phone number in quotes). Append one line per lead to `<state>/webcheck.jsonl` and run verify and build
   again, so a business that turns out to have its own site, or to be closed, is dropped before anyone is
   contacted. Then run `factory/outreach.py` for today and give the owner the HTML files directly.
   They contain real businesses, so they are never committed.
6. **Record.** Commit code changes here. Commit the state folder in its private home (see below), never here.
7. **Report.** Finish with the numbers: leads verified, sites built, removals, claims, edits applied, rows
   ready per channel and country, rows blocked and why, and anything only the owner can do.

## Outreach rules

| Who | Email | Page message (Facebook, Instagram) | Phone call | Text, WhatsApp | Post |
|---|---|---|---|---|---|
| US, email listed | **Yes.** CAN-SPAM: truthful subject, your postal address, working opt-out | not used | not used | **Never** | not used |
| US, page but no email | no address | **Yes**, by hand, one at a time | not used | **Never** (TCPA needs consent) | not used |
| US, phone only | no address | no page | **Yes**, by hand to the business line; stop at the first no | **Never** | Prepared, costs money |
| UK company (name ends Ltd, Limited, LLP, PLC), email listed | **Yes**, says who you are, offers opt-out | not used | not used | **Never** | not used |
| UK company, no email | no address | only if `uk_page_messages` | only if screened | **Never** | Prepared, costs money |
| UK sole trader or partnership | **Never** (PECR needs consent) | only if `uk_page_messages` | only if screened | **Never** | Prepared, costs money |

- **Why `uk_page_messages` is off.** PECR covers "electronic mail", and the cautious reading includes direct
  messages on social platforms. The research notes could not confirm either reading. Turning it on is the
  owner's decision and risk. Keep it to a few messages a day, each sent by hand.
- **Company or sole trader** is judged from the name only. A company whose listing drops "Ltd" is treated
  as a sole trader, which is the safe side. If unsure, check the free Companies House search.
- **Every message says:** who is writing, that nobody asked for the site, that looking is free, that it is
  $19 a month to keep, that the prices shown are examples, and that one click removes it and ends all contact.
- **One message per business.** No follow-ups, no second channel.
- **Never:** fake urgency, pretending to be a customer, "Re:" subjects, automation of any send, bought lists.
- These rules come from the project's own research notes, parts of which are unverified. They are
  deliberately stricter than the notes. They are not legal advice.

## Hard rules

1. **Spend nothing.** No paid service, no sign-up that needs a card. Post and paid calls are the owner's call.
2. **Contact nobody automatically.** The factory prepares. Only the owner sends.
3. **Commit only the published pages.** The preview pages in `us/`, `uk/` and `lookup/` are public by
   design. The leads, rejects and web-check results (`factory/data/`, `factory/out/`, `dist/`) and the state
   folder are never committed. Tests, fixtures and docs use invented businesses with 555-01xx numbers.
4. **Removal wins.** A remove request or a refusal takes the page down at the next build and puts the
   business in `suppress.txt` for good. Nothing re-adds it.
5. **Never present example prices as the business's own.** Unclaimed sites keep the preview strip,
   `noindex`, the claim link and the remove link. Never show a street address.

## Honest limits

- Nobody knows yet how many owners reply or pay. The first queue is the measurement.
- Post rows carry no delivery address: the lead record has none (a sole trader's address is a home). The
  owner takes it from the public listing if they choose to post.
- The US phone-only call list assumes the listed number is a business line. Hang up politely if it is not.
- UK reach is small: UK law rules out cold email and texts to sole traders, so nearly every UK lead is
  post only unless the owner turns on page messages or pays for call screening.

## What the first run measured (1 January 2027)

| Step | US | UK |
|---|---|---|
| Listings read (33 categories, newest release) | 348,298 | 115,885 |
| No website on the listing | 112,426 | 55,258 |
| Passed every check (grade A or B) | 28,332 | 15,912 |

- Run time: pull about 4 minutes, address lookup about 17 minutes (370,000 lookups, cached afterwards),
  verify about 90 seconds, build 44,244 sites in about 15 seconds.
- Reach among passed leads: US 9,800 by email, 5,900 by page message, 12,600 by phone only.
  UK 26 by email, the rest post only.

### What the web checks found

Independent checkers looked leads up on the web (name and town, then the phone number). Search results
only: pages could not be opened from the checking sessions.

- **First check, 100 random passed leads.** 64 could be traced. 47 of those had no website of their own,
  13 had one the map data missed, 4 were unclear. 2 were not a business of that kind. 34 left no trace.
  Missed websites were more common in the US (10 of 36 traced) than the UK (3 of 28), and grade A was no
  better than grade B on this point.
- **The fix.** 8 of the 15 websites found sat on an address made from the business name.
  `factory/domain_check.py` looks such addresses up for every candidate. It found one for 19,423 of
  85,193 candidates, and verify drops those. On the first sample it caught 10 of the 15 websites and
  also dropped 6 of 47 leads that truly had none: a real lead lost is the cheaper mistake.
- **Second check, a fresh 60 from the tightened list.** 19 could be traced and none had a website of
  its own. 1 was the wrong trade. 41 left no trace on the web, so nothing is known about them.
- So the known error is now small among leads that can be traced, and most leads cannot be traced at
  all. Whether those are quiet sole traders or dead listings only contact will show. The weekly routine
  web-checks each lead before contact, and `<state>/webcheck.jsonl` keeps every result.
