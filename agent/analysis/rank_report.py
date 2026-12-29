"""Quick-glance versions of the ranked table, with a link to each listing.

`markdown(rows, notes)` -> text for data/rank.md; `html(rows, notes)` -> a self-contained page for data/rank.html.
`rows` are rank-stage Listings (extra["rank"], extra["filter"], extra["price_vs_area"], extra["area"]).
"""
from __future__ import annotations

from datetime import date
from html import escape

from agent.analysis import analyze

LISTING_PAGE = "https://portal.onehome.com/en-US/property/{id}"   # needs your OneHome login


def link(l) -> str:
    return l.url or (LISTING_PAGE.format(id=l.raw["id"]) if l.raw.get("id") else "")


def _hood(l) -> str:
    a = l.extra.get("area") or {}
    return (a.get("neighborhood") or "-") + ("" if a.get("selected", True) else " *")


def _cells(l) -> dict:
    """Every number shown, already formatted. Missing numbers show as '-'."""
    r, pva = l.extra["rank"], l.extra.get("price_vs_area")
    pr = l.extra.get("public_record") or {}
    sqft = l.sqft or pr.get("building_sq_ft")
    try:
        sqft = float(str(sqft).replace(",", "")) if sqft else None
    except ValueError:
        sqft = None
    ok = r["status"] == "analyzed"
    money = lambda v: ("-" if v is None else f"-${-v:,.0f}" if v < 0 else f"${v:,.0f}")
    out = {
        "addr": l.street.title() if l.street.islower() else l.street,
        "hood": _hood(l),
        "price": money(l.price),
        "bbs": f"{l.beds:g} bd / {l.baths:g} ba / {sqft:,.0f} sf" if l.beds and l.baths and sqft else "-",
        "units": _units(l),
        "yb": _year(pr.get("year_built") or l.extra.get("detail", {}).get("year_built")),
        "dom": str(l.days_on_market) if l.days_on_market is not None else "-",
        "cut": _cut(l),
        "sold": _sold(pr),
        "soldtip": _soldtip(pr),
        "vs": f"{pva['verdict']} {pva['diff']:+.0%} (${pva['ppsf']:,.0f}/{pva.get('unit', 'sf')} vs ${pva['area_ppsf']:,.0f}, {pva['basis']}, {pva['n']} sales)" if pva else "-",
    }
    if not ok:
        out["note"] = f"{r['status']}: {r['why']}"
        return out
    out.update({
        "rent": f"${r['rent']:,.0f}",
        "range": ((f"${r['rent_low']:,.0f}-${r['rent_high']:,.0f} ({r['rent_comps']} comps)" if r.get("rent_low") else "-")
                  + _listed(r)),
        "irr": f"{r['irr']:.1%}" if r["irr"] is not None else "n/a",
        "cf1": money(r["year1_cash_flow"]),
        "full": money(r["live_in"]["house_cost"]) if r.get("live_in") else "-",
        "vsapt": (f"{r['live_in']['vs_apartment']:+,}" if r.get("live_in", {}).get("vs_apartment") is not None else "-"),
        "crime": _crime(r.get("crime")),
        "pcm": _pcm(r.get("access")),
        "marta": (f"{r['access']['marta']} {r['access']['marta_mi']:g} mi / {r['access']['marta_min']} min" if r.get("access") else "-"),
        "mine": money(r["live_in"]["your_cost"]) if r.get("live_in") else "-",
        "tip": (f"house ${r['live_in']['house_cost']:,} - other units ${r['live_in']['from_other_units']:,}"
                f" = ${r['live_in']['house_cost'] - r['live_in']['from_other_units']:,}; roommate pays ${r['live_in']['from_roommate']:,};"
                f" you pay ${r['live_in']['your_cost']:,} a month") if r.get("live_in") else "",
        "vsnow": (f"{r['live_in']['vs_now']:+,}" if r.get("live_in", {}).get("vs_now") is not None else "-"),
        "be": str(r["breakeven_year"]) if r["breakeven_year"] else "never",
        "becf": money(r["breakeven_cash_flow"]) if r.get("breakeven_cash_flow") is not None else "-",
        "cash": money(r["cash_invested"]),
        "tax": money(r["tax"]),
        "ins": money(r["insurance"]),
        "cap": f"{r['cap_rate']:.1%}" if r.get("cap_rate") is not None else "-",
        "works": ("meets target now" if r["meets_target"] else
                  " or ".join(x for x in (f"price <= ${r['max_price']/1000:,.0f}k" if r["max_price"] else "",
                                          f"rent >= ${r['min_rent']:,.0f}" if r["min_rent"] else "") if x) or "-"),
    })
    return out


