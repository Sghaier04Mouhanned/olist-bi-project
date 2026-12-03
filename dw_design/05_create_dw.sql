/* ============================================================
   05_create_dw.sql
   Star schema (fact constellation) in schema dw.

   Facts (grain = what one row is):
     dw.FactSales     one row per order item       revenue, freight, quantity
     dw.FactOrders    one row per order            status, delivery, review, repeat
     dw.FactPayments  one row per payment line     payment type, installments, value
   Dimensions (surrogate keys, -1 = "Unknown" member):
     dw.DimDate, dw.DimCustomer, dw.DimProduct, dw.DimSeller,
     dw.DimOrderStatus, dw.DimPaymentType
   Reference data (static, not truncated by the ETL):
     stg.RefStateRegion, stg.RefCategoryFix

   Re-runnable: drops and recreates every dw object.
   ============================================================ */
USE OlistDW;
GO
-- Required for the persisted computed column (SSMS sets these by default, sqlcmd does not)
SET QUOTED_IDENTIFIER ON;
SET ANSI_NULLS ON;
GO

/* ---------- drop (facts first, they reference the dimensions) ---------- */
DROP TABLE IF EXISTS dw.FactSales, dw.FactOrders, dw.FactPayments;
DROP TABLE IF EXISTS dw.DimDate, dw.DimCustomer, dw.DimProduct, dw.DimSeller,
                     dw.DimOrderStatus, dw.DimPaymentType;
DROP TABLE IF EXISTS stg.RefStateRegion, stg.RefCategoryFix;
GO

/* =====================  REFERENCE DATA  ===================== */

-- Brazilian state -> macro-region (used for the Region > State > City hierarchy)
CREATE TABLE stg.RefStateRegion (
    StateCode  CHAR(2)       NOT NULL PRIMARY KEY,
    StateName  NVARCHAR(30)  NOT NULL,
    Region     NVARCHAR(20)  NOT NULL
);
INSERT stg.RefStateRegion VALUES
 ('AC',N'Acre','North'),('AP',N'Amapá','North'),('AM',N'Amazonas','North'),('PA',N'Pará','North'),
 ('RO',N'Rondônia','North'),('RR',N'Roraima','North'),('TO',N'Tocantins','North'),
 ('AL',N'Alagoas','Northeast'),('BA',N'Bahia','Northeast'),('CE',N'Ceará','Northeast'),
 ('MA',N'Maranhão','Northeast'),('PB',N'Paraíba','Northeast'),('PE',N'Pernambuco','Northeast'),
 ('PI',N'Piauí','Northeast'),('RN',N'Rio Grande do Norte','Northeast'),('SE',N'Sergipe','Northeast'),
 ('DF',N'Distrito Federal','Central-West'),('GO',N'Goiás','Central-West'),
 ('MT',N'Mato Grosso','Central-West'),('MS',N'Mato Grosso do Sul','Central-West'),
 ('ES',N'Espírito Santo','Southeast'),('MG',N'Minas Gerais','Southeast'),
 ('RJ',N'Rio de Janeiro','Southeast'),('SP',N'São Paulo','Southeast'),
 ('PR',N'Paraná','South'),('RS',N'Rio Grande do Sul','South'),('SC',N'Santa Catarina','South');

-- The 2 categories missing from product_category_name_translation.csv (found in profiling)
CREATE TABLE stg.RefCategoryFix (
    product_category_name          NVARCHAR(100) NOT NULL PRIMARY KEY,
    product_category_name_english  NVARCHAR(100) NOT NULL
);
INSERT stg.RefCategoryFix VALUES
 (N'pc_gamer', N'pc_gamer'),
 (N'portateis_cozinha_e_preparadores_de_alimentos', N'portable_kitchen_and_food_preparers');
GO

/* =====================  DIMENSIONS  ===================== */

-- Date: smart key yyyymmdd, filled by dw.usp_LoadDimDate (2016-01-01 .. 2018-12-31)
-- Hierarchy: Year > Quarter > Month > Day
CREATE TABLE dw.DimDate (
    DateKey       INT          NOT NULL PRIMARY KEY,   -- 20170315
    FullDate      DATE         NOT NULL UNIQUE,
    [Year]        SMALLINT     NOT NULL,
    [Quarter]     TINYINT      NOT NULL,
    QuarterName   CHAR(2)      NOT NULL,               -- Q1
    [Month]       TINYINT      NOT NULL,
    MonthName     NVARCHAR(10) NOT NULL,               -- March
    MonthShort    CHAR(3)      NOT NULL,               -- Mar
    YearMonth     CHAR(7)      NOT NULL,               -- 2017-03
    YearMonthNum  INT          NOT NULL,               -- 201703 (sort key)
    [Day]         TINYINT      NOT NULL,
    DayOfWeek     TINYINT      NOT NULL,               -- 1 = Monday
    DayName       NVARCHAR(10) NOT NULL,
    WeekOfYear    TINYINT      NOT NULL,               -- ISO week
    IsWeekend     BIT          NOT NULL,
    IsBlackFriday BIT          NOT NULL,               -- explains the Nov-2017 peak
    IsJanToAug    BIT          NOT NULL                -- comparable period 2017 vs 2018
);

