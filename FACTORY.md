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
| `checkout_url` | Publish the $19 a month membership on Gumroad and paste its link | The claim page says the plan opens soon |
| `request_endpoint` | Optional: a free form endpoint for claim, edit and remove requests | Requests fall back to email |
| `uk_page_messages` | Leave `false` unless you accept the risk described under Outreach rules | No UK page messages |

Also decide:

1. **Where to host.** Any free static host works. The built pages in `dist/` carry real business names, so
   they are published from `dist/`, never committed to this repository.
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

**1 pull.** _Details to be filled in by the coordinator._

**2 verify.** _Details to be filled in by the coordinator (checks, thresholds, grades)._

**3 presets.** _Details to be filled in by the coordinator._

**4 build.** _Details to be filled in by the coordinator._

**5 owner flow.** _Details to be filled in by the coordinator (how requests arrive and are applied)._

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

## Weekly routine (for an automated session)

Follow these steps in order. Change nothing outside this repository, spend nothing, contact nobody.

1. **Removals first.** Apply every removal request before anything else (`factory/apply_requests.py`).
   Import any marks file the owner handed back (`factory/outreach.py mark <file>`), which also records
   refusals. Removal wins over every other request for the same business.
2. **Claims and edits.** Apply claims and owner edits. A claimed site loses the preview strip and `noindex`.
3. **Refresh and rebuild.** Run pull (when a new Overture release exists), verify and build. Run the tests:
   `python3 -m pytest tests/` and `python3 build.py`. If anything fails, fix it or revert.
4. **Publish.** Copy `dist/` to the host the owner chose. Check that a removed business's page is gone.
5. **Make the queue.** Run `factory/outreach.py` for today and give the owner the HTML files directly.
   They contain real businesses, so they are never committed.
6. **Record.** Commit code and `factory/state/` changes with a message saying what changed and why, and push.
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
3. **Never commit real business rows.** Names and phones live only in `factory/data/`, `factory/out/` and
   `dist/`, all gitignored. Tests, fixtures and docs use invented businesses with 555-01xx numbers.
4. **Removal wins.** A remove request or a refusal takes the page down at the next build and puts the
   business in `suppress.txt` for good. Nothing re-adds it.
5. **Never present example prices as the business's own.** Unclaimed sites keep the preview strip,
   `noindex`, the claim link and the remove link. Never show a street address.

## Honest limits

- Nobody knows yet how many owners reply or pay. The first queue is the measurement.
- Post rows carry no delivery address: the lead record has none (a sole trader's address is a home). The
  owner takes it from the public listing if they choose to post.
- The US phone-only call list assumes the listed number is a business line. Hang up politely if it is not.
- _Measured numbers: to be added by the coordinator._
