/* ============================================================
   05_create_etl_views.sql
   Objects used by the SSIS packages (run after 04_create_warehouse.sql):
     etl.fn_CleanCity             city cleaning (cut "/sp", title case, ...)
     etl.vw_Src*                  the source of each SSIS data flow (one view per dimension / fact)
     etl.vw_RowReconciliation     source rows = loaded rows + rejected rows, for every table
     etl.usp_CheckReconciliation  last task of 00_Master.dtsx: fails the run if a line is not OK

   Split of the work
     SQL views : set-based work - trimming, joins, distinct places, averages of coordinates,
                 payment allocation, latest review, duplicate ranking (DupRank)
     SSIS      : data type conversion, surrogate-key lookups, derived columns (business rules),
                 validation (conditional split) and rejected rows
   Every view column is CAST so that the SSIS metadata is exact. Re-runnable (CREATE OR ALTER).
   ============================================================ */
USE OlistDW;
GO
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

/* =====================  CITY CLEANING  =====================
   Seller cities are typed by hand: 'Auriflama/sp', 'Sao Paulo / Sao Paulo', 'Rio de Janeiro \rio de Janeiro',
   even a zip code ('04482255'). Rule: keep the text before '/' or '\', trim, NULL if no letter is left,
   then title case with Portuguese linking words in lower case ('rio de janeiro' -> 'Rio de Janeiro'). */