-- Customer: grain = customer_id (Olist creates one per order).
-- customer_unique_id identifies the real person -> used for repeat-customer KPI.
-- Hierarchy: Region > State > City
CREATE TABLE dw.DimCustomer (
    CustomerKey       INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    CustomerID        CHAR(32)      NOT NULL UNIQUE,     -- business key
    CustomerUniqueID  CHAR(32)      NOT NULL,
    ZipCodePrefix     CHAR(5)       NOT NULL,
    City              NVARCHAR(60)  NOT NULL,
    StateCode         CHAR(2)       NOT NULL,
    StateName         NVARCHAR(30)  NOT NULL,
    Region            NVARCHAR(20)  NOT NULL,
    Latitude          DECIMAL(9,6)  NULL,                -- NULL: zip not in geolocation
    Longitude         DECIMAL(9,6)  NULL
);
CREATE INDEX IX_DimCustomer_Unique ON dw.DimCustomer (CustomerUniqueID);

-- Seller. Hierarchy: Region > State > City
CREATE TABLE dw.DimSeller (
    SellerKey      INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    SellerID       CHAR(32)      NOT NULL UNIQUE,
    ZipCodePrefix  CHAR(5)       NOT NULL,
    City           NVARCHAR(60)  NOT NULL,
    StateCode      CHAR(2)       NOT NULL,
    StateName      NVARCHAR(30)  NOT NULL,
    Region         NVARCHAR(20)  NOT NULL,
    Latitude       DECIMAL(9,6)  NULL,
    Longitude      DECIMAL(9,6)  NULL
);

-- Product. Hierarchy: Category > Product
CREATE TABLE dw.DimProduct (
    ProductKey          INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    ProductID           CHAR(32)       NOT NULL UNIQUE,
    CategoryPT          NVARCHAR(60)   NOT NULL,          -- 'sem_categoria' if blank
    CategoryEN          NVARCHAR(60)   NOT NULL,          -- 'Unknown' if blank
    NameLength          SMALLINT       NULL,
    DescriptionLength   SMALLINT       NULL,
    PhotosQty           TINYINT        NULL,
    WeightG             INT            NULL,              -- 0 -> NULL (invalid)
    LengthCm            SMALLINT       NULL,
    HeightCm            SMALLINT       NULL,
    WidthCm             SMALLINT       NULL,
    VolumeCm3           INT            NULL,              -- derived L*H*W
    WeightClass         NVARCHAR(20)   NOT NULL           -- derived: Light/Medium/Heavy/Very heavy/Unknown
);

-- Order status (8 values). IsFailed = canceled OR unavailable (cancellation KPI).
CREATE TABLE dw.DimOrderStatus (
    OrderStatusKey  INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    StatusCode      NVARCHAR(20)  NOT NULL UNIQUE,      -- business key (source value)
    StatusLabel     NVARCHAR(20)  NOT NULL,             -- Delivered
    StatusGroup     NVARCHAR(20)  NOT NULL,             -- Completed / In progress / Failed
    IsDelivered     BIT           NOT NULL,
    IsFailed        BIT           NOT NULL
);

-- Payment type (5 values incl. not_defined)
CREATE TABLE dw.DimPaymentType (
    PaymentTypeKey    INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    PaymentTypeCode   NVARCHAR(20)  NOT NULL UNIQUE,
    PaymentTypeLabel  NVARCHAR(20)  NOT NULL            -- Credit card, Boleto, ...
);
GO

/* =====================  FACTS  ===================== */

-- FactSales: grain = one order item. Source: order_items (+ orders for date/status/customer)
CREATE TABLE dw.FactSales (
    OrderID          CHAR(32)       NOT NULL,           -- degenerate dimension
    OrderItemID      TINYINT        NOT NULL,
    PurchaseDateKey  INT            NOT NULL REFERENCES dw.DimDate(DateKey),
    CustomerKey      INT            NOT NULL REFERENCES dw.DimCustomer(CustomerKey),
    ProductKey       INT            NOT NULL REFERENCES dw.DimProduct(ProductKey),
    SellerKey        INT            NOT NULL REFERENCES dw.DimSeller(SellerKey),
    OrderStatusKey   INT            NOT NULL REFERENCES dw.DimOrderStatus(OrderStatusKey),
    Quantity         TINYINT        NOT NULL DEFAULT 1, -- each row = 1 unit
    Price            DECIMAL(10,2)  NOT NULL,
    FreightValue     DECIMAL(10,2)  NOT NULL,
    ItemTotal        AS (Price + FreightValue) PERSISTED,
    CONSTRAINT PK_FactSales PRIMARY KEY (OrderID, OrderItemID)
);

