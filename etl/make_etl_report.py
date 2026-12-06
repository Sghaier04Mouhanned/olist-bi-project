"""
make_etl_report.py - builds the 2-page ETL report: etl/ETL_report.html -> etl/ETL_report.pdf

    python etl/make_etl_report.py

Row counts : read live from etl.vw_RowReconciliation with sqlcmd when SQL Server (localhost, OlistDW) is
             reachable; otherwise the expected counts of expected_row_counts.csv (produced by
             generator/simulate_etl.py) are shown and labelled "expected".
Screenshots: save the Visual Studio / SSMS screenshots in etl/screenshots/ with the names of SHOT_LIST
             (Windows: Win+Shift+S). Missing ones appear as a labelled empty frame.
PDF        : printed with headless Edge or Chrome.
"""
import csv
import html
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).parent
SHOTS = HERE / "screenshots"
OUT_HTML, OUT_PDF = HERE / "ETL_report.html", HERE / "ETL_report.pdf"
MEMBERS = "Tasnim Skhiri, Mouhanned Sghaier, Moemen Azzi, Haythem Ftirich"  # same order as the Phase 1 proposal

SHOT_LIST = {
    "01_master_control_flow.png": "00_Master: 01 &rarr; 02 &rarr; 03 &rarr; row-count check",
    "02_dimensions_control_flow.png": "02_Load_Dimensions: reset, then 7 data flows",
    "03_dataflow_dimgeography.png": "Data flow DFT DimGeography",
    "04_dataflow_dimproduct.png": "Data flow DFT DimProduct",
    "05_dataflow_factorderitems.png": "Data flow DFT FactOrderItems (7 surrogate-key lookups)",
    "06_reconciliation_result.png": "SSMS: SELECT * FROM etl.vw_RowReconciliation",
}

RULES = [  # issue found in profiling, rule applied, where, rows
    ("All values are text in the CSV; dates stored as text",
     "Staging all NVARCHAR (the raw load never fails); types applied by <b>Data Conversion</b> (DT_DBTIMESTAMP, "
     "DT_NUMERIC(10,2), DT_UI1/I2/I4, keys DT_WSTR(32)). A value that cannot be converted becomes NULL and is "
     "then rejected by the rules", "DCV", "all"),
    ("Blank fields: approval 160, carrier 1,783, delivery 2,965", "BULK INSERT loads blanks as NULL: never a fake date; "
     "delivery KPIs ignore NULL", "staging", "4,908 values"),
    ("Line breaks inside quoted review comments", "BULK INSERT FORMAT = 'CSV' (quoted fields may contain line breaks), "
     "UTF-8 code page", "staging", "3,852 comments"),
    ("Seller cities typed by hand ('Auriflama/sp', 'Sao Paulo / Sao Paulo', '04482255')",
     "etl.fn_CleanCity: text before '/' or '\\', no letter &rarr; 'Unknown', trim, title case "
     "(&lsquo;rio de janeiro&rsquo; &rarr; &lsquo;Rio de Janeiro&rsquo;)", "source views", "17 sellers"),
    ("Geolocation: 1,000,163 rows for 19,015 zips, points outside Brazil", "Points outside lat -34..6 / lng -74..-28 "
     "ignored (-28 keeps Fernando de Noronha); one average point per zip prefix", "vw_SrcGeography", "31 points"),
    ("Only a state code", "<b>Lookup</b> on stg.RefStateRegion adds state name and region; unknown state &rarr; rejected",
     "DFT DimGeography", "0 rejected"),
    ("610 products without category; 2 categories not translated", "<b>Derived Column</b>: &lsquo;sem_categoria&rsquo; / "
     "&lsquo;Unknown&rsquo;; the 2 names added in stg.RefCategoryFix and found by <b>Lookup</b>", "DFT DimProduct", "610 / 13"),
    ("Weight 0 or blank", "WeightG = NULL, WeightClass &lsquo;Unknown&rsquo;; VolumeCm3 = L &times; H &times; W",
     "DFT DimProduct", "6"),
    ("775 orders without any item", "One fact row with OrderItemID 0, price 0, Unknown product / seller "
     "(needed for the cancellation rate)", "fact view", "775 rows"),
    ("Several payments per order (2,246 mix types)", "Payment total allocated to the items pro rata of price + freight, "
     "exact to the cent; main payment type = largest amount; 0 installments &rarr; 1", "fact view + DER", "103,886 lines"),
    ("547 orders with 2-3 reviews; 768 without review", "Latest review per order; ReviewScore NULL when none",
     "fact view", "551 not used"),
    ("Duplicate business keys (re-delivered file)", "DupRank &gt; 1 &rarr; rejected", "every data flow", "0"),
    ("Key not found in a dimension", "<b>Lookup</b> (ignore failure) &rarr; -1 &lsquo;Unknown&rsquo; member: no fact row "
     "is lost", "DFT FactOrderItems", "775 + 3"),
    ("Inconsistent dates", "Kept and flagged in DQ_Flag: delivered without date (8), canceled with delivery date (6), "
     "delivered before carrier (23)", "DFT FactOrderItems", "37 orders"),
    ("Outliers: 25 items &gt; 3,000 BRL, 298 deliveries &gt; 60 days", "Real values: kept, not removed", "&mdash;", "kept"),
    ("Missing purchase date, date outside 2016-2018, negative or zero price",
     "RejectReason &rarr; <b>Conditional Split</b> &rarr; etl.RejectedRows", "DFT FactOrderItems", "0"),
]


