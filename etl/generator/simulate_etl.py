"""
simulate_etl.py - executes the generated SSIS packages 02 and 03 on the real CSV data, without SQL Server.

    python etl/generator/simulate_etl.py

What is simulated
  * the staging load (the 9 CSV files read with pandas) and the source views of 05_create_etl_views.sql,
    re-implemented in pandas / Python
  * every data-flow component as SSIS runs it, read from the .dtsx files themselves:
      Derived Column and Conditional Split (the SSIS expressions are parsed and evaluated with SSIS rules:
      NULL propagation, three-valued && / ||, casts with truncation and overflow errors, integer division),
      Data Conversion (redirect or ignore failure), Lookup (full cache: exact, case-sensitive match),
      OLE DB destination
  * the target tables, with the constraints of model.py: NOT NULL, primary keys, unique business keys,
    foreign keys, data-type ranges
  * the reconciliation of etl.vw_RowReconciliation: source rows = loaded rows + rejected rows
Output
  * a pass / fail report, etl/expected_row_counts.csv, dw_design/kpi_baseline.json
A failure here (expression error, truncation, NULL in a NOT NULL column, FK violation...) is a bug
that would also make the real package fail.
"""
import csv
import json
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "dw_design"))
import model as M  # noqa: E402

RAW, PKG = ROOT / "data_raw", ROOT / "etl" / "OlistETL"
D = "{www.microsoft.com/SqlServer/Dts}"
NULL = None


class SsisError(Exception):
    """An error that makes the component fail (or be redirected, for Data Conversion)."""


# =============================================================================== expressions
TOKEN = re.compile(r'\s*(?:(#\{[^}]*\})|("(?:[^"\\]|\\.)*")|(\d+\.\d+|\d+)|(\|\||&&|==|!=|<=|>=|[-+*/%!<>?:(),])|([A-Za-z_][A-Za-z0-9_]*))')


def tokenize(s):
    out, pos = [], 0
    while pos < len(s):
        m = TOKEN.match(s, pos)
        if not m or m.end() == pos:
            if s[pos:].strip() == "":
                break
            raise SyntaxError(f"bad token at {s[pos:pos + 20]!r}")
        pos = m.end()
        for kind, v in zip(("col", "str", "num", "op", "id"), m.groups()):
            if v is not None:
                out.append((kind, v))
    return out


class Parser:
    """Recursive-descent parser of the SSIS expression language (the subset used by the packages)."""

    def __init__(self, text):
        self.t, self.i, self.text = tokenize(text), 0, text

    def peek(self, k=0):
        return self.t[self.i + k] if self.i + k < len(self.t) else (None, None)

    def take(self, v=None):
        tok = self.peek()
        if v is not None and tok[1] != v:
            raise SyntaxError(f"expected {v!r}, got {tok[1]!r} in {self.text[:80]}")
        self.i += 1
        return tok

    def parse(self):
        n = self.cond()
        if self.i != len(self.t):
            raise SyntaxError(f"unexpected {self.peek()[1]!r} in {self.text[:80]}")
        return n

    def cond(self):
        c = self.binary(0)
        if self.peek()[1] == "?":
            self.take("?")
            a = self.cond()
            self.take(":")
            b = self.cond()
            return ("?", c, a, b)
        return c

    LEVELS = [["||"], ["&&"], ["==", "!="], ["<", ">", "<=", ">="], ["+", "-"], ["*", "/", "%"]]

    def binary(self, lvl):
        if lvl == len(self.LEVELS):
            return self.unary()
        n = self.binary(lvl + 1)
        while self.peek()[0] == "op" and self.peek()[1] in self.LEVELS[lvl]:
            op = self.take()[1]
            n = (op, n, self.binary(lvl + 1))
        return n

    def unary(self):
        k, v = self.peek()
        if v == "!":
            self.take()
            return ("!", self.unary())
        if v == "-":
            self.take()
            return ("neg", self.unary())
        if v == "(" and self.peek(1)[0] == "id" and self.peek(1)[1].startswith("DT_"):
            self.take("(")
            typ = self.take()[1]
            args = []
            while self.peek()[1] == ",":
                self.take(",")
                args.append(int(self.take()[1]))
            self.take(")")
            return ("cast", typ, args, self.unary())
        return self.primary()

    def primary(self):
        k, v = self.take()
        if k == "col":
            return ("col", v[2:-1])
        if k == "str":
            return ("lit", bytes(v[1:-1], "utf-8").decode("unicode_escape"))
        if k == "num":
            return ("lit", Decimal(v) if "." in v else int(v))
        if v == "(":
            n = self.cond()
            self.take(")")
            return n
        if k == "id":
            if v == "NULL":
                self.take("(")
                typ = self.take()[1]
                while self.peek()[1] == ",":
                    self.take(",")
                    self.take()
                self.take(")")
                return ("lit", NULL)
            if v in ("TRUE", "FALSE"):
                return ("lit", v == "TRUE")
            self.take("(")
            args = []
            if self.peek()[1] != ")":
                args.append(self.cond())
                while self.peek()[1] == ",":
                    self.take(",")
                    args.append(self.cond())
            self.take(")")
            return ("fn", v, args)
        raise SyntaxError(f"unexpected {v!r} in {self.text[:80]}")


INT_RANGE = {"DT_I2": (-32768, 32767), "DT_I4": (-2**31, 2**31 - 1), "DT_I8": (-2**63, 2**63 - 1),
             "DT_UI1": (0, 255), "DT_UI8": (0, 2**64 - 1)}


def parse_ts(s):
    for f in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(s.strip(), f)
        except ValueError:
            pass
    raise SsisError(f"cannot convert {s!r} to DT_DBTIMESTAMP")


