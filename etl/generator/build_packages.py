"""
build_packages.py - generates the SSIS project etl/OlistETL/ for the OlistDW star schema.

    python etl/generator/build_packages.py        then   python etl/generator/validate_packages.py
                                                          python etl/generator/simulate_etl.py

    00_Master.dtsx           runs 01 -> 02 -> 03, then checks the row counts
    01_Load_Staging.dtsx     1 task: EXEC etl.usp_LoadStaging (BULK INSERT of the 9 CSV files)
    02_Load_Dimensions.dtsx  reset (truncate) + one data flow per dimension (7)
    03_Load_Fact.dtsx        truncate + one data flow for FactOrderItems

Every data flow has the same simple shape, read from top to bottom in Visual Studio:
    Source (etl.vw_Src* view) -> Data Conversion -> Lookup(s) -> Derived Column -> Conditional Split
        -> "Valid" rows    -> OLE DB Destination (dw table)
        -> "Rejected" rows -> OLE DB Destination (etl.RejectedRows, with the reason)
The Derived Column computes the business rules AND a RejectReason column (NULL when the row is valid);
the Conditional Split only tests !ISNULL([RejectReason]).
Column types of every destination come from dw_design/model.py.
"""
import re
import sys
from pathlib import Path

from ssis_xml import B, I2, I4, N, TS, U1, W, DataFlow, ExecPackageTask, Package, SqlTask, e, gid

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "dw_design"))
import model as M  # noqa: E402

OUT = ROOT / "etl" / "OlistETL"


# ----------------------------------------------------------------------------- model -> SSIS types
def ssis_col(name, sqltype):
    t = sqltype.upper()
    simple = {"INT": I4, "SMALLINT": I2, "TINYINT": U1, "BIT": B, "DATETIME": TS}
    if t in simple:
        return simple[t](name)
    m = re.fullmatch(r"DECIMAL\((\d+),(\d+)\)", t)
    if m:
        return N(name, int(m.group(1)), int(m.group(2)))
    m = re.fullmatch(r"NVARCHAR\((\d+)\)", t)
    if m:
        return W(name, int(m.group(1)))
    raise ValueError(f"no SSIS type for {sqltype}")


def table_cols(t):
    return [ssis_col(c[0], c[1]) for c in t.columns]


def loadable(t):
    """Columns written by SSIS: all except IDENTITY keys and GETDATE() defaults."""
    return [c[0] for c in t.columns if not (c[0] in M.IDENTITY and c[3].startswith("PK")) and c[0] not in M.DEFAULT_NOW]


def same(names):
    return [(n, n) for n in names]


def reject_columns(table, key_expr, reason_expr):
    """The 3 columns every Derived Column adds for the reject path."""
    return [(W("RejTable", 50), f'"{table}"'), (W("RejKey", 100), key_expr), (W("RejectReason", 200), reason_expr)]


def split_and_load(df, s, table, x=0, y=0):
    """Conditional Split -> dw table (Valid) / etl.RejectedRows (Rejected)."""
    short = table.name.split(".")[1]
    sp = df.conditional_split("CSPL Valid or rejected", s, [("Rejected", "!ISNULL([RejectReason])")], "Valid", (x, y))
    df.ole_destination(f"DST {short}", sp["Valid"], f"[dw].[{short}]", table_cols(table), same(loadable(table)),
                       (x, y + 1))
    df.ole_destination("DST Rejected rows", sp["Rejected"], "[etl].[RejectedRows]", table_cols(M.REJECTED),
                       [("RejTable", "TableName"), ("RejKey", "BusinessKey"), ("RejectReason", "Reason")],
                       (x + 1, y + 1), fast_options="CHECK_CONSTRAINTS")


def reasons(*rules):
    """[(condition, message), ...] -> cond1 ? msg1 : cond2 ? msg2 : NULL (NULL = valid row).
    A message is a plain text, or an SSIS expression when it starts with a double quote."""
    s = "NULL(DT_WSTR,200)"
    for cond, msg in reversed(rules):
        text = msg if msg.startswith('"') else f'"{msg}"'
        s = f"({cond}) ? {text} : {s}"
    return s


def date_key(ts):
    return f"ISNULL([{ts}]) ? NULL(DT_I4) : YEAR([{ts}]) * 10000 + MONTH([{ts}]) * 100 + DAY([{ts}])"


def unknown(k):
    return f"ISNULL([Lkp{k}]) ? -1 : [Lkp{k}]"