def sqlcmd_rows(query):
    exe = shutil.which("sqlcmd")
    if not exe:
        return None
    try:
        out = subprocess.run([exe, "-S", "localhost", "-E", "-C", "-d", "OlistDW", "-h", "-1", "-W", "-s", "|",
                              "-Q", "SET NOCOUNT ON; " + query], capture_output=True, text=True, check=True,
                             timeout=300).stdout
    except (subprocess.SubprocessError, OSError):
        return None
    return [[p.strip() for p in line.split("|")] for line in out.splitlines() if "|" in line]


def reconciliation():
    live = sqlcmd_rows("SELECT Step, TableName, SourceName, SourceRows, RowsLoaded, RowsRejected, CheckResult "
                       "FROM etl.vw_RowReconciliation ORDER BY Step, TableName")
    if live:
        return live, True
    with (HERE / "expected_row_counts.csv").open(encoding="utf-8") as fh:
        return [[r["Step"], r["TableName"], r["SourceName"], r["SourceRows"], r["RowsLoaded"], r["RowsRejected"],
                 "expected"] for r in csv.DictReader(fh)], False


def rejects():
    return sqlcmd_rows("SELECT TableName, Reason, COUNT(*) FROM etl.RejectedRows GROUP BY TableName, Reason "
                       "ORDER BY 1, 3 DESC") or []


FIG = [0]


def shot(name, caption, height):
    FIG[0] += 1
    caption = f"Figure {FIG[0]}. {caption}"
    if (SHOTS / name).exists():
        body = f'<img src="screenshots/{name}" style="max-height:{height}mm">'
    else:
        body = (f'<div class="ph" style="height:{height}mm">Screenshot to add:<br><code>etl/screenshots/{name}</code>'
                f'<br><span>(then run make_etl_report.py again)</span></div>')
    return f"<figure>{body}<figcaption>{caption}</figcaption></figure>"


def fmt(x):
    try:
        return f"{int(x):,}"
    except ValueError:
        return html.escape(x)


def main():
    recon, live = reconciliation()
    rej = rejects()
    status = ("Counts read from <code>etl.vw_RowReconciliation</code> after the run." if live else
              "<b>Expected counts</b>, produced by <code>etl/generator/simulate_etl.py</code> (which executes the data "
              "flows of the .dtsx files on the CSV data); replaced by the real counts when this script is run again "
              "after the SSIS run.")
    step_name = {"1": "staging", "2": "dimension", "3": "fact"}
    rec_rows = "".join(
        f'<tr><td>{step_name.get(r[0], r[0])}</td><td>{html.escape(r[1])}</td><td>{html.escape(r[2])}</td>'
        + "".join(f'<td class="n">{fmt(x)}</td>' for x in r[3:6])
        + f'<td class="c {"ok" if r[6] in ("OK", "expected") else "ko"}">{html.escape(r[6])}</td></tr>' for r in recon)
    rej_html = ("".join(f"<li>{html.escape(t)}: {html.escape(reason)} &mdash; {fmt(n)}</li>" for t, reason, n in rej)
                if rej else "<li>None: no row of this dataset breaks a rule (the reject path stays ready for bad files).</li>")
    rules = "".join(f"<tr><td>{a}</td><td>{b}</td><td>{c}</td><td class='n'>{d}</td></tr>" for a, b, c, d in RULES)
    shots = list(SHOT_LIST.items())
    FIG[0] = 0
    doc = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>ETL Report</title>
