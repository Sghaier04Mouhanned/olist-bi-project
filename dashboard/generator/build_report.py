"""
build_report.py - writes the Power BI report OlistBI.Report (PBIR format) and the theme.

Pages (1280 x 720):
  1. Executive Summary   - the 12 Phase 1 KPIs as cards (green / red against their target), revenue trend
  2. Sales & Customers   - deep dive: revenue over time with growth, category ranking, buying hours,
                           payment mix, top sellers
  3. Delivery & Reviews  - deep dive: on-time gauge vs target, delivery time and review trend, review
                           distribution, slowest states, delivery stages, freight by weight
  4. Geography           - Azure map of Brazil, customer vs seller region, state ranking
  5. State Profile       - drill-through page (right-click a state > Drill through > State profile)

Every main page has the same header with page navigation buttons and the same four slicers (Year, Region,
Category, Payment type), synced across pages: a selection made on one page applies to the whole report.
"""
import json
import shutil
import sys
import uuid
from pathlib import Path

from pbir import (DEFAULT, M, PAGE_SCHEMA, SCHEMA, VISUAL_SCHEMA, col, color, color_from_measure, container,
                  mea, props, query, sel, sort_by, vid)

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from measures import TARGETS  # noqa: E402

ROOT = HERE.parents[1]
NAME = "OlistBI"
REPORT = ROOT / "dashboard" / f"{NAME}.Report"
DEF = REPORT / "definition"
THEME_FILE = "OlistBrazil.json"
BASE_THEME = HERE / "CY24SU10.json"        # Microsoft's standard base theme (copied from Power BI Desktop)

W, H, MARGIN, GAP = 1280, 720, 24, 12
NAVY, NAVY2, GOLD, GREEN, BLUE, CORAL = "#0F2747", "#1C3A63", "#F2A541", "#0B6E4F", "#1D4E89", "#E4572E"
INK, MUTED, CANVAS, WALL, LINE = "#1F2A44", "#5B6478", "#EEF2F7", "#DCE3EC", "#E1E6EE"
PALETTE = [GREEN, BLUE, GOLD, CORAL, "#5C80BC", "#6CC5A0", "#8E6C8A", "#F7C548", "#2E3A59", "#A3B4C8",
           "#3FA796", "#C46D5E"]

PAGES = [  # name, display name, header title
    ("Executive", "Executive Summary", "Executive Summary"),
    ("Sales", "Sales & Customers", "Sales & Customers"),
    ("Delivery", "Delivery & Reviews", "Delivery & Reviews"),
    ("Geography", "Geography", "Geography"),
]
DRILL = ("StateProfile", "State Profile", "State Profile")
SLICERS = [  # sync group, table, column, header, width
    ("Year", "DimDate", "Year", "Year", 150),
    ("Region", "DimGeography", "Region", "Customer region", 190),
    ("Category", "DimProduct", "CategoryEN", "Product category", 250),
    ("Payment", "DimPaymentType", "PaymentTypeLabel", "Payment type", 180),
]
CONTENT_Y = 146                                  # first row under header (0-64) and slicer bar (72-134)


# ============================================================================================ visuals
class Page:
    def __init__(self, name):
        self.name, self.visuals, self.z = name, [], 0

    def add(self, key, x, y, w, h, visual, filters=None):
        assert x >= 0 and y >= 0 and x + w <= W and y + h <= H, f"{self.name}/{key} outside the canvas"
        self.z += 1
        v = {"$schema": VISUAL_SCHEMA, "name": vid(self.name, key),
             "position": {"x": x, "y": y, "z": self.z * 100, "height": h, "width": w, "tabOrder": self.z * 100},
             "visual": visual}
        if filters:
            v["filterConfig"] = {"filters": filters}
        self.visuals.append(v)
        return v


def textbox(runs, align="left"):
    """runs: list of paragraphs, each a list of (text, size pt, colour, bold)."""
    paragraphs = []
    for para in runs:
        paragraphs.append({"textRuns": [{"value": t, "textStyle": {"fontFamily": "Segoe UI", "fontSize": f"{s}pt",
                           "color": c, **({"fontWeight": "bold"} if b else {})}} for t, s, c, b in para],
                           "horizontalTextAlignment": align})
    return {"visualType": "textbox", "objects": {"general": [{"properties": {"paragraphs": paragraphs}}]},
            "visualContainerObjects": container(background=False, border=False, shadow=False, padding=0),
            "drillFilterOtherVisuals": True}