def hours_or_days(a, b, divisor):
    return (f"(ISNULL([{a}]) || ISNULL([{b}])) ? NULL(DT_NUMERIC,8,2) : "
            f'(DT_NUMERIC,8,2)(DATEDIFF("mi",[{a}],[{b}]) / {divisor})')


def outside_dimdate(ts):
    return f"(!ISNULL([{ts}]) && (YEAR([{ts}]) < 2016 || YEAR([{ts}]) > 2018))"


# Lookup reference queries. Business keys are cast to the type of the source column (exact match).
LKP = {
    "Customer": ("SELECT CustomerKey, CAST(CustomerID AS NVARCHAR(50)) AS CustomerID FROM dw.DimCustomer WHERE CustomerKey > 0",
                 [I4("CustomerKey"), W("CustomerID", 50)]),
    "Product": ("SELECT ProductKey, CAST(ProductID AS NVARCHAR(50)) AS ProductID FROM dw.DimProduct WHERE ProductKey > 0",
                [I4("ProductKey"), W("ProductID", 50)]),
    "Seller": ("SELECT SellerKey, CAST(SellerID AS NVARCHAR(50)) AS SellerID FROM dw.DimSeller WHERE SellerKey > 0",
               [I4("SellerKey"), W("SellerID", 50)]),
    "OrderStatus": ("SELECT OrderStatusKey, CAST(StatusCode AS NVARCHAR(30)) AS StatusCode FROM dw.DimOrderStatus "
                    "WHERE OrderStatusKey > 0", [I4("OrderStatusKey"), W("StatusCode", 30)]),
    "PaymentType": ("SELECT PaymentTypeKey, CAST(PaymentTypeCode AS NVARCHAR(30)) AS PaymentTypeCode FROM dw.DimPaymentType "
                    "WHERE PaymentTypeKey > 0", [I4("PaymentTypeKey"), W("PaymentTypeCode", 30)]),
    "Geography": ("SELECT GeographyKey, ZipCodePrefix, City, StateCode FROM dw.DimGeography WHERE GeographyKey > 0",
                  [I4("GeographyKey"), W("ZipCodePrefix", 5), W("City", 60), W("StateCode", 2)]),
}


# ============================================================================= 01 staging
def build_staging():
    p = Package("01_Load_Staging", "Loads the 9 Olist CSV files into the stg tables (truncate + BULK INSERT).")
    t = SqlTask(p, "SQL Load the 9 CSV files into staging", "EXEC etl.usp_LoadStaging;",
                description="Empties and reloads the 9 stg tables from C:\\Users\\Public\\olist_data\\ "
                            "(folder set in etl.usp_LoadStaging, 02_create_staging.sql).")
    p.place(t, 0, 0)
    return p