def _pcm(a) -> str:
    """Home from Ponce City Market. With a traffic key: the 5 PM weekday drive; without: free-flow, and it says so."""
    if not a:
        return "-"
    if a.get("rush"):
        z = a["rush"]
        return f"{z['mi']:g} mi / {z['min']} min at 5 PM" + (f" ({z['free_min']} without traffic)" if z.get("free_min") else "")
    return f"{a['pcm_mi']:g} mi / {a['pcm_min']} min (no traffic)"


def _crime(c) -> str:
    """Police reports within half a mile in the last 12 months, with the multiple of a typical half-mile circle in the city."""
    if not c:
        return "-"
    x = lambda v: f" ({v:.1f}x)" if v is not None else ""
    return f"person {c['person']}{x(c.get('person_x'))}, property {c['property']}{x(c.get('property_x'))}"


def _sold(pr) -> str:
    """The county's last recorded sale that had a price: '$135,000 (2009)'. Deeds without a price (family transfers, affidavits) are skipped."""
    for h in pr.get("sale_history") or []:
        if h.get("price"):
            return f"${h['price']:,.0f} ({h['date'][:4]})"
    return "-"


def _soldtip(pr) -> str:
    hist = pr.get("sale_history") or []
    return "; ".join(f"{h['date']} {h['deed'].title()}" + (f" ${h['price']:,.0f}" if h.get("price") else "") for h in hist[:8]) or "no county sale history"


def _cut(l) -> str:
    """A price cut the listing shows: how much, and how long ago."""
    if not (l.previous_price and l.price and l.price < l.previous_price):
        return "-"
    d = l.previous_price - l.price
    when = ""
    if l.last_change == "PriceChange" and l.last_change_at:
        when = f", {(date.today() - date.fromisoformat(l.last_change_at[:10])).days}d ago"
    return f"-${d:,.0f} ({d / l.previous_price:.1%}){when}"


def _year(v) -> str:
    try:
        return str(int(float(v))) if v else "-"
    except (TypeError, ValueError):
        return "-"


def _listed(r) -> str:
    """The listing agent's own stated rents (multi-unit listings often have them). Unverified: a cross-check only."""
    got = [u["listed_rent"] for u in r.get("unit_rents") or [] if u.get("listed_rent")]
    return f"; listing says ${sum(got):,.0f}" if got else ""


NEW_DAYS = 7   # a listing this young gets a NEW tag: the good ones go fast


def _new(l) -> bool:
    return l.days_on_market is not None and l.days_on_market <= NEW_DAYS


def _dom_cell(l, c) -> str:
    return f'<b class="good">{c["dom"]} NEW</b>' if _new(l) else c["dom"]


def _units(l) -> str:
    """'1' for a house; '2: 3bd/2ba + 3bd/2ba' for a duplex."""
    mix = (l.extra.get("detail") or {}).get("unit_mix") or []
    if len(mix) < 2:
        return "1"
    return f"{len(mix)}: " + " + ".join(f"{m['beds']:g}bd/{m['baths']:g}ba" for m in mix if m["beds"] is not None)


def _flags(l) -> tuple[list[str], list[str]]:
    f = l.extra["filter"]
    return f["flags"], f.get("signals", [])