def shape(fill, radius=0):
    objects = {"shape": [props(tileShape="rectangleRounded" if radius else "rectangle")],
               "fill": [sel(props(fillColor=color(fill), transparency=0), DEFAULT)],
               "outline": [sel(props(show=False), DEFAULT)]}
    if radius:
        objects["shape"][0]["properties"]["roundEdge"] = {"expr": {"Literal": {"Value": f"{radius}L"}}}
    return {"visualType": "shape", "objects": objects,
            "visualContainerObjects": container(background=False, border=False, shadow=False, padding=0),
            "drillFilterOtherVisuals": True}


def button(label, action, target=None, active=False, tooltip=None):
    fill, font, hover = (GOLD, NAVY, "#F5B964") if active else (NAVY2, "#FFFFFF", "#2B5185")
    link = {"show": True, "type": action}
    if target:
        link["navigationSection"] = target
    if tooltip:
        link["tooltip"] = tooltip
    return {
        "visualType": "actionButton",
        "objects": {
            "text": [props(show=True),
                     sel(props(text=label, fontSize=10, fontColor=color(font), horizontalAlignment="center",
                               fontFamily="Segoe UI Semibold"), DEFAULT),
                     sel(props(fontColor=color(font)), {"id": "hover"})],
            "icon": [props(show=False)],
            "fill": [props(show=True), sel(props(fillColor=color(fill), transparency=0), DEFAULT),
                     sel(props(fillColor=color(hover), transparency=0), {"id": "hover"})],
            "outline": [props(show=False)],
            "shape": [sel(props(tileShape="rectangleRounded",
                                roundEdge={"expr": {"Literal": {"Value": "6L"}}}), DEFAULT)],
        },
        "visualContainerObjects": {**container(background=False, border=False, shadow=False, padding=0),
                                   "visualLink": [props(**link)]},
        "drillFilterOtherVisuals": True,
    }


def slicer(group, table, column, header):
    return {
        "visualType": "slicer",
        "query": query(Values=[col(table, column)]),
        "syncGroup": {"groupName": group, "fieldChanges": True, "filterChanges": True},
        "objects": {"data": [props(mode="Dropdown")],
                    "header": [props(show=True, text=header, fontColor=color(MUTED), textSize=9)],
                    "items": [props(textSize=10, fontColor=color(INK))]},
        "visualContainerObjects": container(padding=4, shadow=False),
        "drillFilterOtherVisuals": True,
    }


def card(measure, title, label, accent, value_color=None, value_size=20):
    """KPI tile: title on top, value in the middle (green/red against target), target text under it."""
    value = props(fontSize=value_size, fontFamily="Segoe UI Semibold",
                  fontColor=color_from_measure(value_color) if value_color else color(INK))
    return {
        "visualType": "cardVisual",
        "query": query(Data=[mea(measure)]),
        "objects": {
            "value": [sel(value, DEFAULT)],
            "label": [sel(props(show=True, text=label, fontSize=9, fontColor=color(MUTED)), DEFAULT)],
            "accentBar": [sel(props(show=True, position="Left", width=5, color=color(accent)), DEFAULT)],
            "outline": [sel(props(show=False), DEFAULT)],
            "padding": [sel(props(paddingUniform=6), DEFAULT)],
            "layout": [sel(props(paddingUniform=0), DEFAULT)],
        },
        "visualContainerObjects": {**container(title=title, padding=4),
                                   "spacing": [sel(props(customizeSpacing=True, verticalSpacing=2), DEFAULT)]},
        "drillFilterOtherVisuals": True,
    }


def kpi_card(measure, title, accent, value_size=20):
    """Card for a Phase 1 KPI: label = target, colour = status (only when the KPI has a target)."""
    if measure in TARGETS:
        return card(measure, title, TARGETS[measure][4], accent, f"Color {measure}", value_size)
    note = {"Total Revenue": "delivered items, freight excluded", "Number of Orders": "all statuses"}[measure]
    return card(measure, title, note, accent, None, value_size)