# ============================================================================= 02 dimensions
def build_dimensions():
    p = Package("02_Load_Dimensions", "Truncate step, then one data flow per dimension of the star schema.")
    reset = SqlTask(p, "SQL Reset warehouse",
                    "EXEC dw.usp_ResetWarehouse;   -- empties the fact and the 7 dimensions, re-adds the -1 members\n"
                    "DELETE etl.RejectedRows;",
                    description="Truncate step: running the ETL twice never duplicates data.")
    flows = []

    # ---- DimDate: Source -> Derived Column -> Destination ------------------------------
    df = DataFlow(p, "DFT DimDate", "Every day 2016-2018 -> dw.DimDate")
    derived = ("DateKey", "QuarterName", "YearMonth", "YearMonthNum")
    date_src = [c for c in table_cols(M.DIM_DATE) if c.name not in derived]
    s = df.ole_source("SRC Days 2016-2018", "SELECT " + ", ".join(f"[{c.name}]" for c in date_src) +
                      "\nFROM etl.vw_SrcDate", date_src, (0, 0))
    s = df.derived("DER Date key and labels", s, [
        (I4("DateKey"), "YEAR([FullDate]) * 10000 + MONTH([FullDate]) * 100 + DAY([FullDate])"),
        (W("QuarterName", 2), '"Q" + (DT_WSTR,1)[Quarter]'),
        (W("YearMonth", 7), '(DT_WSTR,4)[Year] + "-" + RIGHT("0" + (DT_WSTR,2)[Month],2)'),
        (I4("YearMonthNum"), "[Year] * 100 + [Month]"),
    ], (0, 1))
    df.ole_destination("DST DimDate", s, "[dw].[DimDate]", table_cols(M.DIM_DATE), same(loadable(M.DIM_DATE)), (0, 2))
    flows.append(df)

    # ---- DimOrderStatus -------------------------------------------------------------------
    df = DataFlow(p, "DFT DimOrderStatus", "Distinct order statuses -> dw.DimOrderStatus")
    s = df.ole_source("SRC Order statuses", "SELECT StatusCode FROM etl.vw_SrcOrderStatus", [W("StatusCode", 20)], (0, 0))
    s = df.derived("DER Status label and group", s, [
        (W("StatusLabel", 20), "UPPER(SUBSTRING([StatusCode],1,1)) + SUBSTRING([StatusCode],2,LEN([StatusCode]))"),
        (W("StatusGroup", 20), '[StatusCode] == "delivered" ? "Completed" : '
                               '([StatusCode] == "canceled" || [StatusCode] == "unavailable") ? "Failed" : "In progress"'),
        (B("IsDelivered"), '[StatusCode] == "delivered"'),
        (B("IsFailed"), '[StatusCode] == "canceled" || [StatusCode] == "unavailable"'),
    ], (0, 1))
    df.ole_destination("DST DimOrderStatus", s, "[dw].[DimOrderStatus]", table_cols(M.DIM_STATUS),
                       same(loadable(M.DIM_STATUS)), (0, 2))
    flows.append(df)

    # ---- DimPaymentType -------------------------------------------------------------------
    df = DataFlow(p, "DFT DimPaymentType", "Distinct payment types -> dw.DimPaymentType")
    s = df.ole_source("SRC Payment types", "SELECT PaymentTypeCode FROM etl.vw_SrcPaymentType",
                      [W("PaymentTypeCode", 20)], (0, 0))
    s = df.derived("DER Payment label", s, [
        (W("PaymentTypeLabel", 20),
         '[PaymentTypeCode] == "credit_card" ? "Credit card" : [PaymentTypeCode] == "debit_card" ? "Debit card" : '
         '[PaymentTypeCode] == "boleto" ? "Boleto" : [PaymentTypeCode] == "voucher" ? "Voucher" : '
         '[PaymentTypeCode] == "not_defined" ? "Not defined" : '
         'UPPER(SUBSTRING([PaymentTypeCode],1,1)) + REPLACE(SUBSTRING([PaymentTypeCode],2,LEN([PaymentTypeCode])),"_"," ")'),
    ], (0, 1))
    df.ole_destination("DST DimPaymentType", s, "[dw].[DimPaymentType]", table_cols(M.DIM_PAYTYPE),
                       same(loadable(M.DIM_PAYTYPE)), (0, 2))
    flows.append(df)

    # ---- DimGeography: Source -> Lookup -> Derived Column -> Conditional Split ------------
    df = DataFlow(p, "DFT DimGeography", "Customer and seller places + coordinates + state/region -> dw.DimGeography")
    s = df.ole_source("SRC Places", "SELECT ZipCodePrefix, City, StateCode, Latitude, Longitude FROM etl.vw_SrcGeography",
                      [W("ZipCodePrefix", 5), W("City", 60), W("StateCode", 2), N("Latitude", 9, 6), N("Longitude", 9, 6)],
                      (0, 0))
    s, _ = df.lookup("LKP State name and region", s, "SELECT StateCode, StateName, Region FROM stg.RefStateRegion",
                     [W("StateCode", 2), W("StateName", 30), W("Region", 20)], [("StateCode", "StateCode")],
                     [("StateName", "StateName"), ("Region", "Region")], (0, 1), no_match="ignore")
    s = df.derived("DER Reject reason", s, reject_columns(
        "dw.DimGeography", '[ZipCodePrefix] + " " + [City] + " " + [StateCode]',
        reasons(("ISNULL([StateName])", '"Unknown state code: " + [StateCode]'))), (0, 2))
    split_and_load(df, s, M.DIM_GEOGRAPHY, 0, 3)
    flows.append(df)

    # ---- DimCustomer / DimSeller: Source -> Data Conversion -> Derived Column -> Split ----
    df = DataFlow(p, "DFT DimCustomer", "stg.Customers -> dw.DimCustomer")
    s = df.ole_source("SRC Customers", "SELECT customer_id, customer_unique_id, DupRank FROM etl.vw_SrcCustomer",
                      [W("customer_id", 50), W("customer_unique_id", 50), I4("DupRank")], (0, 0))
    s, _ = df.data_conversion("DCV Keys to 32 characters", s, [("customer_id", W("CustomerID", 32)),
                                                               ("customer_unique_id", W("CustomerUniqueID", 32))],
                              (0, 1), on_error="ignore")
    s = df.derived("DER Reject reason", s, reject_columns("dw.DimCustomer", "[customer_id]", reasons(
        ("[DupRank] > 1", "Duplicate customer_id"),
        ("ISNULL([CustomerID]) || LEN([CustomerID]) != 32", "Invalid customer_id"),
        ("ISNULL([CustomerUniqueID]) || LEN([CustomerUniqueID]) != 32", "Invalid customer_unique_id"))), (0, 2))
    split_and_load(df, s, M.DIM_CUSTOMER, 0, 3)
    flows.append(df)

    df = DataFlow(p, "DFT DimSeller", "stg.Sellers -> dw.DimSeller")
    s = df.ole_source("SRC Sellers", "SELECT seller_id, DupRank FROM etl.vw_SrcSeller", [W("seller_id", 50), I4("DupRank")],
                      (0, 0))
    s, _ = df.data_conversion("DCV Key to 32 characters", s, [("seller_id", W("SellerID", 32))], (0, 1), on_error="ignore")
    s = df.derived("DER Reject reason", s, reject_columns("dw.DimSeller", "[seller_id]", reasons(
        ("[DupRank] > 1", "Duplicate seller_id"),
        ("ISNULL([SellerID]) || LEN([SellerID]) != 32", "Invalid seller_id"))), (0, 2))
    split_and_load(df, s, M.DIM_SELLER, 0, 3)
    flows.append(df)

    # ---- DimProduct: Source -> Lookup -> Data Conversion -> Derived Column -> Split --------
    df = DataFlow(p, "DFT DimProduct", "stg.Products + English category names -> dw.DimProduct")
    s = df.ole_source("SRC Products", "SELECT product_id, category_pt, name_length_text, description_length_text, "
                      "photos_qty_text, weight_g_text, length_cm_text, height_cm_text, width_cm_text, DupRank\n"
                      "FROM etl.vw_SrcProduct",
                      [W("product_id", 50), W("category_pt", 100), W("name_length_text", 10),
                       W("description_length_text", 10), W("photos_qty_text", 10), W("weight_g_text", 20),
                       W("length_cm_text", 20), W("height_cm_text", 20), W("width_cm_text", 20), I4("DupRank")], (0, 0))
    s, _ = df.lookup("LKP English category name", s, "SELECT category_pt, category_en FROM etl.vw_RefCategory",
                     [W("category_pt", 100), W("category_en", 60)], [("category_pt", "category_pt")],
                     [("category_en", "LkpCategoryEN")], (0, 1), no_match="ignore")
    s, _ = df.data_conversion("DCV Text to numbers", s, [
        ("product_id", W("ProductID", 32)), ("name_length_text", I2("NameLength")),
        ("description_length_text", I2("DescriptionLength")), ("photos_qty_text", U1("PhotosQty")),
        ("weight_g_text", I4("WeightRaw")), ("length_cm_text", I2("LengthCm")),
        ("height_cm_text", I2("HeightCm")), ("width_cm_text", I2("WidthCm"))], (0, 2), on_error="ignore")
    s = df.derived("DER Category, weight and reject reason", s, [
        (W("CategoryPT", 60), 'ISNULL([category_pt]) ? "sem_categoria" : [category_pt]'),
        (W("CategoryEN", 60), 'ISNULL([category_pt]) ? "Unknown" : (ISNULL([LkpCategoryEN]) ? [category_pt] : [LkpCategoryEN])'),
        (I4("WeightG"), "(ISNULL([WeightRaw]) || [WeightRaw] == 0) ? NULL(DT_I4) : [WeightRaw]"),
        (I4("VolumeCm3"), "(DT_I4)[LengthCm] * (DT_I4)[HeightCm] * (DT_I4)[WidthCm]"),
        (W("WeightClass", 20), '(ISNULL([WeightRaw]) || [WeightRaw] == 0) ? "Unknown" : [WeightRaw] < 1000 ? "Light" : '
                               '[WeightRaw] <= 5000 ? "Medium" : [WeightRaw] <= 20000 ? "Heavy" : "Very heavy"'),
    ] + reject_columns("dw.DimProduct", "[product_id]", reasons(
        ("[DupRank] > 1", "Duplicate product_id"),
        ("ISNULL([ProductID]) || LEN([ProductID]) != 32", "Invalid product_id"))), (0, 3))
    split_and_load(df, s, M.DIM_PRODUCT, 0, 4)
    flows.append(df)

    for k, f in enumerate(flows):
        p.then(reset, f)
        p.place(f, k % 4, 1 + k // 4)
    p.place(reset, 1, 0)
    return p


# ============================================================================= 03 fact
def build_fact():
    p = Package("03_Load_Fact", "Loads dw.FactOrderItems (grain: one order item) with the surrogate keys of the dimensions.")
    prep = SqlTask(p, "SQL Truncate fact table",
                   "TRUNCATE TABLE dw.FactOrderItems;\nDELETE etl.RejectedRows WHERE TableName = N'dw.FactOrderItems';",
                   description="Truncate step: the package can be run again on its own.")
    df = DataFlow(p, "DFT FactOrderItems", "Order items + order attributes + allocated payments + latest review")
    s = df.ole_source(
        "SRC Order items",
        "SELECT order_id, order_item_id_text, product_id, seller_id, price_text, freight_text, AllocatedPayment, "
        "installments_raw, payment_type, customer_id, customer_zip, customer_city, customer_state, seller_zip, "
        "seller_city, seller_state, order_status, purchase_ts_text, approved_ts_text, carrier_ts_text, "
        "delivered_ts_text, estimated_ts_text, review_score_text, CustomerOrderSeq, DupRank\nFROM etl.vw_SrcFactOrderItems",
        [W("order_id", 50), W("order_item_id_text", 10), W("product_id", 50), W("seller_id", 50), W("price_text", 30),
         W("freight_text", 30), N("AllocatedPayment", 10, 2), I4("installments_raw"), W("payment_type", 30),
         W("customer_id", 50), W("customer_zip", 5), W("customer_city", 60), W("customer_state", 2),
         W("seller_zip", 5), W("seller_city", 60), W("seller_state", 2), W("order_status", 30),
         W("purchase_ts_text", 30), W("approved_ts_text", 30), W("carrier_ts_text", 30), W("delivered_ts_text", 30),
         W("estimated_ts_text", 30), W("review_score_text", 10), I2("CustomerOrderSeq"), I4("DupRank")], (0, 0))
    s, _ = df.data_conversion("DCV Text to numbers and dates", s, [
        ("order_id", W("OrderID", 32)), ("order_item_id_text", U1("OrderItemID")),
        ("price_text", N("Price", 10, 2)), ("freight_text", N("FreightValue", 10, 2)),
        ("purchase_ts_text", TS("PurchaseTs")), ("approved_ts_text", TS("ApprovedTs")),
        ("carrier_ts_text", TS("CarrierTs")), ("delivered_ts_text", TS("DeliveredTs")),
        ("estimated_ts_text", TS("EstimatedTs")), ("review_score_text", U1("ReviewScore"))], (0, 1), on_error="ignore")
    lookups = [("LKP Customer", "Customer", [("customer_id", "CustomerID")], "CustomerKey"),
               ("LKP Customer geography", "Geography", [("customer_zip", "ZipCodePrefix"), ("customer_city", "City"),
                                                       ("customer_state", "StateCode")], "CustomerGeographyKey"),
               ("LKP Product", "Product", [("product_id", "ProductID")], "ProductKey"),
               ("LKP Seller", "Seller", [("seller_id", "SellerID")], "SellerKey"),
               ("LKP Seller geography", "Geography", [("seller_zip", "ZipCodePrefix"), ("seller_city", "City"),
                                                     ("seller_state", "StateCode")], "SellerGeographyKey"),
               ("LKP Order status", "OrderStatus", [("order_status", "StatusCode")], "OrderStatusKey"),
               ("LKP Payment type", "PaymentType", [("payment_type", "PaymentTypeCode")], "PaymentTypeKey")]
    for k, (name, dim, join, key) in enumerate(lookups):
        sql, cols = LKP[dim]
        s, _ = df.lookup(name, s, sql, cols, join, [(cols[0].name, "Lkp" + key)], (0, 2 + k), no_match="ignore")
    keys = [key for *_, key in lookups]
    s = df.derived("DER Keys, measures and reject reason", s, [(I4(k), unknown(k)) for k in keys] + [
        (I4("PurchaseDateKey"), date_key("PurchaseTs")), (I4("ApprovedDateKey"), date_key("ApprovedTs")),
        (I4("DeliveredDateKey"), date_key("DeliveredTs")), (I4("EstimatedDateKey"), date_key("EstimatedTs")),
        (U1("Quantity"), "[OrderItemID] == 0 ? 0 : 1"),
        (U1("Installments"), "(ISNULL([installments_raw]) || [installments_raw] <= 0) ? 1 : [installments_raw]"),
        (U1("PurchaseHour"), 'DATEPART("hh",[PurchaseTs])'),
        (I2("DeliveryDays"), '(ISNULL([DeliveredTs]) || ISNULL([PurchaseTs])) ? NULL(DT_I2) : '
                             '(DT_I2)DATEDIFF("dd",[PurchaseTs],[DeliveredTs])'),
        (I2("DelayDays"), '(ISNULL([DeliveredTs]) || ISNULL([EstimatedTs])) ? NULL(DT_I2) : '
                          '(DT_I2)DATEDIFF("dd",[EstimatedTs],[DeliveredTs])'),
        (B("IsOnTime"), '(ISNULL([DeliveredTs]) || ISNULL([EstimatedTs])) ? NULL(DT_BOOL) : '
                        'DATEDIFF("dd",[EstimatedTs],[DeliveredTs]) <= 0'),
        (N("ApprovalHours", 8, 2), hours_or_days("PurchaseTs", "ApprovedTs", "60.0")),
        (N("CarrierDays", 8, 2), hours_or_days("ApprovedTs", "CarrierTs", "1440.0")),
        (N("TransportDays", 8, 2), hours_or_days("CarrierTs", "DeliveredTs", "1440.0")),
        (W("DQ_Flag", 40), 'ISNULL([DeliveredTs]) ? ([order_status] == "delivered" ? "Delivered without date" : '
                           'NULL(DT_WSTR,40)) : ([order_status] == "canceled" ? "Canceled with delivery date" : '
                           '((!ISNULL([CarrierTs]) && [DeliveredTs] < [CarrierTs]) ? "Delivered before carrier" : '
                           'NULL(DT_WSTR,40)))'),
    ] + reject_columns("dw.FactOrderItems", '[order_id] + "-" + [order_item_id_text]', reasons(
        ("[DupRank] > 1", "Duplicate order item"),
        ("ISNULL([OrderID]) || LEN([OrderID]) != 32", "Invalid order_id"),
        ("ISNULL([OrderItemID])", "Invalid order_item_id"),
        ("ISNULL([PurchaseTs])", "Order not found or purchase date missing"),
        ("ISNULL([EstimatedTs])", "Estimated delivery date missing"),
        (" || ".join(outside_dimdate(t) for t in ("PurchaseTs", "ApprovedTs", "DeliveredTs", "EstimatedTs")),
         "Date outside the DimDate range"),
        ("ISNULL([Price]) || [Price] < 0 || ([OrderItemID] > 0 && [Price] == 0)", "Price missing, zero or negative"),
        ("ISNULL([FreightValue]) || [FreightValue] < 0", "Freight missing or negative"))), (0, 9))
    split_and_load(df, s, M.FACT, 0, 10)
    p.then(prep, df)
    p.place(prep, 0, 0)
    p.place(df, 0, 1)
    return p


# ============================================================================= 00 master
def build_master():
    p = Package("00_Master", "Runs the whole ETL: staging, dimensions, fact, then checks the row counts.")
    a = ExecPackageTask(p, "EPT 01 Load staging", "01_Load_Staging.dtsx")
    b = ExecPackageTask(p, "EPT 02 Load dimensions", "02_Load_Dimensions.dtsx")
    c = ExecPackageTask(p, "EPT 03 Load fact", "03_Load_Fact.dtsx")
    d = SqlTask(p, "SQL Check row counts", "EXEC etl.usp_CheckReconciliation;",
                description="Fails the run if, for a table, source rows <> loaded rows + rejected rows.")
    p.then(a, b)
    p.then(b, c)
    p.then(c, d)
    for k, t in enumerate((a, b, c, d)):
        p.place(t, 0, k)
    return p


# ============================================================================= project files
PROJECT_DATABASE = (
    '<Database xmlns:xsd="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
    'xmlns:ddl2="http://schemas.microsoft.com/analysisservices/2003/engine/2" '
    'xmlns:ddl2_2="http://schemas.microsoft.com/analysisservices/2003/engine/2/2" '
    'xmlns:ddl100_100="http://schemas.microsoft.com/analysisservices/2008/engine/100/100" '
    'xmlns:ddl200="http://schemas.microsoft.com/analysisservices/2010/engine/200" '
    'xmlns:ddl200_200="http://schemas.microsoft.com/analysisservices/2010/engine/200/200" '
    'xmlns:ddl300="http://schemas.microsoft.com/analysisservices/2011/engine/300" '
    'xmlns:ddl300_300="http://schemas.microsoft.com/analysisservices/2011/engine/300/300" '
    'xmlns:ddl400="http://schemas.microsoft.com/analysisservices/2012/engine/400" '
    'xmlns:ddl400_400="http://schemas.microsoft.com/analysisservices/2012/engine/400/400" '
    'xmlns:ddl500="http://schemas.microsoft.com/analysisservices/2013/engine/500" '
    'xmlns:ddl500_500="http://schemas.microsoft.com/analysisservices/2013/engine/500/500" '
    'xmlns:dwd="http://schemas.microsoft.com/DataWarehouse/Designer/1.0" '
    'xmlns="http://schemas.microsoft.com/analysisservices/2003/engine">\n'
    '  <ID>OlistETL</ID>\n  <Name>OlistETL</Name>\n'
    '  <CreatedTimestamp>0001-01-01T00:00:00Z</CreatedTimestamp>\n'
    '  <LastSchemaUpdate>0001-01-01T00:00:00Z</LastSchemaUpdate>\n'
    '  <LastProcessed>0001-01-01T00:00:00Z</LastProcessed>\n  <State>Unprocessed</State>\n'
    '  <LastUpdate>0001-01-01T00:00:00Z</LastUpdate>\n  <DataSourceImpersonationInfo>\n'
    '    <ImpersonationMode>Default</ImpersonationMode>\n'
    '    <ImpersonationInfoSecurity>Unchanged</ImpersonationInfoSecurity>\n'
    '  </DataSourceImpersonationInfo>\n</Database>\n')


def project_files(packages):
    pkg_list = "".join(f'<SSIS:Package SSIS:Name="{p.name}.dtsx" SSIS:EntryPoint="{1 if p.name == "00_Master" else 0}" />'
                       for p in packages)
    meta = "".join(
        f'<SSIS:PackageMetaData SSIS:Name="{p.name}.dtsx"><SSIS:Properties>'
        f'<SSIS:Property SSIS:Name="ID">{p.dtsid}</SSIS:Property>'
        f'<SSIS:Property SSIS:Name="Name">{p.name}</SSIS:Property>'
        f'<SSIS:Property SSIS:Name="VersionMajor">1</SSIS:Property>'
        f'<SSIS:Property SSIS:Name="VersionMinor">0</SSIS:Property>'
        f'<SSIS:Property SSIS:Name="VersionBuild">1</SSIS:Property>'
        f'<SSIS:Property SSIS:Name="VersionComments"></SSIS:Property>'
        f'<SSIS:Property SSIS:Name="VersionGUID">{gid(p.name + "/version")}</SSIS:Property>'
        f'<SSIS:Property SSIS:Name="PackageFormatVersion">8</SSIS:Property>'
        f'<SSIS:Property SSIS:Name="Description">{e(p.description)}</SSIS:Property>'
        f'<SSIS:Property SSIS:Name="ProtectionLevel">0</SSIS:Property></SSIS:Properties>'
        f'<SSIS:Parameters /></SSIS:PackageMetaData>' for p in packages)
    items = "".join(f'<Package><Name>{p.name}.dtsx</Name><FullPath>{p.name}.dtsx</FullPath></Package>' for p in packages)
    dtproj = f'''<?xml version="1.0" encoding="utf-8"?>
<Project xmlns:xsd="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <DeploymentModel>Project</DeploymentModel>
  <ProductVersion>15.0.2000.180</ProductVersion>
  <SchemaVersion>9.0.1.0</SchemaVersion>
  <Database>
    <Name>OlistETL.database</Name>
    <FullPath>OlistETL.database</FullPath>
  </Database>
  <DataSources />
  <DataSourceViews />
  <DeploymentModelSpecificContent>
    <Manifest>
      <SSIS:Project SSIS:ProtectionLevel="DontSaveSensitive" xmlns:SSIS="www.microsoft.com/SqlServer/SSIS">
        <SSIS:Properties>
          <SSIS:Property SSIS:Name="ID">{gid("project/OlistETL")}</SSIS:Property>
          <SSIS:Property SSIS:Name="Name">OlistETL</SSIS:Property>
          <SSIS:Property SSIS:Name="VersionMajor">1</SSIS:Property>
          <SSIS:Property SSIS:Name="VersionMinor">0</SSIS:Property>
          <SSIS:Property SSIS:Name="VersionBuild">0</SSIS:Property>
          <SSIS:Property SSIS:Name="VersionComments"></SSIS:Property>
          <SSIS:Property SSIS:Name="CreationDate">2026-12-04T12:00:00</SSIS:Property>
          <SSIS:Property SSIS:Name="CreatorName">Olist BI team</SSIS:Property>
          <SSIS:Property SSIS:Name="CreatorComputerName">OLIST-BI</SSIS:Property>
          <SSIS:Property SSIS:Name="Description">Olist data warehouse ETL (star schema)</SSIS:Property>
          <SSIS:Property SSIS:Name="FormatVersion">1</SSIS:Property>
        </SSIS:Properties>
        <SSIS:Packages>{pkg_list}</SSIS:Packages>
        <SSIS:ConnectionManagers />
        <SSIS:DeploymentInfo>
          <SSIS:ProjectConnectionParameters />
          <SSIS:PackageInfo>{meta}</SSIS:PackageInfo>
        </SSIS:DeploymentInfo>
      </SSIS:Project>
    </Manifest>
  </DeploymentModelSpecificContent>
  <ConfigurationManager>
    <Configurations>
      <Configuration>
        <Name>Development</Name>
        <Options>
          <OutputPath>bin</OutputPath>
          <ConnectionMappings />
          <ConnectionProviderMappings />
          <ConnectionSecurityMappings />
          <DatabaseStorageLocations />
          <TargetServerVersion>SQLServer2019</TargetServerVersion>
          <ParameterConfigurationValues>
            <ConfigurationSetting>
              <Id>LastDeploymentPath</Id>
              <Name>LastDeploymentPath</Name>
              <Value xsi:type="xsd:string" />
            </ConfigurationSetting>
          </ParameterConfigurationValues>
        </Options>
      </Configuration>
    </Configurations>
  </ConfigurationManager>
  <Packages>{items}</Packages>
</Project>
'''
    params = '<?xml version="1.0"?>\n<SSIS:Parameters xmlns:SSIS="www.microsoft.com/SqlServer/SSIS" />\n'
    proj = gid("project/OlistETL/vs")
    sln = (f'\nMicrosoft Visual Studio Solution File, Format Version 12.00\n# Visual Studio Version 17\n'
           f'VisualStudioVersion = 17.0.31903.59\nMinimumVisualStudioVersion = 10.0.40219.1\n'
           f'Project("{{159641D6-6404-4A2A-AE62-294DE0FE8301}}") = "OlistETL", "OlistETL\\OlistETL.dtproj", "{proj}"\n'
           f'EndProject\nGlobal\n\tGlobalSection(SolutionConfigurationPlatforms) = preSolution\n'
           f'\t\tDevelopment|Default = Development|Default\n\tEndGlobalSection\n'
           f'\tGlobalSection(ProjectConfigurationPlatforms) = postSolution\n'
           f'\t\t{proj}.Development|Default.ActiveCfg = Development\n\t\t{proj}.Development|Default.Build.0 = Development\n'
           f'\tEndGlobalSection\n\tGlobalSection(SolutionProperties) = preSolution\n\t\tHideSolutionNode = FALSE\n'
           f'\tEndGlobalSection\nEndGlobal\n')
    return dtproj, PROJECT_DATABASE, params, sln


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.dtsx"):
        old.unlink()
    packages = [build_master(), build_staging(), build_dimensions(), build_fact()]
    for p in packages:
        (OUT / f"{p.name}.dtsx").write_text(p.xml(), encoding="utf-8")
        flows = [t for t in p.executables if isinstance(t, DataFlow)]
        print(f"{p.name}.dtsx  tasks={len(p.executables)}  data flows={len(flows)}  "
              f"components per flow={[len(t.comps) for t in flows]}")
    dtproj, database, params, sln = project_files(packages)
    (OUT / "OlistETL.dtproj").write_text(dtproj, encoding="utf-8")
    (OUT / "OlistETL.database").write_text(database, encoding="utf-8")
    (OUT / "Project.params").write_text(params, encoding="utf-8")
    (OUT.parent / "OlistETL.sln").write_text(sln.replace("\n", "\r\n"), encoding="utf-8-sig")


if __name__ == "__main__":
    main()
