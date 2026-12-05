"""
measures.py - every DAX measure of the Power BI model, in one place.

Used by:
  build_semantic_model.py -> dashboard/OlistBI.SemanticModel/definition/tables/_Measures.tmdl
  make_dax_doc.py         -> dashboard/DAX_measures.md (the list asked for in the Phase 3 deliverables)
  validate_pbip.py        -> checks that every [Measure] and Table[Column] used in DAX exists

The 12 KPIs are the ones of the Phase 1 proposal, with the same targets. Their DAX is the one of
dw_design/measure_definitions.pdf (Phase 2); only Revenue PY was made safer for the incomplete years
(see its description).

Measure = (name, display folder, format string, DAX, short explanation, hidden)
"""

F = "FactOrderItems"
BRL = r"\R\$ #,0"            # TMDL format strings: backslash escapes a literal character
BRL2 = r"\R\$ #,0.00"
PCT = "0.0%"
PCT2 = "0.00%"
INT = "#,0"
DEC1 = "0.0"
DEC2 = "0.00"

GOOD, BAD, NEUTRAL = "#0B8457", "#D1495B", "#5B6478"

# Phase 1 targets: KPI measure -> (target measure, value, format, comparison, text shown on the dashboard)
TARGETS = {
    "Average Order Value":      ("AOV Target",           140,  BRL,  ">",  "target > R$ 140"),
    "Revenue Achievement Rate": ("Achievement Target",   1,    PCT,  ">=", "target ≥ 100%"),
    "On-Time Delivery Rate":    ("On-Time Target",       0.92, PCT,  ">",  "target > 92%"),
    "Average Delivery Time":    ("Delivery Time Target", 10,   DEC1, "<",  "target < 10 days"),
    "Average Review Score":     ("Review Score Target",  4.2,  DEC2, ">=", "target ≥ 4.2"),
    "Freight Ratio":            ("Freight Ratio Target", 0.20, PCT,  "<",  "target < 20%"),
    "Order Cancellation Rate":  ("Cancellation Target",  0.01, PCT2, "<",  "target < 1%"),
    "Repeat Customer Rate":     ("Repeat Customer Target", 0.05, PCT, ">", "target > 5%"),
    "Revenue Growth YoY":       ("Growth Target",        0,    PCT,  ">",  "target > 0%"),
    "Seller Concentration":     ("Concentration Target", 0.60, PCT,  "<",  "target < 60%"),
}

# The 12 KPIs of Phase 1, in the proposal's order (used by the Executive page and the DAX document)
KPI_ORDER = ["Total Revenue", "Number of Orders", "Average Order Value", "Revenue Achievement Rate",
             "On-Time Delivery Rate", "Average Delivery Time", "Average Review Score", "Freight Ratio",
             "Order Cancellation Rate", "Repeat Customer Rate", "Revenue Growth YoY", "Seller Concentration"]


def m(name, folder, fmt, dax, desc, hidden=False):
    return (name, folder, fmt, dax.strip("\n"), desc, hidden)