def series_colors(pairs):
    """dataPoint colour per measure of a chart: [(measure, hex)]"""
    return [sel(props(fill=color(c)), {"metadata": f"{M}.{m_}"}) for m_, c in pairs]


def chart(vtype, title, roles, subtitle=None, sort=None, objects=None):
    v = {"visualType": vtype, "query": query(**roles), "objects": objects or {},
         "visualContainerObjects": container(title=title, subtitle=subtitle), "drillFilterOtherVisuals": True}
    if sort:
        v["query"]["sortDefinition"] = sort
    return v


def single_color(hex_, labels=False):
    o = {"dataPoint": [props(fill=color(hex_))]}
    if labels:
        o["labels"] = [props(show=True, color=color(INK), fontSize=8)]
    return o


def not_blank_filter(name, table, column):
    """Visual-level filter 'is not blank' (here: hides the orders without review)."""
    ref = {"Column": {"Expression": {"SourceRef": {"Source": "t"}}, "Property": column}}
    return {"name": name, "field": {"Column": {"Expression": {"SourceRef": {"Entity": table}}, "Property": column}},
            "type": "Advanced",
            "filter": {"Version": 2, "From": [{"Name": "t", "Entity": table, "Type": 0}],
                       "Where": [{"Condition": {"Not": {"Expression": {"Comparison": {
                           "ComparisonKind": 0, "Left": ref, "Right": {"Literal": {"Value": "null"}}}}}}}]}}


def row_positions(n, y, h, x0=MARGIN, width=W - 2 * MARGIN):
    w = (width - GAP * (n - 1)) // n
    return [(x0 + i * (w + GAP), y, w, h) for i in range(n)]


# ============================================================================================ chrome
def header(p, title, active):
    p.add("hdr_band", 0, 0, W, 64, shape(NAVY))
    p.add("hdr_stripe", 0, 64, W, 4, shape(GOLD))
    p.add("hdr_title", MARGIN, 8, 560, 30, textbox([[("OLIST", 17, GOLD, True), ("  ·  " + title, 17, "#FFFFFF", True)]]))
    p.add("hdr_sub", MARGIN, 38, 560, 20, textbox([[(
        "Brazilian e-commerce · Sep 2016 – Oct 2018 · amounts in BRL · OlistDW star schema", 9, "#A9B8D0", False)]]))
    if active is None:
        return
    x = W - MARGIN - 4 * 150 - 3 * 8
    for i, (pname, disp, _t) in enumerate(PAGES):
        p.add(f"nav_{pname}", x + i * 158, 16, 150, 32,
              button(disp, "PageNavigation", pname, active=(pname == active), tooltip=f"Go to {disp}"))


def slicer_bar(p):
    x = MARGIN
    for group, table, column, head, w in SLICERS:
        p.add(f"slc_{group}", x, 74, w, 60, slicer(group, table, column, head))
        x += w + GAP
    p.add("btn_clear", W - MARGIN - 150, 90, 150, 32, button("Clear all filters", "ClearAllSlicers",
                                                              tooltip="Reset the slicers"))
    p.add("hint", x + 4, 80, W - MARGIN - 150 - GAP - x - 4, 48, textbox([
        [("Slicers are synced on every page.", 8, MUTED, False)],
        [("Geography: right-click a state › Drill through › State Profile.", 8, MUTED, False)]]))


