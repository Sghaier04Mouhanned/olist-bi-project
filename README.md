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
| data_raw | Source CSVs (download instructions inside; the files are in the submission ZIP, not in git) |
| dw_design | Data profiling, star schema diagram, SQL scripts, data dictionary, measure definitions |
| etl | SSIS solution, ETL report (the database backup `OlistDW.bak` is in the submission ZIP) |
| dashboard | Power BI report (.pbix), PDF export of all pages, DAX measures list |
| report | Use case proposal, insights report |
| presentation | Final slides |

## Phase 1 - Use case
| Deliverable | File |
|---|---|
| Use case proposal | `report/Use-Case-1-BI-project.pdf` |

## Phase 2 - Data warehouse and ETL
**Star schema:** one fact table `dw.FactOrderItems` (grain: one order item; the 775 orders without items
have one row with `OrderItemID = 0`) and 7 dimensions, all linked directly to the fact: DimDate,
DimGeography, DimCustomer, DimSeller, DimProduct, DimOrderStatus, DimPaymentType. DimDate (4 dates) and
DimGeography (customer and seller location) are role-playing dimensions.

| Deliverable | File |
|---|---|
| Data profiling | `dw_design/data_profiling.md`, `dw_design/03_profiling.sql` |
| Star schema diagram | `dw_design/star_schema.png`, `dw_design/star_schema.pdf` |
| SQL scripts that create the warehouse | `dw_design/01`, `02`, `04`, `05` `*.sql` |
| Data dictionary | `dw_design/data_dictionary.xlsx` |
| Measure definitions (1 page) | `dw_design/measure_definitions.pdf` |
| SSIS solution | `etl/OlistETL.sln` (4 packages in `etl/OlistETL/`) |
| ETL report (2 pages) | `etl/ETL_report.pdf` |
| Loaded warehouse | SQL scripts above + `OlistDW.bak` in the submission ZIP |

## Phase 3 - Power BI dashboard
Five pages on the star schema: **Executive Summary** (the 12 Phase 1 KPIs, green or red against their
target), **Sales & Customers** and **Delivery & Reviews** (deep dives: rankings, comparisons, trends),
**Geography** (map, customer vs seller region, state ranking) and a **State Profile** drill-through
page. Navigation buttons and 4 slicers synced on every page. 55 DAX measures, including time intelligence
(SAMEPERIODLASTYEAR, TOTALYTD, DATEADD) and ratios with DIVIDE.

| Deliverable | File |
|---|---|
| Power BI report | `dashboard/OlistBI.pbix` |
| PDF export of all pages | `dashboard/OlistBI.pdf` |
| DAX measures with explanations | `dashboard/DAX_measures.pdf` |

## Phase 4 - Insights and presentation
| Deliverable | File |
|---|---|
| Insights report | `report/` |
| Final slides | `presentation/` |

## Reproduce
1. Download the 9 CSV files into `data_raw/` and copy them to `C:\Users\Public\olist_data\`.
2. SSMS: run `dw_design/01_create_database.sql`, `02_create_staging.sql`, `04_create_warehouse.sql`,
   `05_create_etl_views.sql`.
3. Visual Studio 2026 (SSIS extension): open `etl/OlistETL.sln`, execute `00_Master.dtsx`.
4. SSMS: `SELECT * FROM etl.vw_RowReconciliation;` - 17 lines, all OK.
5. Power BI Desktop: open `dashboard/OlistBI.pbix` and click *Refresh*.