def explain(rows=None) -> list[str]:
    """What the money columns mean, in two lines, with your own numbers in them."""
    from agent.analysis.livein import load_profile
    from agent.analysis.underwrite import Assumptions
    pr = load_profile()
    vac = Assumptions().vacancy_pct
    return [
        f"House cost/mo = mortgage + mortgage insurance + property tax + home insurance + upkeep, if you paid all of it. "
        f"vs whole apartment = the apartment's base rent (${pr.apartment_total or 0:,.0f}) minus that; positive = the house is cheaper.",
        f"You pay/mo = (house cost minus rent from any other units) x your {1 - pr.roommate_share:.0%} share, because your roommate pays the rest. "
        f"Only strangers' rent has vacancy taken off ({vac}% = the share of the year a rented unit sits empty); your roommate does not. "
        f"vs your rent now = your ${pr.current_housing or 0:,.0f} share of today's rent minus You pay/mo; positive = cheaper than today. "
        f"Utilities, internet and pet fees are left out on both sides.",
        "Property tax is charged in full: no homestead exemption is modeled. You get none in the first tax year (you must own and live in the house on "
        "January 1 and apply by April 1). From year 2 a Fulton County Atlanta house would pay about $1,175 a year (about $98/mo) less "
        "(Fulton County Board of Assessors 2026 guide: $30,000 off assessed value for county, city and city-school tax, at about 39.4 mills). DeKalb's amount is not looked up.",
        "Crime = police reports within half a mile of the house in the last 12 months (Atlanta Police open data, City of Atlanta only), "
        "with the multiple of a typical half-mile circle anywhere in the city in brackets. Reports, not convictions: a rough comparison.",
    ]


def markdown(rows, notes: list[str]) -> str:
    notes = notes + explain(rows)
    head = ("| # | Address | Neighborhood | Price | Units | Bd/Ba/Sqft | Built | Days listed | Price cut | Last sale (county) | vs area | Rent (range) | IRR | Yr1 CF | House cost/mo (alone) | vs whole apartment | You pay/mo (with roommate) | vs your rent now | B/E yr | B/E CF "
            "| Home from Ponce City Market (5 PM drive) | MARTA (drive) | Crime (0.5 mi, 12 mo) | Cash in | Tax | Ins | Works at | Flags |")
    lines = [head, "|" + "---|" * (head.count("|") - 1)]
    for i, l in enumerate(rows, 1):
        c = _cells(l)
        flags, sigs = _flags(l)
        fl = "<br>".join([f"! {x}" for x in flags] + [f"+ {x}" for x in sigs])
        a = f"[{c['addr']}]({link(l)})" if link(l) else c["addr"]
        if "note" in c:
            lines.append(f"| - | {a} | {c['hood']} | {c['price']} | {c['units']} | {c['bbs']} | {c['yb']} | {c['dom']} | {c['cut']} | {c['sold']} | {c['vs']} | {c['note']} ||||||||||||||{fl} |")
            continue
        lines.append(f"| {i} | {a} | {c['hood']} | {c['price']} | {c['units']} | {c['bbs']} | {c['yb']} | {c['dom']}{' NEW' if _new(l) else ''} | {c['cut']} | {c['sold']} | {c['vs']} | "
                     f"{c['rent']} {c['range']} | {c['irr']} | {c['cf1']} | {c['full']} | {c['vsapt']} | {c['mine']} | {c['vsnow']} | {c['be']} | {c['becf']} | {c['pcm']} | {c['marta']} | {c['crime']} | {c['cash']} | "
                     f"{c['tax']} | {c['ins']} | {c['works']} | {fl} |")
    return "\n".join(lines) + "\n\n" + "\n".join(n.strip("\n") + "  " for n in notes) + "\n"


