"""
make_measure_definitions.py - one-page measure definitions: measure_definitions.html -> .pdf

    python dw_design/make_measure_definitions.py

KPIs, formulas and targets are those of the Phase 1 proposal, written on the star schema
(dw.FactOrderItems). The baseline column comes from kpi_baseline.json, computed by
etl/generator/simulate_etl.py on the loaded warehouse (Power BI must show the same values).
"""
import json
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).parent
K = json.loads((HERE / "kpi_baseline.json").read_text(encoding="utf-8"))
F = "FactOrderItems"


def brl(x):
    return f"{x:,.2f} BRL"


KPIS = [  # name, description, calculation, unit, target (Phase 1), baseline, met?, purpose
    ("Total Revenue", "Value of the items of delivered orders (freight excluded)",
     f"CALCULATE(SUM({F}[Price]), DimOrderStatus[IsDelivered] = TRUE)", "BRL",
     "Growing period over period", brl(K["total_revenue_delivered"]), None, "Monitor sales performance (Q1-Q4)"),
    ("Number of Orders", "Orders placed, all statuses", f"DISTINCTCOUNT({F}[OrderID])", "orders",
     "Growing, peaks at seasonal events", f'{K["orders"]:,}', None, "Measure demand, seasonality (Q1, Q2)"),
    ("Average Order Value", "Revenue per delivered order", "DIVIDE([Total Revenue], [Delivered Orders])", "BRL",
     "Above 140", brl(K["average_order_value"]), K["average_order_value"] > 140, "Analyse customer spending (Q6)"),
    ("Revenue Achievement Rate", "Actual revenue vs target = previous year + 10%",
     "DIVIDE([Total Revenue], [Revenue PY] * 1.10)", "%", "100% or more",
     f'{K["revenue_achievement_jan_aug_2018_pct"]:.1f}% (Jan-Aug 2018)', K["revenue_achievement_jan_aug_2018_pct"] >= 100,
     "Is the company reaching its target?"),
    ("On-Time Delivery Rate", "Delivered orders arriving on or before the estimated date",
     f"DIVIDE(CALCULATE(DISTINCTCOUNT({F}[OrderID]), {F}[IsOnTime] = TRUE), CALCULATE(DISTINCTCOUNT({F}[OrderID]), "
     f"NOT ISBLANK({F}[IsOnTime])))", "%", "Above 92%", f'{K["on_time_rate_pct"]:.2f}%', K["on_time_rate_pct"] > 92,
     "Keep the delivery promise (Q7)"),
    ("Average Delivery Time", "Days from purchase to delivery, per order",
     f"AVERAGEX(VALUES({F}[OrderID]), CALCULATE(MAX({F}[DeliveryDays])))", "days", "Below 10 days",
     f'{K["average_delivery_days"]:.2f} days', K["average_delivery_days"] < 10, "Logistics speed (Q8)"),
    ("Average Review Score", "Score of the latest review, per order",
     f"AVERAGEX(VALUES({F}[OrderID]), CALCULATE(MAX({F}[ReviewScore])))", "1-5", "4.2 or higher",
     f'{K["average_review_score"]:.2f}', K["average_review_score"] >= 4.2, "Customer satisfaction (Q10)"),
    ("Freight Ratio", "Freight as a share of the item value", "DIVIDE([Total Freight], [Total Revenue])", "%",
     "Below 20%", f'{K["freight_ratio_pct"]:.2f}%', K["freight_ratio_pct"] < 20, "Weight of shipping in the price (Q11)"),
    ("Order Cancellation Rate", "Canceled + unavailable orders among all orders",
     f"DIVIDE(CALCULATE(DISTINCTCOUNT({F}[OrderID]), DimOrderStatus[IsFailed] = TRUE), [Number of Orders])", "%",
     "Below 1%", f'{K["cancellation_rate_pct"]:.2f}%', K["cancellation_rate_pct"] < 1, "Lost sales, stock problems (Q12)"),
    ("Repeat Customer Rate", "Real customers (CustomerUniqueID) with 2 or more orders",
     "DIVIDE(COUNTROWS(FILTER(VALUES(DimCustomer[CustomerUniqueID]), CALCULATE(DISTINCTCOUNT("
     f"{F}[OrderID])) >= 2)), [Customers])", "%", "Above 5%",
     f'{K["repeat_customer_rate_pct"]:.2f}%', K["repeat_customer_rate_pct"] > 5, "Loyalty and retention (Q13)"),
    ("Revenue Growth (YoY)", "Revenue vs the same period of the previous year",
     "DIVIDE([Total Revenue] - [Revenue PY], [Revenue PY])", "%", "Positive",
     f'+{K["yoy_growth_jan_aug_pct"]:.1f}% (Jan-Aug 2018 vs 2017)', K["yoy_growth_jan_aug_pct"] > 0,
     "Business evolution (Q2)"),
    ("Seller Concentration", "Revenue share of the top 10% sellers",
     "DIVIDE(CALCULATE([Total Revenue], TOPN(ROUND(COUNTROWS(FILTER(VALUES(DimSeller[SellerKey]), "
     "[Total Revenue] > 0)) * 0.1, 0), VALUES(DimSeller[SellerKey]), [Total Revenue])), [Total Revenue])", "%", "Below 60%",
     f'{K["seller_concentration_top10pct"]:.2f}%', K["seller_concentration_top10pct"] < 60,
     "Dependence on a few sellers (Q5)"),
]

