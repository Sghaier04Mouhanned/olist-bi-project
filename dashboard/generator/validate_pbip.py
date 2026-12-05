"""
validate_pbip.py - checks the generated Power BI project before it is opened in Power BI Desktop.

  python validate_pbip.py [--schemas <folder with microsoft/json-schemas>] [--theme-schema <reportThemeSchema.json>]

1. Every PBIR file (report, pages, visuals, version) against Microsoft's official JSON schemas
   (github.com/microsoft/json-schemas, folder fabric/item/report/definition), when --schemas is given
2. The theme against the official report theme schema (github.com/microsoft/powerbi-desktop-samples,
   folder "Report Theme JSON Schema"), when --theme-schema is given
3. Model <-> report: every column and measure used by a visual exists in the TMDL model, data roles are
   the right ones for each visual type, navigation targets exist, synced slicers use the same column,
   the drill-through field exists
4. DAX: every [Measure] and Table[Column] used in a measure exists, brackets are balanced, no circular
   reference between measures
5. Layout: every visual inside the 1280 x 720 page, no two content visuals overlapping
Exit code 1 when anything fails.
"""
import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DASH = HERE.parent
REPORT = DASH / "OlistBI.Report"
SM = DASH / "OlistBI.SemanticModel" / "definition"
sys.path.insert(0, str(HERE))
from measures import MEASURES  # noqa: E402

errors, checks = [], 0


def check(ok, msg):
    global checks
    checks += 1
    if not ok:
        errors.append(msg)


# ------------------------------------------------------------------------------------- model (TMDL)
def read_model():
    columns, measures = {}, set()
    for f in sorted((SM / "tables").glob("*.tmdl")):
        table = None
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.startswith("table "):
                table = line[6:].strip().strip("'")
                columns[table] = set()
            mc = re.match(r"^\tcolumn ('([^']|'')+'|\S+)", line)
            if mc:
                columns[table].add(mc.group(1).strip("'").replace("''", "'"))
            mm = re.match(r"^\tmeasure ('(?:[^']|'')+'|\S+) =", line)
            if mm:
                measures.add(mm.group(1).strip("'").replace("''", "'"))
    return columns, measures


# ------------------------------------------------------------------------------------- schemas
def validate_schemas(schema_root, theme_schema):
    import jsonschema
    from referencing import Registry, Resource

    prefix = "https://developer.microsoft.com/json-schemas/"

    def retrieve(uri):
        path = Path(schema_root) / uri.replace(prefix, "")
        return Resource.from_contents(json.loads(path.read_text(encoding="utf-8")))

    registry = Registry(retrieve=retrieve)
    files = sorted((REPORT / "definition").rglob("*.json"))
    for f in files:
        doc = json.loads(f.read_text(encoding="utf-8"))
        uri = doc.get("$schema", "")
        check(uri.startswith(prefix), f"{f.relative_to(DASH)}: no $schema")
        if not uri.startswith(prefix):
            continue
        schema = retrieve(uri).contents
        v = jsonschema.Draft7Validator(schema, registry=registry)
        errs = sorted(v.iter_errors(doc), key=lambda e: list(e.path))
        check(not errs, f"{f.relative_to(DASH)}: " + "; ".join(
            f"{'/'.join(map(str, e.path))}: {e.message[:160]}" for e in errs[:3]))
    print(f"  schemas: {len(files)} PBIR files validated")
    if theme_schema:
        theme = json.loads((REPORT / "StaticResources/RegisteredResources/OlistBrazil.json").read_text(encoding="utf-8"))
        schema = json.loads(Path(theme_schema).read_text(encoding="utf-8"))
        cls = jsonschema.validators.validator_for(schema)
        errs = list(cls(schema).iter_errors(theme))
        check(not errs, "theme: " + "; ".join(f"{'/'.join(map(str, e.path))}: {e.message[:160]}" for e in errs[:5]))
        print(f"  theme: validated against {Path(theme_schema).name}")