# ============================================================================================ pages
def page_executive():
    p = Page("Executive")
    header(p, "Executive Summary", "Executive")
    slicer_bar(p)
    row1 = [("Total Revenue", "Total revenue", BLUE), ("Number of Orders", "Orders", BLUE),
            ("Average Order Value", "Average order value", BLUE),
            ("Revenue Achievement Rate", "Revenue achievement", CORAL),
            ("Revenue Growth YoY", "Revenue growth YoY", CORAL),
            ("Seller Concentration", "Seller concentration", CORAL)]
    row2 = [("On-Time Delivery Rate", "On-time delivery", GREEN),
            ("Average Delivery Time", "Avg delivery time (days)", GREEN),
            ("Freight Ratio", "Freight ratio", GREEN),
            ("Average Review Score", "Avg review score", GOLD),
            ("Order Cancellation Rate", "Cancellation rate", GOLD),
            ("Repeat Customer Rate", "Repeat customers", GOLD)]
    for (m_, t, a), pos in zip(row1, row_positions(6, CONTENT_Y, 94)):
        p.add("kpi_" + m_.replace(" ", ""), *pos, kpi_card(m_, t, a))
    for (m_, t, a), pos in zip(row2, row_positions(6, CONTENT_Y + 94 + GAP, 94)):
        p.add("kpi_" + m_.replace(" ", ""), *pos, kpi_card(m_, t, a))
    y = CONTENT_Y + 2 * 94 + 2 * GAP                      # 358
    h = H - MARGIN + 8 - y                                # down to 704
    month = col("DimDate", "YearMonth")
    p.add("trend", MARGIN, y, 808, h, chart(
        "lineChart", "Revenue vs previous year and target (PY + 10%)",
        {"Category": [month], "Y": [mea("Total Revenue"), mea("Revenue PY"), mea("Revenue Target")]},
        subtitle="Monthly revenue of delivered orders, BRL. Black Friday 2017 is the November peak.",
        sort=sort_by(month, "Ascending"),
        objects={"dataPoint": series_colors([("Total Revenue", GREEN), ("Revenue PY", "#9AA7BA"),
                                             ("Revenue Target", GOLD)]),
                 "lineStyles": [sel(props(strokeWidth=3), {"metadata": f"{M}.Total Revenue"}),
                                sel(props(lineStyle="dashed", strokeWidth=2), {"metadata": f"{M}.Revenue PY"}),
                                sel(props(lineStyle="dotted", strokeWidth=2), {"metadata": f"{M}.Revenue Target"})],
                 "legend": [props(show=True, position="Top")]}))
    p.add("region_donut", MARGIN + 808 + GAP, y, W - 2 * MARGIN - 808 - GAP, h, chart(
        "donutChart", "Orders by customer region",
        {"Category": [col("DimGeography", "Region")], "Y": [mea("Number of Orders")]},
        subtitle="The Southeast (São Paulo, Rio, Minas) places most orders",
        objects={"legend": [props(show=True, position="Bottom")],
                 "labels": [props(show=True, labelStyle="Percent of total")]}))
    return p


def page_sales():
    p = Page("Sales")
    header(p, "Sales & Customers", "Sales")
    slicer_bar(p)
    cards = [("Total Revenue", "Total revenue", BLUE), ("Number of Orders", "Orders", BLUE),
             ("Average Order Value", "Average order value", BLUE),
             ("Repeat Customer Rate", "Repeat customers", GOLD),
             ("Seller Concentration", "Seller concentration", CORAL)]
    for (m_, t, a), pos in zip(cards, row_positions(5, CONTENT_Y, 86)):
        p.add("kpi_" + m_.replace(" ", ""), *pos, kpi_card(m_, t, a, 18))
    y1, h1 = CONTENT_Y + 86 + GAP, 228                   # 244 .. 472
    month = col("DimDate", "YearMonth")
    mon = col("DimDate", "MonthShort")
    p.add("rev_growth", MARGIN, y1, 610, h1, chart(
        "clusteredColumnChart", "Revenue by month, year against year",
        {"Category": [mon], "Series": [col("DimDate", "Year")], "Y": [mea("Total Revenue")]},
        subtitle="Jan-Aug 2018 is +141% on Jan-Aug 2017 (data stops in Aug 2018)",
        sort=sort_by(mon, "Ascending"),
        objects={"legend": [props(show=True, position="Top")]}))
    cat = mea("Total Revenue")
    p.add("cat_rank", MARGIN + 610 + GAP, y1, W - 2 * MARGIN - 610 - GAP, h1, chart(
        "barChart", "Product categories ranked by revenue",
        {"Category": [col("DimProduct", "CategoryEN")], "Y": [cat]},
        subtitle="Scroll for all 73 categories", sort=sort_by(cat), objects=single_color(BLUE, labels=True)))
    y2 = y1 + h1 + GAP                                    # 484
    h2 = H - MARGIN + 8 - y2                              # 220
    xs = row_positions(3, y2, h2)
    hour = col("FactOrderItems", "PurchaseHour")
    p.add("by_hour", xs[0][0], y2, xs[0][2], h2, chart(
        "columnChart", "When do customers buy? Orders by hour",
        {"Category": [hour], "Y": [mea("Number of Orders")]}, subtitle="Hour of purchase (0-23)",
        sort=sort_by(hour, "Ascending"), objects=single_color(GOLD)))
    p.add("pay_mix", xs[1][0], y2, xs[1][2], h2, chart(
        "donutChart", "Revenue by payment type",
        {"Category": [col("DimPaymentType", "PaymentTypeLabel")], "Y": [mea("Total Revenue")]},
        subtitle="Main payment type of each order",
        objects={"legend": [props(show=True, position="Right")],
                 "labels": [props(show=True, labelStyle="Percent of total")]}))
    rev = mea("Total Revenue")
    p.add("top_sellers", xs[2][0], y2, xs[2][2], h2, chart(
        "tableEx", "Seller ranking",
        {"Values": [col("DimSeller", "SellerID"), rev, mea("Delivered Orders"), mea("Average Review Score")]},
        subtitle="Sorted by revenue, highest first", sort=sort_by(rev),
        objects={"columnHeaders": [props(fontColor=color("#FFFFFF"), backColor=color(NAVY2), fontSize=9)],
                 "values": [props(fontSize=9)]}))
    return p