CREATE OR ALTER FUNCTION etl.fn_CleanCity (@s NVARCHAR(100))
RETURNS NVARCHAR(100)
WITH SCHEMABINDING
AS
BEGIN
    DECLARE @r NVARCHAR(100) = LTRIM(RTRIM(@s));
    IF @r IS NULL OR @r = N'' RETURN NULL;
    DECLARE @cut INT = PATINDEX(N'%[/\]%', @r);
    IF @cut > 0 SET @r = LTRIM(RTRIM(LEFT(@r, @cut - 1)));
    IF @r NOT LIKE N'%[a-zA-Z]%' RETURN NULL;
    SET @r = LOWER(@r);
    DECLARE @i INT = 1, @n INT = LEN(@r), @prev NCHAR(1) = N' ';
    WHILE @i <= @n
    BEGIN
        IF @prev IN (N' ', N'-', N'''', N'(', N'.')
            SET @r = STUFF(@r, @i, 1, UPPER(SUBSTRING(@r, @i, 1)));
        SET @prev = SUBSTRING(@r, @i, 1);
        SET @i += 1;
    END;
    SET @r = N' ' + @r + N' ';
    SET @r = REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(@r,
             N' De ', N' de '), N' Da ', N' da '), N' Do ', N' do '), N' Das ', N' das '),
             N' Dos ', N' dos '), N' E ', N' e '), N' Del ', N' del ');
    RETURN LTRIM(RTRIM(@r));
END;
GO

/* =====================  DIMENSION SOURCES  ===================== */

-- DimDate: every day from 2016-01-01 to 2018-12-31 (1,096 days). Names do not depend on the server language.
-- 1900-01-01 was a Monday, so DATEDIFF(day, '19000101', date) % 7 = 0 on Mondays.
CREATE OR ALTER VIEW etl.vw_SrcDate AS
WITH n AS (
    SELECT TOP (1096) ROW_NUMBER() OVER (ORDER BY (SELECT NULL)) - 1 AS i
    FROM sys.all_objects a CROSS JOIN sys.all_objects b
), d AS (
    SELECT DATEADD(DAY, i, CAST('20160101' AS DATETIME)) AS dt,
           DATEDIFF(DAY, CAST('19000101' AS DATETIME), DATEADD(DAY, i, CAST('20160101' AS DATETIME))) % 7 AS wd
    FROM n
)
SELECT CAST(dt AS DATETIME)                    AS FullDate,
       CAST(YEAR(dt) AS SMALLINT)              AS [Year],
       CAST(DATEPART(QUARTER, dt) AS TINYINT)  AS [Quarter],
       CAST(MONTH(dt) AS TINYINT)              AS [Month],
       CAST(CHOOSE(MONTH(dt), N'January', N'February', N'March', N'April', N'May', N'June', N'July',
                   N'August', N'September', N'October', N'November', N'December') AS NVARCHAR(10)) AS [MonthName],
       CAST(CHOOSE(MONTH(dt), N'Jan', N'Feb', N'Mar', N'Apr', N'May', N'Jun', N'Jul', N'Aug', N'Sep', N'Oct',
                   N'Nov', N'Dec') AS NVARCHAR(3)) AS MonthShort,
       CAST(DAY(dt) AS TINYINT)                AS [Day],
       CAST(wd + 1 AS TINYINT)                 AS [DayOfWeek],      -- 1 = Monday .. 7 = Sunday
       CAST(CHOOSE(wd + 1, N'Monday', N'Tuesday', N'Wednesday', N'Thursday', N'Friday', N'Saturday',
                   N'Sunday') AS NVARCHAR(10)) AS [DayName],
       CAST(DATEPART(ISO_WEEK, dt) AS TINYINT) AS WeekOfYear,
       CAST(CASE WHEN wd >= 5 THEN 1 ELSE 0 END AS BIT) AS IsWeekend,
       CAST(CASE WHEN MONTH(dt) = 11 AND DAY(dt) BETWEEN 23 AND 29 AND wd = 4 THEN 1 ELSE 0 END AS BIT) AS IsBlackFriday,
       CAST(CASE WHEN MONTH(dt) <= 8 THEN 1 ELSE 0 END AS BIT) AS IsJanToAug
FROM d;
GO

-- DimGeography: every distinct place (zip prefix + clean city + state) of a customer or a seller,
-- with the average coordinates of the zip prefix. Geolocation points outside Brazil are ignored
-- (lat -34..6, lng -74..-28; -28 keeps the Atlantic islands such as Fernando de Noronha).
CREATE OR ALTER VIEW etl.vw_SrcGeography AS
WITH places AS (
    SELECT RIGHT(N'00000' + LTRIM(RTRIM(customer_zip_code_prefix)), 5)  AS zip,
           ISNULL(etl.fn_CleanCity(customer_city), N'Unknown')           AS city,
           UPPER(LTRIM(RTRIM(customer_state)))                           AS state_code
    FROM stg.Customers
    UNION
    SELECT RIGHT(N'00000' + LTRIM(RTRIM(seller_zip_code_prefix)), 5),
           ISNULL(etl.fn_CleanCity(seller_city), N'Unknown'),
           UPPER(LTRIM(RTRIM(seller_state)))
    FROM stg.Sellers
), points AS (
    SELECT RIGHT(N'00000' + LTRIM(RTRIM(geolocation_zip_code_prefix)), 5) AS zip,
           AVG(TRY_CONVERT(FLOAT, geolocation_lat)) AS lat,
           AVG(TRY_CONVERT(FLOAT, geolocation_lng)) AS lng
    FROM stg.Geolocation
    WHERE TRY_CONVERT(FLOAT, geolocation_lat) BETWEEN -34 AND 6
      AND TRY_CONVERT(FLOAT, geolocation_lng) BETWEEN -74 AND -28
    GROUP BY RIGHT(N'00000' + LTRIM(RTRIM(geolocation_zip_code_prefix)), 5)
)
SELECT CAST(p.zip AS NVARCHAR(5))         AS ZipCodePrefix,
       CAST(p.city AS NVARCHAR(60))       AS City,
       CAST(p.state_code AS NVARCHAR(2))  AS StateCode,
       CAST(g.lat AS DECIMAL(9,6))        AS Latitude,
       CAST(g.lng AS DECIMAL(9,6))        AS Longitude
FROM places p
LEFT JOIN points g ON g.zip = p.zip;
GO

CREATE OR ALTER VIEW etl.vw_SrcCustomer AS
SELECT CAST(LTRIM(RTRIM(customer_id)) AS NVARCHAR(50))        AS customer_id,
       CAST(LTRIM(RTRIM(customer_unique_id)) AS NVARCHAR(50)) AS customer_unique_id,
       CAST(ROW_NUMBER() OVER (PARTITION BY LTRIM(RTRIM(customer_id)) ORDER BY (SELECT NULL)) AS INT) AS DupRank
FROM stg.Customers;
GO

CREATE OR ALTER VIEW etl.vw_SrcSeller AS
SELECT CAST(LTRIM(RTRIM(seller_id)) AS NVARCHAR(50)) AS seller_id,
       CAST(ROW_NUMBER() OVER (PARTITION BY LTRIM(RTRIM(seller_id)) ORDER BY (SELECT NULL)) AS INT) AS DupRank
FROM stg.Sellers;
GO

-- translation file + the 2 categories it misses (stg.RefCategoryFix)
CREATE OR ALTER VIEW etl.vw_RefCategory AS
SELECT CAST(LOWER(LTRIM(RTRIM(product_category_name))) AS NVARCHAR(100)) AS category_pt,
       CAST(LOWER(LTRIM(RTRIM(product_category_name_english))) AS NVARCHAR(60)) AS category_en
FROM stg.CategoryTranslation
WHERE NULLIF(LTRIM(RTRIM(product_category_name)), N'') IS NOT NULL
UNION
SELECT CAST(f.product_category_name AS NVARCHAR(100)), CAST(f.product_category_name_english AS NVARCHAR(60))
FROM stg.RefCategoryFix f
WHERE NOT EXISTS (SELECT 1 FROM stg.CategoryTranslation t
                  WHERE LOWER(LTRIM(RTRIM(t.product_category_name))) = f.product_category_name);
GO

CREATE OR ALTER VIEW etl.vw_SrcProduct AS
SELECT CAST(LTRIM(RTRIM(product_id)) AS NVARCHAR(50))                                 AS product_id,
       CAST(NULLIF(LOWER(LTRIM(RTRIM(product_category_name))), N'') AS NVARCHAR(100)) AS category_pt,
       CAST(NULLIF(LTRIM(RTRIM(product_name_lenght)), N'') AS NVARCHAR(10))           AS name_length_text,
       CAST(NULLIF(LTRIM(RTRIM(product_description_lenght)), N'') AS NVARCHAR(10))    AS description_length_text,
       CAST(NULLIF(LTRIM(RTRIM(product_photos_qty)), N'') AS NVARCHAR(10))            AS photos_qty_text,
       CAST(NULLIF(LTRIM(RTRIM(product_weight_g)), N'') AS NVARCHAR(20))              AS weight_g_text,
       CAST(NULLIF(LTRIM(RTRIM(product_length_cm)), N'') AS NVARCHAR(20))             AS length_cm_text,
       CAST(NULLIF(LTRIM(RTRIM(product_height_cm)), N'') AS NVARCHAR(20))             AS height_cm_text,
       CAST(NULLIF(LTRIM(RTRIM(product_width_cm)), N'') AS NVARCHAR(20))              AS width_cm_text,
       CAST(ROW_NUMBER() OVER (PARTITION BY LTRIM(RTRIM(product_id)) ORDER BY (SELECT NULL)) AS INT) AS DupRank
FROM stg.Products;
GO

CREATE OR ALTER VIEW etl.vw_SrcOrderStatus AS
SELECT DISTINCT CAST(LOWER(LTRIM(RTRIM(order_status))) AS NVARCHAR(20)) AS StatusCode
FROM stg.Orders
WHERE NULLIF(LTRIM(RTRIM(order_status)), N'') IS NOT NULL;
GO

CREATE OR ALTER VIEW etl.vw_SrcPaymentType AS
SELECT DISTINCT CAST(LOWER(LTRIM(RTRIM(payment_type))) AS NVARCHAR(20)) AS PaymentTypeCode
FROM stg.Payments
WHERE NULLIF(LTRIM(RTRIM(payment_type)), N'') IS NOT NULL;
GO

/* =====================  FACT SOURCE  =====================
   One row per order item.
     items  : the items, plus ONE row (order_item_id 0, price 0) per order that has no item
     pay    : payment total and maximum installments of the order
     ptype  : main payment type = the type with the largest paid amount (ties: first payment)
     rev    : latest review of the order (removes the duplicated reviews)
     seq    : rank of the order among the orders of the same person (customer_unique_id)
     alloc  : the payment total shared between the items pro rata of price + freight; the rounding
              difference goes to the last item so that SUM(AllocatedPayment) = payment total
   Customer and seller places (zip, clean city, state) are given so that SSIS can look up
   CustomerGeographyKey and SellerGeographyKey in DimGeography. */
CREATE OR ALTER VIEW etl.vw_SrcFactOrderItems AS
WITH ord AS (
    SELECT LTRIM(RTRIM(order_id))                                        AS order_id,
           LTRIM(RTRIM(customer_id))                                     AS customer_id,
           LOWER(LTRIM(RTRIM(order_status)))                             AS order_status,
           NULLIF(LTRIM(RTRIM(order_purchase_timestamp)), N'')           AS purchase_ts,
           NULLIF(LTRIM(RTRIM(order_approved_at)), N'')                  AS approved_ts,
           NULLIF(LTRIM(RTRIM(order_delivered_carrier_date)), N'')       AS carrier_ts,
           NULLIF(LTRIM(RTRIM(order_delivered_customer_date)), N'')      AS delivered_ts,
           NULLIF(LTRIM(RTRIM(order_estimated_delivery_date)), N'')      AS estimated_ts
    FROM stg.Orders
), items AS (
    SELECT LTRIM(RTRIM(order_id))                    AS order_id,
           LTRIM(RTRIM(order_item_id))               AS order_item_id,
           NULLIF(LTRIM(RTRIM(product_id)), N'')     AS product_id,
           NULLIF(LTRIM(RTRIM(seller_id)), N'')      AS seller_id,
           LTRIM(RTRIM(price))                       AS price_text,
           LTRIM(RTRIM(freight_value))               AS freight_text,
           CAST(TRY_CONVERT(DECIMAL(12,2), price) + TRY_CONVERT(DECIMAL(12,2), freight_value) AS DECIMAL(13,2)) AS item_total
    FROM stg.OrderItems
    UNION ALL
    SELECT o.order_id, N'0', NULL, NULL, N'0', N'0', CAST(0 AS DECIMAL(13,2))
    FROM ord o
    WHERE NOT EXISTS (SELECT 1 FROM stg.OrderItems i WHERE LTRIM(RTRIM(i.order_id)) = o.order_id)
), pay AS (
    SELECT LTRIM(RTRIM(order_id))                                AS order_id,
           SUM(TRY_CONVERT(DECIMAL(12,2), payment_value))        AS paid_total,
           MAX(TRY_CONVERT(INT, payment_installments))           AS max_installments
    FROM stg.Payments
    GROUP BY LTRIM(RTRIM(order_id))
), ptype AS (
    SELECT order_id, payment_type,
           ROW_NUMBER() OVER (PARTITION BY order_id ORDER BY type_value DESC, first_seq) AS rn
    FROM (SELECT LTRIM(RTRIM(order_id))                          AS order_id,
                 LOWER(LTRIM(RTRIM(payment_type)))               AS payment_type,
                 SUM(TRY_CONVERT(DECIMAL(12,2), payment_value))  AS type_value,
                 MIN(TRY_CONVERT(INT, payment_sequential))       AS first_seq
          FROM stg.Payments
          GROUP BY LTRIM(RTRIM(order_id)), LOWER(LTRIM(RTRIM(payment_type)))) t
), rev AS (
    SELECT LTRIM(RTRIM(order_id)) AS order_id,
           LTRIM(RTRIM(review_score)) AS review_score,
           ROW_NUMBER() OVER (PARTITION BY LTRIM(RTRIM(order_id))
                              ORDER BY review_answer_timestamp DESC, review_creation_date DESC, review_id) AS rn
    FROM stg.Reviews
), cust AS (
    SELECT LTRIM(RTRIM(customer_id))                                     AS customer_id,
           LTRIM(RTRIM(customer_unique_id))                              AS customer_unique_id,
           RIGHT(N'00000' + LTRIM(RTRIM(customer_zip_code_prefix)), 5)   AS zip,
           ISNULL(etl.fn_CleanCity(customer_city), N'Unknown')           AS city,
           UPPER(LTRIM(RTRIM(customer_state)))                           AS state_code
    FROM stg.Customers
), sell AS (
    SELECT LTRIM(RTRIM(seller_id))                                       AS seller_id,
           RIGHT(N'00000' + LTRIM(RTRIM(seller_zip_code_prefix)), 5)     AS zip,
           ISNULL(etl.fn_CleanCity(seller_city), N'Unknown')             AS city,
           UPPER(LTRIM(RTRIM(seller_state)))                             AS state_code
    FROM stg.Sellers
), seq AS (
    SELECT o.order_id,
           ROW_NUMBER() OVER (PARTITION BY c.customer_unique_id ORDER BY o.purchase_ts, o.order_id) AS customer_order_seq
    FROM ord o
    LEFT JOIN cust c ON c.customer_id = o.customer_id
), share AS (
    SELECT i.order_id, i.order_item_id, i.product_id, i.seller_id, i.price_text, i.freight_text, i.item_total,
           p.paid_total, p.max_installments,
           SUM(i.item_total) OVER (PARTITION BY i.order_id) AS order_total,
           ROW_NUMBER() OVER (PARTITION BY i.order_id ORDER BY TRY_CONVERT(INT, i.order_item_id) DESC) AS rn_last
    FROM items i
    LEFT JOIN pay p ON p.order_id = i.order_id
), alloc AS (
    SELECT s.*,
           CASE WHEN s.paid_total IS NULL THEN NULL
                WHEN ISNULL(s.order_total, 0) = 0 THEN s.paid_total
                ELSE ROUND(s.paid_total * s.item_total / s.order_total, 2) END AS share_value
    FROM share s
)
SELECT CAST(a.order_id AS NVARCHAR(50))        AS order_id,
       CAST(a.order_item_id AS NVARCHAR(10))   AS order_item_id_text,
       CAST(a.product_id AS NVARCHAR(50))      AS product_id,
       CAST(a.seller_id AS NVARCHAR(50))       AS seller_id,
       CAST(a.price_text AS NVARCHAR(30))      AS price_text,
       CAST(a.freight_text AS NVARCHAR(30))    AS freight_text,
       CAST(CASE WHEN a.rn_last = 1
                 THEN a.paid_total - (SUM(a.share_value) OVER (PARTITION BY a.order_id) - a.share_value)
                 ELSE a.share_value END AS DECIMAL(10,2)) AS AllocatedPayment,
       CAST(a.max_installments AS INT)         AS installments_raw,
       CAST(pt.payment_type AS NVARCHAR(30))   AS payment_type,
       CAST(o.customer_id AS NVARCHAR(50))     AS customer_id,
       CAST(c.zip AS NVARCHAR(5))              AS customer_zip,
       CAST(c.city AS NVARCHAR(60))            AS customer_city,
       CAST(c.state_code AS NVARCHAR(2))       AS customer_state,
       CAST(sl.zip AS NVARCHAR(5))             AS seller_zip,
       CAST(sl.city AS NVARCHAR(60))           AS seller_city,
       CAST(sl.state_code AS NVARCHAR(2))      AS seller_state,
       CAST(o.order_status AS NVARCHAR(30))    AS order_status,
       CAST(o.purchase_ts AS NVARCHAR(30))     AS purchase_ts_text,
       CAST(o.approved_ts AS NVARCHAR(30))     AS approved_ts_text,
       CAST(o.carrier_ts AS NVARCHAR(30))      AS carrier_ts_text,
       CAST(o.delivered_ts AS NVARCHAR(30))    AS delivered_ts_text,
       CAST(o.estimated_ts AS NVARCHAR(30))    AS estimated_ts_text,
       CAST(r.review_score AS NVARCHAR(10))    AS review_score_text,
       CAST(ISNULL(sq.customer_order_seq, 1) AS SMALLINT) AS CustomerOrderSeq,
       CAST(ROW_NUMBER() OVER (PARTITION BY a.order_id, a.order_item_id ORDER BY (SELECT NULL)) AS INT) AS DupRank
FROM alloc a
LEFT JOIN ord   o  ON o.order_id = a.order_id
LEFT JOIN cust  c  ON c.customer_id = o.customer_id
LEFT JOIN sell  sl ON sl.seller_id = a.seller_id
LEFT JOIN ptype pt ON pt.order_id = a.order_id AND pt.rn = 1
LEFT JOIN rev   r  ON r.order_id = a.order_id AND r.rn = 1
LEFT JOIN seq   sq ON sq.order_id = a.order_id;
GO

/* =====================  RECONCILIATION  =====================
   For every table: rows in the source = rows loaded + rows rejected.
   Staging: the source is the CSV file (row counts measured during profiling).
   Dimensions and fact: the source is the etl.vw_Src* view read by the SSIS data flow.
   Dimension counts exclude the -1 Unknown member. No counter is needed in SSIS. */
CREATE OR ALTER VIEW etl.vw_RowReconciliation AS
WITH rej AS (
    SELECT TableName, COUNT(*) AS n FROM etl.RejectedRows GROUP BY TableName
), x AS (
    SELECT 1 AS Step, N'stg.Orders' AS TableName, N'olist_orders_dataset.csv' AS SourceName, 99441 AS SourceRows,
           (SELECT COUNT(*) FROM stg.Orders) AS RowsLoaded UNION ALL
    SELECT 1, N'stg.OrderItems', N'olist_order_items_dataset.csv', 112650, (SELECT COUNT(*) FROM stg.OrderItems) UNION ALL
    SELECT 1, N'stg.Payments', N'olist_order_payments_dataset.csv', 103886, (SELECT COUNT(*) FROM stg.Payments) UNION ALL
    SELECT 1, N'stg.Reviews', N'olist_order_reviews_dataset.csv', 99224, (SELECT COUNT(*) FROM stg.Reviews) UNION ALL
    SELECT 1, N'stg.Customers', N'olist_customers_dataset.csv', 99441, (SELECT COUNT(*) FROM stg.Customers) UNION ALL
    SELECT 1, N'stg.Sellers', N'olist_sellers_dataset.csv', 3095, (SELECT COUNT(*) FROM stg.Sellers) UNION ALL
    SELECT 1, N'stg.Products', N'olist_products_dataset.csv', 32951, (SELECT COUNT(*) FROM stg.Products) UNION ALL
    SELECT 1, N'stg.Geolocation', N'olist_geolocation_dataset.csv', 1000163, (SELECT COUNT(*) FROM stg.Geolocation) UNION ALL
    SELECT 1, N'stg.CategoryTranslation', N'product_category_name_translation.csv', 71,
           (SELECT COUNT(*) FROM stg.CategoryTranslation) UNION ALL
    SELECT 2, N'dw.DimDate', N'etl.vw_SrcDate', (SELECT COUNT(*) FROM etl.vw_SrcDate),
           (SELECT COUNT(*) FROM dw.DimDate) UNION ALL
    SELECT 2, N'dw.DimGeography', N'etl.vw_SrcGeography', (SELECT COUNT(*) FROM etl.vw_SrcGeography),
           (SELECT COUNT(*) FROM dw.DimGeography WHERE GeographyKey > 0) UNION ALL
    SELECT 2, N'dw.DimCustomer', N'etl.vw_SrcCustomer', (SELECT COUNT(*) FROM etl.vw_SrcCustomer),
           (SELECT COUNT(*) FROM dw.DimCustomer WHERE CustomerKey > 0) UNION ALL
    SELECT 2, N'dw.DimSeller', N'etl.vw_SrcSeller', (SELECT COUNT(*) FROM etl.vw_SrcSeller),
           (SELECT COUNT(*) FROM dw.DimSeller WHERE SellerKey > 0) UNION ALL
    SELECT 2, N'dw.DimProduct', N'etl.vw_SrcProduct', (SELECT COUNT(*) FROM etl.vw_SrcProduct),
           (SELECT COUNT(*) FROM dw.DimProduct WHERE ProductKey > 0) UNION ALL
    SELECT 2, N'dw.DimOrderStatus', N'etl.vw_SrcOrderStatus', (SELECT COUNT(*) FROM etl.vw_SrcOrderStatus),
           (SELECT COUNT(*) FROM dw.DimOrderStatus WHERE OrderStatusKey > 0) UNION ALL
    SELECT 2, N'dw.DimPaymentType', N'etl.vw_SrcPaymentType', (SELECT COUNT(*) FROM etl.vw_SrcPaymentType),
           (SELECT COUNT(*) FROM dw.DimPaymentType WHERE PaymentTypeKey > 0) UNION ALL
    SELECT 3, N'dw.FactOrderItems', N'etl.vw_SrcFactOrderItems', (SELECT COUNT(*) FROM etl.vw_SrcFactOrderItems),
           (SELECT COUNT(*) FROM dw.FactOrderItems)
)
SELECT x.Step, x.TableName, x.SourceName, x.SourceRows, x.RowsLoaded, ISNULL(r.n, 0) AS RowsRejected,
       CASE WHEN x.SourceRows = x.RowsLoaded + ISNULL(r.n, 0) THEN 'OK' ELSE 'MISMATCH' END AS CheckResult
FROM x
LEFT JOIN rej r ON r.TableName = x.TableName;
GO

-- Last task of 00_Master.dtsx: shows the table and fails the run if a line is not OK.
CREATE OR ALTER PROCEDURE etl.usp_CheckReconciliation
AS
BEGIN
    SET NOCOUNT ON;
    SELECT Step, TableName, SourceName, SourceRows, RowsLoaded, RowsRejected, CheckResult
    INTO #r FROM etl.vw_RowReconciliation;
    SELECT * FROM #r ORDER BY Step, TableName;
    IF EXISTS (SELECT 1 FROM #r WHERE CheckResult <> 'OK')
        THROW 50001, 'Row-count reconciliation failed: see etl.vw_RowReconciliation.', 1;
END;
GO

SELECT s.name + '.' + o.name AS object_name, o.type_desc
FROM sys.objects o JOIN sys.schemas s ON s.schema_id = o.schema_id
WHERE s.name = 'etl' ORDER BY o.type_desc, object_name;