# ------------------------------------------------------------------------------------- report <-> model
ROLES = {  # visual type -> {role: kind}; G = column, M = measure
    "cardVisual": {"Data": "M"}, "lineChart": {"Category": "G", "Y": "M", "Y2": "M"},
    "barChart": {"Category": "G", "Y": "M"}, "clusteredBarChart": {"Category": "G", "Y": "M"},
    "columnChart": {"Category": "G", "Y": "M"}, "clusteredColumnChart": {"Category": "G", "Series": "G", "Y": "M"},
    "lineClusteredColumnComboChart": {"Category": "G", "Y": "M", "Y2": "M"},
    "donutChart": {"Category": "G", "Y": "M"}, "tableEx": {"Values": "GM"}, "slicer": {"Values": "G"},
    "gauge": {"Y": "M", "TargetValue": "M", "MinValue": "M", "MaxValue": "M"},
    "azureMap": {"Category": "G", "Size": "M", "Y": "GM", "X": "GM", "Tooltips": "M"},
}
REQUIRED = {"cardVisual": ["Data"], "lineChart": ["Category", "Y"], "barChart": ["Category", "Y"],
            "clusteredBarChart": ["Category", "Y"], "columnChart": ["Category", "Y"],
            "clusteredColumnChart": ["Category", "Y"], "lineClusteredColumnComboChart": ["Category"],
            "donutChart": ["Category", "Y"], "tableEx": ["Values"], "slicer": ["Values"], "gauge": ["Y"],
            "azureMap": ["Category"]}
DECOR = {"shape", "textbox", "actionButton"}


def walk_fields(obj, found):
    if isinstance(obj, dict):
        for kind in ("Column", "Measure"):
            if kind in obj and isinstance(obj[kind], dict) and "Property" in obj[kind]:
                ent = obj[kind].get("Expression", {}).get("SourceRef", {}).get("Entity")
                found.append((kind, ent, obj[kind]["Property"]))
        for v in obj.values():
            walk_fields(v, found)
    elif isinstance(obj, list):
        for v in obj:
            walk_fields(v, found)


def check_report(columns, measures):
    pages_meta = json.loads((REPORT / "definition/pages/pages.json").read_text(encoding="utf-8"))
    page_names = set(pages_meta["pageOrder"])
    check(pages_meta["activePageName"] in page_names, "activePageName is not a page")
    sync, n_visuals, types = {}, 0, set()
    for pname in pages_meta["pageOrder"]:
        pdir = REPORT / "definition/pages" / pname
        page = json.loads((pdir / "page.json").read_text(encoding="utf-8"))
        check(page["name"] == pname, f"{pname}: folder and name differ")
        found = []
        walk_fields(page.get("filterConfig", {}), found)
        walk_fields(page.get("pageBinding", {}), found)
        for kind, ent, prop in found:
            check(prop in columns.get(ent, ()), f"{pname}: page filter on missing column {ent}[{prop}]")
        boxes = []
        names = set()
        for vf in sorted((pdir / "visuals").glob("*/visual.json")):
            v = json.loads(vf.read_text(encoding="utf-8"))
            n_visuals += 1
            vt = v["visual"]["visualType"]
            types.add(vt)
            tag = f"{pname}/{v['name']}"
            check(vf.parent.name == v["name"], f"{tag}: folder and name differ")
            check(v["name"] not in names, f"{tag}: duplicate name")
            names.add(v["name"])
            pos = v["position"]
            check(pos["x"] >= 0 and pos["y"] >= 0 and pos["x"] + pos["width"] <= page["width"]
                  and pos["y"] + pos["height"] <= page["height"], f"{tag}: outside the page")
            if vt not in DECOR:
                boxes.append((tag, pos))
            # fields used by the visual exist
            found = []
            walk_fields(v["visual"], found)
            for kind, ent, prop in found:
                if kind == "Measure":
                    check(ent == "_Measures" and prop in measures, f"{tag}: missing measure {ent}[{prop}]")
                else:
                    check(prop in columns.get(ent, ()), f"{tag}: missing column {ent}[{prop}]")
            # roles
            qs = v["visual"].get("query", {}).get("queryState", {})
            if vt in ROLES:
                for role in REQUIRED.get(vt, []):
                    check(role in qs, f"{tag}: {vt} needs role {role}")
                for role, rdef in qs.items():
                    check(role in ROLES[vt], f"{tag}: role {role} is not a role of {vt}")
                    for pr in rdef["projections"]:
                        kind = "M" if "Measure" in pr["field"] else "G"
                        check(kind in ROLES[vt].get(role, "GM"), f"{tag}: {role} gets a {'measure' if kind == 'M' else 'column'}")
                        ent = next(iter(pr["field"].values()))["Expression"]["SourceRef"]["Entity"]
                        prop = next(iter(pr["field"].values()))["Property"]
                        check(pr["queryRef"] == f"{ent}.{prop}", f"{tag}: queryRef {pr['queryRef']}")
            elif vt not in DECOR:
                check(False, f"{tag}: visual type {vt} not covered by the checker")
            # navigation and sync groups
            for link in v["visual"].get("visualContainerObjects", {}).get("visualLink", []):
                p = link["properties"]
                if p.get("type", {}).get("expr", {}).get("Literal", {}).get("Value") == "'PageNavigation'":
                    target = p["navigationSection"]["expr"]["Literal"]["Value"].strip("'")
                    check(target in page_names, f"{tag}: navigation to unknown page {target}")
            if "syncGroup" in v["visual"]:
                field = json.dumps(qs["Values"]["projections"][0]["field"], sort_keys=True)
                g = v["visual"]["syncGroup"]["groupName"]
                check(sync.setdefault(g, field) == field, f"{tag}: sync group {g} bound to another column")
        for i, (ta, a) in enumerate(boxes):
            for tb, b in boxes[i + 1:]:
                overlap = (a["x"] < b["x"] + b["width"] and b["x"] < a["x"] + a["width"]
                           and a["y"] < b["y"] + b["height"] and b["y"] < a["y"] + a["height"])
                check(not overlap, f"overlap: {ta} and {tb}")
    print(f"  report: {len(page_names)} pages, {n_visuals} visuals, {len(types)} visual types, "
          f"{len(sync)} synced slicer groups")
    return n_visuals


