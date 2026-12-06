# etl — SSIS solution, ETL report, generation scripts

| Item | Content |
|---|---|
| `OlistETL.sln`, `OlistETL/` | SSIS project, 4 packages |
| `ETL_report.pdf` (+ `.html`) | 2-page ETL report: control / data flows, cleaning rules, row-count reconciliation |
| `make_etl_report.py` | Rebuilds the report (real counts through `sqlcmd`, screenshots from `screenshots/`) |
| `expected_row_counts.csv` | Row counts the ETL must produce (from `generator/simulate_etl.py`) |
| `generator/` | Python that writes the `.dtsx` files, checks them and simulates them on the data |

## The 4 packages

| Package | What it does |
|---|---|
| `00_Master.dtsx` | Runs 01 → 02 → 03, then `etl.usp_CheckReconciliation` (fails if a table does not reconcile) |
| `01_Load_Staging.dtsx` | **One task**: `EXEC etl.usp_LoadStaging` — empties the 9 `stg` tables and reloads them from the CSV files (BULK INSERT) |
| `02_Load_Dimensions.dtsx` | `dw.usp_ResetWarehouse` (truncate), then **one data flow per dimension**: DimDate, DimOrderStatus, DimPaymentType, DimGeography, DimCustomer, DimSeller, DimProduct |
| `03_Load_Fact.dtsx` | Truncates `dw.FactOrderItems`, then **one data flow** that loads it |

Every data flow has the same shape (top to bottom in Visual Studio):

```
Source (etl.vw_Src... view)
  → Data Conversion        text → numbers, dates, 32-character keys
  → Lookup(s)              state & region, English category, surrogate keys of the dimensions
  → Derived Column         business rules + RejectReason (NULL when the row is valid)
  → Conditional Split      Valid / Rejected
      → Valid    → OLE DB Destination (dw table)
      → Rejected → OLE DB Destination (etl.RejectedRows, with the reason)
```
DimDate, DimOrderStatus and DimPaymentType are even shorter: Source → Derived Column → Destination.
No variables, no parameters: the row-count check is done afterwards in SQL (`etl.vw_RowReconciliation`).

## Run it

1. **Data** — copy the 9 CSV files to `C:\Users\Public\olist_data\`
   (SQL Server reads them itself, so use a folder its service account can read; another folder:
   change the default of `@Folder` in `dw_design/02_create_staging.sql`).
2. **SSMS** — run, in this order: `dw_design/01_create_database.sql`, `02_create_staging.sql`,
   `04_create_warehouse.sql`, `05_create_etl_views.sql`.
3. **Visual Studio Community** (with the *SQL Server Integration Services Projects 2022+* extension) —
   open `etl/OlistETL.sln`, in Solution Explorer expand *SSIS Packages*, right-click
   `00_Master.dtsx` → *Execute Package*.
4. **Check** in SSMS:
   ```sql
   SELECT * FROM etl.vw_RowReconciliation;   -- 17 lines, CheckResult = OK
   SELECT * FROM etl.RejectedRows;           -- empty with this dataset
   ```
5. **Re-run test** — execute `00_Master.dtsx` again: same counts and keys, no duplicate.
6. **Report** — save the 6 screenshots below in `etl/screenshots/`, then run `python etl/make_etl_report.py`.
7. **Backup** for the submission ZIP (not in git): SSMS → OlistDW → Tasks → Back Up… → `OlistDW.bak`.

### To look at a data flow
Double-click `02_Load_Dimensions.dtsx` → double-click a box such as *DFT DimGeography*.
For the fact: `03_Load_Fact.dtsx` → *DFT FactOrderItems*. Double-click a component to see its settings.
If boxes overlap: *Format → Auto Layout → Diagram*, then save.

### Screenshots (`etl/screenshots/`)

| File | What to capture |
|---|---|
| `01_master_control_flow.png` | Control Flow of 00_Master after a successful run (green ticks) |
| `02_dimensions_control_flow.png` | Control Flow of 02_Load_Dimensions after the run |
| `03_dataflow_dimgeography.png` | Data Flow *DFT DimGeography* after the run (row counts on the arrows) |
| `04_dataflow_dimproduct.png` | Data Flow *DFT DimProduct* after the run |
| `05_dataflow_factorderitems.png` | Data Flow *DFT FactOrderItems* after the run |
| `06_reconciliation_result.png` | SSMS result of `SELECT * FROM etl.vw_RowReconciliation` |

## Expected result

| Table | Source rows | Loaded | Rejected |
|---|---:|---:|---:|
| 9 staging tables | 1,550,922 | 1,550,922 | 0 |
| DimDate / DimOrderStatus / DimPaymentType | 1,096 / 8 / 5 | same | 0 |
| DimGeography | 15,235 | 15,235 | 0 |
| DimCustomer / DimSeller / DimProduct | 99,441 / 3,095 / 32,951 | same | 0 |
| FactOrderItems | 113,425 | 113,425 | 0 |

## How the packages were checked before running on SQL Server

- `generator/validate_packages.py` — structure: every column reference, path and connection resolves.
- `generator/simulate_etl.py` — executes the data flows of 02 and 03 on the real CSV data (SSIS expressions
  evaluated with SSIS rules, conversions, case-sensitive lookups), then checks NOT NULL, primary keys, unique
  business keys, foreign keys and the reconciliation. Result: the counts above, no error.

## If something does not work

| Symptom | Fix |
|---|---|
| The project does not open | *File → New → Integration Services Project*, right-click *SSIS Packages* → *Add Existing Package*, add the 4 `.dtsx` of `etl/OlistETL/` |
| `Cannot bulk load ... Access is denied` / file not found | The CSV files must be in a folder SQL Server can read (`C:\Users\Public\olist_data\`), with their original names |
| `Incorrect syntax near 'FORMAT'` | BULK INSERT `FORMAT = 'CSV'` needs SQL Server 2017 or later |
| Connection fails | Variable `ServerName` (default `localhost`) in each package: e.g. `localhost\SQLEXPRESS`. Provider `MSOLEDBSQL19` (Microsoft OLE DB Driver 19 for SQL Server, installed with SSMS 19+ / SQL Server 2022+; free download if missing). The legacy `SQLOLEDB.1` cannot connect to SQL Server 2022/2025 |
| `VS_NEEDSNEWMETADATA` on a component | A table or view changed after generation: double-click the component, *OK*, save |
| Change a package | Edit it in Visual Studio, or change `generator/build_packages.py` and run `build_packages.py`, `validate_packages.py`, `simulate_etl.py` (regenerating overwrites manual edits) |