SUPPORT = [
    ("Delivered Orders", f"CALCULATE(DISTINCTCOUNT({F}[OrderID]), DimOrderStatus[IsDelivered] = TRUE)", f'{K["delivered_orders"]:,}'),
    ("Revenue PY", "CALCULATE([Total Revenue], SAMEPERIODLASTYEAR(DimDate[FullDate]))", "time intelligence"),
    ("Total Freight", f"CALCULATE(SUM({F}[FreightValue]), DimOrderStatus[IsDelivered] = TRUE)", "&mdash;"),
    ("Total Payments", f"SUM({F}[AllocatedPayment])", brl(K["payments_total"])),
    ("Customers", f"CALCULATE(DISTINCTCOUNT(DimCustomer[CustomerUniqueID]), {F})", f'{K["customers_persons"]:,}'),
    ("Avg Approval Hours", f"AVERAGEX(VALUES({F}[OrderID]), CALCULATE(MAX({F}[ApprovalHours])))", f'{K["avg_approval_hours"]:.1f} h'),
    ("Avg Carrier / Transport Days", "same pattern on CarrierDays / TransportDays",
     f'{K["avg_carrier_days"]:.1f} / {K["avg_transport_days"]:.1f} days'),
    ("Avg Installments", f"AVERAGEX(VALUES({F}[OrderID]), CALCULATE(MAX({F}[Installments])))", f'{K["avg_installments"]:.2f}'),
    ("Revenue by Seller Region", "CALCULATE([Total Revenue], USERELATIONSHIP(" + F + "[SellerGeographyKey], "
     "DimGeography[GeographyKey]))", "by region"),
]


def main():
    rows = "".join(
        f'<tr><td class="n">{k}</td><td class="k">{n}</td><td>{d}</td><td><code>{c}</code></td><td>{u}</td>'
        f'<td>{t}</td><td class="b">{b}</td><td class="m {"" if ok is None else "y" if ok else "x"}">'
        f'{"&mdash;" if ok is None else "met" if ok else "missed"}</td><td>{pur}</td></tr>'
        for k, (n, d, c, u, t, b, ok, pur) in enumerate(KPIS, 1))
    sup = "".join(f'<tr><td class="k">{n}</td><td><code>{c}</code></td><td class="b">{b}</td></tr>' for n, c, b in SUPPORT)
    doc = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Measure Definitions</title><style>
