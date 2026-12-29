"""The email: what is new since the last one, ready to send.

Reads the rank stages and data/tracker.json (run `uv run report` first). A listing is news if it has never been
emailed, or its price dropped since the last email. Writes data/digest.html (the email body) and data/digest.txt
(the subject line), and prints "SEND" or "SKIP" (nothing new: no email). `--mark-sent` records that the email went
out, so the same listings are not announced twice. `--force` writes the email even when nothing is new.
Sorted best IRR first; every new listing is included, no top-N.
"""
from __future__ import annotations

import argparse
import json
from html import escape

from agent.analysis import analyze, rank_report
from agent.analysis.livein import load_profile
from agent.pipeline import DATA_DIR
from agent.stages.rank_stage import sort_key
from agent.stages.report_stage import LEDGER, in_zone, load_all

PAGE = "https://claude.ai/artifact/EMs5Rknd9sSnR6RtLEeTGs"   # the private page with the table and the map. Headless runs have no Artifact tool, so it is refreshed by hand
FONT = "font-family:-apple-system,'Segoe UI',Roboto,Arial,sans-serif"


def _card(n: int, label: str, l, why: str) -> str:
    """One listing: an address line, then the numbers that decide whether to look. A single full-width cell per listing,
    so the rules between listings always run the whole width (email clients mangle wide multi-column tables)."""
    c = rank_report._cells(l)
    r = l.extra["rank"]
    url = rank_report.link(l)
    addr = f'<a href="{escape(url)}" style="color:#1f5e8c;text-decoration:none">{escape(c["addr"])}</a>' if url else escape(c["addr"])
    new = ' <span style="color:#1d7a46;font-weight:700">NEW</span>' if rank_report._new(l) else ""
    top = (f'<div style="font-size:16px;font-weight:700">{addr} &nbsp;<span style="font-weight:600">{c["price"]}</span></div>'
           f'<div style="font-size:12px;color:#6a7283;margin:2px 0 6px">{escape(c["hood"])} &middot; {escape(label)} &middot; '
           f'{escape(c["bbs"])} &middot; listed {c["dom"]} day{"" if c["dom"] == "1" else "s"}{new}'
           + (f' &middot; <b>{escape(why)}</b>' if why else "") + "</div>")
    if "note" in c:
        stats = f'<div style="font-size:13px;color:#6a7283">{escape(c["note"])}</div>'
    else:
        good = "#1d7a46" if r["irr"] is not None and r["irr"] > analyze.TARGET_IRR else "#1d2330"
        cheaper = c["vsnow"].startswith("+")
        stats = (f'<div style="font-size:14px;line-height:1.6">IRR <b style="color:{good}">{c["irr"]}</b>'
                 f' &nbsp;|&nbsp; You pay <b>{c["mine"]}</b>/mo (<span style="color:{"#1d7a46" if cheaper else "#b3362d"}">{escape(c["vsnow"])} vs now</span>)'
                 f' &nbsp;|&nbsp; Break-even year <b>{c["be"]}</b>'
                 f' &nbsp;|&nbsp; {escape(c["pcm"])} to Ponce City Market</div>')
    flags = "".join(f'<div style="font-size:12px;color:#b3362d">! {escape(x)}</div>' for x in l.extra["filter"]["flags"])
    sigs = "".join(f'<div style="font-size:12px;color:#1d7a46">+ {escape(x)}</div>' for x in l.extra["filter"].get("signals", []))
    return (f'<tr><td style="padding:12px 0;border-bottom:1px solid #e1ddd2;{FONT};color:#1d2330">{top}{stats}{flags}{sigs}</td></tr>')


def _section(title: str, cards: list[str]) -> str:
    return (f'<tr><td style="padding:18px 0 2px;{FONT};font-size:15px;font-weight:700;color:#1d2330;border-bottom:2px solid #1d2330">{escape(title)}</td></tr>'
            + "".join(cards))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--mark-sent", action="store_true", help="record that the email went out")
    ap.add_argument("--force", action="store_true", help="write the email even if nothing is new")
    args = ap.parse_args()
    ledger = json.loads(LEDGER.read_text())

    if args.mark_sent:
        for e in ledger.values():
            e["notified"], e["notified_price"] = True, e.get("price")
        LEDGER.write_text(json.dumps(ledger, indent=1))
        print("marked sent")
        return

    from agent.areas import load_area
    area = load_area()
    # only the real pipelines, and only inside your zone: single-family (east of I-85) and 2-4 unit buildings inside the outline
    pairs = [p for p in sorted(load_all(), key=lambda p: sort_key(p[1])) if in_zone(p[0], p[1], area)]
    new, drops = [], []
    for n, (label, l) in enumerate(pairs, 1):
        e = ledger.get(l.id, {})
        if not e.get("notified"):
            new.append((n, label, l, ""))
        elif e.get("notified_price") and l.price < e["notified_price"]:
            drops.append((n, label, l, f"price cut ${e['notified_price']:,.0f} to ${l.price:,.0f}"))
    # an email goes out every day, even with nothing new: it doubles as proof the automation ran

    pr = load_profile()
    head = (f'<tr><td style="{FONT};font-size:14px;color:#1d2330;padding-bottom:4px">{len(pairs)} listings tracked in your zone. '
            f'<a href="{PAGE}" style="color:#1f5e8c">Open the full ranking and map</a> (refreshed by hand, so it can lag). '
            f'Target: IRR above {analyze.TARGET_IRR:.1%}, break-even by year {analyze.TARGET_BREAKEVEN_YEAR}.</td></tr>')
    body = [head]
    if drops:
        body.append(_section("Price cuts", [_card(*d) for d in drops]))
    if new:
        body.append(_section(f"New since the last email ({len(new)})", [_card(*d) for d in new]))
    if not (new or drops):
        body.append(f'<tr><td style="padding:14px 0;{FONT};font-size:14px;color:#1d2330">Nothing new since yesterday.</td></tr>')
    shown = {d[2].id for d in new + drops}
    top = [(n, label, l, "") for n, (label, l) in enumerate(pairs, 1)
           if l.id not in shown and l.extra["rank"]["status"] == "analyzed"][:5]
    if top:
        body.append(_section("Best five still on the market", [_card(*d) for d in top]))
    foot = (f'<tr><td style="padding-top:16px;{FONT};font-size:12px;color:#6a7283;line-height:1.5">'
            f'You pay = your share of the monthly cost after your roommate and any other units pay theirs. '
            f'vs now compares it with your ${pr.current_housing or 0:,.0f} share of the rent today (+ = cheaper). '
            f'Rents are RentCast estimates; verify before offering. Listing links need your OneHome login.</td></tr>')
    html = (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:680px;margin:0 auto;border-collapse:collapse">'
            f'{"".join(body)}{foot}</table>')
    best = max((l.extra["rank"]["irr"] or 0 for _, _, l, _ in new + drops), default=0)
    subject = f"Houses: {len(new)} new" + (f", {len(drops)} price cut" if drops else "") + (f" (best IRR {best:.1%})" if best else f", {len(pairs)} tracked")
    (DATA_DIR / "digest.html").write_text(html, encoding="utf-8")
    (DATA_DIR / "digest.txt").write_text(subject, encoding="utf-8")
    print(f"SEND: {subject}")