def page_delivery():
    p = Page("Delivery")
    header(p, "Delivery & Reviews", "Delivery")
    slicer_bar(p)
    cards = [("On-Time Delivery Rate", "On-time delivery", GREEN),
             ("Average Delivery Time", "Avg delivery time (days)", GREEN),
             ("Freight Ratio", "Freight ratio", GREEN),
             ("Average Review Score", "Avg review score", GOLD),
             ("Order Cancellation Rate", "Cancellation rate", GOLD)]
    for (m_, t, a), pos in zip(cards, row_positions(5, CONTENT_Y, 86)):
        p.add("kpi_" + m_.replace(" ", ""), *pos, kpi_card(m_, t, a, 18))
    y1, h1 = CONTENT_Y + 86 + GAP, 228
    p.add("ontime_gauge", MARGIN, y1, 300, h1, chart(
        "gauge", "On-time delivery vs 92% target",
        {"Y": [mea("On-Time Delivery Rate")], "TargetValue": [mea("On-Time Target")]},
        subtitle="Gold line = Phase 1 target",
        objects={"axis": [props(min=0.8, max=1)],
                 "dataPoint": [props(fill=color(GREEN), target=color(GOLD))]}))
    month = col("DimDate", "YearMonth")
    p.add("delivery_trend", MARGIN + 300 + GAP, y1, W - 2 * MARGIN - 300 - GAP, h1, chart(
        "lineChart", "Delivery time and review score by month of purchase",
        {"Category": [month], "Y": [mea("Average Delivery Time")], "Y2": [mea("Average Review Score")]},
        subtitle="Slower deliveries go with lower scores (see Feb-Mar 2018)", sort=sort_by(month, "Ascending"),
        objects={"dataPoint": series_colors([("Average Delivery Time", GREEN), ("Average Review Score", GOLD)]),
                 "lineStyles": [props(strokeWidth=3)],
                 "legend": [props(show=True, position="Top")]}))
    y2 = y1 + h1 + GAP
    h2 = H - MARGIN + 8 - y2
    xs = row_positions(4, y2, h2)
    score = col("FactOrderItems", "ReviewScore")
    p.add("score_dist", *xs[0], chart(
        "columnChart", "Orders by review score", {"Category": [score], "Y": [mea("Number of Orders")]},
        subtitle="1 = very unhappy · 5 = very happy (orders without review left out)",
        sort=sort_by(score, "Ascending"), objects=single_color(GOLD, labels=True)),
        filters=[not_blank_filter("Filter_ReviewScoreNotBlank", "FactOrderItems", "ReviewScore")])
    slow = mea("Average Delivery Time")
    p.add("slow_states", *xs[1], chart(
        "barChart", "Slowest states (avg delivery days)",
        {"Category": [col("DimGeography", "StateName")], "Y": [slow]},
        subtitle="Customer's state · right-click to drill through", sort=sort_by(slow),
        objects=single_color(CORAL, labels=True)))
    p.add("stages", *xs[2], chart(
        "clusteredColumnChart", "Where the delivery time goes",
        {"Category": [col("DimGeography", "Region")],
         "Y": [mea("Average Carrier Days"), mea("Average Transport Days")]},
        subtitle="Days with the seller vs days with the carrier",
        objects={"dataPoint": series_colors([("Average Carrier Days", BLUE), ("Average Transport Days", GREEN)]),
                 "legend": [props(show=True, position="Top")]}))
    fr = mea("Freight Ratio")
    p.add("freight_weight", *xs[3], chart(
        "columnChart", "Freight ratio by product weight",
        {"Category": [col("DimProduct", "WeightClass")], "Y": [fr]},
        subtitle="Freight / item value (target < 20%)", sort=sort_by(fr),
        objects=single_color(GREEN, labels=True)))
    return p


