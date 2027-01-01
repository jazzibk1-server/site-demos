#!/usr/bin/env python3
"""Turn the email rows of an outreach queue into emails with a picture.

    python3 factory/email_html.py QUEUE.csv --out emails.json [--posters posters] [--hold FILE]

Reads the CSV that outreach.py wrote, keeps the email rows that are ready to send, and writes a JSON list of
{id, to, subject, body, html, poster_url}. `body` is the plain text from the queue, unchanged. `html` says the
same thing, word for word, with the business's poster (posters/<id>.jpg, drawn by make_posters.js) placed
under the preview link and linked to the preview. A row with no poster file gets html "" and is sent as
plain text. Ids listed in the --hold file (one per line) are left out: use it for rows a person decided
not to email. This script sends nothing.
"""
import argparse
import csv
import html
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
URL_RE = re.compile(r"https://[^\s<>\"]+")
STYLE_P = "margin:0 0 16px;font:16px/1.5 Arial,Helvetica,sans-serif;color:#0e1a2b"


def linkify(text):
    out, last = [], 0
    for m in URL_RE.finditer(text):
        out.append(html.escape(text[last:m.start()]))
        u = html.escape(m.group(0), quote=True)
        out.append(f'<a href="{u}" style="color:#1546d8">{u}</a>')
        last = m.end()
    out.append(html.escape(text[last:]))
    return "".join(out)


def to_html(body, preview_url, poster_url, name):
    """The plain body as simple HTML, with the poster under the paragraph that carries the preview link."""
    parts, placed = [], False
    for para in re.split(r"\n\s*\n", body.strip()):
        lines = "<br>".join(linkify(ln) for ln in para.split("\n"))
        parts.append(f'<p style="{STYLE_P}">{lines}</p>')
        if not placed and preview_url in para:
            alt = html.escape(f"Preview website made for {name}", quote=True)
            parts.append(
                f'<p style="margin:0 0 16px"><a href="{html.escape(preview_url, quote=True)}">'
                f'<img src="{html.escape(poster_url, quote=True)}" width="300" alt="{alt}" '
                f'style="display:block;width:300px;max-width:100%;height:auto;border:0;border-radius:10px"></a></p>')
            placed = True
    if not placed:
        return ""
    return '<div style="max-width:600px">' + "".join(parts) + "</div>"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Add each business's poster to its outreach email.")
    ap.add_argument("queue")
    ap.add_argument("--out", required=True)
    ap.add_argument("--posters", default=os.path.join(ROOT, "posters"))
    ap.add_argument("--config", default=os.path.join(HERE, "config.json"))
    ap.add_argument("--hold", help="file of lead ids to leave out, one per line")
    a = ap.parse_args(argv)
    with open(a.config, encoding="utf-8") as f:
        base = (json.load(f).get("base_url") or "").rstrip("/")
    hold = set()
    if a.hold and os.path.exists(a.hold):
        with open(a.hold, encoding="utf-8") as f:
            hold = {ln.split("#")[0].strip().lower() for ln in f if ln.split("#")[0].strip()}
    out, plain, held = [], 0, 0
    with open(a.queue, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            if r.get("channel") != "email" or r.get("sendable") != "yes":
                continue
            if r["id"].lower() in hold:
                held += 1
                continue
            poster_url, page = "", ""
            if base and os.path.exists(os.path.join(a.posters, r["id"] + ".jpg")):
                poster_url = f"{base}/posters/{r['id']}.jpg"
                page = to_html(r["body"], r["preview_url"], poster_url, r["name"])
            if not page:
                plain += 1
            out.append({"id": r["id"], "to": r["to"], "subject": r["subject"], "body": r["body"],
                        "html": page, "poster_url": poster_url if page else ""})
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"emails: {len(out)} written to {a.out} ({len(out) - plain} with a poster, {plain} plain text, {held} held back)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