-- FactOrders: grain = one order. Includes the 773 orders without items.
CREATE TABLE dw.FactOrders (
    OrderID             CHAR(32)       NOT NULL PRIMARY KEY,
    CustomerKey         INT            NOT NULL REFERENCES dw.DimCustomer(CustomerKey),
    OrderStatusKey      INT            NOT NULL REFERENCES dw.DimOrderStatus(OrderStatusKey),
    PurchaseDateKey     INT            NOT NULL REFERENCES dw.DimDate(DateKey),  -- active relationship
    ApprovedDateKey     INT            NULL     REFERENCES dw.DimDate(DateKey),  -- role-playing dates:
    DeliveredDateKey    INT            NULL     REFERENCES dw.DimDate(DateKey),  -- inactive in Power BI,
    EstimatedDateKey    INT            NOT NULL REFERENCES dw.DimDate(DateKey),  -- use USERELATIONSHIP
    PurchaseHour        TINYINT        NOT NULL,
    ItemCount           SMALLINT       NOT NULL,          -- 0 for orders without items
    OrderValue          DECIMAL(10,2)  NOT NULL,          -- sum of item prices (0 if no items)
    FreightTotal        DECIMAL(10,2)  NOT NULL,
    PaymentTotal        DECIMAL(10,2)  NULL,              -- NULL: 1 order has no payment
    DeliveryDays        SMALLINT       NULL,              -- purchase -> customer delivery
    DelayDays           SMALLINT       NULL,              -- delivered - estimated (>0 = late)
    IsOnTime            BIT            NULL,              -- NULL when not delivered
    ReviewScore         TINYINT        NULL,              -- latest review of the order
    CustomerOrderSeq    SMALLINT       NOT NULL,          -- 1 = first order of this person, 2+ = repeat
    DQ_Flag             NVARCHAR(40)   NULL               -- data-quality exception, else NULL
);

-- FactPayments: grain = one payment line (an order can be paid in several parts)
CREATE TABLE dw.FactPayments (
    OrderID             CHAR(32)       NOT NULL,
    PaymentSequential   TINYINT        NOT NULL,
    PurchaseDateKey     INT            NOT NULL REFERENCES dw.DimDate(DateKey),
    CustomerKey         INT            NOT NULL REFERENCES dw.DimCustomer(CustomerKey),
    OrderStatusKey      INT            NOT NULL REFERENCES dw.DimOrderStatus(OrderStatusKey),
    PaymentTypeKey      INT            NOT NULL REFERENCES dw.DimPaymentType(PaymentTypeKey),
    Installments        TINYINT        NOT NULL,          -- 0 in source -> 1
    PaymentValue        DECIMAL(10,2)  NOT NULL,
    CONSTRAINT PK_FactPayments PRIMARY KEY (OrderID, PaymentSequential)
);
GO

/* =====================  ETL HELPER PROCEDURES  ===================== */

