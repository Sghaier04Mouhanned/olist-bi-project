"""
make_dax_doc.py - the list of DAX measures with short explanations (Phase 3 deliverable).

Writes dashboard/DAX_measures.md (readable on GitHub) and dashboard/DAX_measures.pdf (to hand in),
both generated from measures.py, so the document is always the code that is in the model.
The "Used on" column is read from the report pages.
"""
import html
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from measures import KPI_ORDER, MEASURES, TARGETS  # noqa: E402

DASH = HERE.parent
PAGES = DASH / "OlistBI.Report" / "definition" / "pages"
PAGE_NAMES = {"Executive": "Executive", "Sales": "Sales", "Delivery": "Delivery", "Geography": "Geography",
              "StateProfile": "State profile"}
E = html.escape


def usage():
    used = {}
    for vf in PAGES.rglob("visual.json"):
        page = vf.parents[2].name
        for name in re.findall(r'"Measure": \{\s*"Expression": \{\s*"SourceRef": \{\s*"Entity": "_Measures"\s*\}\s*\},'
                               r'\s*"Property": "([^"]+)"', vf.read_text(encoding="utf-8")):
            used.setdefault(name, set()).add(page)
    order = list(PAGE_NAMES)
    return {k: ", ".join(PAGE_NAMES[p] for p in order if p in v) for k, v in used.items()}


def kind(name, dax):
    tags = []
    if name in KPI_ORDER:
        tags.append(f"KPI {KPI_ORDER.index(name) + 1}")
    if re.search(r"SAMEPERIODLASTYEAR|TOTALYTD|DATEADD", dax):
        tags.append("time intelligence")
    elif re.search(r"\[Revenue PY\]|\[Revenue Target\]|\(period\)\]", dax):
        tags.append("time intelligence (via Revenue PY)")
    if "DIVIDE" in dax:
        tags.append("ratio (DIVIDE)")
    if "USERELATIONSHIP" in dax:
        tags.append("inactive relationship")
    return ", ".join(tags)


def main():
    used = usage()
    folders = []
    for mm in MEASURES:
        if mm[1] not in folders:
            folders.append(mm[1])
    n_ti = sum(1 for mm in MEASURES if re.search(r"SAMEPERIODLASTYEAR|TOTALYTD|DATEADD", mm[3]))
    n_div = sum(1 for mm in MEASURES if "DIVIDE" in mm[3])

    # ------------------------------------------------------------------ markdown
    md = ["# DAX measures - Olist BI dashboard", "",
          f"All {len(MEASURES)} measures of the Power BI model `OlistBI.SemanticModel` (table `_Measures`), "
          "generated from `generator/measures.py`. They run on the Phase 2 star schema "
          "(`FactOrderItems` + 7 dimensions, `DimDate` marked as the date table).", "",
          f"Project requirements: at least 5 measures (**{len(MEASURES)}**), at least one time-intelligence "
          f"measure (**{n_ti}** call time-intelligence functions: Revenue PY with SAMEPERIODLASTYEAR, Revenue YTD "
          f"with TOTALYTD, Revenue MoM % with DATEADD; Revenue Growth YoY, Revenue Achievement Rate and Revenue "
          f"Target build on Revenue PY), at least one ratio with DIVIDE (**{n_div}**).", "",
          "## The 12 KPIs of Phase 1", "",
          "| # | KPI | Target (Phase 1) | Measure | Page |", "|---|---|---|---|---|"]
    for i, k in enumerate(KPI_ORDER, 1):
        tgt = TARGETS[k][4].replace("target ", "") if k in TARGETS else "growing"
        md.append(f"| {i} | {k} | {tgt} | `[{k}]` | {used.get(k, '')} |")
    md += ["", "Cards turn **green** when the KPI meets its target and **red** when it does not "
           "(measures in folder *7. Status colours*).", ""]
    for f in folders:
        md += [f"## {f}", ""]
        for name, folder, fmt, dax, desc, hidden in MEASURES:
            if folder != f:
                continue
            meta = " · ".join(x for x in [kind(name, dax), "hidden helper" if hidden else "",
                                          f"used on: {used[name]}" if name in used else ""] if x)
            md += [f"### {name}", "", desc, "", f"*{meta}*" if meta else "", "", "```dax",
                   f"{name} =", dax, "```", ""]
    (DASH / "DAX_measures.md").write_text("\n".join(md).replace("\n\n\n", "\n\n"), encoding="utf-8", newline="\n")

    # ------------------------------------------------------------------ pdf (A4, compact)
    rows = []
    for f in folders:
        rows.append(f'<tr class="f"><td colspan="3">{E(f)}</td></tr>')
        for name, folder, fmt, dax, desc, hidden in MEASURES:
            if folder != f:
                continue
            if folder == "7. Status colours" and name != "Color " + next(iter(TARGETS)):
                continue
            if folder == "6. Targets":
                continue
            t = kind(name, dax)
            rows.append(f'<tr><td class="n">{E(name)}{"<span>hidden helper</span>" if hidden else ""}'
                        f'{f"<em>{E(t)}</em>" if t else ""}</td><td><pre>{E(dax)}</pre></td>'
                        f'<td>{E(desc)}{"<br><b>Used on:</b> " + E(used[name]) if name in used else ""}</td></tr>')
            if folder == "7. Status colours":
                rows.append('<tr><td colspan="3" class="note">One colour measure per KPI with a target (10 in '
                            'total), same pattern. Targets (folder 6) are constants: ' +
                            ", ".join(f"{E(v[0])} = {v[1]}" for v in TARGETS.values()) + ".</td></tr>")
    doc = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>
