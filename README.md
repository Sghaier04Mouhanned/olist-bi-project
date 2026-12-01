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
| dashboard | Power BI .pbix, PDF export, DAX list |
| report | Use case proposal, insights report |
| presentation | Final slides |

## Reproduce
1. Download the data into `data_raw/`.
2. Run the SQL script in `dw_design/` to create database `OlistDW` (schemas `stg`, `dw`).
3. Run the SSIS solution in `etl/`.
4. Open the .pbix in `dashboard/`.
