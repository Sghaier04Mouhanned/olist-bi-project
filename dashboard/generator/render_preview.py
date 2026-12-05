"""
render_preview.py - draws a preview of every report page (dashboard/preview/*.png) from the generated PBIR
files (positions, titles, visual types, colours of the theme) and the real figures of preview_data.py.

It is a design preview, not Power BI: the real report is the one opened in Power BI Desktop. It lets the team
see the layout and the expected numbers without SQL Server, and it checks that nothing overlaps or is cut.

  python render_preview.py <folder of the raw CSV files>
"""
import html
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build_report as br  # noqa: E402
from measures import TARGETS  # noqa: E402
from preview_data import compute  # noqa: E402

DASH = HERE.parent
OUT = DASH / "preview"
FONT = "'Segoe UI', 'Noto Sans', 'DejaVu Sans', Arial, sans-serif"
E = html.escape


def money(v, dec=1):
    if v is None:
        return ""
    a = abs(v)
    if a >= 1e6:
        return f"R$ {v / 1e6:.{dec}f}M"
    if a >= 1e3:
        return f"R$ {v / 1e3:.{dec}f}K"
    return f"R$ {v:.0f}"


def short(v):
    if v >= 1e6:
        return f"{v / 1e6:.1f}M"
    if v >= 1e3:
        return f"{v / 1e3:.1f}K"
    return f"{v:.0f}"


KPI_FMT = {
    "Total Revenue": lambda v: money(v, 2), "Number of Orders": lambda v: f"{v / 1000:.2f}K",
    "Average Order Value": lambda v: f"R$ {v:.2f}", "Revenue Achievement Rate": lambda v: f"{v:.1f}%",
    "On-Time Delivery Rate": lambda v: f"{v:.1f}%", "Average Delivery Time": lambda v: f"{v:.1f}",
    "Average Review Score": lambda v: f"{v:.2f}", "Freight Ratio": lambda v: f"{v:.1f}%",
    "Order Cancellation Rate": lambda v: f"{v:.2f}%", "Repeat Customer Rate": lambda v: f"{v:.1f}%",
    "Revenue Growth YoY": lambda v: f"{v:.1f}%", "Seller Concentration": lambda v: f"{v:.1f}%",
}


def status_color(measure, v):
    if measure not in TARGETS:
        return br.INK
    _t, target, _f, op, _txt = TARGETS[measure]
    if measure.endswith(("Rate", "Ratio", "YoY", "Concentration")):
        target = target * 100
    ok = {">": v > target, ">=": v >= target, "<": v < target}[op]
    return "#0B8457" if ok else "#D1495B"


# ------------------------------------------------------------------------------------------- svg charts
def axis_frame(w, h, top, vmax, fmt, left=58, bottom=22, ticks=4):
    g = []
    for k in range(ticks + 1):
        y = top + (h - top - bottom) * (1 - k / ticks)
        g.append(f'<line x1="{left}" x2="{w - 8}" y1="{y:.1f}" y2="{y:.1f}" stroke="{br.LINE}"/>'
                 f'<text x="{left - 5}" y="{y + 3:.1f}" font-size="9" fill="{br.MUTED}" text-anchor="end">'
                 f'{fmt(vmax * k / ticks)}</text>')
    return "".join(g)


def nice(v):
    if v <= 0:
        return 1
    e = 10 ** math.floor(math.log10(v))
    return next(m * e for m in (1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10) if m * e >= v)