# ------------------------------------------------------------------------------------- DAX
def check_dax(columns, measures):
    deps = {}
    for name, _folder, _fmt, dax, _desc, _hidden in MEASURES:
        code = re.sub(r'"[^"]*"', '""', dax)                       # ignore text literals
        check(code.count("(") == code.count(")"), f"DAX {name}: unbalanced parentheses")
        check(code.count("[") == code.count("]"), f"DAX {name}: unbalanced brackets")
        for table, column in re.findall(r"\b([A-Za-z_][A-Za-z0-9_]*)\[([^\]]+)\]", code):
            check(column in columns.get(table, ()), f"DAX {name}: unknown column {table}[{column}]")
        refs = re.findall(r"(?<![A-Za-z0-9_\]])\[([^\]]+)\]", code)
        for r in refs:
            check(r in measures, f"DAX {name}: unknown measure [{r}]")
        deps[name] = set(refs)

    def cyclic(node, stack):
        if node in stack:
            return True
        return any(cyclic(d, stack | {node}) for d in deps.get(node, ()))
    for name in deps:
        check(not cyclic(name, set()), f"DAX {name}: circular reference")
    print(f"  DAX: {len(MEASURES)} measures checked")


def check_relationships(columns):
    text = (SM / "relationships.tmdl").read_text(encoding="utf-8")
    rels = re.findall(r"fromColumn: (\w+)\.(\w+)\s+toColumn: (\w+)\.(\w+)", text)
    for ft, fc, tt, tc in rels:
        check(fc in columns.get(ft, ()) and tc in columns.get(tt, ()), f"relationship {ft}.{fc} -> {tt}.{tc}")
    active = {}
    for block in text.split("relationship ")[1:]:
        to = re.search(r"toColumn: (\w+)\.", block).group(1)
        if "isActive: false" not in block:
            active[to] = active.get(to, 0) + 1
    check(all(v == 1 for v in active.values()), f"more than one active relationship to a table: {active}")
    print(f"  relationships: {len(rels)} ({sum(active.values())} active)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--schemas", help="folder of a clone of github.com/microsoft/json-schemas")
    ap.add_argument("--theme-schema", help="reportThemeSchema-x.json from microsoft/powerbi-desktop-samples")
    a = ap.parse_args()
    columns, measures = read_model()
    print(f"model: {len(columns)} tables, {sum(map(len, columns.values()))} columns, {len(measures)} measures")
    check(measures == {m[0] for m in MEASURES}, "TMDL measures differ from measures.py")
    check_relationships(columns)
    check_dax(columns, measures)
    if a.schemas:
        validate_schemas(a.schemas, a.theme_schema)
    if not errors:
        check_report(columns, measures)
    print(f"{checks} checks, {len(errors)} errors")
    for e in errors:
        print("  ERROR", e)
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