CSS = """
:root{--bg:#f6f4ef;--card:#fffdf8;--fg:#1d2330;--mute:#6a7283;--line:#e1ddd2;--accent:#1f5e8c;--good:#1d7a46;--bad:#b3362d;--warn:#8a6a14;--hl:#e8f3ea}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#14181f;--card:#1b212b;--fg:#e6e9ef;--mute:#98a1b2;--line:#2c3441;--accent:#7fb6e3;--good:#5cc489;--bad:#f07f76;--warn:#e2b84f;--hl:#1c2e25;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#14181f;--card:#1b212b;--fg:#e6e9ef;--mute:#98a1b2;--line:#2c3441;--accent:#7fb6e3;--good:#5cc489;--bad:#f07f76;--warn:#e2b84f;--hl:#1c2e25;color-scheme:dark}
body{background:var(--bg);color:var(--fg);font:14px/1.4 system-ui,-apple-system,"Segoe UI",sans-serif;padding-block:20px;padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px))}
h1{font-size:20px;margin:0 0 4px}.sub{color:var(--mute);margin:0 0 14px}
.wrap{overflow:auto;max-height:calc(100vh - 210px);min-height:320px;border:1px solid var(--line);border-radius:8px;background:var(--card)}
table{border-collapse:collapse;width:100%;min-width:1500px}
th,td{padding:7px 9px;text-align:right;border-bottom:1px solid var(--line);vertical-align:top;white-space:nowrap}
th{position:sticky;top:0;z-index:2;background:var(--card);font-size:12px;color:var(--mute);font-weight:600;border-bottom:2px solid var(--line)}
th.sk,td.sk{position:sticky;box-shadow:1px 0 0 var(--line)}th.sk{z-index:4}td.sk{z-index:1;background:var(--card)}tr.hit td.sk{background:var(--hl)}
td.l,th.l{text-align:left}td.wrapc{white-space:normal;min-width:220px}
tr.hit td{background:var(--hl)}a{color:var(--accent);font-weight:600;text-decoration:none}a:hover{text-decoration:underline}
.mute{color:var(--mute);font-size:12px}.good{color:var(--good)}.bad{color:var(--bad)}.warn{color:var(--warn)}
.tabs{display:flex;gap:6px;margin:0 0 10px}.tabs button{border:1px solid var(--line);background:var(--card);color:var(--fg);border-radius:6px;padding:5px 14px;font:inherit;font-weight:600;cursor:pointer}.tabs button.on{background:var(--accent);color:var(--card);border-color:var(--accent)}
.tools{margin:0 0 10px;display:flex;gap:6px;align-items:center;flex-wrap:wrap}.tools button{border:1px solid var(--line);background:var(--card);color:var(--fg);border-radius:6px;padding:4px 10px;font:inherit;cursor:pointer}[hidden]{display:none!important}
.irr{font-weight:700}.flag{display:block;font-size:12px;color:var(--bad)}.sig{display:block;font-size:12px;color:var(--good)}
.notes{margin-top:14px;color:var(--mute);font-size:12.5px}.notes p{margin:3px 0}
"""


FONT = '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600&family=Space+Grotesk:wght@600&display=swap">'
SCRIPT = r"""<script>
(function(){
var views=[].slice.call(document.querySelectorAll('.view')),btns=[].slice.call(document.querySelectorAll('.tabs button'));
function show(id){views.forEach(function(v){v.hidden=v.id!==id});btns.forEach(function(b){b.className=b.dataset.v===id?'on':''});
try{history.replaceState(null,'','#'+id)}catch(e){}}
btns.forEach(function(b){b.onclick=function(){show(b.dataset.v)}});
var h=location.hash.slice(1);show(views.some(function(v){return v.id===h})?h:views[0].id);
[].forEach.call(document.querySelectorAll('.view'),function(v){
var t=v.querySelector('table.tbl');if(!t)return;var tb=t.tBodies[0],cnt=v.querySelector('.count'),cur='';
function count(){var n=0;[].forEach.call(tb.rows,function(r){var ok=!cur||r.dataset.track===cur;r.hidden=!ok;if(ok)n++});if(cnt)cnt.textContent=n+' listings'}
[].forEach.call(v.querySelectorAll('.tools button'),function(b){b.onclick=function(){cur=b.dataset.t;count()}});
var left=0;[].forEach.call(t.tHead.rows[0].cells,function(hd,i){if(hd.classList.contains('sk')){[].forEach.call(t.rows,function(r){if(r.cells[i]&&r.cells[i].classList.contains('sk'))r.cells[i].style.left=left+'px'});left+=hd.offsetWidth}});
var dir={};[].forEach.call(t.tHead.rows[0].cells,function(hd,i){hd.style.cursor='pointer';hd.title='Click to sort';hd.onclick=function(){
dir[i]=!dir[i];var rows=[].slice.call(tb.rows);var num=function(x){var m=x.replace(/[$,+]/g,'').match(/-?[0-9]+([.][0-9]+)?/);return m?parseFloat(m[0]):(/never/.test(x)?1e9:null)};
rows.sort(function(a,b){var x=a.cells[i].textContent.trim(),y=b.cells[i].textContent.trim(),nx=num(x),ny=num(y),c;
if(nx!==null&&ny!==null)c=nx-ny;else c=x.localeCompare(y);return dir[i]?c:-c});rows.forEach(function(r){tb.appendChild(r)})}});count()})})();
</script>"""


