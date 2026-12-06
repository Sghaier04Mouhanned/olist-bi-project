"""
ssis_xml.py - small library that writes SSIS 2016+ packages (.dtsx, PackageFormatVersion 8).

Why generate instead of drawing in Visual Studio: every package is rebuilt the same way from
one readable Python file (build_packages.py), so column lineage, data types and names stay
consistent across the 4 packages. The output opens and runs in Visual Studio (SSIS extension)
like a package made in the designer, and can be edited there afterwards.

Only the pieces the project needs are implemented:
  control flow : Execute SQL task, Data Flow task, Execute Package task, precedence constraints
  data flow    : Flat File source, OLE DB source, Row Count, Derived Column, Data Conversion,
                 Lookup (full cache), Conditional Split, OLE DB destination
"""
import html
import re
import uuid
from datetime import datetime

NS_DTS = "www.microsoft.com/SqlServer/Dts"
NS_SQLTASK = "www.microsoft.com/sqlserver/dts/tasks/sqltask"
DEFAULT_FOLDER = "C:\\Users\\Public\\olist_data\\"   # only for flat-file connections (the Olist packages load CSVs with BULK INSERT)
PRODUCT_VERSION = "15.0.2000.180"          # SQL Server 2019 tooling; opens in VS 2019/2022
CONTACT = "Microsoft Corporation; Microsoft SQL Server; (C) Microsoft Corporation; All Rights Reserved; http://www.microsoft.com/sql/support"


def gid(seed=None):
    """Stable GUIDs (uuid5 from a seed) so re-generating a package gives a clean git diff."""
    u = uuid.uuid5(uuid.NAMESPACE_URL, "olist-bi/" + seed) if seed else uuid.uuid4()
    return "{" + str(u).upper() + "}"


def e(s):
    return html.escape(str(s), quote=True)


# --------------------------------------------------------------------------- columns
class Col:
    """A data-flow column. dt = SSIS pipeline type name: wstr, str, i2, i4, i8, ui1, ui8, r8,
    bool, numeric, dbTimeStamp."""

    def __init__(self, name, dt, length=0, precision=0, scale=0, codepage=1252, lineage=None):
        self.name, self.dt, self.length = name, dt, length
        self.precision, self.scale, self.codepage = precision, scale, codepage
        self.lineage = lineage

    def at(self, lineage):
        return Col(self.name, self.dt, self.length, self.precision, self.scale, self.codepage, lineage)

    def renamed(self, name):
        return Col(name, self.dt, self.length, self.precision, self.scale, self.codepage)

    def attrs(self):
        a = f'dataType="{self.dt}"'
        if self.dt in ("wstr", "str"):
            a += f' length="{self.length}"'
        if self.dt == "str":
            a += f' codePage="{self.codepage}"'
        if self.dt == "numeric":
            a += f' precision="{self.precision}" scale="{self.scale}"'
        return a

    def cached(self):
        a = f'cachedDataType="{self.dt}"'
        if self.dt in ("wstr", "str"):
            a += f' cachedLength="{self.length}"'
        if self.dt == "str":
            a += f' cachedCodepage="{self.codepage}"'
        if self.dt == "numeric":
            a += f' cachedPrecision="{self.precision}" cachedScale="{self.scale}"'
        return a + f' cachedName="{e(self.name)}"'

    def cast(self):
        """SSIS expression cast to exactly this type."""
        return {
            "wstr": f"(DT_WSTR,{self.length})", "str": f"(DT_STR,{self.length},{self.codepage})",
            "i2": "(DT_I2)", "i4": "(DT_I4)", "i8": "(DT_I8)", "ui1": "(DT_UI1)", "ui8": "(DT_UI8)",
            "r8": "(DT_R8)", "bool": "(DT_BOOL)", "numeric": f"(DT_NUMERIC,{self.precision},{self.scale})",
            "dbTimeStamp": "(DT_DBTIMESTAMP)",
        }[self.dt]

    def dts_type(self):
        """DT_* name used in the Lookup reference metadata."""
        return {"wstr": "DT_WSTR", "str": "DT_STR", "i2": "DT_I2", "i4": "DT_I4", "i8": "DT_I8",
                "ui1": "DT_UI1", "ui8": "DT_UI8", "r8": "DT_R8", "bool": "DT_BOOL",
                "numeric": "DT_NUMERIC", "dbTimeStamp": "DT_DBTIMESTAMP"}[self.dt]


# shorthand constructors
def W(name, n): return Col(name, "wstr", n)
def S(name, n, cp=1252): return Col(name, "str", n, codepage=cp)
def I4(name): return Col(name, "i4")
def I2(name): return Col(name, "i2")
def U1(name): return Col(name, "ui1")
def B(name): return Col(name, "bool")
def N(name, p, s): return Col(name, "numeric", precision=p, scale=s)
def R8(name): return Col(name, "r8")
def TS(name): return Col(name, "dbTimeStamp")


class Out:
    """A component output: refId + the columns a downstream component can see."""

    def __init__(self, ref, name, cols):
        self.ref, self.name, self.cols = ref, name, cols

    def col(self, name):
        for c in reversed(self.cols):
            if c.name == name:
                return c
        raise KeyError(f"column [{name}] not available on output {self.ref}")


def err_cols(oref):
    return (f'<outputColumn refId="{e(oref)}.Columns[ErrorCode]" dataType="i4" '
            f'lineageId="{e(oref)}.Columns[ErrorCode]" name="ErrorCode" specialFlags="1" />'
            f'<outputColumn refId="{e(oref)}.Columns[ErrorColumn]" dataType="i4" '
            f'lineageId="{e(oref)}.Columns[ErrorColumn]" name="ErrorColumn" specialFlags="2" />')


