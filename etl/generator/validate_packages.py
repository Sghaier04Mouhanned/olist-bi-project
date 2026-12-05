"""
validate_packages.py - structural checks on the generated .dtsx files (no SSIS needed).

    python etl/generator/validate_packages.py

Checks, per package:
  * well-formed XML, refIds unique
  * every path starts at an existing output and ends at an existing input; each input has one path
  * every lineage reference (inputColumn lineageId, #{...} in expressions, SourceInputColumnLineageID,
    Lookup ParameterMap) points to a column that really flows into that component (upstream)
  * externalMetadataColumnId references exist
  * Row Count variables, Execute SQL parameter variables and connection managers exist
  * precedence constraints point to existing tasks
"""
import re
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

D = "{www.microsoft.com/SqlServer/Dts}"
SQ = "{www.microsoft.com/sqlserver/dts/tasks/sqltask}"
HERE = Path(__file__).resolve().parents[1] / "OlistETL"


def check(path):
    errors = []
    root = ET.parse(path).getroot()
    refids = [el.get("refId") or el.get(D + "refId") for el in root.iter()]
    refids = [r for r in refids if r]
    dup = {r for r in refids if refids.count(r) > 1}
    if dup:
        errors.append(f"duplicate refIds: {sorted(dup)[:5]}")

    variables = {"User::" + v.get(D + "ObjectName") for v in root.iter(D + "Variable")}
    cms = {c.get(D + "refId") for c in root.find(D + "ConnectionManagers")}
    cm_ids = {c.get(D + "DTSID") for c in root.find(D + "ConnectionManagers")}
    tasks = {x.get(D + "refId") for x in root.find(D + "Executables")}

    for pc in root.iter(D + "PrecedenceConstraint"):
        for k in ("From", "To"):
            if pc.get(D + k) not in tasks:
                errors.append(f"precedence {k} -> unknown task {pc.get(D + k)}")

    for t in root.iter(SQ + "SqlTaskData"):
        if t.get(SQ + "Connection") not in cm_ids:
            errors.append("Execute SQL task with unknown connection")
        n_q = t.get(SQ + "SqlStatementSource").count("?")
        binds = list(t.iter(SQ + "ParameterBinding"))
        if n_q != len(binds):
            errors.append(f"SQL task: {n_q} '?' but {len(binds)} parameter bindings")
        for b in binds:
            if b.get(SQ + "DtsVariableName") not in variables:
                errors.append(f"SQL parameter variable missing {b.get(SQ + 'DtsVariableName')}")

    for pipe in root.iter("pipeline"):
        comps = pipe.find("components")
        out_cols = {}            # output refId -> set of lineage defined there
        out_owner, in_owner = {}, {}
        sync_of = {}             # output refId -> input refId it is synchronous with
        inputs = {}
        ext_ids = set()
        for c in comps:
            cref = c.get("refId")
            for conn in c.iter("connection"):
                if conn.get("connectionManagerRefId") not in cms:
                    errors.append(f"{cref}: unknown connection {conn.get('connectionManagerRefId')}")
            for o in c.iter("output"):
                out_owner[o.get("refId")] = cref
                out_cols[o.get("refId")] = {oc.get("lineageId") for oc in o.iter("outputColumn")}
                if o.get("synchronousInputId"):
                    sync_of[o.get("refId")] = o.get("synchronousInputId")
            for i in c.iter("input"):
                in_owner[i.get("refId")] = cref
                inputs[i.get("refId")] = i
            for x in c.iter("externalMetadataColumn"):
                ext_ids.add(x.get("refId"))
            for pr in c.iter("property"):
                if pr.get("name") == "VariableName" and pr.text not in variables:
                    errors.append(f"{cref}: Row Count variable {pr.text} not declared")
        path_to = defaultdict(list)
        for p in pipe.find("paths"):
            s, t = p.get("startId"), p.get("endId")
            if s not in out_owner:
                errors.append(f"path {p.get('name')}: unknown start {s}")
            if t not in in_owner:
                errors.append(f"path {p.get('name')}: unknown end {t}")
            path_to[t].append(s)
        for i in inputs:
            if len(path_to[i]) != 1:
                errors.append(f"input {i} has {len(path_to[i])} incoming paths")

        # columns visible on an output = its own columns + (if synchronous) everything visible on its input
        memo = {}

        def visible_out(oref):
            if oref in memo:
                return memo[oref]
            v = set(out_cols.get(oref, set()))
            if oref in sync_of:
                v |= visible_in(sync_of[oref])
            memo[oref] = v
            return v

        def visible_in(iref):
            v = set()
            for s in path_to.get(iref, []):
                v |= visible_out(s)
            return v

        for c in comps:
            cref = c.get("refId")
            vis = set()
            for i in c.iter("input"):
                vis |= visible_in(i.get("refId"))
                for ic in i.iter("inputColumn"):
                    if ic.get("lineageId") not in vis:
                        errors.append(f"{cref}: input column {ic.get('cachedName')} not upstream")
                    if ic.get("externalMetadataColumnId") and ic.get("externalMetadataColumnId") not in ext_ids:
                        errors.append(f"{cref}: missing external column {ic.get('externalMetadataColumnId')}")
            own = set()
            for o in c.iter("output"):
                own |= out_cols[o.get("refId")]
                for oc in o.iter("outputColumn"):
                    x = oc.get("externalMetadataColumnId")
                    if x and x not in ext_ids:
                        errors.append(f"{cref}: missing external column {x}")
            for pr in c.iter("property"):
                if pr.get("containsID") == "true" or pr.get("name") == "SourceInputColumnLineageID":
                    for ref in re.findall(r"#\{([^}]*)\}", pr.text or ""):
                        if ref not in vis:
                            errors.append(f"{cref}: expression references {ref.split('Columns')[-1]} not upstream")
    return errors


def main():
    ok = True
    for f in sorted(HERE.glob("*.dtsx")):
        errs = check(f)
        print(f"{f.name}: {'OK' if not errs else str(len(errs)) + ' problem(s)'}")
        for x in errs[:30]:
            print("   -", x)
        ok &= not errs
    for f in ("OlistETL.dtproj", "OlistETL.database", "Project.params"):
        ET.parse(HERE / f)
    print("project files: well-formed XML")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
