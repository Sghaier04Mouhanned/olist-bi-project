/* ============================================================
   03_bulk_load_for_profiling.sql
   Quick manual load of the CSVs into stg, ONLY to profile the data.
   The real, graded load is the SSIS package (same tables, truncate + load).
   BULK INSERT runs inside the SQL Server service, so the files must be
   readable by NT Service\MSSQLSERVER: copy them to C:\Users\Public\olist_data
   (see the copy command in the project notes) and adjust @dir if needed.
   FORMAT='CSV' handles quotes and line breaks inside quoted fields.
   The row terminator must be given explicitly: FORMAT='CSV' fails here
   without it (OLE DB "IID_IColumnsInfo" error).
   CODEPAGE='65001' = UTF-8 (Portuguese accents).
   ============================================================ */
USE OlistDW;
GO

DECLARE @dir NVARCHAR(260) = N'C:\Users\Public\olist_data\';
DECLARE @sql NVARCHAR(MAX) = N'';

DECLARE @map TABLE (tbl SYSNAME, f NVARCHAR(100), rt VARCHAR(10));  -- rt = row terminator of that file (LF or CRLF)
INSERT @map VALUES
 ('stg.Orders',              'olist_orders_dataset.csv', '0x0a'),
 ('stg.OrderItems',          'olist_order_items_dataset.csv', '0x0a'),
 ('stg.Payments',            'olist_order_payments_dataset.csv', '0x0a'),
 ('stg.Reviews',             'olist_order_reviews_dataset.csv', '0x0d0a'),
 ('stg.Customers',           'olist_customers_dataset.csv', '0x0a'),
 ('stg.Sellers',             'olist_sellers_dataset.csv', '0x0a'),
 ('stg.Products',            'olist_products_dataset.csv', '0x0a'),
 ('stg.Geolocation',         'olist_geolocation_dataset.csv', '0x0a'),
 ('stg.CategoryTranslation', 'product_category_name_translation.csv', '0x0d0a');

SELECT @sql += N'TRUNCATE TABLE ' + tbl + N'; BULK INSERT ' + tbl +
               N' FROM ''' + @dir + f + N''' WITH (FORMAT = ''CSV'', FIELDQUOTE = ''"'', ' +
               N'ROWTERMINATOR = ''' + rt + N''', FIRSTROW = 2, CODEPAGE = ''65001'', TABLOCK);' + CHAR(10)
FROM @map;

EXEC sp_executesql @sql;
GO

-- Row counts vs. expected (from the Kaggle page)
SELECT 'Orders' t, COUNT(*) n FROM stg.Orders UNION ALL
SELECT 'OrderItems', COUNT(*) FROM stg.OrderItems UNION ALL
SELECT 'Payments', COUNT(*) FROM stg.Payments UNION ALL
SELECT 'Reviews', COUNT(*) FROM stg.Reviews UNION ALL
SELECT 'Customers', COUNT(*) FROM stg.Customers UNION ALL
SELECT 'Sellers', COUNT(*) FROM stg.Sellers UNION ALL
SELECT 'Products', COUNT(*) FROM stg.Products UNION ALL
SELECT 'Geolocation', COUNT(*) FROM stg.Geolocation UNION ALL
SELECT 'CategoryTranslation', COUNT(*) FROM stg.CategoryTranslation;