@page {{ size: A4 landscape; margin: 6mm 8mm; }}
* {{ box-sizing: border-box; }}
body {{ font-family: Arial, Helvetica, sans-serif; font-size: 7pt; color: #1a1a1a; margin: 0; line-height: 1.18; }}
h1 {{ font-size: 14pt; margin: 0 0 .8mm; color: #1F3864; }}
h2 {{ font-size: 9pt; margin: 2mm 0 .8mm; color: #1F3864; }}
.sub {{ color: #555; margin: 0 0 1.5mm; font-size: 7.6pt; }}
table {{ width: 100%; border-collapse: collapse; table-layout: fixed; }}
th {{ background: #1F3864; color: #fff; text-align: left; padding: .9mm 1.2mm; font-size: 7.1pt; }}
td {{ border-bottom: 1px solid #d0d7e2; padding: .3mm 1.2mm; vertical-align: top; overflow-wrap: anywhere; }}
tr:nth-child(even) td {{ background: #f4f7fb; }}
td.n {{ color: #1F3864; font-weight: bold; text-align: center; }}
td.k {{ font-weight: bold; color: #1F3864; }}
td.b {{ }}
td.m {{ font-weight: bold; text-align: center; }} td.y {{ color: #2e7d32; }} td.x {{ color: #c62828; }}
code {{ font-family: Consolas, "Courier New", monospace; font-size: 6.4pt; color: #233; }}
.cols {{ display: grid; grid-template-columns: 1.1fr 1fr; gap: 5mm; }}
ul {{ margin: 0; padding-left: 4mm; }} li {{ margin-bottom: .4mm; }}
</style></head><body>
<h1>Measure Definitions &mdash; Olist E-Commerce BI</h1>
<p class="sub">Star schema <code>OlistDW.dw</code>: <b>FactOrderItems</b> (grain: one order item; an order without items has one row with
OrderItemID = 0) and DimDate, DimGeography, DimCustomer, DimProduct, DimSeller, DimOrderStatus, DimPaymentType. Amounts in BRL. KPIs and targets from the
Phase 1 proposal; <b>baseline</b> = value on the whole loaded warehouse (Sep 2016 &ndash; Oct 2018), the figure Power BI must reproduce.</p>
<table>
<colgroup><col style="width:2%"><col style="width:11%"><col style="width:15%"><col style="width:36%"><col style="width:4%">
<col style="width:9%"><col style="width:10%"><col style="width:4%"><col style="width:9%"></colgroup>
<tr><th>#</th><th>Measure</th><th>Description</th><th>Calculation (DAX on the star schema)</th><th>Unit</th><th>Target</th>
<th>Baseline</th><th>Status</th><th>Business purpose</th></tr>
{rows}
</table>
<div class="cols"><div>
<h2>Supporting measures</h2>
<table><colgroup><col style="width:24%"><col style="width:58%"><col style="width:18%"></colgroup>
<tr><th>Measure</th><th>Calculation</th><th>Baseline</th></tr>{sup}</table>
</div><div>
<h2>Calculation rules</h2>
<ul>
<li><b>One row per item, measures per order:</b> order-level values (delivery days, delay, on-time, review score, installments)
are repeated on each item of the order, so they are averaged over <code>VALUES(OrderID)</code> and orders are counted with
<code>DISTINCTCOUNT(OrderID)</code> &mdash; an order with 3 items counts once.</li>
<li><b>Revenue</b> = item price of <i>delivered</i> orders (Phase 1 definition); freight and payments are separate measures.
Payments are allocated to the items pro rata of price + freight, so <code>SUM(AllocatedPayment)</code> equals the paid total.</li>
<li><b>Failed order</b> = status canceled or unavailable (<code>DimOrderStatus[IsFailed]</code>). The 775 orders without items are
in the fact (OrderItemID 0), so the cancellation rate covers all 99,441 orders.</li>
<li><b>Dates:</b> DimDate is related to PurchaseDateKey (active); ApprovedDateKey, DeliveredDateKey and EstimatedDateKey are inactive
and used with <code>USERELATIONSHIP</code>. Mark DimDate as date table on FullDate.</li>
<li><b>Year comparisons</b> use January&ndash;August (<code>DimDate[IsJanToAug]</code>): 2016 and Sep&ndash;Oct 2018 are incomplete.</li>
<li><b>Places:</b> DimGeography is related to CustomerGeographyKey (active) and SellerGeographyKey (inactive): a measure by seller region uses <code>CALCULATE([Total Revenue], USERELATIONSHIP(FactOrderItems[SellerGeographyKey], DimGeography[GeographyKey]))</code>.</li>
<li><b>Repeat customers</b> use CustomerUniqueID: Olist creates a new customer_id for every order.</li>
</ul></div></div>
</body></html>"""
    html_path, pdf_path = HERE / "measure_definitions.html", HERE / "measure_definitions.pdf"
    html_path.write_text(doc, encoding="utf-8")
    browser = next((b for b in (shutil.which("msedge"), r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                                shutil.which("google-chrome"), shutil.which("chromium")) if b and Path(b).exists()), None)
    if browser:
        subprocess.run([browser, "--headless", "--disable-gpu", "--no-sandbox", "--no-pdf-header-footer",
                        f"--print-to-pdf={pdf_path}", html_path.resolve().as_uri()], check=True, capture_output=True, timeout=120)
        print("Saved", pdf_path)
    else:
        print("Saved", html_path, "- print it to PDF from a browser")


if __name__ == "__main__":
    main()
