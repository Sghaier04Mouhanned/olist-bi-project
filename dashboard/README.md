# Phase 3 — Power BI dashboard

Power BI report on the Phase 2 star schema (`OlistDW`). It shows the **12 KPIs of the Phase 1 proposal**,
each one green or red against its Phase 1 target, plus the breakdowns that explain them.

![Executive Summary](preview/1_Executive.png)

## Pages

| Page | What it shows | Visuals |
|---|---|---|
| **1. Executive Summary** | The 12 KPI cards (green = target met, red = not met), monthly revenue against the previous year and the target (PY + 10%), orders by customer region | 12 cards, line chart, donut |
| **2. Sales & Customers** | Revenue month by month, year against year; product categories ranked by revenue; orders by hour of purchase; revenue by payment type; seller ranking | 5 cards, clustered columns, bar, columns, donut, table |
| **3. Delivery & Reviews** | On-time delivery gauge against the 92% target; delivery time and review score by month; review score distribution; slowest states; where the delivery time goes (seller vs carrier); freight ratio by product weight | 5 cards, gauge, line (2 axes), columns, bar, clustered columns |
| **4. Geography** | Azure map of Brazil (bubble = revenue of the state, tooltip = orders, AOV, on-time, delivery days, review); revenue by region where customers buy vs where sellers ship from; state ranking | map, clustered bars, table |
| **5. State Profile** | **Drill-through** page: right-click a state on the map, the table or the "slowest states" chart › *Drill through* › *State Profile*. KPIs, monthly revenue + YTD and top categories of that state; *Back* button | 7 cards, line, bar |

On every main page: the same header with **navigation buttons**, the same **4 slicers** (Year, Customer
region, Product category, Payment type) **synced across all pages**, and a *Clear all filters* button.
Theme: `Olist Brazil` (navy, emerald, gold; rounded cards with a soft shadow; one accent colour per
topic: blue = sales, coral = growth, green = delivery, gold = satisfaction).

Previews of all pages, drawn with the real figures: [`preview/`](preview/). They are a design preview;
the real report is the one you open in Power BI Desktop.

## Open it in Power BI Desktop

You need Power BI Desktop (a 2025 or 2026 version) and SQL Server with `OlistDW` loaded (Phase 2).

1. Pull the repository, then open **`dashboard/OlistBI.pbip`** in Power BI Desktop (double-click it, or
   *File › Open* and choose the `.pbip`). It is a Power BI Project: the same report as a `.pbix`, stored
   as text files so Git can track it.
2. If your SQL Server instance is not `localhost` (for example `.\SQLEXPRESS` or `DESKTOP-XXXX\SQLEXPRESS`):
   *Home › Transform data › Edit parameters* › set **server**, then *Close & Apply*.
3. *Home › Refresh*. When asked for credentials choose **Windows › Use my current credentials**. If it
   complains about encryption, accept the unencrypted connection (local server).
4. Check the cards of the Executive Summary with no slicer selected: they must show the values of
   [`expected_values.json`](expected_values.json) (R$ 13.22M, 99.44K orders, AOV R$ 137.04, on-time 93.2%,
   ...). Same numbers = warehouse, model and DAX agree.
5. **Deliverable .pbix:** *File › Save as* › file type **Power BI file (*.pbix)** › `OlistBI.pbix`.
6. **Deliverable PDF:** *File › Export › Export to PDF*. Hidden pages are not exported: to include the
   State Profile, right-click its tab › *Unhide page* first (hide it again afterwards).

In Power BI Desktop the navigation buttons need **Ctrl + click**; in reading view and in the Power BI
service a simple click works. If the map stays empty: *File › Options and settings › Options › Security ›
Map and Filled Map visuals* must be allowed (or ask the organisation admin to allow Azure Maps).

## DAX measures

All 55 measures are in the table `_Measures`, sorted in display folders (1. Sales, 2. Time intelligence,
3. Delivery, 4. Satisfaction, 5. Geography, 6. Targets, 7. Status colours). Full list with the DAX and an
explanation of each one: **[`DAX_measures.md`](DAX_measures.md)** / `DAX_measures.pdf` (deliverable).

- Time intelligence: `Revenue PY` (SAMEPERIODLASTYEAR), `Revenue YTD` (TOTALYTD), `Revenue MoM %` (DATEADD),
  and the KPIs built on them: `Revenue Growth YoY`, `Revenue Achievement Rate`
- Ratios with DIVIDE: AOV, freight ratio, on-time rate, cancellation rate, repeat customer rate, ...
- Inactive relationship: `Revenue by Seller Region` (USERELATIONSHIP on SellerGeographyKey)

The data stops in August 2018, so `Revenue PY` cuts the previous year at the same month: 2018 is compared
with Jan–Aug 2017 (+141.1%), not with all of 2017. With no date selected, the YoY and achievement cards
show the latest year; with a year selected, that year.

## Model

`OlistBI.SemanticModel` imports the 8 tables of the `dw` schema. Relationships follow the star schema:
`FactOrderItems` to each dimension, many-to-one, single direction. Role-playing dimensions: `DimDate`
(PurchaseDateKey active; ApprovedDateKey, DeliveredDateKey, EstimatedDateKey inactive) and `DimGeography`
(CustomerGeographyKey active, SellerGeographyKey inactive). `DimDate` is marked as the date table on
`FullDate`. Keys and raw fact columns are hidden so the report is built on measures (implicit measures are
turned off). Hierarchies: Calendar (Year › Quarter › Month › Day), Geography (Region › State › City › Zip).

## Files

| File | Content |
|---|---|
| `OlistBI.pbip` | Open this in Power BI Desktop |
| `OlistBI.SemanticModel/` | The model in TMDL (tables, relationships, measures, SQL Server parameters) |
| `OlistBI.Report/` | The report in PBIR (one folder per page, one `visual.json` per visual, theme) |
| `DAX_measures.md`, `.pdf` | List of the DAX measures with explanations |
| `expected_values.json` | KPI values the dashboard must show after the refresh |
| `preview/` | Preview of each page with the real figures |
| `generator/` | Python scripts that generate all of the above |

## Regenerate (optional)

The project files are generated, like the Phase 2 SQL and SSIS packages, so the model always matches
`dw_design/model.py`:

```
cd dashboard/generator
python build_semantic_model.py      # TMDL model from dw_design/model.py + measures.py
python build_report.py              # PBIR pages, theme, navigation, slicers
python validate_pbip.py             # model <-> report <-> DAX checks (add --schemas for Microsoft's JSON schemas)
python make_dax_doc.py              # DAX_measures.md / .pdf
python preview_data.py ../../data_raw && python render_preview.py ../../data_raw   # expected values + previews
```

Once someone has edited the report in Power BI Desktop and committed it, do **not** run `build_report.py`
again: it would replace those edits. From then on Power BI Desktop is the editor and Git keeps the history.