@page {{ size: A4; margin: 12mm 11mm; }}
body {{ font-family: 'Segoe UI', 'Noto Sans', Arial, sans-serif; font-size: 8.4pt; color: #1F2A44; }}
h1 {{ font-size: 15pt; margin: 0 0 2px; color: #0F2747; }} .sub {{ color: #5B6478; margin: 0 0 8px; }}
table {{ border-collapse: collapse; width: 100%; }} td, th {{ border-bottom: 1px solid #E1E6EE; padding: 3px 5px; vertical-align: top; }}
th {{ background: #0F2747; color: #fff; text-align: left; }} tr {{ page-break-inside: avoid; }}
tr.f td {{ background: #EEF2F7; font-weight: 700; color: #0B6E4F; padding-top: 5px; }}
td.n {{ width: 19%; font-weight: 600; }} td.n span, td.n em {{ display: block; font-weight: 400; color: #5B6478; font-size: 7.4pt; }}
td.n em {{ color: #E4572E; font-style: normal; }} pre {{ margin: 0; font-family: Consolas, 'DejaVu Sans Mono', monospace; font-size: 7.2pt;
white-space: pre-wrap; }} td:nth-child(2) {{ width: 46%; }} td.note {{ color: #5B6478; font-style: italic; }}
.kpi td, .kpi th {{ padding: 2px 5px; }} .kpi {{ margin-bottom: 8px; }}
</style></head><body>
<h1>DAX measures &ndash; Olist BI dashboard (Phase 3)</h1>
<p class="sub">Tasnim Skhiri, Mouhanned Sghaier, Moemen Azzi, Haythem Ftirich &middot; supervised by Dr. Sabrine Benzarti &middot;
{len(MEASURES)} measures in the table <b>_Measures</b> of OlistBI.SemanticModel, on the Phase 2 star schema (DimDate marked as date table).
Requirements met: &ge; 5 measures, {n_ti} time-intelligence measures, {n_div} ratios with DIVIDE.</p>
<table class="kpi"><tr><th>#</th><th>Phase 1 KPI</th><th>Target</th><th>Shown on</th></tr>
{"".join(f"<tr><td>{j + 1}</td><td><b>{E(k)}</b></td><td>{E(TARGETS[k][4].replace('target ', '') if k in TARGETS else 'growing')}</td><td>{E(used.get(k, ''))}</td></tr>" for j, k in enumerate(KPI_ORDER))}
</table>
<table><tr><th>Measure</th><th>DAX</th><th>What it does</th></tr>{"".join(rows)}</table>
</body></html>"""
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "dax.html"
        src.write_text(doc, encoding="utf-8")
        chrome = next((c for c in ["/usr/bin/google-chrome", "msedge", "chrome"] if Path(c).exists()), "google-chrome")
        subprocess.run([chrome, "--headless", "--disable-gpu", "--no-pdf-header-footer",
                        f"--print-to-pdf={DASH / 'DAX_measures.pdf'}", src.as_uri()],
                       check=True, capture_output=True, timeout=120)
    print(f"DAX document: {len(MEASURES)} measures -> DAX_measures.md, DAX_measures.pdf")


if __name__ == "__main__":
    main()
