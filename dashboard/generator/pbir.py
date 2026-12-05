"""
pbir.py - small helpers that write Power BI report (PBIR) JSON.

PBIR stores every value as an expression: a text is "'text'", a number "12D", a boolean "true".
These helpers hide that, so build_report.py reads like a description of the page.
Schemas: https://developer.microsoft.com/json-schemas/fabric/item/report/definition/...
"""
import hashlib

SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition/"
VISUAL_SCHEMA = SCHEMA + "visualContainer/1.5.0/schema.json"
PAGE_SCHEMA = SCHEMA + "page/1.3.0/schema.json"
M = "_Measures"   # the table that holds every measure


def lit(v):
    return {"expr": {"Literal": {"Value": v}}}


def txt(s):
    return lit("'" + str(s).replace("'", "''") + "'")


def num(n):
    return lit(f"{n}D")


def boolean(b):
    return lit("true" if b else "false")


def color(hex_):
    return {"solid": {"color": txt(hex_)}}


def measure_expr(name):
    return {"Measure": {"Expression": {"SourceRef": {"Entity": M}}, "Property": name}}


def column_expr(table, col):
    return {"Column": {"Expression": {"SourceRef": {"Entity": table}}, "Property": col}}


def color_from_measure(name):
    """Colour property whose value is a measure returning a hex code (field-value conditional formatting)."""
    return {"solid": {"color": {"expr": measure_expr(name)}}}


def mea(name):
    """Projection of a measure in a visual role."""
    return {"field": measure_expr(name), "queryRef": f"{M}.{name}", "nativeQueryRef": name}


def col(table, column):
    """Projection of a column in a visual role."""
    return {"field": column_expr(table, column), "queryRef": f"{table}.{column}", "nativeQueryRef": column}


def query(**roles):
    """query(Category=[col(...)], Y=[mea(...)]) -> PBIR queryState."""
    return {"queryState": {role: {"projections": projs} for role, projs in roles.items() if projs}}


def sort_by(proj, direction="Descending"):
    return {"sort": [{"field": proj["field"], "direction": direction}], "isDefaultSort": True}


def props(**kw):
    """One formatting entry: props(show=True, fontSize=11) -> {"properties": {...}}; values already
    encoded (dicts) are kept, Python values are encoded."""
    out = {}
    for k, v in kw.items():
        if isinstance(v, dict):
            out[k] = v
        elif isinstance(v, bool):
            out[k] = boolean(v)
        elif isinstance(v, (int, float)):
            out[k] = num(v)
        else:
            out[k] = txt(v)
    return {"properties": out}


def sel(entry, selector):
    entry = dict(entry)
    entry["selector"] = selector
    return entry


DEFAULT = {"id": "default"}


def vid(page, name):
    """Visual names: readable, unique on the page, at most 50 characters."""
    base = f"{page}_{name}"
    return base if len(base) <= 50 else base[:41] + hashlib.md5(base.encode()).hexdigest()[:8]


def container(title=None, subtitle=None, background=True, border=True, shadow=True, padding=None):
    """visualContainerObjects: the frame of the visual (title, card background, rounded border, shadow)."""
    vco = {}
    if title is None:
        vco["title"] = [props(show=False)]
    else:
        vco["title"] = [props(show=True, text=title)]
    if subtitle:
        vco["subTitle"] = [props(show=True, text=subtitle)]
    if not background:
        vco["background"] = [props(show=False)]
    if not border:
        vco["border"] = [props(show=False)]
    if not shadow:
        vco["dropShadow"] = [props(show=False)]
    if padding is not None:
        vco["padding"] = [props(top=padding, bottom=padding, left=padding, right=padding)]
    return vco
