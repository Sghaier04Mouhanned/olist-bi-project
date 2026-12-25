/* ============================================================
   02_create_staging.sql
   Staging tables: one per CSV file, every column NVARCHAR (text), no keys.
   Why text: the raw load must never fail on a bad value; types are applied by SSIS
   (Data Conversion) when the dimensions and the fact are loaded.
   etl.usp_LoadStaging empties and reloads the 9 tables from the CSV files (BULK INSERT);
   it is the only task of SSIS package 01_Load_Staging.dtsx. Re-runnable.
   Requires SQL Server 2017 or later (BULK INSERT ... FORMAT = 'CSV').
   ============================================================ */

USE OlistDW;
GO

DROP TABLE IF EXISTS stg.Orders, stg.OrderItems, stg.Payments, stg.Reviews, stg.Customers, stg.Sellers, stg.Products, stg.Geolocation, stg.CategoryTranslation;
GO

-- olist_orders_dataset.csv
CREATE TABLE stg.Orders (
    [order_id] NVARCHAR(50) NULL,
    [customer_id] NVARCHAR(50) NULL,
    [order_status] NVARCHAR(30) NULL,
    [order_purchase_timestamp] NVARCHAR(30) NULL,
    [order_approved_at] NVARCHAR(30) NULL,
    [order_delivered_carrier_date] NVARCHAR(30) NULL,
    [order_delivered_customer_date] NVARCHAR(30) NULL,
    [order_estimated_delivery_date] NVARCHAR(30) NULL
);

-- olist_order_items_dataset.csv
CREATE TABLE stg.OrderItems (
    [order_id] NVARCHAR(50) NULL,
    [order_item_id] NVARCHAR(10) NULL,
    [product_id] NVARCHAR(50) NULL,
    [seller_id] NVARCHAR(50) NULL,
    [shipping_limit_date] NVARCHAR(30) NULL,
    [price] NVARCHAR(30) NULL,
    [freight_value] NVARCHAR(30) NULL
);

-- olist_order_payments_dataset.csv
CREATE TABLE stg.Payments (
    [order_id] NVARCHAR(50) NULL,
    [payment_sequential] NVARCHAR(10) NULL,
    [payment_type] NVARCHAR(30) NULL,
    [payment_installments] NVARCHAR(10) NULL,
    [payment_value] NVARCHAR(30) NULL
);

-- olist_order_reviews_dataset.csv
CREATE TABLE stg.Reviews (
    [review_id] NVARCHAR(50) NULL,
    [order_id] NVARCHAR(50) NULL,
    [review_score] NVARCHAR(10) NULL,
    [review_comment_title] NVARCHAR(500) NULL,
    [review_comment_message] NVARCHAR(2000) NULL,
    [review_creation_date] NVARCHAR(30) NULL,
    [review_answer_timestamp] NVARCHAR(30) NULL
);

-- olist_customers_dataset.csv
CREATE TABLE stg.Customers (
    [customer_id] NVARCHAR(50) NULL,
    [customer_unique_id] NVARCHAR(50) NULL,
    [customer_zip_code_prefix] NVARCHAR(10) NULL,
    [customer_city] NVARCHAR(100) NULL,
    [customer_state] NVARCHAR(10) NULL
);

-- olist_sellers_dataset.csv
CREATE TABLE stg.Sellers (
    [seller_id] NVARCHAR(50) NULL,
    [seller_zip_code_prefix] NVARCHAR(10) NULL,
    [seller_city] NVARCHAR(100) NULL,
    [seller_state] NVARCHAR(10) NULL
);

-- olist_products_dataset.csv   -- column names product_*_lenght are misspelled in the source file
CREATE TABLE stg.Products (
    [product_id] NVARCHAR(50) NULL,
    [product_category_name] NVARCHAR(100) NULL,
    [product_name_lenght] NVARCHAR(10) NULL,
    [product_description_lenght] NVARCHAR(10) NULL,
    [product_photos_qty] NVARCHAR(10) NULL,
    [product_weight_g] NVARCHAR(20) NULL,
    [product_length_cm] NVARCHAR(20) NULL,
    [product_height_cm] NVARCHAR(20) NULL,
    [product_width_cm] NVARCHAR(20) NULL
);

-- olist_geolocation_dataset.csv
CREATE TABLE stg.Geolocation (
    [geolocation_zip_code_prefix] NVARCHAR(10) NULL,
    [geolocation_lat] NVARCHAR(30) NULL,
    [geolocation_lng] NVARCHAR(30) NULL,
    [geolocation_city] NVARCHAR(100) NULL,
    [geolocation_state] NVARCHAR(10) NULL
);

-- product_category_name_translation.csv
CREATE TABLE stg.CategoryTranslation (
    [product_category_name] NVARCHAR(100) NULL,
    [product_category_name_english] NVARCHAR(100) NULL
);

GO