MEASURES = [
    # ------------------------------------------------------------------ 1. Sales
    m("Total Revenue", "1. Sales", BRL, f"""
CALCULATE ( SUM ( {F}[Price] ), DimOrderStatus[IsDelivered] = TRUE () )""",
      "KPI 1. Value of the items of delivered orders, freight excluded (Phase 1 definition of revenue)."),
    m("Number of Orders", "1. Sales", INT, f"""
DISTINCTCOUNT ( {F}[OrderID] )""",
      "KPI 2. Orders placed, all statuses. The fact grain is the order item, so orders are counted distinctly."),
    m("Delivered Orders", "1. Sales", INT, f"""
CALCULATE ( DISTINCTCOUNT ( {F}[OrderID] ), DimOrderStatus[IsDelivered] = TRUE () )""",
      "Orders with status delivered. Denominator of the average order value."),
    m("Average Order Value", "1. Sales", BRL2, """
DIVIDE ( [Total Revenue], [Delivered Orders] )""",
      "KPI 3. Revenue per delivered order. Ratio with DIVIDE (no error when there is no order)."),
    m("Total Freight", "1. Sales", BRL, f"""
CALCULATE ( SUM ( {F}[FreightValue] ), DimOrderStatus[IsDelivered] = TRUE () )""",
      "Freight charged on delivered orders."),
    m("Freight Ratio", "1. Sales", PCT, """
DIVIDE ( [Total Freight], [Total Revenue] )""",
      "KPI 8. Freight as a share of the item value: how heavy shipping is in what the customer pays."),
    m("Customers", "1. Sales", INT, f"""
CALCULATE ( DISTINCTCOUNT ( DimCustomer[CustomerUniqueID] ), {F} )""",
      "Real customers (CustomerUniqueID: Olist gives a new customer_id to every order) who ordered in the "
      "current filter context."),
    m("Repeat Customer Rate", "1. Sales", PCT, f"""
DIVIDE (
    COUNTROWS (
        FILTER (
            VALUES ( DimCustomer[CustomerUniqueID] ),
            CALCULATE ( DISTINCTCOUNT ( {F}[OrderID] ) ) >= 2
        )
    ),
    [Customers]
)""",
      "KPI 10. Share of real customers with two orders or more in the selected period."),
    m("Seller Concentration", "1. Sales", PCT, """
DIVIDE (
    CALCULATE (
        [Total Revenue],
        TOPN (
            ROUND ( COUNTROWS ( FILTER ( VALUES ( DimSeller[SellerKey] ), [Total Revenue] > 0 ) ) * 0.1, 0 ),
            VALUES ( DimSeller[SellerKey] ),
            [Total Revenue]
        )
    ),
    [Total Revenue]
)""",
      "KPI 12. Revenue share of the top 10% of sellers (sellers with revenue). High = dependence on a few sellers."),
    m("Revenue by Seller Region", "1. Sales", BRL, f"""
CALCULATE (
    [Total Revenue],
    USERELATIONSHIP ( {F}[SellerGeographyKey], DimGeography[GeographyKey] )
)""",
      "Revenue placed where the seller is. Activates the inactive SellerGeographyKey relationship "
      "(the active one is the customer's place)."),
    m("Total Payments", "1. Sales", BRL, f"""
SUM ( {F}[AllocatedPayment] )""",
      "Amount paid by customers (items + freight, all statuses), allocated to the items by the ETL."),
    m("Average Installments", "1. Sales", DEC2, f"""
AVERAGEX ( VALUES ( {F}[OrderID] ), CALCULATE ( MAX ( {F}[Installments] ) ) )""",
      "Average number of payment installments per order."),

    # ------------------------------------------------------------------ 2. Time intelligence
    m("Last Delivered Date", "2. Time intelligence", "yyyy-mm-dd", f"""
VAR LastKey =
    CALCULATE ( MAX ( {F}[PurchaseDateKey] ), REMOVEFILTERS (), DimOrderStatus[IsDelivered] = TRUE () )
RETURN
    DATE ( INT ( LastKey / 10000 ), MOD ( INT ( LastKey / 100 ), 100 ), MOD ( LastKey, 100 ) )""",
      "Helper: purchase date of the last delivered order in the warehouse (29 Aug 2018). "
      "Turns the yyyymmdd key back into a date.", hidden=True),
    m("Latest Data Year", "2. Time intelligence", "0", """
YEAR ( [Last Delivered Date] )""",
      "Helper: year of the last delivered order (2018). Used when no period is selected.", hidden=True),
    m("Revenue PY", "2. Time intelligence", BRL, """
VAR Cutoff = EOMONTH ( [Last Delivered Date], 0 )
RETURN
    CALCULATE (
        [Total Revenue],
        SAMEPERIODLASTYEAR ( DimDate[FullDate] ),
        DimDate[FullDate] <= EDATE ( Cutoff, -12 )
    )""",
      "Time intelligence. Revenue of the same period one year earlier (SAMEPERIODLASTYEAR on the marked date "
      "table). The data stops in Aug 2018, so the previous year is cut at the same month: 2018 is compared with "
      "Jan-Aug 2017, not with all of 2017."),
    m("Revenue Target", "2. Time intelligence", BRL, """
[Revenue PY] * 1.10""",
      "Phase 1 revenue target: previous year + 10%."),
    m("YoY Growth (period)", "2. Time intelligence", PCT, """
DIVIDE ( [Total Revenue] - [Revenue PY], [Revenue PY] )""",
      "Helper: growth of the filtered period versus the same period last year.", hidden=True),
    m("Revenue Growth YoY", "2. Time intelligence", PCT, """
VAR LatestYear = [Latest Data Year]
RETURN
    IF (
        ISCROSSFILTERED ( DimDate ),
        [YoY Growth (period)],
        CALCULATE ( [YoY Growth (period)], DimDate[Year] = LatestYear )
    )""",
      "KPI 11. Time intelligence. Revenue growth versus the same period of the previous year. With a year, "
      "month or chart axis it uses that period; with no date filter it shows the latest year "
      "(Jan-Aug 2018 vs Jan-Aug 2017), so the card is never a meaningless all-years figure."),
    m("Achievement (period)", "2. Time intelligence", PCT, """
DIVIDE ( [Total Revenue], [Revenue Target] )""",
      "Helper: revenue of the filtered period divided by its target.", hidden=True),
    m("Revenue Achievement Rate", "2. Time intelligence", PCT, """
VAR LatestYear = [Latest Data Year]
RETURN
    IF (
        ISCROSSFILTERED ( DimDate ),
        [Achievement (period)],
        CALCULATE ( [Achievement (period)], DimDate[Year] = LatestYear )
    )""",
      "KPI 4. Actual revenue divided by the target (previous year + 10%). 100% or more = target reached. "
      "Same period logic as Revenue Growth YoY."),
    m("Revenue YTD", "2. Time intelligence", BRL, """
TOTALYTD ( [Total Revenue], DimDate[FullDate] )""",
      "Time intelligence. Revenue from 1 January to the end of the period on the axis (cumulative line)."),
    m("Revenue MoM %", "2. Time intelligence", PCT, """
VAR PrevMonth = CALCULATE ( [Total Revenue], DATEADD ( DimDate[FullDate], -1, MONTH ) )
RETURN
    DIVIDE ( [Total Revenue] - PrevMonth, PrevMonth )""",
      "Time intelligence. Revenue change versus the previous month."),

    # ------------------------------------------------------------------ 3. Delivery
    m("On-Time Delivery Rate", "3. Delivery", PCT, f"""
DIVIDE (
    CALCULATE ( DISTINCTCOUNT ( {F}[OrderID] ), {F}[IsOnTime] = TRUE () ),
    CALCULATE ( DISTINCTCOUNT ( {F}[OrderID] ), NOT ISBLANK ( {F}[IsOnTime] ) )
)""",
      "KPI 5. Delivered orders that arrived on or before the estimated date, among delivered orders."),
    m("Average Delivery Time", "3. Delivery", DEC1, f"""
AVERAGEX ( VALUES ( {F}[OrderID] ), CALCULATE ( MAX ( {F}[DeliveryDays] ) ) )""",
      "KPI 6. Days from purchase to delivery, averaged per order (not per item, so big orders do not weigh more)."),
    m("Average Approval Hours", "3. Delivery", DEC1, f"""
AVERAGEX ( VALUES ( {F}[OrderID] ), CALCULATE ( MAX ( {F}[ApprovalHours] ) ) )""",
      "Hours from purchase to payment approval, per order."),
    m("Average Carrier Days", "3. Delivery", DEC1, f"""
AVERAGEX ( VALUES ( {F}[OrderID] ), CALCULATE ( MAX ( {F}[CarrierDays] ) ) )""",
      "Days from approval to hand-over to the carrier (seller preparation), per order."),
    m("Average Transport Days", "3. Delivery", DEC1, f"""
AVERAGEX ( VALUES ( {F}[OrderID] ), CALCULATE ( MAX ( {F}[TransportDays] ) ) )""",
      "Days from the carrier to the customer, per order."),
    m("Late Orders", "3. Delivery", INT, f"""
CALCULATE ( DISTINCTCOUNT ( {F}[OrderID] ), {F}[IsOnTime] = FALSE () )""",
      "Delivered orders that arrived after the estimated date."),

    # ------------------------------------------------------------------ 4. Satisfaction
    m("Average Review Score", "4. Satisfaction", DEC2, f"""
AVERAGEX ( VALUES ( {F}[OrderID] ), CALCULATE ( MAX ( {F}[ReviewScore] ) ) )""",
      "KPI 7. Score (1-5) of the latest review, averaged per order. Orders without review are ignored."),
    m("Failed Orders", "4. Satisfaction", INT, f"""
CALCULATE ( DISTINCTCOUNT ( {F}[OrderID] ), DimOrderStatus[IsFailed] = TRUE () )""",
      "Orders canceled or unavailable."),
    m("Order Cancellation Rate", "4. Satisfaction", PCT2, """
DIVIDE ( [Failed Orders], [Number of Orders] )""",
      "KPI 9. Canceled + unavailable orders among all orders."),

    # ------------------------------------------------------------------ 5. Geography
    m("Average Latitude", "5. Geography", "0.0000", """
AVERAGE ( DimGeography[Latitude] )""",
      "Centre of the selected places, used to position the map bubbles (no geocoding needed)."),
    m("Average Longitude", "5. Geography", "0.0000", """
AVERAGE ( DimGeography[Longitude] )""",
      "Centre of the selected places, used to position the map bubbles."),
    m("Selected State", "5. Geography", None, """
SELECTEDVALUE ( DimGeography[StateName], "All states" )""",
      "Name of the state shown on the State profile drill-through page."),
    m("Revenue Share", "5. Geography", PCT, """
DIVIDE ( [Total Revenue], CALCULATE ( [Total Revenue], REMOVEFILTERS ( DimGeography ) ) )""",
      "Share of the revenue made by the place on the row (state, region...)."),
]

# ------------------------------------------------------------------ 6. Targets and 7. Status colours
for kpi, (tname, value, fmt, op, _text) in TARGETS.items():
    MEASURES.append(m(tname, "6. Targets", fmt, str(value), f"Phase 1 target of {kpi} ({op} {value})."))

for kpi, (tname, value, fmt, op, _text) in TARGETS.items():
    MEASURES.append(m(f"Color {kpi}", "7. Status colours", None, f"""
VAR v = [{kpi}]
RETURN
    IF ( ISBLANK ( v ), "{NEUTRAL}", IF ( v {op} [{tname}], "{GOOD}", "{BAD}" ) )""",
                      f"Green when {kpi} meets its target, red otherwise. Drives the card colour.", hidden=True))

MEASURE_NAMES = {x[0] for x in MEASURES}
assert len(MEASURE_NAMES) == len(MEASURES), "duplicate measure name"
assert all(k in MEASURE_NAMES for k in KPI_ORDER)