def page_geography():
    p = Page("Geography")
    header(p, "Geography", "Geography")
    slicer_bar(p)
    h = H - MARGIN + 8 - CONTENT_Y
    p.add("map", MARGIN, CONTENT_Y, 620, h, chart(
        "azureMap", "Revenue by customer state",
        {"Category": [col("DimGeography", "StateName")], "Size": [mea("Total Revenue")],
         "Y": [mea("Average Latitude")], "X": [mea("Average Longitude")],
         "Tooltips": [mea("Number of Orders"), mea("Average Order Value"), mea("On-Time Delivery Rate"),
                      mea("Average Delivery Time"), mea("Average Review Score")]},
        subtitle="Bubble size = revenue · hover for delivery and reviews · right-click › Drill through",
        objects={"bubbleLayer": [props(show=True, sizeByValue=True, fillColor=color(GREEN))]}))
    x = MARGIN + 620 + GAP
    w = W - MARGIN - x
    p.add("region_flow", x, CONTENT_Y, w, 236, chart(
        "clusteredBarChart", "Revenue by region: where customers buy vs where sellers ship from",
        {"Category": [col("DimGeography", "Region")],
         "Y": [mea("Total Revenue"), mea("Revenue by Seller Region")]},
        subtitle="Customer region uses the active relationship, seller region USERELATIONSHIP",
        objects={"dataPoint": series_colors([("Total Revenue", GREEN), ("Revenue by Seller Region", GOLD)]),
                 "legend": [props(show=True, position="Top")]}))
    rev = mea("Total Revenue")
    y = CONTENT_Y + 236 + GAP
    p.add("state_table", x, y, w, H - MARGIN + 8 - y, chart(
        "tableEx", "State ranking",
        {"Values": [col("DimGeography", "StateName"), mea("Number of Orders"), rev, mea("Revenue Share"),
                    mea("On-Time Delivery Rate"), mea("Average Delivery Time"), mea("Average Review Score")]},
        subtitle="Right-click a state › Drill through › State Profile", sort=sort_by(rev),
        objects={"columnHeaders": [props(fontColor=color("#FFFFFF"), backColor=color(NAVY2), fontSize=9)],
                 "values": [props(fontSize=9)]}))
    return p