# Column order: the decision columns first (what it costs you, what it earns), then the property facts, then the detail.
ORDER = ["Track", "First tracked", "#", "Address", "Price", "IRR", "You pay/mo (with roommate)", "vs your rent now", "House cost/mo (alone)", "OneHome estimate/mo", "Rent", "B/E yr",
         "Bd / Ba / Sqft", "Units", "Built", "Days listed", "Price cut", "Last sale (county)", "vs area",
         "Rent range", "Yr1 CF", "vs whole apartment", "B/E CF", "Home from Ponce City Market (5 PM drive)", "MARTA (drive)", "Crime (0.5 mi, 12 mo)", "Cash in", "Tax", "Ins", "Works at", "Flags"]
LEFT = {"Address", "vs area", "Works at", "Flags", "Bd / Ba / Sqft", "Rent range", "Units", "Track", "First tracked", "Price cut", "Last sale (county)", "Crime (0.5 mi, 12 mo)",
        "Home from Ponce City Market (5 PM drive)", "MARTA (drive)"}
STICKY = {"#", "Address"}   # stay put while you scroll sideways, like frozen panes in Excel


def _table(rows, meta: list[dict] | None, prefix: str = "") -> str:
    """One ranking as a table. `meta` (a dict per row: track, first) adds the Track and First tracked columns.
    The header row and the # / Address columns are frozen while you scroll (the .wrap box scrolls both ways)."""
    th = [h for h in ORDER if meta or h not in ("Track", "First tracked")]
    from agent.sources import onehome_estimate
    oh = onehome_estimate.load()
    oh_tip = "OneHome's own estimate: " + ", ".join(f"{k} {v}" for k, v in (oh.get("_assumptions") or {}).items() if k) + " (down payment, rate); the seller's tax bill; no PMI, no upkeep. Ours uses your terms, so it runs higher."
    cls = lambda h, extra="": " ".join(x for x in (("l" if h in LEFT else ""), ("sk" if h in STICKY else ""), extra) if x)
    head = "".join(f'<th class="{cls(h)}">{escape(h)}</th>' for h in th)
    body = []
    for i, l in enumerate(rows, 1):
        m = meta[i - 1] if meta else None
        tr = f' data-track="{escape(m["track"])}"' if m else ""
        c = _cells(l)
        flags, sigs = _flags(l)
        fl = "".join(f'<span class="flag">! {escape(x)}</span>' for x in flags) + "".join(f'<span class="sig">+ {escape(x)}</span>' for x in sigs)
        url = link(l)
        addr = (f'<a href="{escape(url)}" target="_blank" rel="noopener">{escape(c["addr"])}</a>' if url else escape(c["addr"])) \
            + f'<br><span class="mute">{escape(c["hood"])}</span>'
        x = {"Track": escape(m["track"]) if m else "", "First tracked": escape(m["first"]) if m else "", "#": f"{prefix}{i}", "Address": addr, "Price": c["price"],
             "Units": escape(c["units"]), "Bd / Ba / Sqft": escape(c["bbs"]), "Built": c["yb"], "Days listed": _dom_cell(l, c), "Price cut": escape(c["cut"]),
             "Last sale (county)": escape(c["sold"]), "vs area": escape(c["vs"]), "Works at": escape(c.get("works", "")), "Flags": fl}
        extra = {"Address": "wrapc", "vs area": "wrapc", "Works at": "wrapc", "Flags": "wrapc"}
        attrs = {"Last sale (county)": f' title="{escape(c["soldtip"])}"' if "soldtip" in c else ""}
        if "note" in c:   # not analyzed: the facts, then one note across the money columns
            money = [h for h in th if h in ORDER[5:12]]
            rest = [h for h in th if h in ORDER[19:29]]
            cells = []
            for h in th:
                if h in money:
                    if h == money[0]:
                        cells.append(f'<td colspan="{len(money)}" class="l mute wrapc">{escape(c["note"])}</td>')
                elif h in rest:
                    if h == rest[0]:
                        cells.append(f'<td colspan="{len(rest)}"></td>')
                else:
                    cells.append(f'<td class="{cls(h, extra.get(h, ""))}"{attrs.get(h, "")}>{x[h] if h != "#" else "-"}</td>')
            body.append(f'<tr{tr}>{"".join(cells)}</tr>')
            continue
        r = l.extra["rank"]
        irr_cls = "good" if r["irr"] is not None and r["irr"] > analyze.TARGET_IRR else ""
        cf_cls = lambda v: "good" if v is not None and v > 0 else "bad" if v is not None and v < 0 else ""
        sign = lambda v: "good" if v.startswith("+") else "bad" if v.startswith("-") else ""
        x.update({"Rent": c["rent"], "Rent range": escape(c["range"]), "IRR": c["irr"], "Yr1 CF": c["cf1"], "House cost/mo (alone)": c["full"], "vs whole apartment": c["vsapt"], "OneHome estimate/mo": (f"${oh[l.id]['est']:,}" if l.id in oh and oh[l.id].get("price") == l.price else "-"),
                  "You pay/mo (with roommate)": c["mine"], "vs your rent now": c["vsnow"], "B/E yr": c["be"], "B/E CF": c["becf"],
                  "Home from Ponce City Market (5 PM drive)": escape(c["pcm"]), "MARTA (drive)": escape(c["marta"]), "Crime (0.5 mi, 12 mo)": escape(c["crime"]),
                  "Cash in": c["cash"], "Tax": c["tax"], "Ins": c["ins"]})
        extra.update({"Price cut": "good" if c["cut"] != "-" else "", "IRR": f"irr {irr_cls}".strip(), "Yr1 CF": cf_cls(r["year1_cash_flow"]), "vs whole apartment": sign(c["vsapt"]),
                      "vs your rent now": sign(c["vsnow"]), "B/E CF": cf_cls(r.get("breakeven_cash_flow"))})
        attrs["You pay/mo (with roommate)"] = f' title="{escape(c["tip"])}"'
        attrs["OneHome estimate/mo"] = f' title="{escape(oh_tip)}"'
        cells = "".join(f'<td class="{cls(h, extra.get(h, ""))}"{attrs.get(h, "")}>{x[h]}</td>' for h in th)
        body.append(f'<tr{tr} class="{"hit" if r["meets_target"] else ""}">{cells}</tr>')
    return f'<div class="wrap"><table class="tbl"><thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table></div>'