def err_avail(oref, upstream_cols):
    return upstream_cols + [I4("ErrorCode").at(f"{oref}.Columns[ErrorCode]"),
                            I4("ErrorColumn").at(f"{oref}.Columns[ErrorColumn]")]


def prop(name, value, dt="System.String", extra=""):
    return f'<property dataType="{dt}" name="{name}"{extra}>{e(value)}</property>'


# --------------------------------------------------------------------------- data flow
class DataFlow:
    def __init__(self, pkg, name, description=""):
        self.pkg, self.name, self.description = pkg, name, description
        self.ref = "Package\\" + name
        self.comps, self.paths, self.nodes = [], [], []
        self._path_names = set()
        pkg.executables.append(self)

    # helpers -------------------------------------------------------------
    def cref(self, cname):
        return f"{self.ref}\\{cname}"

    def _node(self, cref, pos, w=200):
        self.nodes.append((cref, pos, w))

    def _path(self, out, inref):
        name = out.name
        k = 2
        while name in self._path_names:
            name = f"{out.name} {k}"
            k += 1
        self._path_names.add(name)
        self.paths.append(f'<path refId="{e(self.ref)}.Paths[{e(name)}]" endId="{e(inref)}" '
                          f'name="{e(name)}" startId="{e(out.ref)}" />')

    def _expr(self, up, friendly):
        """[col] -> #{lineage}. Returns (expression, friendly, referenced columns)."""
        used = []

        def rep(m):
            c = up.col(m.group(1))
            if c not in used:
                used.append(c)
            return "#{" + c.lineage + "}"
        expr = re.sub(r"\[([A-Za-z_][A-Za-z0-9_]*)\]", rep, friendly)
        return expr, friendly, used

    @staticmethod
    def _input_cols(inref, cols, extra=None):
        out = []
        for c in cols:
            props = extra(c) if extra else ""
            body = f"<properties>{props}</properties>" if props else ""
            out.append(f'<inputColumn refId="{e(inref)}.Columns[{e(c.name)}]" {c.cached()} '
                       f'lineageId="{e(c.lineage)}"' + (f">{body}</inputColumn>" if body else " />"))
        return "".join(out)

    def _conn(self, cref, cm, name="OleDbConnection"):
        r = f"Package.ConnectionManagers[{cm}]"
        return (f'<connections><connection refId="{e(cref)}.Connections[{name}]" connectionManagerID="{e(r)}" '
                f'connectionManagerRefId="{e(r)}" name="{name}" /></connections>')

    # sources --------------------------------------------------------------
    def flat_file_source(self, name, cm, cols, pos, redirect_errors=True):
        c = self.cref(name)
        o, er = f"{c}.Outputs[Flat File Source Output]", f"{c}.Outputs[Flat File Source Error Output]"
        disp = "RedirectRow" if redirect_errors else "FailComponent"
        oc = "".join(
            f'<outputColumn refId="{e(o)}.Columns[{x.name}]" {x.attrs()} errorOrTruncationOperation="Conversion" '
            f'errorRowDisposition="{disp}" externalMetadataColumnId="{e(o)}.ExternalColumns[{x.name}]" '
            f'lineageId="{e(o)}.Columns[{x.name}]" name="{x.name}" truncationRowDisposition="{disp}">'
            f'<properties>{prop("FastParse", "false", "System.Boolean")}{prop("UseBinaryFormat", "false", "System.Boolean")}</properties>'
            f'</outputColumn>' for x in cols)
        ext = "".join(f'<externalMetadataColumn refId="{e(o)}.ExternalColumns[{x.name}]" {x.attrs()} name="{x.name}" />'
                      for x in cols)
        errout = (f'<outputColumn refId="{e(er)}.Columns[Flat File Source Error Output Column]" codePage="65001" '
                  f'dataType="text" description="Flat File Source Error Output Column" '
                  f'lineageId="{e(er)}.Columns[Flat File Source Error Output Column]" '
                  f'name="Flat File Source Error Output Column" />' + err_cols(er))
        self.comps.append(
            f'<component refId="{e(c)}" componentClassID="Microsoft.FlatFileSource" '
            f'contactInfo="Flat File Source;{CONTACT};1" description="Flat File Source" localeId="1033" '
            f'name="{e(name)}" usesDispositions="true" version="1"><properties>'
            f'{prop("RetainNulls", "true", "System.Boolean")}{prop("FileNameColumnName", "")}</properties>'
            f'{self._conn(c, cm, "FlatFileConnection")}<outputs>'
            f'<output refId="{e(o)}" name="Flat File Source Output"><outputColumns>{oc}</outputColumns>'
            f'<externalMetadataColumns isUsed="True">{ext}</externalMetadataColumns></output>'
            f'<output refId="{e(er)}" isErrorOut="true" name="Flat File Source Error Output">'
            f'<outputColumns>{errout}</outputColumns><externalMetadataColumns /></output></outputs></component>')
        self._node(c, pos)
        main = Out(o, "Flat File Source Output", [x.at(f"{o}.Columns[{x.name}]") for x in cols])
        error = Out(er, "Flat File Source Error Output", [])
        return main, error

    def ole_source(self, name, sql, cols, pos, cm="OlistDW"):
        c = self.cref(name)
        o, er = f"{c}.Outputs[OLE DB Source Output]", f"{c}.Outputs[OLE DB Source Error Output]"
        oc = "".join(
            f'<outputColumn refId="{e(o)}.Columns[{x.name}]" {x.attrs()} errorOrTruncationOperation="Conversion" '
            f'errorRowDisposition="FailComponent" externalMetadataColumnId="{e(o)}.ExternalColumns[{x.name}]" '
            f'lineageId="{e(o)}.Columns[{x.name}]" name="{x.name}" truncationRowDisposition="FailComponent" />'
            for x in cols)
        ext = "".join(f'<externalMetadataColumn refId="{e(o)}.ExternalColumns[{x.name}]" {x.attrs()} name="{x.name}" />'
                      for x in cols)
        ec = "".join(f'<outputColumn refId="{e(er)}.Columns[{x.name}]" {x.attrs()} '
                     f'lineageId="{e(er)}.Columns[{x.name}]" name="{x.name}" />' for x in cols) + err_cols(er)
        self.comps.append(
            f'<component refId="{e(c)}" componentClassID="Microsoft.OLEDBSource" contactInfo="OLE DB Source;{CONTACT};7" '
            f'description="OLE DB Source" localeId="1033" name="{e(name)}" usesDispositions="true" version="7"><properties>'
            f'{prop("CommandTimeout", "0", "System.Int32")}{prop("OpenRowset", "")}{prop("OpenRowsetVariable", "")}'
            f'{prop("SqlCommand", sql)}{prop("SqlCommandVariable", "")}{prop("DefaultCodePage", "1252", "System.Int32")}'
            f'{prop("AlwaysUseDefaultCodePage", "false", "System.Boolean")}'
            f'{prop("AccessMode", "2", "System.Int32", " typeConverter=\"AccessMode\"")}'
            f'{prop("ParameterMapping", "")}</properties>{self._conn(c, cm)}<outputs>'
            f'<output refId="{e(o)}" name="OLE DB Source Output"><outputColumns>{oc}</outputColumns>'
            f'<externalMetadataColumns isUsed="True">{ext}</externalMetadataColumns></output>'
            f'<output refId="{e(er)}" isErrorOut="true" name="OLE DB Source Error Output"><outputColumns>{ec}</outputColumns>'
            f'<externalMetadataColumns /></output></outputs></component>')
        self._node(c, pos)
        return Out(o, "OLE DB Source Output", [x.at(f"{o}.Columns[{x.name}]") for x in cols])

    # transformations -------------------------------------------------------
    def row_count(self, name, up, variable, pos):
        c = self.cref(name)
        i, o = f"{c}.Inputs[Row Count Input 1]", f"{c}.Outputs[Row Count Output 1]"
        self.comps.append(
            f'<component refId="{e(c)}" componentClassID="Microsoft.RowCount" contactInfo="Row Count;{CONTACT};0" '
            f'description="Counts rows as they pass through a data flow." name="{e(name)}" version="0"><properties>'
            f'{prop("VariableName", variable)}</properties><inputs>'
            f'<input refId="{e(i)}" name="Row Count Input 1"><externalMetadataColumns /></input></inputs><outputs>'
            f'<output refId="{e(o)}" name="Row Count Output 1" synchronousInputId="{e(i)}"><externalMetadataColumns />'
            f'</output></outputs></component>')
        self._path(up, i)
        self._node(c, pos)
        return Out(o, "Row Count Output 1", list(up.cols))

    def derived(self, name, up, new_cols, pos):
        """new_cols: list of (Col, friendly expression using [column] names). The expression is
        wrapped in an explicit cast to the column type."""
        c = self.cref(name)
        i, o, er = (f"{c}.Inputs[Derived Column Input]", f"{c}.Outputs[Derived Column Output]",
                    f"{c}.Outputs[Derived Column Error Output]")
        used, ocs, avail = [], [], []
        for col, fx in new_cols:
            friendly = f"{col.cast()}({fx})"
            expr, friendly, refs = self._expr(up, friendly)
            used += [r for r in refs if r not in used]
            lin = f"{o}.Columns[{col.name}]"
            ocs.append(
                f'<outputColumn refId="{e(lin)}" {col.attrs()} errorOrTruncationOperation="Computation" '
                f'errorRowDisposition="FailComponent" lineageId="{e(lin)}" name="{e(col.name)}" '
                f'truncationRowDisposition="FailComponent"><properties>'
                f'<property containsID="true" dataType="System.String" description="Derived Column Expression" name="Expression">{e(expr)}</property>'
                f'<property containsID="true" dataType="System.String" description="Derived Column Friendly Expression" '
                f'expressionType="Notify" name="FriendlyExpression">{e(friendly)}</property></properties></outputColumn>')
            avail.append(col.at(lin))
        self.comps.append(
            f'<component refId="{e(c)}" componentClassID="Microsoft.DerivedColumn" contactInfo="Derived Column;{CONTACT};0" '
            f'description="Creates new column values by applying expressions to transformation input columns." '
            f'name="{e(name)}" usesDispositions="true"><inputs>'
            f'<input refId="{e(i)}" description="Input to the Derived Column Transformation" name="Derived Column Input">'
            f'<inputColumns>{self._input_cols(i, used)}</inputColumns><externalMetadataColumns /></input></inputs><outputs>'
            f'<output refId="{e(o)}" description="Default Output of the Derived Column Transformation" exclusionGroup="1" '
            f'name="Derived Column Output" synchronousInputId="{e(i)}"><outputColumns>{"".join(ocs)}</outputColumns>'
            f'<externalMetadataColumns /></output>'
            f'<output refId="{e(er)}" description="Error Output of the Derived Column Transformation" exclusionGroup="1" '
            f'isErrorOut="true" name="Derived Column Error Output" synchronousInputId="{e(i)}"><outputColumns>'
            f'{err_cols(er)}</outputColumns><externalMetadataColumns /></output></outputs></component>')
        self._path(up, i)
        self._node(c, pos)
        return Out(o, "Derived Column Output", up.cols + avail)

    def data_conversion(self, name, up, conversions, pos, on_error="redirect"):
        """conversions: list of (source column name, target Col).
        on_error='redirect': a value that cannot be converted sends the row to the error output (returned second)
        on_error='ignore'  : the converted value becomes NULL and the row continues (a later rule rejects it)"""
        c = self.cref(name)
        i, o, er = (f"{c}.Inputs[Data Conversion Input]", f"{c}.Outputs[Data Conversion Output]",
                    f"{c}.Outputs[Data Conversion Error Output]")
        used, ocs, avail = [], [], []
        disp = "IgnoreFailure" if on_error == "ignore" else "RedirectRow"
        for src, col in conversions:
            s = up.col(src)
            if s not in used:
                used.append(s)
            lin = f"{o}.Columns[{col.name}]"
            ocs.append(
                f'<outputColumn refId="{e(lin)}" {col.attrs()} errorOrTruncationOperation="Conversion" '
                f'errorRowDisposition="{disp}" lineageId="{e(lin)}" name="{e(col.name)}" '
                f'truncationRowDisposition="{disp}"><properties>'
                f'<property containsID="true" dataType="System.Int32" description="Specifies the input column used as the source of data for the conversion." '
                f'name="SourceInputColumnLineageID">#{{{e(s.lineage)}}}</property>'
                f'{prop("FastParse", "false", "System.Boolean")}</properties></outputColumn>')
            avail.append(col.at(lin))
        self.comps.append(
            f'<component refId="{e(c)}" componentClassID="Microsoft.DataConvert" contactInfo="Data Conversion;{CONTACT};0" '
            f'description="Data Conversion" localeId="1033" name="{e(name)}" usesDispositions="true"><inputs>'
            f'<input refId="{e(i)}" name="Data Conversion Input"><inputColumns>{self._input_cols(i, used)}</inputColumns>'
            f'<externalMetadataColumns /></input></inputs><outputs>'
            f'<output refId="{e(o)}" exclusionGroup="1" name="Data Conversion Output" synchronousInputId="{e(i)}">'
            f'<outputColumns>{"".join(ocs)}</outputColumns><externalMetadataColumns /></output>'
            f'<output refId="{e(er)}" exclusionGroup="1" isErrorOut="true" name="Data Conversion Error Output" '
            f'synchronousInputId="{e(i)}"><outputColumns>{err_cols(er)}</outputColumns><externalMetadataColumns />'
            f'</output></outputs></component>')
        self._path(up, i)
        self._node(c, pos)
        return (Out(o, "Data Conversion Output", up.cols + avail),
                Out(er, "Data Conversion Error Output", err_avail(er, up.cols)))

    def lookup(self, name, up, sql, ref_cols, join, returns, pos, no_match="ignore", cm="OlistDW"):
        """Full-cache Lookup.
        ref_cols : Col list describing the reference query columns
        join     : list of (input column name, reference column name)
        returns  : list of (reference column name, new output column name)
        no_match : 'ignore'  -> row continues with NULL in the returned columns
                   'redirect'-> row goes to the 'Lookup No Match Output' (returned second)"""
        c = self.cref(name)
        i = f"{c}.Inputs[Lookup Input]"
        o, nm, er = (f"{c}.Outputs[Lookup Match Output]", f"{c}.Outputs[Lookup No Match Output]",
                     f"{c}.Outputs[Lookup Error Output]")
        refmap = {r.name: r for r in ref_cols}
        meta = "<referenceMetadata><referenceColumns>" + "".join(
            f'<referenceColumn name="{r.name}" dataType="{r.dts_type()}" length="{r.length}" '
            f'precision="{r.precision}" scale="{r.scale}" codePage="{r.codepage if r.dt == "str" else 0}"/>'
            for r in ref_cols) + "</referenceColumns></referenceMetadata>"
        join_in = [(up.col(a), b) for a, b in join]
        param_sql = (f"select * from ({sql}) [refTable] where " +
                     " and ".join(f"[refTable].[{b}] = ?" for _, b in join))
        param_map = "".join("#{" + a.lineage + "};" for a, _ in join_in)
        jprops = {a.name: b for a, b in join_in}
        incols = self._input_cols(i, [a for a, _ in join_in], extra=lambda col: (
            f'<property dataType="System.String" description="Specifies the column in the reference table that a column joins." '
            f'name="JoinToReferenceColumn">{e(jprops[col.name])}</property>'
            f'<property dataType="System.Null" description="Specifies the column in the reference table from which a column is copied." '
            f'name="CopyFromReferenceColumn" />'))
        ocs, avail = [], []
        for refname, outname in returns:
            col = refmap[refname].renamed(outname)
            lin = f"{o}.Columns[{outname}]"
            ocs.append(
                f'<outputColumn refId="{e(lin)}" {col.attrs()} errorOrTruncationOperation="Copy Column" '
                f'lineageId="{e(lin)}" name="{e(outname)}" '
                f'truncationRowDisposition="FailComponent"><properties>'
                f'<property dataType="System.String" description="Specifies the column in the reference table from which a column is copied." '
                f'name="CopyFromReferenceColumn">{e(refname)}</property></properties></outputColumn>')
            avail.append(col.at(lin))
        nomatch_behavior = "1" if no_match == "redirect" else "0"
        in_disp = "IgnoreFailure" if no_match == "ignore" else "FailComponent"
        self.comps.append(
            f'<component refId="{e(c)}" componentClassID="Microsoft.Lookup" contactInfo="Lookup;{CONTACT};6" '
            f'description="Looks up values in a reference dataset by using exact matching." name="{e(name)}" '
            f'usesDispositions="true" version="6"><properties>'
            f'<property dataType="System.String" description="Specifies the SQL statement that generates the lookup table." '
            f'expressionType="Notify" name="SqlCommand">{e(sql)}</property>'
            f'<property dataType="System.String" description="Specifies the actual SQL statement that is issued to the database for lookups." '
            f'expressionType="Notify" name="SqlCommandParam">{e(param_sql)}</property>'
            f'<property dataType="System.Int32" description="Specifies the type of connection used to access the reference dataset." '
            f'name="ConnectionType" typeConverter="LookupConnectionType">0</property>'
            f'<property dataType="System.Int32" description="Specifies the cache type of the lookup table." '
            f'name="CacheType" typeConverter="CacheType">0</property>'
            f'<property dataType="System.Int32" description="Specifies how the Lookup transformation handles rows without matching entries in the reference data set." '
            f'name="NoMatchBehavior" typeConverter="LookupNoMatchBehavior">{nomatch_behavior}</property>'
            f'<property dataType="System.Int32" description="Specifies the percentage of the cache that is allocated for rows with no matching entries in the reference dataset." '
            f'name="NoMatchCachePercentage">0</property>'
            f'<property dataType="System.Int32" description="Specifies the maximum memory usage for the reference table in the 32-bit environment." '
            f'name="MaxMemoryUsage">25</property>'
            f'<property dataType="System.Int64" description="Specifies the maximum memory usage for the reference table in the 64-bit environment." '
            f'name="MaxMemoryUsage64">25</property>'
            f'<property dataType="System.String" description="Specifies the XML metadata of the reference dataset." '
            f'name="ReferenceMetadataXml">{e(meta)}</property>'
            f'<property containsID="true" dataType="System.String" description="Specifies the mapping between input columns and the parameters of the SQL statement." '
            f'name="ParameterMap">{e(param_map)}</property>'
            f'<property dataType="System.Int32" description="Specifies the default code page to use when code page information is not available from the data source." '
            f'name="DefaultCodePage">1252</property>'
            f'<property dataType="System.Boolean" description="Indicates whether duplicate keys in the reference data are treated as errors." '
            f'name="TreatDuplicateKeysAsError">false</property></properties>'
            f'{self._conn(c, cm)}<inputs>'
            # SSIS 2025 validates the no-match disposition on the Match Output, not on the Lookup Input
            f'<input refId="{e(i)}" name="Lookup Input">'
            f'<inputColumns>{incols}</inputColumns><externalMetadataColumns /></input></inputs><outputs>'
            f'<output refId="{e(o)}" description="Output for rows that match entries in the reference dataset." exclusionGroup="1" '
            f'errorOrTruncationOperation="Lookup" errorRowDisposition="{in_disp}" '
            f'name="Lookup Match Output" synchronousInputId="{e(i)}"><outputColumns>{"".join(ocs)}</outputColumns>'
            f'<externalMetadataColumns /></output>'
            f'<output refId="{e(nm)}" description="Output for rows that do not match entries in the reference dataset." '
            f'exclusionGroup="1" name="Lookup No Match Output" synchronousInputId="{e(i)}"><externalMetadataColumns /></output>'
            f'<output refId="{e(er)}" description="Lookup Error Output" exclusionGroup="1" isErrorOut="true" '
            f'name="Lookup Error Output" synchronousInputId="{e(i)}"><outputColumns>{err_cols(er)}</outputColumns>'
            f'<externalMetadataColumns /></output></outputs></component>')
        self._path(up, i)
        self._node(c, pos)
        return (Out(o, "Lookup Match Output", up.cols + avail),
                Out(nm, "Lookup No Match Output", list(up.cols)))

    def conditional_split(self, name, up, conditions, default_name, pos):
        """conditions: list of (output name, friendly boolean expression). Returns dict name -> Out."""
        c = self.cref(name)
        i, er = f"{c}.Inputs[Conditional Split Input]", f"{c}.Outputs[Conditional Split Error Output]"
        used, outs, result = [], [], {}
        for k, (oname, fx) in enumerate(conditions):
            expr, friendly, refs = self._expr(up, fx)
            used += [r for r in refs if r not in used]
            oref = f"{c}.Outputs[{oname}]"
            outs.append(
                f'<output refId="{e(oref)}" description="Output {k + 1} of the Conditional Split Transformation" '
                f'errorOrTruncationOperation="Computation" errorRowDisposition="FailComponent" exclusionGroup="1" '
                f'name="{e(oname)}" synchronousInputId="{e(i)}" truncationRowDisposition="FailComponent"><properties>'
                f'<property dataType="System.Int32" description="Specifies the position of the condition in the list of conditions that the transformation evaluates. The evaluation order is from the lowest to the highest value." '
                f'name="EvaluationOrder">{k}</property>'
                f'<property dataType="System.String" description="Specifies the expression. This expression should evaluate to True or False." '
                f'expressionType="Notify" name="FriendlyExpression">{e(friendly)}</property>'
                f'<property containsID="true" dataType="System.String" description="Specifies the expression with the lineage identifiers instead of column names." '
                f'name="Expression">{e(expr)}</property></properties><externalMetadataColumns /></output>')
            result[oname] = Out(oref, oname, list(up.cols))
        dref = f"{c}.Outputs[{default_name}]"
        outs.append(
            f'<output refId="{e(dref)}" description="Default Output of the Conditional Split Transformation" '
            f'exclusionGroup="1" name="{e(default_name)}" synchronousInputId="{e(i)}"><properties>'
            f'<property dataType="System.Boolean" description="Specifies whether the output is the default output." '
            f'name="IsDefaultOut">true</property></properties><externalMetadataColumns /></output>')
        result[default_name] = Out(dref, default_name, list(up.cols))
        outs.append(
            f'<output refId="{e(er)}" description="Error Output of the Conditional Split Transformation" exclusionGroup="1" '
            f'isErrorOut="true" name="Conditional Split Error Output" synchronousInputId="{e(i)}"><outputColumns>'
            f'{err_cols(er)}</outputColumns><externalMetadataColumns /></output>')
        self.comps.append(
            f'<component refId="{e(c)}" componentClassID="Microsoft.ConditionalSplit" contactInfo="Conditional Split;{CONTACT};0" '
            f'description="Routes data rows to different outputs depending on the content of the data." '
            f'name="{e(name)}" usesDispositions="true"><inputs>'
            f'<input refId="{e(i)}" description="Input to the Conditional Split Transformation" name="Conditional Split Input">'
            f'<inputColumns>{self._input_cols(i, used)}</inputColumns><externalMetadataColumns /></input></inputs>'
            f'<outputs>{"".join(outs)}</outputs></component>')
        self._path(up, i)
        self._node(c, pos)
        return result

    # destination ------------------------------------------------------------
    def ole_destination(self, name, up, table, table_cols, mapping, pos, fast_options="TABLOCK,CHECK_CONSTRAINTS",
                        cm="OlistDW"):
        """table_cols: every column of the target table (external metadata, mapped or not).
        mapping: list of (upstream column name, table column name)."""
        c = self.cref(name)
        i, er = f"{c}.Inputs[OLE DB Destination Input]", f"{c}.Outputs[OLE DB Destination Error Output]"
        ext = "".join(f'<externalMetadataColumn refId="{e(i)}.ExternalColumns[{x.name}]" {x.attrs()} name="{x.name}" />'
                      for x in table_cols)
        tnames = {x.name: x for x in table_cols}
        ics = []
        for src, dst in mapping:
            s = up.col(src)
            t = tnames[dst]
            if (s.dt, s.length, s.precision, s.scale) != (t.dt, t.length, t.precision, t.scale):
                raise ValueError(f"{name}: type mismatch {src} {s.dt}({s.length},{s.precision},{s.scale}) -> "
                                 f"{dst} {t.dt}({t.length},{t.precision},{t.scale})")
            ics.append(f'<inputColumn refId="{e(i)}.Columns[{e(s.name)}]" {s.cached()} '
                       f'externalMetadataColumnId="{e(i)}.ExternalColumns[{dst}]" lineageId="{e(s.lineage)}" />')
        self.comps.append(
            f'<component refId="{e(c)}" componentClassID="Microsoft.OLEDBDestination" contactInfo="OLE DB Destination;{CONTACT};4" '
            f'description="OLE DB Destination" name="{e(name)}" usesDispositions="true" version="4"><properties>'
            f'{prop("CommandTimeout", "0", "System.Int32")}{prop("OpenRowset", table)}{prop("OpenRowsetVariable", "")}'
            f'{prop("SqlCommand", "")}{prop("DefaultCodePage", "1252", "System.Int32")}'
            f'{prop("AlwaysUseDefaultCodePage", "false", "System.Boolean")}'
            f'{prop("AccessMode", "3", "System.Int32", " typeConverter=\"AccessMode\"")}'
            f'{prop("FastLoadKeepIdentity", "false", "System.Boolean")}{prop("FastLoadKeepNulls", "false", "System.Boolean")}'
            f'{prop("FastLoadOptions", fast_options)}{prop("FastLoadMaxInsertCommitSize", "2147483647", "System.Int32")}'
            f'</properties>{self._conn(c, cm)}<inputs>'
            f'<input refId="{e(i)}" errorOrTruncationOperation="Insert" errorRowDisposition="FailComponent" '
            f'hasSideEffects="true" name="OLE DB Destination Input"><inputColumns>{"".join(ics)}</inputColumns>'
            f'<externalMetadataColumns isUsed="True">{ext}</externalMetadataColumns></input></inputs><outputs>'
            f'<output refId="{e(er)}" exclusionGroup="1" isErrorOut="true" name="OLE DB Destination Error Output" '
            f'synchronousInputId="{e(i)}"><outputColumns>{err_cols(er)}</outputColumns><externalMetadataColumns />'
            f'</output></outputs></component>')
        self._path(up, i)
        self._node(c, pos)

    # serialisation ------------------------------------------------------------
    def xml(self):
        return (f'<DTS:Executable DTS:refId="{e(self.ref)}" DTS:CreationName="Microsoft.Pipeline" '
                f'DTS:DelayValidation="True" DTS:Description="{e(self.description or "Data Flow Task")}" '
                f'DTS:DTSID="{gid(self.pkg.name + self.ref)}" DTS:ExecutableType="Microsoft.Pipeline" DTS:LocaleID="-1" '
                f'DTS:ObjectName="{e(self.name)}" DTS:TaskContact="Performs high-performance data extraction, '
                f'transformation and loading;Microsoft Corporation; Microsoft SQL Server; (C) Microsoft Corporation; '
                f'All Rights Reserved;http://www.microsoft.com/sql/support/default.asp;1"><DTS:Variables />'
                f'<DTS:ObjectData><pipeline version="1"><components>{"".join(self.comps)}</components>'
                f'<paths>{"".join(self.paths)}</paths></pipeline></DTS:ObjectData></DTS:Executable>')

    def layout(self):
        nodes = "".join(f'<NodeLayout Size="{w},42" Id="{e(r)}" TopLeft="{x * 230 + 20},{y * 90 + 20}" />'
                        for r, (x, y), w in self.nodes)
        return (f'<TaskHost design-time-name="{e(self.ref)}"><LayoutInfo><GraphLayout Capacity="64" '
                f'xmlns="clr-namespace:Microsoft.SqlServer.IntegrationServices.Designer.Model.Serialization;assembly=Microsoft.SqlServer.IntegrationServices.Graph" '
                f'xmlns:mssgle="clr-namespace:Microsoft.SqlServer.Graph.LayoutEngine;assembly=Microsoft.SqlServer.Graph" '
                f'xmlns:assembly="http://schemas.microsoft.com/winfx/2006/xaml">{nodes}</GraphLayout></LayoutInfo></TaskHost>')


