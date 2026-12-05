"""
build_semantic_model.py - writes the Power BI semantic model OlistBI.SemanticModel in TMDL.

Tables and columns come from dw_design/model.py (the same source as the SQL DDL and the SSIS packages),
so the model always matches the warehouse. Measures come from measures.py.

Model:
  - Import mode from SQL Server, parameters `server` (default localhost) and `database` (OlistDW)
  - FactOrderItems + 7 dimensions of the star schema, one relationship per foreign key
  - role-playing dimensions: DimDate (PurchaseDateKey active; Approved, Delivered, Estimated inactive)
    and DimGeography (CustomerGeographyKey active; SellerGeographyKey inactive, used with USERELATIONSHIP)
  - DimDate marked as the date table on FullDate (needed by SAMEPERIODLASTYEAR, TOTALYTD, DATEADD)
  - a _Measures table holding every measure, sorted in display folders
"""
import json
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "dw_design"))
import model  # noqa: E402
from measures import MEASURES  # noqa: E402

NAME = "OlistBI"
SM = ROOT / "dashboard" / f"{NAME}.SemanticModel"


def tag(*parts):
    """Stable lineage tag: the same object gets the same GUID every time the generator runs."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "olistbi/" + "/".join(parts)))


def q(name):
    """Quote a TMDL object name when it contains anything but letters, digits and _."""
    return name if name.replace("_", "").isalnum() else "'" + name.replace("'", "''") + "'"


def tmdl_type(sql):
    s = sql.upper()
    if s.startswith(("INT", "SMALLINT", "TINYINT", "BIGINT")):
        return "int64"
    if s.startswith("DECIMAL(10,2)"):
        return "decimal"                   # money: fixed decimal, exact sums
    if s.startswith("DECIMAL"):
        return "double"                    # coordinates (6 decimals) and durations
    if s == "BIT":
        return "boolean"
    if s.startswith("DATETIME") or s == "DATE":
        return "dateTime"
    return "string"


# ---------------------------------------------------------------- column settings that SQL does not carry
SORT_BY = {("DimDate", "MonthName"): "Month", ("DimDate", "MonthShort"): "Month",
           ("DimDate", "YearMonth"): "YearMonthNum", ("DimDate", "DayName"): "DayOfWeek",
           ("DimDate", "QuarterName"): "Quarter"}
DATA_CATEGORY = {("DimGeography", "Latitude"): "Latitude", ("DimGeography", "Longitude"): "Longitude",
                 ("DimGeography", "City"): "City", ("DimGeography", "StateName"): "StateOrProvince",
                 ("DimGeography", "ZipCodePrefix"): "PostalCode"}
FORMAT = {"Price": r"\R\$ #,0.00", "FreightValue": r"\R\$ #,0.00", "AllocatedPayment": r"\R\$ #,0.00",
          "Latitude": "0.000000", "Longitude": "0.000000", "FullDate": "yyyy-mm-dd"}
# fact columns left visible: the ones used as chart axes or for exploring; the rest go through measures
FACT_VISIBLE = {"OrderID", "PurchaseHour", "ReviewScore", "CustomerOrderSeq", "DQ_Flag", "Installments"}
HIERARCHIES = {
    "DimDate": ("Calendar", ["Year", "QuarterName", "MonthName", "Day"]),
    "DimGeography": ("Geography", ["Region", "StateName", "City", "ZipCodePrefix"]),
    "DimOrderStatus": ("Status", ["StatusGroup", "StatusLabel"]),
}
TABLE_DESC = {t.name.split(".")[1]: t.grain for t in model.DW_TABLES}


def column_block(table, c):
    name, sqltype = c[0], c[1]
    dtype = tmdl_type(sqltype)
    hidden = name.endswith("Key") or (table == "FactOrderItems" and name not in FACT_VISIBLE)
    lines = [f"\t/// {c[4]}", f"\tcolumn {q(name)}", f"\t\tdataType: {dtype}"]
    if hidden:
        lines.append("\t\tisHidden")
    if (table, name) == ("DimDate", "FullDate"):
        lines.append("\t\tisKey")
    fmt = FORMAT.get(name) or {"int64": "0", "decimal": r"\R\$ #,0.00", "double": "0.00"}.get(dtype)
    if fmt:
        lines.append(f"\t\tformatString: {fmt}")
    lines += [f"\t\tlineageTag: {tag(table, name)}", "\t\tsummarizeBy: none", f"\t\tsourceColumn: {name}"]
    if (table, name) in DATA_CATEGORY:
        lines.append(f"\t\tdataCategory: {DATA_CATEGORY[(table, name)]}")
    if (table, name) in SORT_BY:
        lines.append(f"\t\tsortByColumn: {SORT_BY[(table, name)]}")
    lines += ["", "\t\tannotation SummarizationSetBy = Automatic"]
    if dtype == "dateTime":
        lines += ["", "\t\tannotation UnderlyingDateTimeDataType = Date"]
    return "\n".join(lines)


def table_tmdl(t):
    tname = t.name.split(".")[1]
    out = [f"/// {TABLE_DESC[tname]}", f"table {tname}", f"\tlineageTag: {tag(tname)}"]
    if tname == "DimDate":
        out.append("\tdataCategory: Time")          # = "Mark as date table" on FullDate (isKey)
    out.append("")
    for c in t.columns:
        out += [column_block(tname, c), ""]
    if tname in HIERARCHIES:
        hname, levels = HIERARCHIES[tname]
        out += [f"\thierarchy {q(hname)}", f"\t\tlineageTag: {tag(tname, 'h', hname)}", ""]
        for lv in levels:
            out += [f"\t\tlevel {q(lv)}", f"\t\t\tlineageTag: {tag(tname, 'h', hname, lv)}",
                    f"\t\t\tcolumn: {q(lv)}", ""]
    out += [f"\tpartition {tname} = m", "\t\tmode: import", "\t\tsource =",
            "\t\t\t\tlet",
            "\t\t\t\t    Source = Sql.Database(server, database),",
            f'\t\t\t\t    Data = Source{{[Schema="dw", Item="{tname}"]}}[Data]',
            "\t\t\t\tin",
            "\t\t\t\t    Data", "",
            "\tannotation PBI_ResultType = Table", ""]
    return "\n".join(out)


def measures_tmdl():
    out = ["/// All the measures of the report (KPIs of Phase 1 and supporting measures)", "table _Measures",
           f"\tlineageTag: {tag('_Measures')}", ""]
    for name, folder, fmt, dax, desc, hidden in MEASURES:
        out.append(f"\t/// {desc}")
        out.append(f"\tmeasure {q(name)} = ```")
        out += ["\t\t\t" + line if line.strip() else "" for line in dax.split("\n")]
        out.append("\t\t\t```")
        if fmt:
            out.append(f"\t\tformatString: {fmt}")
        if hidden:
            out.append("\t\tisHidden")
        out += [f"\t\tdisplayFolder: {folder}", f"\t\tlineageTag: {tag('_Measures', name)}", ""]
    out += ["\tcolumn Value", "\t\tisHidden", "\t\tformatString: 0", f"\t\tlineageTag: {tag('_Measures', 'Value')}",
            "\t\tsummarizeBy: none", "\t\tisNameInferred", "\t\tsourceColumn: [Value]", "",
            "\t\tannotation SummarizationSetBy = Automatic", "",
            "\tpartition _Measures = calculated", "\t\tmode: import", "\t\tsource = ```", "\t\t\t\t{0}",
            "\t\t\t\t```", ""]
    return "\n".join(out)


def relationships_tmdl():
    out = []
    for c in model.FACT.columns:
        key = c[3]
        if "FK" not in key:
            continue
        dim = key.split("FK ")[1].strip()
        dim_key = next(x[0] for x in getattr(model, {"DimDate": "DIM_DATE", "DimGeography": "DIM_GEOGRAPHY",
                       "DimCustomer": "DIM_CUSTOMER", "DimSeller": "DIM_SELLER", "DimProduct": "DIM_PRODUCT",
                       "DimOrderStatus": "DIM_STATUS", "DimPaymentType": "DIM_PAYTYPE"}[dim]).columns
                       if x[3].startswith("PK"))
        active = c[0] not in {"ApprovedDateKey", "DeliveredDateKey", "EstimatedDateKey", "SellerGeographyKey"}
        out.append(f"relationship {tag('rel', c[0])}")
        if not active:
            out.append("\tisActive: false")
        out += [f"\tfromColumn: FactOrderItems.{c[0]}", f"\ttoColumn: {dim}.{dim_key}", ""]
    return "\n".join(out)


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.replace("\r\n", "\n"), encoding="utf-8", newline="\n")


def main():
    d = SM / "definition"
    tables = [t.name.split(".")[1] for t in model.DW_TABLES] + ["_Measures"]
    write(SM / "definition.pbism", json.dumps({"version": "4.1", "settings": {}}, indent=2) + "\n")
    write(SM / ".platform", json.dumps({
        "$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
        "metadata": {"type": "SemanticModel", "displayName": NAME},
        "config": {"version": "2.0", "logicalId": tag("logical", "semanticmodel")}}, indent=2) + "\n")
    write(d / "database.tmdl", "database\n\tcompatibilityLevel: 1567\n\n")
    write(d / "model.tmdl", "\n".join([
        "model Model", "\tculture: en-US", "\tdefaultPowerBIDataSourceVersion: powerBI_V3",
        "\tdiscourageImplicitMeasures", "\tsourceQueryCulture: en-US", "\tdataAccessOptions",
        "\t\tlegacyRedirects", "\t\treturnErrorValuesAsNull", "",
        "annotation __PBI_TimeIntelligenceEnabled = 0", "",
        "annotation PBI_QueryOrder = " + json.dumps(["server", "database"] + tables[:-1], separators=(",", ":")), "",
        *[f"ref table {t}" for t in tables], ""]))
    write(d / "expressions.tmdl", "\n".join([
        '/// SQL Server instance that hosts OlistDW (change it in Transform data > Edit parameters)',
        'expression server = "localhost" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]',
        f"\tlineageTag: {tag('param', 'server')}", "", "\tannotation PBI_ResultType = Text", "",
        '/// Warehouse database built in Phase 2',
        'expression database = "OlistDW" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]',
        f"\tlineageTag: {tag('param', 'database')}", "", "\tannotation PBI_ResultType = Text", ""]))
    write(d / "relationships.tmdl", relationships_tmdl())
    for t in model.DW_TABLES:
        write(d / "tables" / f"{t.name.split('.')[1]}.tmdl", table_tmdl(t))
    write(d / "tables" / "_Measures.tmdl", measures_tmdl())
    print(f"semantic model: {len(model.DW_TABLES)} tables + _Measures ({len(MEASURES)} measures) -> {SM}")


if __name__ == "__main__":
    main()