def svg_line(w, h, labels, series, fmt, y2=None, fmt2=None, top=26, legend=True):
    left, bottom = 58, 22
    vmax = nice(max(v for _n, vals, _c, _d in series for v in vals if v is not None))
    pw, ph = w - left - (44 if y2 else 10), h - top - bottom
    n = len(labels)
    x = lambda i: left + pw * i / max(n - 1, 1)  # noqa: E731
    out = [axis_frame(w - (36 if y2 else 0), h, top, vmax, fmt, left)]
    for name, vals, c, dash in series:
        pts = [(x(i), top + ph * (1 - v / vmax)) for i, v in enumerate(vals) if v is not None]
        d = " ".join(f"{px:.1f},{py:.1f}" for px, py in pts)
        out.append(f'<polyline points="{d}" fill="none" stroke="{c}" stroke-width="{2.6 if not dash else 2}" '
                   f'stroke-dasharray="{dash or ""}" stroke-linejoin="round"/>')
    if y2:
        name, vals, c, lo, hi = y2
        for k in range(5):
            yy = top + ph * (1 - k / 4)
            out.append(f'<text x="{w - 6}" y="{yy + 3:.1f}" font-size="9" fill="{c}" text-anchor="end">'
                       f'{fmt2(lo + (hi - lo) * k / 4)}</text>')
        pts = [(x(i), top + ph * (1 - (v - lo) / (hi - lo))) for i, v in enumerate(vals) if v is not None]
        out.append('<polyline points="' + " ".join(f"{a:.1f},{b:.1f}" for a, b in pts) +
                   f'" fill="none" stroke="{c}" stroke-width="2.4"/>')
        series = series + [(name, None, c, None)]
    step = max(1, n // 8)
    for i in range(0, n - 1, step):
        out.append(f'<text x="{x(i):.1f}" y="{h - 6}" font-size="9" fill="{br.MUTED}" text-anchor="middle">{labels[i]}</text>')
    if legend:
        lx = left
        for name, _v, c, dash in series:
            out.append(f'<line x1="{lx}" x2="{lx + 16}" y1="10" y2="10" stroke="{c}" stroke-width="3" '
                       f'stroke-dasharray="{dash or ""}"/><text x="{lx + 20}" y="13" font-size="9.5" fill="{br.INK}">{E(name)}</text>')
            lx += 30 + 6.2 * len(name)
    return "".join(out)


def svg_columns(w, h, labels, values, c, fmt, top=12, line=None, label_values=False):
    left, bottom = 58, 22
    vmax = nice(max(values))
    pw, ph = w - left - (40 if line else 8), h - top - bottom
    n = len(values)
    bw = pw / n
    out = [axis_frame(w - (34 if line else 0), h, top, vmax, fmt, left)]
    for i, v in enumerate(values):
        bh = ph * v / vmax
        out.append(f'<rect x="{left + i * bw + bw * 0.15:.1f}" y="{top + ph - bh:.1f}" width="{bw * 0.7:.1f}" '
                   f'height="{bh:.1f}" rx="2" fill="{c}"/>')
        if label_values:
            out.append(f'<text x="{left + i * bw + bw / 2:.1f}" y="{top + ph - bh - 3:.1f}" font-size="8.5" '
                       f'fill="{br.INK}" text-anchor="middle">{fmt(v)}</text>')
    step = max(1, n // 9)
    for i in range(0, n, step):
        out.append(f'<text x="{left + i * bw + bw / 2:.1f}" y="{h - 6}" font-size="9" fill="{br.MUTED}" '
                   f'text-anchor="middle">{E(str(labels[i]))}</text>')
    if line:
        vals, lc, lo, hi, f2 = line
        pts = [(left + i * bw + bw / 2, top + ph * (1 - (min(max(v, lo), hi) - lo) / (hi - lo)))
               for i, v in enumerate(vals) if v is not None]
        out.append('<polyline points="' + " ".join(f"{a:.1f},{b:.1f}" for a, b in pts) +
                   f'" fill="none" stroke="{lc}" stroke-width="2.4"/>')
        for k in range(5):
            yy = top + ph * (1 - k / 4)
            out.append(f'<text x="{w - 4}" y="{yy + 3:.1f}" font-size="9" fill="{lc}" text-anchor="end">{f2(lo + (hi - lo) * k / 4)}</text>')
    return "".join(out)


def svg_hbars(w, h, items, c, fmt, top=6, label_w=118):
    n = max(1, int((h - top) // 19))
    items = items[:n]
    vmax = max(v for _k, v in items)
    out = []
    for i, (k, v) in enumerate(items):
        y = top + i * 19
        bw = (w - label_w - 60) * v / vmax
        out.append(f'<text x="{label_w - 6}" y="{y + 12}" font-size="9.5" fill="{br.INK}" text-anchor="end">'
                   f'{E(str(k)[:20])}</text><rect x="{label_w}" y="{y + 2}" width="{bw:.1f}" height="13" rx="2" '
                   f'fill="{c}"/><text x="{label_w + bw + 4:.1f}" y="{y + 12}" font-size="9" fill="{br.MUTED}">{fmt(v)}</text>')
    return "".join(out)


def svg_grouped_bars(w, h, cats, s1, s2, c1, c2, names, fmt, horizontal=False):
    out = [f'<rect x="10" y="4" width="10" height="10" fill="{c1}"/><text x="24" y="13" font-size="9.5" fill="{br.INK}">{names[0]}</text>'
           f'<rect x="{34 + 6 * len(names[0])}" y="4" width="10" height="10" fill="{c2}"/>'
           f'<text x="{48 + 6 * len(names[0])}" y="13" font-size="9.5" fill="{br.INK}">{names[1]}</text>']
    vmax = nice(max(s1 + s2))
    if horizontal:
        lw, top = 90, 26
        rowh = (h - top - 4) / len(cats)
        for i, cat in enumerate(cats):
            y = top + i * rowh
            out.append(f'<text x="{lw - 6}" y="{y + rowh / 2 + 3:.1f}" font-size="9.5" fill="{br.INK}" text-anchor="end">{cat}</text>')
            for j, (v, c) in enumerate(((s1[i], c1), (s2[i], c2))):
                bw = (w - lw - 60) * v / vmax
                yy = y + rowh * 0.12 + j * rowh * 0.38
                out.append(f'<rect x="{lw}" y="{yy:.1f}" width="{bw:.1f}" height="{rowh * 0.34:.1f}" rx="2" fill="{c}"/>'
                           f'<text x="{lw + bw + 4:.1f}" y="{yy + rowh * 0.27:.1f}" font-size="8.5" fill="{br.MUTED}">{fmt(v)}</text>')
        return "".join(out)
    left, top, bottom = 58, 24, 22
    ph = h - top - bottom
    out.append(axis_frame(w, h, top, vmax, fmt, left))
    gw = (w - left - 8) / len(cats)
    for i, cat in enumerate(cats):
        for j, (v, c) in enumerate(((s1[i], c1), (s2[i], c2))):
            bh = ph * v / vmax
            out.append(f'<rect x="{left + i * gw + gw * 0.14 + j * gw * 0.36:.1f}" y="{top + ph - bh:.1f}" '
                       f'width="{gw * 0.34:.1f}" height="{bh:.1f}" rx="2" fill="{c}"/>')
        out.append(f'<text x="{left + i * gw + gw / 2:.1f}" y="{h - 6}" font-size="8.5" fill="{br.MUTED}" '
                   f'text-anchor="middle">{cat[:12]}</text>')
    return "".join(out)


def svg_donut(w, h, items, colors, fmt=None):
    r = min(h * 0.36, w * 0.22)
    cx, cy = r + 14, h / 2
    tot = sum(v for _k, v in items)
    a, out = -math.pi / 2, []
    for (k, v), c in zip(items, colors):
        b = a + 2 * math.pi * v / tot
        large = 1 if b - a > math.pi else 0
        out.append(f'<path d="M{cx + r * math.cos(a):.1f},{cy + r * math.sin(a):.1f} A{r},{r} 0 {large} 1 '
                   f'{cx + r * math.cos(b):.1f},{cy + r * math.sin(b):.1f}" stroke="{c}" stroke-width="{r * 0.42:.1f}" fill="none"/>')
        a = b
    lx = cx + r + r * 0.4 + 6
    for i, ((k, v), c) in enumerate(zip(items, colors)):
        y = cy - len(items) * 9 + i * 18 + 6
        out.append(f'<rect x="{lx}" y="{y - 8}" width="9" height="9" rx="2" fill="{c}"/>'
                   f'<text x="{lx + 13}" y="{y}" font-size="9.5" fill="{br.INK}">{E(k)} '
                   f'<tspan fill="{br.MUTED}">{100 * v / tot:.1f}%</tspan></text>')
    return "".join(out)


def svg_gauge(w, h, v, lo, hi, target):
    cx, cy, r = w / 2, h * 0.78, min(w * 0.38, h * 0.62)

    def pt(f, rr):
        a = math.pi * (1 - f)
        return cx + rr * math.cos(a), cy - rr * math.sin(a)
    f = (v - lo) / (hi - lo)
    x0, y0 = pt(0, r)
    x1, y1 = pt(1, r)
    xv, yv = pt(f, r)
    t1, t2 = pt((target - lo) / (hi - lo), r * 0.72), pt((target - lo) / (hi - lo), r * 1.12)
    return (f'<path d="M{x0:.1f},{y0:.1f} A{r},{r} 0 0 1 {x1:.1f},{y1:.1f}" stroke="{br.LINE}" stroke-width="{r * 0.32:.1f}" fill="none"/>'
            f'<path d="M{x0:.1f},{y0:.1f} A{r},{r} 0 0 1 {xv:.1f},{yv:.1f}" stroke="{br.GREEN}" stroke-width="{r * 0.32:.1f}" fill="none"/>'
            f'<line x1="{t1[0]:.1f}" y1="{t1[1]:.1f}" x2="{t2[0]:.1f}" y2="{t2[1]:.1f}" stroke="{br.GOLD}" stroke-width="3.5"/>'
            f'<text x="{cx}" y="{cy - 4}" font-size="24" font-weight="600" fill="{br.INK}" text-anchor="middle">{v * 100:.1f}%</text>'
            f'<text x="{x0}" y="{cy + 16}" font-size="9" fill="{br.MUTED}" text-anchor="middle">{lo * 100:.0f}%</text>'
            f'<text x="{x1}" y="{cy + 16}" font-size="9" fill="{br.MUTED}" text-anchor="middle">{hi * 100:.0f}%</text>'
            f'<text x="{t2[0]:.1f}" y="{t2[1] - 4:.1f}" font-size="9" fill="{br.GOLD}" text-anchor="middle">target {target * 100:.0f}%</text>')


def html_table(headers, rows, w):
    th = "".join(f'<th>{E(x)}</th>' for x in headers)
    tr = "".join("<tr>" + "".join(f"<td>{E(str(c))}</td>" for c in r) + "</tr>" for r in rows)
    return f'<table class="tb"><tr>{th}</tr>{tr}</table>'


def svg_map(w, h, states):
    lat0, lat1, lng0, lng1 = -34.5, 6, -74.5, -33
    sx = lambda g: 10 + (w - 20) * (g - lng0) / (lng1 - lng0)  # noqa: E731
    sy = lambda a: 6 + (h - 12) * (lat1 - a) / (lat1 - lat0)  # noqa: E731
    vmax = max(s["revenue"] for s in states)
    out = [f'<rect x="0" y="0" width="{w}" height="{h}" rx="6" fill="#E6EEF4"/>']
    for g in range(-70, -30, 5):
        out.append(f'<line x1="{sx(g):.1f}" x2="{sx(g):.1f}" y1="0" y2="{h}" stroke="#D4DEE8"/>')
    for a in range(-30, 6, 5):
        out.append(f'<line y1="{sy(a):.1f}" y2="{sy(a):.1f}" x1="0" x2="{w}" stroke="#D4DEE8"/>')
    for s in sorted(states, key=lambda s: -s["revenue"]):
        r = 4 + 34 * math.sqrt(s["revenue"] / vmax)
        out.append(f'<circle cx="{sx(s["lng"]):.1f}" cy="{sy(s["lat"]):.1f}" r="{r:.1f}" fill="{br.GREEN}" '
                   f'fill-opacity="0.55" stroke="#FFFFFF" stroke-width="1.2"/>'
                   f'<text x="{sx(s["lng"]):.1f}" y="{sy(s["lat"]) + 3:.1f}" font-size="8.5" fill="{br.INK}" '
                   f'text-anchor="middle">{s["code"]}</text>')
    out.append(f'<text x="{w - 8}" y="{h - 8}" font-size="8.5" fill="{br.MUTED}" text-anchor="end">'
               f'preview: Azure Maps tiles appear in Power BI</text>')
    return "".join(out)


# ------------------------------------------------------------------------------------------- visuals
def body(key, w, h, D):
    k = D["kpis"]
    tr = D["trend"]
    labels = [t["ym"] for t in tr]
    pct = lambda v: f"{v * 100:.0f}%"  # noqa: E731
    if key == "trend":
        return svg_line(w, h, labels, [("Total Revenue", [t["revenue"] for t in tr], br.GREEN, None),
                                       ("Revenue PY", [t["py"] for t in tr], "#9AA7BA", "5 4"),
                                       ("Revenue Target", [t["target"] for t in tr], br.GOLD, "2 3")], money)
    if key == "region_donut":
        return svg_donut(w, h, list(D["orders_by_region"].items()), br.PALETTE)
    if key == "rev_growth":
        by = {t["ym"]: t["revenue"] or 0 for t in tr}
        mons = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
        out = svg_grouped_bars(w, h, mons, [by.get(f"2017-{i:02d}", 0) for i in range(1, 13)],
                               [by.get(f"2018-{i:02d}", 0) for i in range(1, 13)], br.GREEN, br.BLUE,
                               ["2017", "2018"], lambda v: money(v, 0))
        return out
    if key in ("cat_rank", "state_cats"):
        items = list((D["sp_profile"]["categories"] if key == "state_cats" else D["categories"]).items())
        return svg_hbars(w, h, items, br.BLUE, money, label_w=150)
    if key == "by_hour":
        bh = D["orders_by_hour"]
        return svg_columns(w, h, list(bh.keys()), list(bh.values()), br.GOLD, short)
    if key == "pay_mix":
        return svg_donut(w, h, list(D["revenue_by_payment"].items()), br.PALETTE)
    if key == "top_sellers":
        return html_table(["SellerID", "Revenue", "Orders", "Review"],
                          [(s["id"][:14] + "…", money(s["revenue"], 1), s["orders"], f'{s["review"]:.2f}')
                           for s in D["sellers"][:8]], w)
    if key == "ontime_gauge":
        return svg_gauge(w, h, k["On-Time Delivery Rate"] / 100, 0.8, 1, 0.92)
    if key == "delivery_trend":
        md = [x for x in D["monthly_delivery"] if x["ym"] >= "2017-01"]
        return svg_line(w, h, [x["ym"] for x in md], [("Average Delivery Time", [x["days"] for x in md], br.GREEN, None)],
                        lambda v: f"{v:.0f}", y2=("Average Review Score", [x["review"] for x in md], br.GOLD, 3.5, 4.5),
                        fmt2=lambda v: f"{v:.2f}")
    if key == "score_dist":
        rd = D["review_dist"]
        return svg_columns(w, h, list(rd.keys()), list(rd.values()), br.GOLD, short, top=16, label_values=True)
    if key == "slow_states":
        items = sorted(((s["state"], s["delivery_days"]) for s in D["states"]), key=lambda x: -x[1])
        return svg_hbars(w, h, items, br.CORAL, lambda v: f"{v:.1f}", label_w=110)
    if key == "stages":
        st = D["stages"]
        cats = list(st)
        return svg_grouped_bars(w, h, cats, [st[c]["carrier"] for c in cats], [st[c]["transport"] for c in cats],
                                br.BLUE, br.GREEN, ["Carrier days", "Transport days"], lambda v: f"{v:.0f}")
    if key == "freight_weight":
        fw = D["freight_by_weight"]
        return svg_columns(w, h, list(fw.keys()), list(fw.values()), br.GREEN, pct, top=16, label_values=True)
    if key == "map":
        return svg_map(w, h, D["states"])
    if key == "region_flow":
        rf = D["region_flow"]
        cats = list(rf)
        return svg_grouped_bars(w, h, cats, [rf[c]["customer"] for c in cats], [rf[c]["seller"] for c in cats],
                                br.GREEN, br.GOLD, ["Customer region", "Seller region"], lambda v: money(v, 1),
                                horizontal=True)
    if key == "state_table":
        return html_table(["State", "Orders", "Revenue", "Share", "On-time", "Days", "Review"],
                          [(s["state"], f'{s["orders"]:,}', money(s["revenue"], 2), f'{s["share"]:.1f}%',
                            f'{s["on_time"]:.1f}%', s["delivery_days"], f'{s["review"]:.2f}') for s in D["states"][:12]], w)
    if key == "state_trend":
        t = D["sp_profile"]["trend"]
        ytd, run, vals = [], {}, list(t.items())
        for ym, v in vals:
            run[ym[:4]] = run.get(ym[:4], 0) + v
            ytd.append(run[ym[:4]])
        return svg_line(w, h, [a for a, _ in vals], [("Total Revenue", [v for _, v in vals], br.GREEN, None)], money,
                        y2=("Revenue YTD", ytd, br.BLUE, 0, nice(max(ytd))), fmt2=money)
    return ""


def render_visual(v, D, page):
    vis = v["visual"]
    p = v["position"]
    key = v["name"][len(page) + 1:]
    vt = vis["visualType"]
    style = f'left:{p["x"]}px;top:{p["y"]}px;width:{p["width"]}px;height:{p["height"]}px;z-index:{p["z"]}'
    vco = vis.get("visualContainerObjects", {})
    get = lambda obj, prop: vco.get(obj, [{}])[0].get("properties", {}).get(prop, {}).get("expr", {}).get("Literal", {}).get("Value", "").strip("'").replace("''", "'")  # noqa: E731
    if vt == "shape":
        fill = vis["objects"]["fill"][0]["properties"]["fillColor"]["solid"]["color"]["expr"]["Literal"]["Value"].strip("'")
        return f'<div class="abs" style="{style};background:{fill}"></div>'
    if vt == "textbox":
        paras = vis["objects"]["general"][0]["properties"]["paragraphs"]
        inner = "".join("<div>" + "".join(
            f'<span style="font-size:{r["textStyle"]["fontSize"]};color:{r["textStyle"]["color"]};'
            f'font-weight:{700 if r["textStyle"].get("fontWeight") else 400}">{E(r["value"])}</span>'
            for r in para["textRuns"]) + "</div>" for para in paras)
        return f'<div class="abs" style="{style};line-height:1.35">{inner}</div>'
    if vt == "actionButton":
        t = vis["objects"]["text"][1]["properties"]
        label = t["text"]["expr"]["Literal"]["Value"].strip("'")
        fc = t["fontColor"]["solid"]["color"]["expr"]["Literal"]["Value"].strip("'")
        bg = vis["objects"]["fill"][1]["properties"]["fillColor"]["solid"]["color"]["expr"]["Literal"]["Value"].strip("'")
        return (f'<div class="abs btn" style="{style};background:{bg};color:{fc}">{E(label)}</div>')
    if vt == "slicer":
        head = vis["objects"]["header"][0]["properties"]["text"]["expr"]["Literal"]["Value"].strip("'")
        return (f'<div class="abs vis" style="{style};padding:5px 8px;box-shadow:none"><div class="sh">{E(head)}</div>'
                f'<div class="dd">All<span>▾</span></div></div>')
    title, sub = get("title", "text"), get("subTitle", "text")
    if vt == "cardVisual":
        mname = vis["query"]["queryState"]["Data"]["projections"][0]["nativeQueryRef"]
        label = vis["objects"]["label"][0]["properties"]["text"]["expr"]["Literal"]["Value"].strip("'").replace("''", "'")
        accent = vis["objects"]["accentBar"][0]["properties"]["color"]["solid"]["color"]["expr"]["Literal"]["Value"].strip("'")
        size = float(vis["objects"]["value"][0]["properties"]["fontSize"]["expr"]["Literal"]["Value"][:-1])
        src = D["sp_profile"]["kpis"] if page == "StateProfile" else D["kpis"]
        if mname == "Selected State":
            val, c = D["sp_profile"]["state"] + "  (example)", br.INK
        else:
            raw = src[mname]
            val, c = KPI_FMT[mname](raw), status_color(mname, raw)
        t = f'<div class="ct">{E(title)}</div>' if title else ""
        return (f'<div class="abs vis card" style="{style}"><div class="acc" style="background:{accent}"></div>{t}'
                f'<div class="cv" style="color:{c};font-size:{size * 1.33:.0f}px">{E(val)}</div>'
                f'<div class="cl">{E(label)}</div></div>')
    head = f'<div class="vt">{E(title)}</div>' + (f'<div class="vs">{E(sub)}</div>' if sub else "")
    hh = 18 + (14 if sub else 0) + 14
    w, h = p["width"] - 20, p["height"] - hh
    b = body(key, w, h, D)
    inner = b if b.startswith("<table") else f'<svg width="{w}" height="{h}" font-family="{FONT}">{b}</svg>'
    return f'<div class="abs vis" style="{style}">{head}<div class="vb">{inner}</div></div>'


CSS = f"""
*{{box-sizing:border-box;margin:0}} body{{font-family:{FONT};background:{br.WALL}}}
.page{{position:relative;width:1280px;height:720px;background:{br.CANVAS};overflow:hidden}}
.abs{{position:absolute}} .vis{{background:#fff;border:1px solid {br.LINE};border-radius:10px;
box-shadow:0 2px 8px rgba(31,42,68,.12);padding:8px 10px;overflow:hidden}}
.vt{{font-size:14.5px;font-weight:600;color:{br.INK};white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.vs{{font-size:10.5px;color:{br.MUTED};white-space:nowrap;overflow:hidden;text-overflow:ellipsis}} .vb{{margin-top:6px}}
.btn{{border-radius:6px;font-size:13px;font-weight:600;display:flex;align-items:center;justify-content:center}}
.sh{{font-size:12px;color:{br.MUTED}}} .dd{{margin-top:4px;border:1px solid {br.LINE};border-radius:4px;padding:3px 8px;
font-size:13px;color:{br.INK};display:flex;justify-content:space-between}}
.card{{padding:6px 10px 6px 16px}} .acc{{position:absolute;left:0;top:0;bottom:0;width:5px}}
.ct{{font-size:13px;font-weight:600;color:{br.INK};white-space:nowrap}} .cv{{font-weight:600;line-height:1.25;margin-top:2px;white-space:nowrap}}
.cl{{font-size:11.5px;color:{br.MUTED};white-space:nowrap}}
.tb{{border-collapse:collapse;width:100%;font-size:10.5px;color:{br.INK}}} .tb th{{background:{br.NAVY2};color:#fff;
text-align:left;padding:3px 5px;font-weight:600}} .tb td{{padding:2.5px 5px;border-bottom:1px solid {br.LINE};white-space:nowrap}}
.tag{{position:absolute;right:8px;bottom:4px;font-size:10px;color:{br.MUTED};z-index:99999}}
"""


def main():
    raw = sys.argv[1] if len(sys.argv) > 1 else str(DASH.parent / "data_raw")
    D = compute(raw)
    OUT.mkdir(exist_ok=True)
    pages = json.loads((br.DEF / "pages" / "pages.json").read_text(encoding="utf-8"))["pageOrder"]
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path="/usr/bin/google-chrome")
        tab = browser.new_page(viewport={"width": 1280, "height": 720}, device_scale_factor=1.5)
        for i, page in enumerate(pages, 1):
            visuals = [json.loads(f.read_text(encoding="utf-8"))
                       for f in sorted((br.DEF / "pages" / page / "visuals").glob("*/visual.json"))]
            visuals.sort(key=lambda v: v["position"]["z"])
            note = "State Profile shown for São Paulo (example of a drill-through)" if page == "StateProfile" else ""
            doc = (f'<html><head><meta charset="utf-8"><style>{CSS}</style></head><body><div class="page">'
                   + "".join(render_visual(v, D, page) for v in visuals)
                   + f'<div class="tag">Design preview · real figures from the Olist data, no filter · {E(note)}</div>'
                   + "</div></body></html>")
            tab.set_content(doc)
            tab.screenshot(path=str(OUT / f"{i}_{page}.png"))
        browser.close()
    print(f"preview: {len(pages)} pages -> {OUT}")


if __name__ == "__main__":
    main()