# --------------------------------------------------------------------------- control flow
class SqlTask:
    def __init__(self, pkg, name, sql, params=(), description="Execute SQL Task"):
        """params: list of variable names (User::X) bound in order to the ? markers (OLE DB, Int32)."""
        self.pkg, self.name, self.sql, self.params, self.description = pkg, name, sql, params, description
        self.ref = "Package\\" + name
        pkg.executables.append(self)

    def xml(self):
        binds = "".join(
            f'<SQLTask:ParameterBinding SQLTask:ParameterName="{k}" SQLTask:DtsVariableName="{v}" '
            f'SQLTask:ParameterDirection="Input" SQLTask:DataType="3" SQLTask:ParameterSize="-1" />'
            for k, v in enumerate(self.params))
        return (f'<DTS:Executable DTS:refId="{e(self.ref)}" DTS:CreationName="Microsoft.ExecuteSQLTask" '
                f'DTS:Description="{e(self.description)}" DTS:DTSID="{gid(self.pkg.name + self.ref)}" '
                f'DTS:ExecutableType="Microsoft.ExecuteSQLTask" DTS:LocaleID="-1" DTS:ObjectName="{e(self.name)}" '
                f'DTS:TaskContact="Execute SQL Task; Microsoft Corporation; SQL Server 2019; (C) Microsoft Corporation; All Rights Reserved;http://www.microsoft.com/sql/support/default.asp;1" '
                f'DTS:ThreadHint="0"><DTS:Variables /><DTS:ObjectData>'
                f'<SQLTask:SqlTaskData SQLTask:Connection="{self.pkg.cm_ids["OlistDW"]}" SQLTask:TimeOut="0" SQLTask:BypassPrepare="True" '
                f'SQLTask:SqlStatementSource="{e(self.sql)}" xmlns:SQLTask="{NS_SQLTASK}">{binds}</SQLTask:SqlTaskData>'
                f'</DTS:ObjectData></DTS:Executable>')