def page_state_profile():
    p = Page("StateProfile")
    header(p, "State Profile", None)
    p.add("btn_back", W - MARGIN - 150, 16, 150, 32, button("‹  Back", "Back", active=True, tooltip="Back"))
    p.add("state_name", MARGIN, 74, 420, 64, card("Selected State", None, "state picked by the drill-through", GOLD, None, 18))
    p.add("drill_hint", MARGIN + 420 + GAP, 84, 700, 48, textbox([
        [("Everything on this page is filtered on the state you drilled through from.", 9, MUTED, False)],
        [("The report slicers (year, category, payment type) still apply.", 9, MUTED, False)]]))
    cards = [("Total Revenue", "Revenue", BLUE), ("Number of Orders", "Orders", BLUE),
             ("Average Order Value", "Average order value", BLUE),
             ("On-Time Delivery Rate", "On-time delivery", GREEN),
             ("Average Delivery Time", "Avg delivery time (days)", GREEN),
             ("Average Review Score", "Avg review score", GOLD)]
    for (m_, t, a), pos in zip(cards, row_positions(6, CONTENT_Y, 90)):
        p.add("kpi_" + m_.replace(" ", ""), *pos, kpi_card(m_, t, a, 18))
    y = CONTENT_Y + 90 + GAP
    h = H - MARGIN + 8 - y
    month = col("DimDate", "YearMonth")
    p.add("state_trend", MARGIN, y, 740, h, chart(
        "lineChart", "Revenue and year-to-date revenue by month",
        {"Category": [month], "Y": [mea("Total Revenue")], "Y2": [mea("Revenue YTD")]},
        sort=sort_by(month, "Ascending"),
        objects={"dataPoint": series_colors([("Total Revenue", GREEN), ("Revenue YTD", BLUE)]),
                 "legend": [props(show=True, position="Top")]}))
    rev = mea("Total Revenue")
    p.add("state_cats", MARGIN + 740 + GAP, y, W - 2 * MARGIN - 740 - GAP, h, chart(
        "barChart", "Top categories in this state", {"Category": [col("DimProduct", "CategoryEN")], "Y": [rev]},
        sort=sort_by(rev), objects=single_color(BLUE, labels=True)))
    return p


DRILL_FILTER = "Filter_DrillState"
DRILL_FIELD = {"Column": {"Expression": {"SourceRef": {"Entity": "DimGeography"}}, "Property": "StateName"}}


# ============================================================================================ theme
def theme():
    return {
        "name": "Olist Brazil",
        "dataColors": PALETTE,
        "good": "#0B8457", "neutral": GOLD, "bad": "#D1495B",
        "maximum": GREEN, "center": GOLD, "minimum": "#E8F3EE",
        "background": "#FFFFFF", "foreground": INK, "tableAccent": GREEN,
        "textClasses": {
            "callout": {"fontSize": 20, "fontFace": "Segoe UI Semibold", "color": INK},
            "title": {"fontSize": 11, "fontFace": "Segoe UI Semibold", "color": INK},
            "header": {"fontSize": 10, "fontFace": "Segoe UI Semibold", "color": INK},
            "label": {"fontSize": 9, "fontFace": "Segoe UI", "color": MUTED},
        },
        "visualStyles": {
            "*": {"*": {
                "background": [{"show": True, "color": {"solid": {"color": "#FFFFFF"}}, "transparency": 0}],
                "border": [{"show": True, "color": {"solid": {"color": LINE}}, "radius": 10}],
                "dropShadow": [{"show": True, "color": {"solid": {"color": INK}}, "position": "Outer",
                                "preset": "Custom", "shadowSpread": 0, "shadowBlur": 8, "angle": 90,
                                "shadowDistance": 2, "transparency": 88}],
                "title": [{"show": True, "fontColor": {"solid": {"color": INK}}, "fontSize": 11,
                           "fontFamily": "'Segoe UI Semibold'"}],
                "subTitle": [{"fontColor": {"solid": {"color": MUTED}}, "fontSize": 8, "fontFamily": "'Segoe UI'"}],
                "padding": [{"top": 8, "bottom": 8, "left": 10, "right": 10}],
                "outspacePane": [{"backgroundColor": {"solid": {"color": "#FFFFFF"}},
                                  "foregroundColor": {"solid": {"color": INK}},
                                  "border": True, "borderColor": {"solid": {"color": LINE}},
                                  "checkboxAndApplyColor": {"solid": {"color": GREEN}},
                                  "inputBoxColor": {"solid": {"color": "#FFFFFF"}}, "titleSize": 12}],
                "filterCard": [{"$id": "Applied", "backgroundColor": {"solid": {"color": "#E8F3EE"}}},
                               {"$id": "Available", "backgroundColor": {"solid": {"color": "#FFFFFF"}}}],
            }},
            "page": {"*": {
                "background": [{"color": {"solid": {"color": CANVAS}}, "transparency": 0}],
                "outspace": [{"color": {"solid": {"color": WALL}}, "transparency": 0}],
            }},
            "lineChart": {"*": {"legend": [{"show": True, "position": "Top"}],
                                "valueAxis": [{"gridlineColor": {"solid": {"color": LINE}}}]}},
            "tableEx": {"*": {"grid": [{"gridHorizontalColor": {"solid": {"color": LINE}}}]}},
        },
    }