def cast(typ, args, v):
    if v is NULL:
        return NULL
    if typ == "DT_WSTR":
        if isinstance(v, bool):
            s = "True" if v else "False"
        elif isinstance(v, datetime):
            s = v.strftime("%Y-%m-%d %H:%M:%S")
        else:
            s = str(v)
        if len(s) > args[0]:
            raise SsisError(f"truncation: {s!r} longer than DT_WSTR {args[0]}")
        return s
    if typ in INT_RANGE:
        if isinstance(v, str):
            if not re.fullmatch(r"\s*-?\d+\s*", v):
                raise SsisError(f"cannot convert {v!r} to {typ}")
            v = int(v)
        elif isinstance(v, bool):
            v = -1 if v else 0
        elif isinstance(v, Decimal) or isinstance(v, float):
            v = int(v)  # SSIS truncates toward zero when casting numeric to integer
        lo, hi = INT_RANGE[typ]
        if not lo <= v <= hi:
            raise SsisError(f"overflow: {v} does not fit {typ}")
        return v
    if typ == "DT_NUMERIC":
        p, s = args
        try:
            d = Decimal(v.strip()) if isinstance(v, str) else Decimal(v)
        except InvalidOperation:
            raise SsisError(f"cannot convert {v!r} to DT_NUMERIC")
        d = d.quantize(Decimal(1).scaleb(-s), rounding=ROUND_HALF_UP)
        if len(d.as_tuple().digits) - max(0, -d.as_tuple().exponent) > p - s and d != 0:
            if abs(d) >= Decimal(10) ** (p - s):
                raise SsisError(f"overflow: {d} does not fit DT_NUMERIC({p},{s})")
        return d
    if typ == "DT_R8":
        try:
            return float(v)
        except ValueError:
            raise SsisError(f"cannot convert {v!r} to DT_R8")
    if typ == "DT_BOOL":
        if isinstance(v, str):
            raise SsisError("string to DT_BOOL")
        return bool(v)
    if typ == "DT_DBTIMESTAMP":
        return v if isinstance(v, datetime) else parse_ts(v)
    raise SsisError(f"cast {typ} not supported")


def num(v):
    return isinstance(v, (int, Decimal, float)) and not isinstance(v, bool)


def arith(op, a, b):
    if a is NULL or b is NULL:
        return NULL
    if op == "+" and isinstance(a, str) and isinstance(b, str):
        return a + b
    if not (num(a) and num(b)):
        raise SsisError(f"operator {op} on {type(a).__name__} and {type(b).__name__}")
    if isinstance(a, float) or isinstance(b, float):
        a, b = float(a), float(b)
    elif isinstance(a, Decimal) or isinstance(b, Decimal):
        a, b = Decimal(a), Decimal(b)
    if op == "+":
        return a + b
    if op == "-":
        return a - b
    if op == "*":
        return a * b
    if op == "/":
        if b == 0:
            raise SsisError("division by zero")
        if isinstance(a, int) and isinstance(b, int):
            q = abs(a) // abs(b)
            return q if (a >= 0) == (b >= 0) else -q
        return a / b
    if op == "%":
        if not (isinstance(a, int) and isinstance(b, int)):
            raise SsisError("% needs integers")
        return a % b if a >= 0 else -((-a) % b)