def html(rows, notes: list[str], meta: list[dict] | None = None, gone: list[dict] | None = None,
         map_block: tuple[str, str] | None = None, groups: list[dict] | None = None,
         title: str = "Ranked Listings", heading: str = "Ranked listings", built: str | None = None) -> str:
    """The page. `groups` = separate rankings, each {id, title, rows, meta, prefix, blurb}, shown as tabs (plus a Map tab when
    `map_block` is given); without it, one table of `rows`. `gone` = tracked listings no longer on the market."""
    groups = groups or [{"id": "all", "title": "Listings", "rows": rows, "meta": meta, "prefix": "", "blurb": ""}]
    views, tabs = [], []
    for g in groups:
        tools = ""
        if g["meta"]:
            names = sorted({m["track"] for m in g["meta"]})
            tools = ('<div class="tools"><button data-t="">All</button>' + "".join(f'<button data-t="{escape(n)}">{escape(n)}</button>' for n in names)
                     + '<span class="mute count"></span></div>')
        blurb = f'<p class="sub">{escape(g["blurb"])}</p>' if g.get("blurb") else ""
        views.append(f'<div class="view" id="{g["id"]}">{blurb}{tools}{_table(g["rows"], g["meta"], g.get("prefix", ""))}</div>')
        tabs.append(f'<button data-v="{g["id"]}">{escape(g["title"])} ({len(g["rows"])})</button>')
    mcss, mbody = map_block or ("", "")
    if map_block:
        views.append(f'<div class="view" id="map">{mbody}</div>')
        tabs.append('<button data-v="map">Map</button>')
    tab_html = f'<div class="tabs">{"".join(tabs)}</div>' if len(tabs) > 1 else ""
    note_html = "".join(f"<p>{escape(n.strip())}</p>" for n in notes + explain() if n.strip())
    if gone:
        note_html += ("<p><b>No longer listed</b> (sold, pulled, or dropped out of the search): "
                      + escape("; ".join(f"{g['street']} (${g['price']:,.0f}, last seen {g['last_seen']})" for g in gone)) + "</p>")
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{escape(title)}</title><style>{CSS}{mcss}</style>{FONT}</head><body>'
            f'<h1>{escape(heading)}</h1><p class="sub">Ranked by IRR; earlier break-even breaks ties. Green rows meet your target. Listing links need your OneHome login.'
            + (f' Built {escape(built)}.' if built else "") + '</p>'
            f'{tab_html}{"".join(views)}'
            f'<div class="notes">{note_html}<p>! = red flag to check &nbsp; + = possible upside</p></div>{SCRIPT}</body></html>')