# ============================================================================================ writing
def dump(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def page_json(name, display, extra=None):
    obj = {"$schema": PAGE_SCHEMA, "name": name, "displayName": display, "displayOption": "FitToPage",
           "height": H, "width": W,
           "objects": {"background": [props(color=color(CANVAS), transparency=0)],
                       "outspace": [props(color=color(WALL), transparency=0)]}}
    obj.update(extra or {})
    return obj


def main():
    if DEF.exists():
        shutil.rmtree(DEF)                                  # pages are regenerated from scratch
    pages = [(page_executive(), PAGES[0]), (page_sales(), PAGES[1]), (page_delivery(), PAGES[2]),
             (page_geography(), PAGES[3]), (page_state_profile(), DRILL)]
    for p, (name, display, _t) in pages:
        extra = None
        if name == DRILL[0]:
            extra = {
                "filterConfig": {"filters": [{"name": DRILL_FILTER, "field": DRILL_FIELD, "type": "Categorical",
                                              "howCreated": "Drillthrough"}]},
                "pageBinding": {"name": "Pod", "type": "Drillthrough", "parameters": [
                    {"name": "Param_" + DRILL_FILTER, "boundFilter": DRILL_FILTER, "fieldExpr": DRILL_FIELD}]},
                "visibility": "HiddenInViewMode",
            }
        dump(DEF / "pages" / name / "page.json", page_json(name, display, extra))
        for v in p.visuals:
            dump(DEF / "pages" / name / "visuals" / v["name"] / "visual.json", v)
    dump(DEF / "pages" / "pages.json", {"$schema": SCHEMA + "pagesMetadata/1.0.0/schema.json",
                                         "pageOrder": [n for _, (n, _d, _t) in pages],
                                         "activePageName": PAGES[0][0]})
    dump(DEF / "version.json", {"$schema": SCHEMA + "versionMetadata/1.0.0/schema.json", "version": "2.0.0"})
    dump(DEF / "report.json", {
        "$schema": SCHEMA + "report/1.2.0/schema.json",
        "themeCollection": {
            "baseTheme": {"name": "CY24SU10", "reportVersionAtImport": "5.61", "type": "SharedResources"},
            "customTheme": {"name": THEME_FILE, "reportVersionAtImport": "5.61", "type": "RegisteredResources"}},
        "layoutOptimization": "None",
        "objects": {"section": [props(verticalAlignment="Top")],
                    "outspacePane": [props(visible=True, expanded=False)]},
        "resourcePackages": [
            {"name": "RegisteredResources", "type": "RegisteredResources",
             "items": [{"name": THEME_FILE, "path": THEME_FILE, "type": "CustomTheme"}]},
            {"name": "SharedResources", "type": "SharedResources",
             "items": [{"name": "CY24SU10", "path": "BaseThemes/CY24SU10.json", "type": "BaseTheme"}]}],
        "settings": {"useStylableVisualContainerHeader": True, "defaultDrillFilterOtherVisuals": True,
                     "allowChangeFilterTypes": True, "useEnhancedTooltips": True,
                     "useDefaultAggregateDisplayName": True},
    })
    dump(REPORT / "StaticResources" / "RegisteredResources" / THEME_FILE, theme())
    base = REPORT / "StaticResources" / "SharedResources" / "BaseThemes" / "CY24SU10.json"
    base.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(BASE_THEME, base)
    dump(REPORT / "definition.pbir", {"version": "4.0",
                                       "datasetReference": {"byPath": {"path": f"../{NAME}.SemanticModel"}}})
    dump(REPORT / ".platform", {
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "Report", "displayName": NAME},
        "config": {"version": "2.0", "logicalId": str(uuid.uuid5(uuid.NAMESPACE_URL, "olistbi/logical/report"))}})
    dump(ROOT / "dashboard" / f"{NAME}.pbip", {"version": "1.0", "artifacts": [{"report": {"path": f"{NAME}.Report"}}],
                                                "settings": {"enableAutoRecovery": True}})
    n = sum(len(p.visuals) for p, _ in pages)
    print(f"report: {len(pages)} pages, {n} visuals -> {REPORT}")


if __name__ == "__main__":
    main()