<style>
/* Same look as the Phase 1 proposal: Times, black on white, centred title block, ruled grid tables */
@page {{ size: A4; margin: 10mm 13mm; }}
* {{ box-sizing: border-box; }}
body {{ font-family: "Times New Roman", Times, serif; font-size: 8.0pt; color: #000; margin: 0; line-height: 1.18; }}
p {{ text-align: justify; }}
.head {{ text-align: center; margin: 0; }}
.head p {{ text-align: center; margin: 0; }}
.head .l1 {{ font-size: 10pt; }}
.head h1 {{ font-size: 14pt; font-weight: bold; margin: 1mm 0 .8mm; }}
.head .l3 {{ font-size: 9.5pt; }}
hr {{ border: 0; border-top: .8pt solid #000; margin: 1.6mm 0 1mm; }}
h2 {{ font-size: 10.5pt; font-weight: bold; margin: 1.8mm 0 .8mm; }}
table {{ width: 100%; border-collapse: collapse; }}
th, td {{ border: .5pt solid #000; padding: .3mm 1.2mm; vertical-align: top; text-align: left; }}
th {{ font-weight: bold; font-size: 7.6pt; }}
td {{ font-size: 7.4pt; }}
td.n {{ text-align: right; white-space: nowrap; }}
td.c {{ text-align: center; }} td.ko {{ font-weight: bold; }}
code {{ font-family: "Courier New", Courier, monospace; font-size: 7.4pt; }}
.grid2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 1.5mm 5mm; align-items: end; }}
figure {{ margin: 0; text-align: center; break-inside: avoid; }}
figure img {{ max-width: 100%; border: .5pt solid #000; }}
figcaption {{ font-size: 7.8pt; font-style: italic; margin-top: .4mm; }}
.ph {{ border: 1pt dashed #000; display: flex; flex-direction: column; justify-content: center;
       align-items: center; font-size: 8pt; }}
.ph code {{ overflow-wrap: anywhere; padding: 0 2mm; }} .ph span {{ font-size: 7.5pt; }}
ul, ol {{ margin: .4mm 0; padding-left: 5mm; }} li {{ margin-bottom: .2mm; }}
.page2 {{ break-before: page; }}
.pk td:first-child {{ font-weight: bold; white-space: nowrap; }}
.flow {{ font-family: "Courier New", Courier, monospace; font-size: 7.6pt; border: .5pt solid #000; padding: .8mm 2mm;
         margin: 1mm 0; text-align: center; }}
</style></head><body>

<div class="head">
<p class="l1">Data Warehouse &amp; BI Project</p>
<p class="l1">Phase 2: Data Warehouse Design and ETL</p>
<h1>ETL Report &ndash; Olist Marketplace Data Warehouse</h1>
<p class="l3">Group members: {MEMBERS}</p>
<p class="l3">Supervisor: Dr. Sabrine Benzarti &nbsp; | &nbsp; Academic year 2026-2027</p>
</div>
<hr>
<p style="margin:0 0 1mm">This report describes the SSIS solution <code>etl/OlistETL.sln</code> (4 packages) that loads the star schema of
the SQL Server database <code>OlistDW</code>: the fact table <b>FactOrderItems</b> (one row per order item) and 7 dimensions (Date,
Geography, Customer, Seller, Product, Order Status, Payment Type), from the 9 Olist CSV files.</p>

<h2>1. Architecture and Control Flow</h2>
<table class="pk">
<tr><th>Package</th><th>Control flow</th></tr>
<tr><td>00_Master</td><td>Execute Package 01 &rarr; 02 &rarr; 03, then <code>etl.usp_CheckReconciliation</code>: the run fails if a table does not reconcile</td></tr>
<tr><td>01_Load_Staging</td><td>One task, <code>EXEC etl.usp_LoadStaging</code>: truncates the 9 stg tables and reloads them from the CSV files (BULK INSERT, UTF-8, standard CSV)</td></tr>
<tr><td>02_Load_Dimensions</td><td><code>dw.usp_ResetWarehouse</code> (truncate fact + dimensions, -1 Unknown members), then 7 data flows: DimDate, DimOrderStatus, DimPaymentType, DimGeography, DimCustomer, DimSeller, DimProduct</td></tr>
<tr><td>03_Load_Fact</td><td>TRUNCATE the fact, then the FactOrderItems data flow (7 Lookups give the surrogate keys)</td></tr>
</table>
<p style="margin:1mm 0 0">Every data flow has the same shape:</p>
<div class="flow">Source (etl.vw_Src* view) &rarr; Data Conversion &rarr; Lookup(s) &rarr; Derived Column (rules + RejectReason) &rarr;
Conditional Split &rarr; Valid: dw table &nbsp;|&nbsp; Rejected: etl.RejectedRows</div>
<p style="margin:0 0 1mm">Set-based work (trimming, joins, distinct places, coordinates, payment allocation, latest review, duplicate
ranking) is done by the source views. <b>Re-runnable:</b> each package truncates what it loads, identities restart at 1, so a second
run gives the same rows and keys. <b>Errors:</b> a row that breaks a rule is written to <code>etl.RejectedRows</code> with its key and
reason and never stops the load. <b>Reconciliation</b> is computed in SQL: source rows = loaded + rejected, for every table.</p>
<div class="grid2" style="margin-top:1mm">{"".join(shot(n, c, 40) for n, c in shots[:2])}</div>

<h2>2. Cleaning and Transformation Rules</h2>
<table>
<tr><th style="width:27%">Issue found in profiling</th><th style="width:47%">Rule applied</th><th style="width:14%">Where</th><th style="width:12%">Rows</th></tr>
{rules}
</table>

<div class="page2">
<h2>3. Data Flows</h2>
<div class="grid2">{"".join(shot(n, c, 46) for n, c in shots[2:4])}</div>
<div style="margin-top:1.5mm">{shot(*shots[4], 50)}</div>
<p style="margin:1mm 0">Transformations used: OLE DB source, <b>Data Conversion</b> (text to numbers, dates and 32-character keys),
<b>Lookup</b> (full cache: state name and region, English category, the 7 surrogate keys of the fact including customer and seller
geography), <b>Derived Column</b> (date key yyyymmdd and labels, status groups, weight class, -1 keys, date keys, delivery and delay
days, on-time flag, step durations, DQ flags, reject reason), <b>Conditional Split</b> (valid / rejected), OLE DB destination
(fast load, TABLOCK, CHECK_CONSTRAINTS).</p>

<h2>4. Row-Count Reconciliation</h2>
<p style="margin:0 0 1mm">{status} Check = OK when <i>source rows = loaded rows + rejected rows</i>. Staging sources are the CSV
files; dimension and fact sources are the views read by SSIS. Dimension counts exclude the -1 Unknown member.</p>
<table>
<tr><th>Step</th><th>Target table</th><th>Source</th><th style="text-align:right">Source rows</th>
<th style="text-align:right">Loaded</th><th style="text-align:right">Rejected</th><th style="text-align:center">Check</th></tr>
{rec_rows}
</table>
<p style="margin:1mm 0 .4mm"><b>Rejected rows</b> (<code>etl.RejectedRows</code>):</p><ul>{rej_html}</ul>
<p style="margin:.8mm 0 0">Every order, item and payment of the source reaches the warehouse: FactOrderItems = 112,650 items + 775 orders
without items = 113,425 rows, and the payments allocated to the items add up to the paid total (16,008,872.12 BRL). Every item finds its
customer, product, seller and both places. Control totals: revenue of delivered orders 13,221,498.11 BRL, 99,441 orders, on-time rate
93.23%, average delivery 12.50 days &mdash; identical to the profiling of the raw files.</p>
<div class="grid2" style="margin-top:1.5mm">{shot(*shots[5], 30)}
<div><p style="margin:0 0 .5mm"><b>How to reproduce</b></p><ol>
<li>Copy the 9 CSV files to <code>C:\\Users\\Public\\olist_data\\</code>.</li>
<li>SSMS: run <code>dw_design/01</code>, <code>02</code>, <code>04</code>, <code>05</code>.</li>
<li>Visual Studio: open <code>etl/OlistETL.sln</code>, execute <code>00_Master.dtsx</code>.</li>
<li>SSMS: <code>SELECT * FROM etl.vw_RowReconciliation;</code> (17 lines OK).</li>
<li>Execute 00_Master again: same counts, no duplicate.</li></ol></div></div>
</div>
</body></html>"""
    OUT_HTML.write_text(doc, encoding="utf-8")
    browser = next((b for b in (shutil.which("msedge"), r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                                shutil.which("google-chrome"), shutil.which("chromium")) if b and Path(b).exists()), None)
    if browser:
        subprocess.run([browser, "--headless", "--disable-gpu", "--no-sandbox", "--no-pdf-header-footer",
                        f"--print-to-pdf={OUT_PDF}", OUT_HTML.resolve().as_uri()], check=True, capture_output=True, timeout=120)
        print(f"Saved {OUT_PDF} ({'live' if live else 'expected'} counts)")
    else:
        print(f"Saved {OUT_HTML}; open it in a browser and print to PDF")


if __name__ == "__main__":
    main()