def compare(op, a, b):
    if a is NULL or b is NULL:
        return NULL
    if isinstance(a, str) != isinstance(b, str):
        raise SsisError(f"cannot compare {type(a).__name__} and {type(b).__name__}")
    return {"==": a == b, "!=": a != b, "<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[op]


def day_boundaries(a, b):
    return (b.date() - a.date()).days


def evaluate(n, row):
    k = n[0]
    if k == "lit":
        return n[1]
    if k == "col":
        if n[1] not in row:
            raise SsisError(f"column {n[1]} not in row")
        return row[n[1]]
    if k == "?":
        c = evaluate(n[1], row)
        if c is NULL:
            return NULL
        if not isinstance(c, bool):
            raise SsisError("condition is not boolean")
        return evaluate(n[2] if c else n[3], row)
    if k == "!":
        v = evaluate(n[1], row)
        return NULL if v is NULL else (not v)
    if k == "neg":
        v = evaluate(n[1], row)
        return NULL if v is NULL else -v
    if k == "cast":
        return cast(n[1], n[2], evaluate(n[3], row))
    if k in ("&&", "||"):
        a, b = evaluate(n[1], row), evaluate(n[2], row)
        for x in (a, b):
            if x is not NULL and not isinstance(x, bool):
                raise SsisError(f"{k} on non-boolean")
        if k == "&&":
            if a is False or b is False:
                return False
            return NULL if NULL in (a, b) else True
        if a is True or b is True:
            return True
        return NULL if NULL in (a, b) else False
    if k in ("==", "!=", "<", ">", "<=", ">="):
        return compare(k, evaluate(n[1], row), evaluate(n[2], row))
    if k in ("+", "-", "*", "/", "%"):
        return arith(k, evaluate(n[1], row), evaluate(n[2], row))
    if k == "fn":
        f, args = n[1], [evaluate(a, row) for a in n[2]]
        if f == "ISNULL":
            return args[0] is NULL
        if any(a is NULL for a in args):
            return NULL
        if f in ("YEAR", "MONTH", "DAY"):
            return getattr(args[0], f.lower())
        if f == "DATEPART":
            part, d = args
            return {"qq": (d.month - 1) // 3 + 1, "hh": d.hour, "mm": d.month, "dd": d.day}[part]
        if f == "DATEDIFF":
            part, a, b = args
            if part == "dd":
                return day_boundaries(a, b)
            if part == "mi":
                return int((b.replace(second=0, microsecond=0) - a.replace(second=0, microsecond=0)).total_seconds() // 60)
            raise SsisError(part)
        if f == "DATEADD":
            part, k2, d = args
            if part != "dd":
                raise SsisError(part)
            return d + timedelta(days=k2)
        if f == "UPPER":
            return args[0].upper()
        if f == "LEN":
            return len(args[0])
        if f == "SUBSTRING":
            s, st, ln = args
            return s[st - 1: st - 1 + ln]
        if f == "REPLACE":
            return args[0].replace(args[1], args[2])
        if f == "RIGHT":
            return args[0][-args[1]:] if args[1] else ""
        raise SsisError(f"function {f} not simulated")
    raise SsisError(f"node {k}")


# =============================================================================== column types
def check_type(dt, length, precision, scale, v, where):
    if v is NULL:
        return
    if dt == "wstr":
        if not isinstance(v, str):
            raise SsisError(f"{where}: {v!r} is not a string")
        if len(v) > length:
            raise SsisError(f"{where}: truncation, {len(v)} > {length}")
    elif dt in ("i2", "i4", "ui1", "i8"):
        rng = INT_RANGE["DT_" + dt.upper()]
        if not isinstance(v, int) or isinstance(v, bool) or not rng[0] <= v <= rng[1]:
            raise SsisError(f"{where}: {v!r} not a valid {dt}")
    elif dt == "numeric":
        if not isinstance(v, Decimal) or abs(v) >= Decimal(10) ** (precision - scale):
            raise SsisError(f"{where}: {v!r} not a valid numeric({precision},{scale})")
    elif dt == "bool" and not isinstance(v, bool):
        raise SsisError(f"{where}: {v!r} not bool")
    elif dt == "dbTimeStamp" and not isinstance(v, datetime):
        raise SsisError(f"{where}: {v!r} not datetime")
    elif dt == "r8" and not isinstance(v, float):
        raise SsisError(f"{where}: {v!r} not float")


def convert(dt, length, precision, scale, v):
    """Data Conversion component."""
    if v is NULL:
        return NULL
    typ = {"wstr": "DT_WSTR", "i2": "DT_I2", "i4": "DT_I4", "ui1": "DT_UI1", "numeric": "DT_NUMERIC",
           "r8": "DT_R8", "dbTimeStamp": "DT_DBTIMESTAMP", "bool": "DT_BOOL"}[dt]
    args = [length] if dt == "wstr" else [precision, scale] if dt == "numeric" else []
    if dt == "numeric" and isinstance(v, str) and not re.fullmatch(r"\s*-?\d+(\.\d+)?\s*", v):
        raise SsisError(f"cannot convert {v!r}")
    return cast(typ, args, v)


# =============================================================================== staging and views
def load_staging():
    st = {}
    for t, (f, cols) in M.STAGING.items():
        df = pd.read_csv(RAW / f, dtype=str, keep_default_na=False, na_values=[""], encoding="utf-8-sig")
        df.columns = [c for c, _ in cols]
        st[t] = df.astype(object).where(df.notna(), None)
        for c, n in cols:   # NVARCHAR(n) of 02_create_staging.sql
            longest = st[t][c].dropna().str.len().max()
            if longest and longest > n:
                raise SsisError(f"stg.{t}.{c}: value of {longest} characters > NVARCHAR({n})")
    return st




# =============================================================================== staging and views
def load_staging():
    """The 9 CSV files as etl.usp_LoadStaging loads them: text, blank -> NULL."""
    st = {}
    for t, (f, cols) in M.STAGING.items():
        df = pd.read_csv(RAW / f, dtype=str, keep_default_na=False, na_values=[""], encoding="utf-8-sig")
        df.columns = [c for c, _ in cols]
        st[t] = df.astype(object).where(df.notna(), None)
        for c, n in cols:   # NVARCHAR(n) of 02_create_staging.sql
            longest = st[t][c].dropna().str.len().max()
            if longest and longest > n:
                raise SsisError(f"stg.{t}.{c}: value of {longest} characters > NVARCHAR({n})")
    return st


def trim(v):
    return None if v is None else v.strip()


def nz(v):
    v = trim(v)
    return None if v in (None, "") else v


def lower(v):
    return None if v is None else v.lower()


def clean_city(s):
    """Python copy of etl.fn_CleanCity."""
    r = trim(s)
    if not r:
        return None
    m = re.search(r"[/\\]", r)
    if m:
        r = r[:m.start()].strip()
    if not re.search(r"[A-Za-z]", r):
        return None
    r = list(r.lower())
    prev = " "
    for i, ch in enumerate(r):
        if prev in (" ", "-", "'", "(", "."):
            r[i] = ch.upper()
        prev = r[i]
    r = " " + "".join(r) + " "
    for a, b in ((" De ", " de "), (" Da ", " da "), (" Do ", " do "), (" Das ", " das "), (" Dos ", " dos "),
                 (" E ", " e "), (" Del ", " del ")):
        r = r.replace(a, b)
    return r.strip()


def zip5(v):
    return ("00000" + trim(v))[-5:]


def dec(v):
    try:
        return Decimal(v.strip()) if v is not None else None
    except InvalidOperation:
        return None


def round_to(d, places):
    return d.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def view_rows(st, name):
    """Python copy of each etl.vw_Src* view."""
    if name == "vw_SrcDate":
        out = []
        for i in range(1096):
            d = datetime(2016, 1, 1) + timedelta(days=i)
            wd = (d - datetime(1900, 1, 1)).days % 7
            out.append({"FullDate": d, "Year": d.year, "Quarter": (d.month - 1) // 3 + 1, "Month": d.month,
                        "MonthName": MONTHS[d.month - 1], "MonthShort": MONTHS[d.month - 1][:3], "Day": d.day,
                        "DayOfWeek": wd + 1, "DayName": DAYS[wd], "WeekOfYear": d.isocalendar()[1],
                        "IsWeekend": wd >= 5, "IsBlackFriday": d.month == 11 and 23 <= d.day <= 29 and wd == 4,
                        "IsJanToAug": d.month <= 8})
        return out
    if name == "vw_SrcOrderStatus":
        return [{"StatusCode": s} for s in sorted({lower(nz(x)) for x in st["Orders"].order_status if nz(x)})]
    if name == "vw_SrcPaymentType":
        return [{"PaymentTypeCode": s} for s in sorted({lower(nz(x)) for x in st["Payments"].payment_type if nz(x)})]
    if name == "vw_SrcGeography":
        places = set()
        for z, c, s in zip(st["Customers"].customer_zip_code_prefix, st["Customers"].customer_city,
                           st["Customers"].customer_state):
            places.add((zip5(z), clean_city(c) or "Unknown", trim(s).upper()))
        for z, c, s in zip(st["Sellers"].seller_zip_code_prefix, st["Sellers"].seller_city, st["Sellers"].seller_state):
            places.add((zip5(z), clean_city(c) or "Unknown", trim(s).upper()))
        pts = defaultdict(lambda: [0.0, 0.0, 0])
        g = st["Geolocation"]
        for z, a, b in zip(g.geolocation_zip_code_prefix, g.geolocation_lat, g.geolocation_lng):
            la, lo = to_float(a), to_float(b)
            if la is not None and lo is not None and -34 <= la <= 6 and -74 <= lo <= -28:
                p = pts[zip5(z)]
                p[0] += la
                p[1] += lo
                p[2] += 1
        out = []
        for z, c, s in sorted(places):
            p = pts.get(z)
            out.append({"ZipCodePrefix": z, "City": c, "StateCode": s,
                        "Latitude": round_to(Decimal(p[0] / p[2]), 6) if p else None,
                        "Longitude": round_to(Decimal(p[1] / p[2]), 6) if p else None})
        return out
    if name in ("vw_SrcCustomer", "vw_SrcSeller"):
        kind = "customer" if name == "vw_SrcCustomer" else "seller"
        df = st["Customers" if kind == "customer" else "Sellers"]
        cnt, out = Counter(), []
        for r in df.to_dict("records"):
            k = trim(r[f"{kind}_id"])
            cnt[k] += 1
            row = {f"{kind}_id": k, "DupRank": cnt[k]}
            if kind == "customer":
                row["customer_unique_id"] = trim(r["customer_unique_id"])
            out.append(row)
        return out
    if name == "vw_SrcProduct":
        cnt, out = Counter(), []
        for r in st["Products"].itertuples(index=False):
            k = trim(r.product_id)
            cnt[k] += 1
            out.append({"product_id": k, "category_pt": lower(nz(r.product_category_name)),
                        "name_length_text": nz(r.product_name_lenght), "description_length_text": nz(r.product_description_lenght),
                        "photos_qty_text": nz(r.product_photos_qty), "weight_g_text": nz(r.product_weight_g),
                        "length_cm_text": nz(r.product_length_cm), "height_cm_text": nz(r.product_height_cm),
                        "width_cm_text": nz(r.product_width_cm), "DupRank": cnt[k]})
        return out
    if name == "vw_SrcFactOrderItems":
        return fact_view(st)
    raise KeyError(name)


def fact_view(st):
    ords = {}
    for r in st["Orders"].to_dict("records"):
        ords[trim(r["order_id"])] = {
            "customer_id": trim(r["customer_id"]), "order_status": lower(trim(r["order_status"])),
            "purchase_ts": nz(r["order_purchase_timestamp"]), "approved_ts": nz(r["order_approved_at"]),
            "carrier_ts": nz(r["order_delivered_carrier_date"]), "delivered_ts": nz(r["order_delivered_customer_date"]),
            "estimated_ts": nz(r["order_estimated_delivery_date"])}
    cust = {trim(r["customer_id"]): (trim(r["customer_unique_id"]), zip5(r["customer_zip_code_prefix"]),
                                     clean_city(r["customer_city"]) or "Unknown", trim(r["customer_state"]).upper())
            for r in st["Customers"].to_dict("records")}
    sell = {trim(r["seller_id"]): (zip5(r["seller_zip_code_prefix"]), clean_city(r["seller_city"]) or "Unknown",
                                   trim(r["seller_state"]).upper()) for r in st["Sellers"].to_dict("records")}
    items, with_items = [], set()
    for r in st["OrderItems"].to_dict("records"):
        oid = trim(r["order_id"])
        with_items.add(oid)
        p, f = dec(r["price"]), dec(r["freight_value"])
        items.append({"order_id": oid, "order_item_id": trim(r["order_item_id"]), "product_id": nz(r["product_id"]),
                      "seller_id": nz(r["seller_id"]), "price_text": trim(r["price"]), "freight_text": trim(r["freight_value"]),
                      "item_total": None if p is None or f is None else p + f})
    for oid in ords:
        if oid not in with_items:
            items.append({"order_id": oid, "order_item_id": "0", "product_id": None, "seller_id": None,
                          "price_text": "0", "freight_text": "0", "item_total": Decimal("0.00")})
    paid, inst = {}, {}
    types = defaultdict(lambda: defaultdict(lambda: [Decimal(0), 10**9]))
    for r in st["Payments"].to_dict("records"):
        oid = trim(r["order_id"])
        v = dec(r["payment_value"]) or Decimal(0)
        paid[oid] = paid.get(oid, Decimal(0)) + v
        try:
            i = int(r["payment_installments"])
        except (TypeError, ValueError):
            i = None
        if i is not None:
            inst[oid] = max(inst.get(oid, i), i)
        t = types[oid][lower(trim(r["payment_type"]))]
        t[0] += v
        t[1] = min(t[1], int(r["payment_sequential"]))
    main_type = {oid: sorted(d.items(), key=lambda kv: (-kv[1][0], kv[1][1]))[0][0] for oid, d in types.items()}
    best_rev = {}
    for r in st["Reviews"].to_dict("records"):   # ORDER BY answer DESC, creation DESC, review_id ASC
        oid = trim(r["order_id"])
        key = (r["review_answer_timestamp"] or "", r["review_creation_date"] or "")
        cur = best_rev.get(oid)
        if cur is None or key > cur[0] or (key == cur[0] and r["review_id"] < cur[1]):
            best_rev[oid] = (key, r["review_id"], trim(r["review_score"]))
    by_person = defaultdict(list)
    for oid, a in ords.items():
        by_person[cust.get(a["customer_id"], (None,))[0]].append((a["purchase_ts"] or "", oid))
    seq = {oid: k for lst in by_person.values() for k, (_, oid) in enumerate(sorted(lst), 1)}
    by_order = defaultdict(list)
    for it in items:
        by_order[it["order_id"]].append(it)
    out = []
    for oid, lst in by_order.items():
        p = paid.get(oid)
        tot = sum((x["item_total"] or 0) for x in lst)
        last = max(lst, key=lambda x: int(x["order_item_id"]))
        shares = {}
        for x in lst:
            if p is None:
                shares[id(x)] = None
            elif tot == 0:
                shares[id(x)] = p
            else:
                shares[id(x)] = None if x["item_total"] is None else round_to(p * x["item_total"] / tot, 2)
        dup = Counter()
        a = ords.get(oid, {})
        c = cust.get(a.get("customer_id"))
        rv = best_rev.get(oid)
        for x in lst:
            s = shares[id(x)]
            if x is last and p is not None:
                s = p - (sum(v for v in shares.values() if v is not None) - (s or 0))
            dup[x["order_item_id"]] += 1
            sl = sell.get(x["seller_id"])
            out.append({
                "order_id": oid, "order_item_id_text": x["order_item_id"], "product_id": x["product_id"],
                "seller_id": x["seller_id"], "price_text": x["price_text"], "freight_text": x["freight_text"],
                "AllocatedPayment": None if s is None else round_to(s, 2), "installments_raw": inst.get(oid),
                "payment_type": main_type.get(oid), "customer_id": a.get("customer_id"),
                "customer_zip": c[1] if c else None, "customer_city": c[2] if c else None,
                "customer_state": c[3] if c else None,
                "seller_zip": sl[0] if sl else None, "seller_city": sl[1] if sl else None,
                "seller_state": sl[2] if sl else None,
                "order_status": a.get("order_status"), "purchase_ts_text": a.get("purchase_ts"),
                "approved_ts_text": a.get("approved_ts"), "carrier_ts_text": a.get("carrier_ts"),
                "delivered_ts_text": a.get("delivered_ts"), "estimated_ts_text": a.get("estimated_ts"),
                "review_score_text": rv[2] if rv else None, "CustomerOrderSeq": seq.get(oid, 1),
                "DupRank": dup[x["order_item_id"]]})
    return out


def ref_category(st):
    t = st["CategoryTranslation"]
    rows = {lower(trim(a)): lower(trim(b)) for a, b in zip(t.product_category_name, t.product_category_name_english) if nz(a)}
    for a, b in M.CATEGORY_FIX:
        rows.setdefault(a, b)
    return [{"category_pt": a, "category_en": b} for a, b in rows.items()]


# =============================================================================== data-flow engine
class Engine:
    def __init__(self, st):
        self.st, self.tables, self.problems = st, defaultdict(list), []
        self.identity, self.parsed, self.source_counts = Counter(), {}, {}

    def expr(self, text):
        if text not in self.parsed:
            self.parsed[text] = Parser(text).parse()
        return self.parsed[text]

    def reference(self, sql):
        if "etl.vw_RefCategory" in sql:
            return ref_category(self.st)
        if "stg.RefStateRegion" in sql:
            return [{"StateCode": a, "StateName": b, "Region": c} for a, b, c in M.STATES]
        m = re.search(r"FROM (dw\.Dim\w+)", sql)
        if m:
            key = next(t for t in M.DW_TABLES if t.name == m.group(1)).columns[0][0]
            return [r for r in self.tables[m.group(1)] if r[key] > 0]
        raise KeyError(sql)

    def run_flow(self, pipe, flow_name):
        comps = {c.get("refId"): c for c in pipe.find("components")}
        paths = {p.get("startId"): p.get("endId") for p in pipe.find("paths")}
        in_owner = {i.get("refId"): c.get("refId") for c in comps.values() for i in c.iter("input")}
        src = [c for c in comps.values() if c.get("componentClassID") == "Microsoft.OLEDBSource"]
        assert len(src) == 1, flow_name
        src = src[0]
        sql = next(p.text for p in src.find("properties") if p.get("name") == "SqlCommand")
        view = re.search(r"FROM etl\.(vw_\w+)", sql).group(1)
        out = src.find("outputs").find("output")
        cols = [(oc.get("name"), oc.get("lineageId"), oc.get("dataType"), int(oc.get("length") or 0),
                 int(oc.get("precision") or 0), int(oc.get("scale") or 0)) for oc in out.iter("outputColumn")]
        rows = []
        src_rows = view_rows(self.st, view)
        self.source_counts[view] = len(src_rows)
        for r in src_rows:
            row = {}
            for name, lin, dt, ln, pr, sc in cols:
                v = r[name]
                if dt == "numeric" and v is not None:
                    v = Decimal(v)
                check_type(dt, ln, pr, sc, v, f"{flow_name} source {name}")
                row[lin] = v
            rows.append(row)
        self.push(comps, paths, in_owner, out.get("refId"), rows, flow_name)

    def push(self, comps, paths, in_owner, out_ref, rows, flow):
        if out_ref not in paths:
            if rows:
                self.problems.append(f"{flow}: {len(rows)} rows leave {out_ref} with no path")
            return
        c = comps[in_owner[paths[out_ref]]]
        cls, cname = c.get("componentClassID"), c.get("name")
        outs = {o.get("name"): o for o in c.find("outputs")} if c.find("outputs") is not None else {}

        def go(name, rs):
            if rs:
                self.push(comps, paths, in_owner, outs[name].get("refId"), rs, flow)

        if cls == "Microsoft.DerivedColumn":
            spec = [(oc.get("lineageId"), self.expr(next(p.text for p in oc.iter("property") if p.get("name") == "Expression")), oc)
                    for oc in outs["Derived Column Output"].iter("outputColumn")]
            for r in rows:
                for lin, tree, oc in spec:
                    try:
                        v = evaluate(tree, r)
                        check_type(oc.get("dataType"), int(oc.get("length") or 0), int(oc.get("precision") or 0),
                                   int(oc.get("scale") or 0), v, oc.get("name"))
                    except SsisError as ex:
                        raise SsisError(f"{flow}/{cname}/{oc.get('name')}: {ex}")
                    r[lin] = v
            go("Derived Column Output", rows)
        elif cls == "Microsoft.DataConvert":
            spec = [(oc.get("lineageId"), next(p.text for p in oc.iter("property")
                                               if p.get("name") == "SourceInputColumnLineageID")[2:-1], oc)
                    for oc in outs["Data Conversion Output"].iter("outputColumn")]
            ec = {oc.get("name"): oc.get("lineageId") for oc in outs["Data Conversion Error Output"].iter("outputColumn")}
            ok, bad = [], []
            for r in rows:
                redirected = False
                for lin, srclin, oc in spec:
                    try:
                        r[lin] = convert(oc.get("dataType"), int(oc.get("length") or 0), int(oc.get("precision") or 0),
                                         int(oc.get("scale") or 0), r[srclin])
                    except SsisError:
                        if oc.get("errorRowDisposition") == "IgnoreFailure":
                            r[lin] = None          # SSIS: the column becomes NULL, the row continues
                        else:
                            redirected = True
                            break
                if redirected:
                    r[ec["ErrorCode"]], r[ec["ErrorColumn"]] = -1071607694, 0
                    bad.append(r)
                else:
                    ok.append(r)
            go("Data Conversion Output", ok)
            go("Data Conversion Error Output", bad)
        elif cls == "Microsoft.Lookup":
            props = {p.get("name"): p.text for p in c.find("properties")}
            ref = self.reference(props["SqlCommand"])
            joins = [(ic.get("lineageId"), next(p.text for p in ic.iter("property") if p.get("name") == "JoinToReferenceColumn"))
                     for ic in c.find("inputs").find("input").iter("inputColumn")]
            ret = [(oc.get("lineageId"), next(p.text for p in oc.iter("property") if p.get("name") == "CopyFromReferenceColumn"))
                   for oc in outs["Lookup Match Output"].iter("outputColumn")]
            index = {}
            for rr in ref:
                index.setdefault(tuple(rr[j] for _, j in joins), rr)
            redirect = props["NoMatchBehavior"] == "1"
            ignore = c.find("inputs").find("input").get("errorRowDisposition") == "IgnoreFailure"
            match, nomatch = [], []
            for r in rows:
                key = tuple(r[lin] for lin, _ in joins)
                hit = index.get(key) if None not in key else None
                if hit is None and redirect:
                    nomatch.append(r)
                    continue
                if hit is None and not ignore:
                    raise SsisError(f"{flow}/{cname}: no match for {key} and failure not ignored")
                for lin, rc in ret:
                    r[lin] = hit[rc] if hit else None
                match.append(r)
            go("Lookup Match Output", match)
            go("Lookup No Match Output", nomatch)
        elif cls == "Microsoft.ConditionalSplit":
            conds, default = [], None
            for o in c.find("outputs"):
                if o.get("isErrorOut") == "true":
                    continue
                p = {x.get("name"): x.text for x in o.iter("property")}
                if p.get("IsDefaultOut") == "true":
                    default = o.get("name")
                else:
                    conds.append((int(p["EvaluationOrder"]), o.get("name"), self.expr(p["Expression"])))
            conds.sort()
            groups = defaultdict(list)
            for r in rows:
                for _, oname, tree in conds:
                    try:
                        v = evaluate(tree, r)
                    except SsisError as ex:
                        raise SsisError(f"{flow}/{cname}/{oname}: {ex}")
                    if v is True:
                        groups[oname].append(r)
                        break
                else:
                    groups[default].append(r)
            for oname, rs in groups.items():
                go(oname, rs)
        elif cls == "Microsoft.OLEDBDestination":
            table = next(p.text for p in c.find("properties") if p.get("name") == "OpenRowset").replace("[", "").replace("]", "")
            inp = c.find("inputs").find("input")
            ext = {x.get("refId"): x.get("name") for x in inp.iter("externalMetadataColumn")}
            mapping = [(ic.get("lineageId"), ext[ic.get("externalMetadataColumnId")]) for ic in inp.iter("inputColumn")]
            tdef = next(t for t in M.DW_TABLES + M.OTHER_TABLES if t.name == table)
            for r in rows:
                rec = {}
                for cc in tdef.columns:
                    if cc[0] in M.IDENTITY and cc[3].startswith("PK"):
                        self.identity[table] += 1
                        rec[cc[0]] = self.identity[table]
                for lin, colname in mapping:
                    rec[colname] = r[lin]
                self.tables[table].append(rec)
        else:
            raise SsisError(f"component {cls} not simulated")


# =============================================================================== constraints
def sql_check(value, sqltype, where):
    t = sqltype.upper()
    if value is None:
        return
    m = re.fullmatch(r"NVARCHAR\((\d+)\)", t)
    if m and (not isinstance(value, str) or len(value) > int(m.group(1))):
        raise SsisError(f"{where}: {value!r} does not fit {sqltype}")
    if t in ("INT", "SMALLINT", "TINYINT"):
        rng = {"INT": INT_RANGE["DT_I4"], "SMALLINT": INT_RANGE["DT_I2"], "TINYINT": INT_RANGE["DT_UI1"]}[t]
        if not isinstance(value, int) or isinstance(value, bool) or not rng[0] <= value <= rng[1]:
            raise SsisError(f"{where}: {value!r} does not fit {sqltype}")
    m = re.fullmatch(r"DECIMAL\((\d+),(\d+)\)", t)
    if m and abs(Decimal(value)) >= Decimal(10) ** (int(m.group(1)) - int(m.group(2))):
        raise SsisError(f"{where}: {value!r} does not fit {sqltype}")


def check_constraints(tables):
    problems, keys = [], {}
    for t in M.DW_TABLES + M.OTHER_TABLES:
        rows = tables.get(t.name, [])
        pk = [c[0] for c in t.columns if c[3].startswith("PK")]
        bk = [c[0] for c in t.columns if c[3] == "BK"]
        seen_pk, seen_bk = set(), set()
        for r in rows:
            for name, typ, null, *_ in t.columns:
                if name in M.DEFAULT_NOW:
                    continue
                v = r.get(name)
                if v is None and not null:
                    problems.append(f"{t.name}.{name}: NULL in a NOT NULL column")
                    break
                try:
                    sql_check(v, typ, f"{t.name}.{name}")
                except SsisError as ex:
                    problems.append(str(ex))
            k = tuple(r.get(p) for p in pk)
            if pk and k in seen_pk:
                problems.append(f"{t.name}: duplicate primary key {k}")
            seen_pk.add(k)
            if bk:   # SQL Server compares text without case: check the business key the same way
                b = tuple(x.lower() if isinstance(x, str) else x for x in (r.get(c) for c in bk))
                if b in seen_bk:
                    problems.append(f"{t.name}: duplicate business key {b}")
                seen_bk.add(b)
        keys[t.name] = {r[pk[0]] for r in rows} if len(pk) == 1 else None
    for c in M.FACT.columns:
        m = re.search(r"FK (Dim\w+)", c[3])
        if m:
            valid = keys.get("dw." + m.group(1)) or set()
            bad = [r[c[0]] for r in tables.get("dw.FactOrderItems", []) if r[c[0]] is not None and r[c[0]] not in valid]
            if bad:
                problems.append(f"FK {c[0]}: {len(bad)} values not in dw.{m.group(1)} (e.g. {bad[:3]})")
    return problems


# =============================================================================== packages
def parse_values(s):
    return [None if v == "NULL" else int(v) if re.fullmatch(r"-?\d+", v) else v[2:-1]
            for v in (x.strip() for x in s.split(","))]


def run_package(engine, name):
    root = ET.parse(PKG / f"{name}.dtsx").getroot()
    tasks = {x.get(D + "refId"): x for x in root.find(D + "Executables")}
    pcs = [(p.get(D + "From"), p.get(D + "To")) for p in root.iter(D + "PrecedenceConstraint")]
    order, pending = [], set(tasks)
    while pending:                                   # follow the precedence constraints
        ready = sorted(t for t in pending if not any(b == t and a in pending for a, b in pcs))
        if not ready:
            raise SsisError("cycle in precedence constraints")
        order += ready
        pending -= set(ready)
    for ref in order:
        x = tasks[ref]
        title = x.get(D + "ObjectName")
        if x.get(D + "ExecutableType") == "Microsoft.Pipeline":
            engine.run_flow(x.find(D + "ObjectData").find("pipeline"), title)
        elif "Reset warehouse" in title:             # dw.usp_ResetWarehouse + DELETE etl.RejectedRows
            engine.tables.clear()
            engine.identity.clear()
            for t in M.DW_TABLES:
                if t.name in M.UNKNOWN_MEMBERS:
                    rec = dict(zip([c[0] for c in t.columns], [-1] + parse_values(M.UNKNOWN_MEMBERS[t.name])))
                    engine.tables[t.name].append(rec)
        elif "Truncate fact" in title:
            engine.tables["dw.FactOrderItems"] = []
            engine.tables["etl.RejectedRows"] = [r for r in engine.tables["etl.RejectedRows"]
                                                 if r["TableName"] != "dw.FactOrderItems"]


# =============================================================================== main
def main():
    st = load_staging()
    eng = Engine(st)
    problems = []
    # the staging row counts written in 05_create_etl_views.sql must be the real ones
    sql05 = (ROOT / "dw_design" / "05_create_etl_views.sql").read_text(encoding="utf-8")
    for t in M.STAGING:
        m = re.search(rf"N'stg\.{t}'(?: AS \w+)?, N'[^']+'(?: AS \w+)?, (\d+)", sql05)
        if not m or int(m.group(1)) != len(st[t]) or M.STAGING_ROWS[t] != len(st[t]):
            problems.append(f"stg.{t}: file has {len(st[t])} rows, 05 says {m and m.group(1)}, model says {M.STAGING_ROWS[t]}")
    for name in ("02_Load_Dimensions", "03_Load_Fact"):
        try:
            run_package(eng, name)
        except (SsisError, SyntaxError) as ex:
            print("FAILED:", ex)
            sys.exit(1)
    problems += eng.problems + check_constraints(eng.tables)
    # every real item must find its customer, product, seller and both places (only the 775 orders without
    # item have Unknown product / seller / seller place; 1 order has no payment -> Unknown payment type)
    fact = eng.tables["dw.FactOrderItems"]
    unknown = {k: sum(1 for r in fact if r[k] == -1) for k in ("CustomerKey", "CustomerGeographyKey", "ProductKey",
                                                               "SellerKey", "SellerGeographyKey", "OrderStatusKey",
                                                               "PaymentTypeKey")}
    print("fact rows with the -1 Unknown member:", unknown)
    no_item = sum(1 for r in fact if r["OrderItemID"] == 0)
    expected_unknown = {"CustomerKey": 0, "CustomerGeographyKey": 0, "ProductKey": no_item, "SellerKey": no_item,
                        "SellerGeographyKey": no_item, "OrderStatusKey": 0}
    for k, v in expected_unknown.items():
        if unknown[k] != v:
            problems.append(f"{k}: {unknown[k]} rows with -1, expected {v}")

    rejected = Counter(r["TableName"] for r in eng.tables["etl.RejectedRows"])
    rows = [(1, f"stg.{t}", f, M.STAGING_ROWS[t], len(st[t]), 0) for t, (f, _) in M.STAGING.items()]
    for t in M.DW_TABLES:
        view = {"dw.DimOrderStatus": "vw_SrcOrderStatus", "dw.DimPaymentType": "vw_SrcPaymentType",
                "dw.FactOrderItems": "vw_SrcFactOrderItems"}.get(t.name, "vw_Src" + t.name.split(".Dim")[-1])
        key = t.columns[0][0]
        loaded = len([r for r in eng.tables[t.name] if t.kind == "Fact" or t.name == "dw.DimDate" or r[key] > 0])
        rows.append((2 if t.kind == "Dimension" else 3, t.name, "etl." + view, eng.source_counts[view], loaded,
                     rejected.get(t.name, 0)))
    rows.sort(key=lambda r: (r[0], r[1]))
    for r in rows:
        if r[3] != r[4] + r[5]:
            problems.append(f"reconciliation mismatch: {r}")
    with (ROOT / "etl" / "expected_row_counts.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Step", "TableName", "SourceName", "SourceRows", "RowsLoaded", "RowsRejected"])
        w.writerows(rows)
    kpi = baseline(eng.tables)
    (ROOT / "dw_design" / "kpi_baseline.json").write_text(json.dumps(kpi, indent=1), encoding="utf-8")

    print(f"{'table':<26}{'source':>10}{'loaded':>10}{'rejected':>9}")
    for r in rows:
        print(f"{r[1]:<26}{r[3]:>10,}{r[4]:>10,}{r[5]:>9,}")
    print("rejected rows by reason:", dict(Counter((r["TableName"], r["Reason"]) for r in eng.tables["etl.RejectedRows"])))
    print("KPI baseline:", json.dumps(kpi, indent=1))
    if problems:
        print(f"\n{len(problems)} PROBLEM(S):")
        for p in problems[:40]:
            print("  -", p)
        sys.exit(1)
    print("\nSIMULATION OK: no expression error, no conversion failure, all constraints hold, counts reconcile.")


def baseline(T):
    """KPI values of the Phase 1 proposal, computed on the simulated warehouse (Power BI must find the same)."""
    f = pd.DataFrame(T["dw.FactOrderItems"])
    st = pd.DataFrame(T["dw.DimOrderStatus"]).set_index("OrderStatusKey")
    cu = pd.DataFrame(T["dw.DimCustomer"]).set_index("CustomerKey")
    geo = pd.DataFrame(T["dw.DimGeography"]).set_index("GeographyKey")
    f["IsDelivered"] = f.OrderStatusKey.map(st.IsDelivered)
    f["IsFailed"] = f.OrderStatusKey.map(st.IsFailed)
    f["Person"] = f.CustomerKey.map(cu.CustomerUniqueID)
    f["CustomerRegion"] = f.CustomerGeographyKey.map(geo.Region)
    f["Year"] = f.PurchaseDateKey // 10000
    f["Month"] = f.PurchaseDateKey // 100 % 100
    num = lambda s: s.map(lambda x: float(x) if x is not None else None)
    f["PriceF"], f["FreightF"], f["PayF"] = num(f.Price), num(f.FreightValue), num(f.AllocatedPayment)
    orders = f.groupby("OrderID").agg(
        IsFailed=("IsFailed", "first"), DeliveryDays=("DeliveryDays", "first"), IsOnTime=("IsOnTime", "first"),
        ReviewScore=("ReviewScore", "first"), Person=("Person", "first"), Region=("CustomerRegion", "first"),
        ApprovalHours=("ApprovalHours", "first"), CarrierDays=("CarrierDays", "first"),
        TransportDays=("TransportDays", "first"), Installments=("Installments", "first"))
    dl = f[f.IsDelivered == True]  # noqa: E712
    revenue = dl.PriceF.sum()
    delivered_orders = dl.OrderID.nunique()
    ontime = orders.IsOnTime.dropna()
    persons = orders.groupby("Person").size()
    ja = dl[dl.Month <= 8]
    r17, r18 = ja[ja.Year == 2017].PriceF.sum(), ja[ja.Year == 2018].PriceF.sum()
    seller_rev = dl.groupby("SellerKey").PriceF.sum().sort_values(ascending=False)
    seller_rev = seller_rev[seller_rev > 0]
    top = max(1, int(Decimal(len(seller_rev) * 0.10).quantize(Decimal(1), ROUND_HALF_UP)))   # DAX ROUND
    mean = lambda s: round(s.dropna().astype(float).mean(), 2)
    return {
        "rows_fact": len(f), "orders": int(f.OrderID.nunique()), "delivered_orders": int(delivered_orders),
        "customers_persons": int(orders.Person.nunique()), "places": int((geo.index > 0).sum()),
        "total_revenue_delivered": round(revenue, 2), "total_revenue_all_items": round(f.PriceF.sum(), 2),
        "average_order_value": round(revenue / delivered_orders, 2),
        "on_time_rate_pct": round(100 * ontime.astype(bool).mean(), 2),
        "average_delivery_days": mean(orders.DeliveryDays),
        "average_review_score": round(orders.ReviewScore.dropna().astype(float).mean(), 3),
        "freight_ratio_pct": round(100 * dl.FreightF.sum() / revenue, 2),
        "cancellation_rate_pct": round(100 * orders.IsFailed.astype(bool).mean(), 2),
        "repeat_customer_rate_pct": round(100 * (persons >= 2).mean(), 2),
        "revenue_jan_aug_2017": round(r17, 2), "revenue_jan_aug_2018": round(r18, 2),
        "yoy_growth_jan_aug_pct": round(100 * (r18 - r17) / r17, 2),
        "revenue_achievement_jan_aug_2018_pct": round(100 * r18 / (r17 * 1.1), 2),
        "seller_concentration_top10pct": round(100 * seller_rev.iloc[:top].sum() / seller_rev.sum(), 2),
        "payments_total": round(f.PayF.sum(), 2),
        "avg_approval_hours": mean(orders.ApprovalHours), "avg_carrier_days": mean(orders.CarrierDays),
        "avg_transport_days": mean(orders.TransportDays), "avg_installments": mean(orders.Installments),
        "orders_by_customer_region_pct": {k: round(100 * v, 1) for k, v in
                                          orders.Region.value_counts(normalize=True).items()},
    }


if __name__ == "__main__":
    main()