class ExecPackageTask:
    def __init__(self, pkg, name, child):
        self.pkg, self.name, self.child = pkg, name, child
        self.ref = "Package\\" + name
        pkg.executables.append(self)

    def xml(self):
        return (f'<DTS:Executable DTS:refId="{e(self.ref)}" DTS:CreationName="Microsoft.ExecutePackageTask" '
                f'DTS:Description="Execute Package Task" DTS:DTSID="{gid(self.pkg.name + self.ref)}" '
                f'DTS:ExecutableType="Microsoft.ExecutePackageTask" DTS:LocaleID="-1" DTS:ObjectName="{e(self.name)}" '
                f'DTS:TaskContact="Microsoft Corporation; Microsoft SQL Server; Microsoft Corporation; All Rights Reserved;http://www.microsoft.com/sql/support/default.asp;1">'
                f'<DTS:Variables /><DTS:ObjectData><ExecutePackageTask><UseProjectReference>True</UseProjectReference>'
                f'<PackageName>{e(self.child)}</PackageName></ExecutePackageTask></DTS:ObjectData></DTS:Executable>')


class Package:
    def __init__(self, name, description):
        self.name, self.description = name, description
        self.executables, self.constraints, self.variables = [], [], []
        self.flat_files = []          # (name, file, columns, crlf, check_row_delimiters)
        self.cm_ids = {"OlistDW": gid(name + "/cm/OlistDW")}
        self.positions = {}
        self.variable("ServerName", "localhost", "String")   # SQL Server instance, e.g. localhost\\SQLEXPRESS

    @property
    def dtsid(self):
        return gid(self.name + "/package")

    def variable(self, name, value=0, kind="Int32"):
        self.variables.append((name, value, kind))
        return "User::" + name

    def flat_file(self, name, filename, cols, crlf=False, check_row_delimiters=True):
        self.cm_ids[name] = gid(self.name + "/cm/" + name)
        self.flat_files.append((name, filename, cols, crlf, check_row_delimiters))

    def then(self, a, b, value="Success"):
        self.constraints.append((a, b, value))

    def place(self, task, x, y):
        self.positions[task.ref] = (x, y)

    # ---------------------------------------------------------------------
    def _connections(self):
        oledb_expr = ('"Data Source=" + @[User::ServerName] + ";Initial Catalog=OlistDW;Provider=MSOLEDBSQL19;'
                      'Integrated Security=SSPI;Trust Server Certificate=True;Application Name=OlistETL;Auto Translate=False;"')
        out = [f'<DTS:ConnectionManager DTS:refId="Package.ConnectionManagers[OlistDW]" DTS:CreationName="OLEDB" '
               f'DTS:DTSID="{self.cm_ids["OlistDW"]}" DTS:ObjectName="OlistDW">'
               f'<DTS:PropertyExpression DTS:Name="ConnectionString">{e(oledb_expr)}</DTS:PropertyExpression>'
               f'<DTS:ObjectData><DTS:ConnectionManager DTS:ConnectionString="Data Source=localhost;Initial Catalog=OlistDW;'
               f'Provider=MSOLEDBSQL19;Integrated Security=SSPI;Trust Server Certificate=True;Application Name=OlistETL;Auto Translate=False;" />'
               f'</DTS:ObjectData></DTS:ConnectionManager>']
        for name, fname, cols, crlf, check in self.flat_files:
            row = "_x000D__x000A_" if crlf else "_x000A_"
            fcols = []
            for k, c in enumerate(cols):
                delim = row if k == len(cols) - 1 else "_x002C_"
                fcols.append(f'<DTS:FlatFileColumn DTS:ColumnType="Delimited" DTS:ColumnDelimiter="{delim}" '
                             f'DTS:MaximumWidth="{c.length}" DTS:DataType="130" DTS:TextQualified="True" '
                             f'DTS:ObjectName="{e(c.name)}" DTS:DTSID="{gid(self.name + name + c.name)}" DTS:CreationName="" />')
            expr = f'@[User::DataFolder] + "{fname}"'
            out.append(
                f'<DTS:ConnectionManager DTS:refId="Package.ConnectionManagers[{name}]" DTS:CreationName="FLATFILE" '
                f'DTS:DTSID="{self.cm_ids[name]}" DTS:ObjectName="{name}">'
                f'<DTS:PropertyExpression DTS:Name="ConnectionString">{e(expr)}</DTS:PropertyExpression>'
                f'<DTS:ObjectData><DTS:ConnectionManager DTS:Format="Delimited" DTS:LocaleID="1033" '
                f'DTS:HeaderRowDelimiter="{row}" DTS:ColumnNamesInFirstDataRow="True" DTS:RowDelimiter="" '
                f'DTS:TextQualifier="_x0022_" DTS:CodePage="65001" '
                f'DTS:AlwaysCheckForRowDelimiters="{"True" if check else "False"}" '
                f'DTS:ConnectionString="{e(DEFAULT_FOLDER + fname)}">'
                f'<DTS:FlatFileColumns>{"".join(fcols)}</DTS:FlatFileColumns></DTS:ConnectionManager>'
                f'</DTS:ObjectData></DTS:ConnectionManager>')
        return "<DTS:ConnectionManagers>" + "".join(out) + "</DTS:ConnectionManagers>"

    def _variables(self):
        out = []
        for name, value, kind in self.variables:
            dt = {"Int32": 3, "String": 8}[kind]
            out.append(f'<DTS:Variable DTS:CreationName="" DTS:DTSID="{gid(self.name + "/var/" + name)}" '
                       f'DTS:IncludeInDebugDump="{"6789" if kind == "Int32" else "2345"}" DTS:Namespace="User" '
                       f'DTS:ObjectName="{name}"><DTS:VariableValue DTS:DataType="{dt}">{e(value)}</DTS:VariableValue>'
                       f'</DTS:Variable>')
        return "<DTS:Variables>" + "".join(out) + "</DTS:Variables>"

    def _constraints(self):
        out = []
        for k, (a, b, val) in enumerate(self.constraints):
            nm = "Constraint" if k == 0 else f"Constraint {k}"
            v = {"Success": "", "Completion": ' DTS:Value="2"', "Failure": ' DTS:Value="1"'}[val]
            out.append(f'<DTS:PrecedenceConstraint DTS:refId="Package.PrecedenceConstraints[{nm}]" DTS:CreationName="" '
                       f'DTS:DTSID="{gid(self.name + "/pc/" + str(k))}" DTS:From="{e(a.ref)}" DTS:LogicalAnd="True" '
                       f'DTS:ObjectName="{nm}" DTS:To="{e(b.ref)}"{v} />')
        return "<DTS:PrecedenceConstraints>" + "".join(out) + "</DTS:PrecedenceConstraints>" if out else ""

    def _design(self):
        nodes = "".join(
            f'<NodeLayout Size="{240},42" Id="{e(t.ref)}" TopLeft="{self.positions.get(t.ref, (0, k))[0] * 270 + 20},'
            f'{self.positions.get(t.ref, (0, k))[1] * 100 + 20}" />'
            for k, t in enumerate(self.executables))
        pkg = (f'<Package design-time-name="Package"><LayoutInfo><GraphLayout Capacity="64" '
               f'xmlns="clr-namespace:Microsoft.SqlServer.IntegrationServices.Designer.Model.Serialization;assembly=Microsoft.SqlServer.IntegrationServices.Graph" '
               f'xmlns:mssgle="clr-namespace:Microsoft.SqlServer.Graph.LayoutEngine;assembly=Microsoft.SqlServer.Graph" '
               f'xmlns:assembly="http://schemas.microsoft.com/winfx/2006/xaml">{nodes}</GraphLayout></LayoutInfo></Package>')
        flows = "".join(t.layout() for t in self.executables if isinstance(t, DataFlow))
        inner = f'<?xml version="1.0"?><Objects Version="8">{pkg}{flows}</Objects>'
        return f"<DTS:DesignTimeProperties><![CDATA[{inner}]]></DTS:DesignTimeProperties>"

    def xml(self):
        now = datetime(2026, 12, 3, 12, 0, 0).strftime("%m/%d/%Y %H:%M:%S")
        body = (self._connections() + self._variables() +
                "<DTS:Executables>" + "".join(t.xml() for t in self.executables) + "</DTS:Executables>" +
                self._constraints() + self._design())
        return (f'<?xml version="1.0"?>\n<DTS:Executable xmlns:DTS="{NS_DTS}" DTS:refId="Package" '
                f'DTS:CreationDate="{now}" DTS:CreationName="Microsoft.Package" DTS:CreatorComputerName="OLIST-BI" '
                f'DTS:CreatorName="OLIST-BI\\team" DTS:Description="{e(self.description)}" DTS:DTSID="{self.dtsid}" '
                f'DTS:ExecutableType="Microsoft.Package" DTS:LastModifiedProductVersion="{PRODUCT_VERSION}" '
                f'DTS:LocaleID="1033" DTS:ObjectName="{e(self.name)}" DTS:PackageType="5" DTS:ProtectionLevel="0" '
                f'DTS:VersionBuild="1" DTS:VersionGUID="{gid(self.name + "/version")}">'
                f'<DTS:Property DTS:Name="PackageFormatVersion">8</DTS:Property>{body}</DTS:Executable>')