-- Called by the first SSIS task: empties the warehouse so a re-run never duplicates.
-- Facts can be TRUNCATEd; dimensions are referenced by FKs, so DELETE + reseed.
-- Then re-inserts the -1 "Unknown" member of each dimension.
CREATE OR ALTER PROCEDURE dw.usp_ResetWarehouse
AS
BEGIN
    SET NOCOUNT ON;
    TRUNCATE TABLE dw.FactSales;
    TRUNCATE TABLE dw.FactOrders;
    TRUNCATE TABLE dw.FactPayments;

    DELETE dw.DimCustomer;    DBCC CHECKIDENT ('dw.DimCustomer',    RESEED, 0) WITH NO_INFOMSGS;
    DELETE dw.DimSeller;      DBCC CHECKIDENT ('dw.DimSeller',      RESEED, 0) WITH NO_INFOMSGS;
    DELETE dw.DimProduct;     DBCC CHECKIDENT ('dw.DimProduct',     RESEED, 0) WITH NO_INFOMSGS;
    DELETE dw.DimOrderStatus; DBCC CHECKIDENT ('dw.DimOrderStatus', RESEED, 0) WITH NO_INFOMSGS;
    DELETE dw.DimPaymentType; DBCC CHECKIDENT ('dw.DimPaymentType', RESEED, 0) WITH NO_INFOMSGS;
    -- DimDate is not deleted here: dw.usp_LoadDimDate rebuilds it.

    SET IDENTITY_INSERT dw.DimCustomer ON;
    INSERT dw.DimCustomer (CustomerKey, CustomerID, CustomerUniqueID, ZipCodePrefix, City, StateCode, StateName, Region)
    VALUES (-1, REPLICATE('-',32), REPLICATE('-',32), '00000', N'Unknown', '--', N'Unknown', N'Unknown');
    SET IDENTITY_INSERT dw.DimCustomer OFF;

    SET IDENTITY_INSERT dw.DimSeller ON;
    INSERT dw.DimSeller (SellerKey, SellerID, ZipCodePrefix, City, StateCode, StateName, Region)
    VALUES (-1, REPLICATE('-',32), '00000', N'Unknown', '--', N'Unknown', N'Unknown');
    SET IDENTITY_INSERT dw.DimSeller OFF;

    SET IDENTITY_INSERT dw.DimProduct ON;
    INSERT dw.DimProduct (ProductKey, ProductID, CategoryPT, CategoryEN, WeightClass)
    VALUES (-1, REPLICATE('-',32), N'desconhecido', N'Unknown', N'Unknown');
    SET IDENTITY_INSERT dw.DimProduct OFF;

    SET IDENTITY_INSERT dw.DimOrderStatus ON;
    INSERT dw.DimOrderStatus (OrderStatusKey, StatusCode, StatusLabel, StatusGroup, IsDelivered, IsFailed)
    VALUES (-1, N'unknown', N'Unknown', N'Unknown', 0, 0);
    SET IDENTITY_INSERT dw.DimOrderStatus OFF;

    SET IDENTITY_INSERT dw.DimPaymentType ON;
    INSERT dw.DimPaymentType (PaymentTypeKey, PaymentTypeCode, PaymentTypeLabel)
    VALUES (-1, N'unknown', N'Unknown');
    SET IDENTITY_INSERT dw.DimPaymentType OFF;
END;
GO

-- Builds DimDate for a date range (re-runnable: rebuilds when no fact references it).
CREATE OR ALTER PROCEDURE dw.usp_LoadDimDate
    @StartDate DATE = '2016-01-01',
    @EndDate   DATE = '2018-12-31'
AS
BEGIN
    SET NOCOUNT ON;
    SET LANGUAGE us_english;   -- month/day names in English whatever the server language
    SET DATEFIRST 1;           -- Monday = 1

    IF EXISTS (SELECT 1 FROM dw.FactSales) OR EXISTS (SELECT 1 FROM dw.FactOrders)
       OR EXISTS (SELECT 1 FROM dw.FactPayments)
    BEGIN
        RAISERROR('Facts are loaded: run dw.usp_ResetWarehouse before rebuilding DimDate.', 16, 1);
        RETURN;
    END;

    DELETE dw.DimDate;

    ;WITH n AS (
        SELECT TOP (DATEDIFF(DAY, @StartDate, @EndDate) + 1)
               ROW_NUMBER() OVER (ORDER BY (SELECT NULL)) - 1 AS i
        FROM sys.all_objects a CROSS JOIN sys.all_objects b
    ), d AS (
        SELECT DATEADD(DAY, i, @StartDate) AS dt FROM n
    )
    INSERT dw.DimDate
    SELECT
        CONVERT(INT, FORMAT(dt, 'yyyyMMdd')),
        dt,
        YEAR(dt),
        DATEPART(QUARTER, dt),
        'Q' + CAST(DATEPART(QUARTER, dt) AS CHAR(1)),
        MONTH(dt),
        DATENAME(MONTH, dt),
        LEFT(DATENAME(MONTH, dt), 3),
        FORMAT(dt, 'yyyy-MM'),
        YEAR(dt) * 100 + MONTH(dt),
        DAY(dt),
        DATEPART(WEEKDAY, dt),
        DATENAME(WEEKDAY, dt),
        DATEPART(ISO_WEEK, dt),
        CASE WHEN DATEPART(WEEKDAY, dt) IN (6, 7) THEN 1 ELSE 0 END,
        -- Black Friday = the Friday between 23 and 29 November
        CASE WHEN MONTH(dt) = 11 AND DAY(dt) BETWEEN 23 AND 29 AND DATEPART(WEEKDAY, dt) = 5 THEN 1 ELSE 0 END,
        CASE WHEN MONTH(dt) <= 8 THEN 1 ELSE 0 END
    FROM d;
END;
GO

/* ---------- first fill so the empty warehouse is usable ---------- */
EXEC dw.usp_ResetWarehouse;
EXEC dw.usp_LoadDimDate;

SELECT 'DimDate' t, COUNT(*) n, MIN(FullDate) first_day, MAX(FullDate) last_day FROM dw.DimDate;
SELECT FullDate, DayName FROM dw.DimDate WHERE IsBlackFriday = 1;
SELECT s.name + '.' + t.name AS table_name FROM sys.tables t JOIN sys.schemas s ON s.schema_id = t.schema_id
WHERE s.name IN ('dw','stg') ORDER BY s.name, t.name;
