# Olist E-Commerce Business Intelligence Project

University BI project: star schema in SQL Server, ETL with SSIS, Power BI dashboards with DAX.

Dataset: Olist Brazilian E-Commerce (Kaggle), Sept 2016 - Oct 2018.

## Team
- Mouhanned Sghaier
- Tasnim Skhiri
- Moemen Azzi
- Haythem Ftirich

## Supervisor
- Dr. Sabrine Benzarti

## Structure
| Folder | Content |
|---|---|
| data_raw | Source CSVs (download instructions inside) |
| dw_design | Star schema diagram, SQL script, data dictionary, measure definitions |
| etl | SSIS solution, ETL report, backup / generation scripts |
| dashboard | Power BI project (.pbip), DAX list, page previews; .pbix and PDF export for the submission |
| report | Use case proposal, insights report |
| presentation | Final slides |

## Phase 2 — data warehouse and ETL (star schema)
**Star schema:** one fact table `dw.FactOrderItems` (grain: one order item; the 775 orders without items
have one row with `OrderItemID = 0`) and 7 dimensions, all linked directly to the fact: DimDate,
DimGeography, DimCustomer, DimSeller, DimProduct, DimOrderStatus, DimPaymentType. DimDate (4 dates) and
DimGeography (customer and seller location) are role-playing dimensions.

| Deliverable | File |
|---|---|
| Data profiling | `dw_design/data_profiling.md` (+ `03_profiling.sql` for SSMS) |
| Star schema diagram | `dw_design/star_schema.png`, `star_schema.pdf` |
| SQL scripts that create the warehouse | `dw_design/01`, `02`, `04`, `05` `*.sql` |
| Data dictionary | `dw_design/data_dictionary.xlsx` |
| Measure definitions (1 page) | `dw_design/measure_definitions.pdf` |
| SSIS solution | `etl/OlistETL.sln` (4 packages in `etl/OlistETL/`) |
| ETL report (2 pages) | `etl/ETL_report.pdf` |
| Loaded warehouse | generation scripts above + `OlistDW.bak` in the submission ZIP (not in git) |

`dw_design/model.py` is the single definition of every table: the SQL scripts (02, 04), the data dictionary,
the diagram and the SSIS destinations are generated from it (`python dw_design/build_design.py`,
`python etl/generator/build_packages.py`).

## Phase 3 — Power BI dashboard
Five pages on the star schema: **Executive Summary** (the 12 Phase 1 KPIs, green or red against their
target), **Sales & Customers** and **Delivery & Reviews** (deep dives: rankings, comparisons, trends),
**Geography** (Azure map, customer vs seller region, state ranking) and a **State Profile** drill-through
page. Navigation buttons and 4 slicers synced on every page. 55 DAX measures, including time intelligence
(SAMEPERIODLASTYEAR, TOTALYTD, DATEADD) and ratios with DIVIDE.

| Deliverable | File |
|---|---|
| Power BI report | `dashboard/OlistBI.pbip` (open in Power BI Desktop, *Save as* `.pbix` for the submission) |
| DAX measures with explanations | `dashboard/DAX_measures.md`, `DAX_measures.pdf` |
| PDF export of all pages | *File › Export › Export to PDF* in Power BI Desktop (steps in `dashboard/README.md`) |
| Page previews | `dashboard/preview/*.png` |

![Executive Summary](dashboard/preview/1_Executive.png)

## Reproduce
1. Download the 9 CSV files into `data_raw/` and copy them to `C:\Users\Public\olist_data\`.
2. SSMS: run `dw_design/01_create_database.sql`, `02_create_staging.sql`, `04_create_warehouse.sql`,
   `05_create_etl_views.sql`.
3. Visual Studio: open `etl/OlistETL.sln`, execute `00_Master.dtsx` (details in `etl/README.md`).
4. SSMS: `SELECT * FROM etl.vw_RowReconciliation;` — 17 lines, all OK.
5. Power BI Desktop: open `dashboard/OlistBI.pbip`, set the `server` parameter if it is not `localhost`,
   *Refresh* (details in `dashboard/README.md`).