/* etl.usp_LoadStaging: loads the 9 CSV files into the staging tables.
   @Folder  folder of the CSV files. SQL Server itself reads the files, so the folder must be
            readable by its service account: C:\Users\Public\olist_data\ works.
            Change the default below, or call EXEC etl.usp_LoadStaging N'D:\my\folder\';
   FORMAT = 'CSV'  standard CSV: quoted fields may contain commas and line breaks (review comments do)
   CODEPAGE 65001  UTF-8 (Portuguese accents)      FIRSTROW = 2  skips the header line
   Row counts are checked against the files by etl.usp_CheckReconciliation (nothing lost silently)
   Blank fields become NULL. */
CREATE OR ALTER PROCEDURE etl.usp_LoadStaging
    @Folder NVARCHAR(260) = N'C:\Users\Public\olist_data\'
AS
BEGIN
    SET NOCOUNT ON;
    IF RIGHT(@Folder, 1) <> N'\' SET @Folder += N'\';
    DECLARE @path NVARCHAR(300) = REPLACE(@Folder, N'''', N'''''');
    DECLARE @options NVARCHAR(400) = N'FORMAT = ''CSV'', FIRSTROW = 2, FIELDQUOTE = ''"'', FIELDTERMINATOR = '','', CODEPAGE = ''65001'', TABLOCK';
    DECLARE @sql NVARCHAR(MAX);

    -- olist_orders_dataset.csv: 99,441 rows, lines end with LF
    TRUNCATE TABLE stg.Orders;
    SET @sql = N'BULK INSERT stg.Orders FROM ''' + @path + N'olist_orders_dataset.csv'' WITH (' + @options
             + N', ROWTERMINATOR = ''0x0a'');';
    EXEC sys.sp_executesql @sql;

    -- olist_order_items_dataset.csv: 112,650 rows, lines end with LF
    TRUNCATE TABLE stg.OrderItems;
    SET @sql = N'BULK INSERT stg.OrderItems FROM ''' + @path + N'olist_order_items_dataset.csv'' WITH (' + @options
             + N', ROWTERMINATOR = ''0x0a'');';
    EXEC sys.sp_executesql @sql;

    -- olist_order_payments_dataset.csv: 103,886 rows, lines end with LF
    TRUNCATE TABLE stg.Payments;
    SET @sql = N'BULK INSERT stg.Payments FROM ''' + @path + N'olist_order_payments_dataset.csv'' WITH (' + @options
             + N', ROWTERMINATOR = ''0x0a'');';
    EXEC sys.sp_executesql @sql;

    -- olist_order_reviews_dataset.csv: 99,224 rows, lines end with CR LF
    TRUNCATE TABLE stg.Reviews;
    SET @sql = N'BULK INSERT stg.Reviews FROM ''' + @path + N'olist_order_reviews_dataset.csv'' WITH (' + @options
             + N', ROWTERMINATOR = ''0x0d0a'');';
    EXEC sys.sp_executesql @sql;

    -- olist_customers_dataset.csv: 99,441 rows, lines end with LF
    TRUNCATE TABLE stg.Customers;
    SET @sql = N'BULK INSERT stg.Customers FROM ''' + @path + N'olist_customers_dataset.csv'' WITH (' + @options
             + N', ROWTERMINATOR = ''0x0a'');';
    EXEC sys.sp_executesql @sql;

    -- olist_sellers_dataset.csv: 3,095 rows, lines end with LF
    TRUNCATE TABLE stg.Sellers;
    SET @sql = N'BULK INSERT stg.Sellers FROM ''' + @path + N'olist_sellers_dataset.csv'' WITH (' + @options
             + N', ROWTERMINATOR = ''0x0a'');';
    EXEC sys.sp_executesql @sql;

    -- olist_products_dataset.csv: 32,951 rows, lines end with LF
    TRUNCATE TABLE stg.Products;
    SET @sql = N'BULK INSERT stg.Products FROM ''' + @path + N'olist_products_dataset.csv'' WITH (' + @options
             + N', ROWTERMINATOR = ''0x0a'');';
    EXEC sys.sp_executesql @sql;

    -- olist_geolocation_dataset.csv: 1,000,163 rows, lines end with LF
    TRUNCATE TABLE stg.Geolocation;
    SET @sql = N'BULK INSERT stg.Geolocation FROM ''' + @path + N'olist_geolocation_dataset.csv'' WITH (' + @options
             + N', ROWTERMINATOR = ''0x0a'');';
    EXEC sys.sp_executesql @sql;

    -- product_category_name_translation.csv: 71 rows, lines end with CR LF
    TRUNCATE TABLE stg.CategoryTranslation;
    SET @sql = N'BULK INSERT stg.CategoryTranslation FROM ''' + @path + N'product_category_name_translation.csv'' WITH (' + @options
             + N', ROWTERMINATOR = ''0x0d0a'');';
    EXEC sys.sp_executesql @sql;
END;
GO

SELECT s.name + '.' + t.name AS staging_table FROM sys.tables t JOIN sys.schemas s ON s.schema_id = t.schema_id
WHERE s.name = 'stg' ORDER BY 1;
