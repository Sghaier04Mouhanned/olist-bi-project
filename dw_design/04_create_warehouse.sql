/* ============================================================
   04_create_warehouse.sql
   Star schema of OlistDW (schema dw):
     dw.FactOrderItems   grain = one order item (orders without items: one row, OrderItemID = 0)
     dw.DimDate, dw.DimGeography, dw.DimCustomer, dw.DimSeller, dw.DimProduct,
     dw.DimOrderStatus, dw.DimPaymentType
   Every dimension is linked directly to the fact (star). DimGeography is linked twice, customer
   location and seller location (role-playing dimension, like DimDate for the 4 dates).
   Surrogate keys: IDENTITY in the dimensions (-1 = Unknown member), DateKey = yyyymmdd.
   Also: reference tables (stg.Ref*), etl.RejectedRows and dw.usp_ResetWarehouse
   (truncate step of the re-runnable load).
   Re-runnable: drops and recreates every object. Run after 01 and 02.
   ============================================================ */

USE OlistDW;
GO
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO

-- drop: fact first (it references the dimensions)
DROP TABLE IF EXISTS dw.FactOrderItems;
DROP TABLE IF EXISTS dw.DimDate;
DROP TABLE IF EXISTS dw.DimGeography;
DROP TABLE IF EXISTS dw.DimCustomer;
DROP TABLE IF EXISTS dw.DimSeller;
DROP TABLE IF EXISTS dw.DimProduct;
DROP TABLE IF EXISTS dw.DimOrderStatus;
DROP TABLE IF EXISTS dw.DimPaymentType;
DROP TABLE IF EXISTS stg.RefStateRegion;
DROP TABLE IF EXISTS stg.RefCategoryFix;
DROP TABLE IF EXISTS etl.RejectedRows;
GO

/* =====================  REFERENCE DATA  ===================== */

-- Reference: One row per Brazilian state
CREATE TABLE stg.RefStateRegion (
    [StateCode] NVARCHAR(2) NOT NULL PRIMARY KEY,
    [StateName] NVARCHAR(30) NOT NULL,
    [Region] NVARCHAR(20) NOT NULL
);

INSERT stg.RefStateRegion (StateCode, StateName, Region) VALUES
 (N'AC', N'Acre', N'North'),
 (N'AP', N'Amapá', N'North'),
 (N'AM', N'Amazonas', N'North'),
 (N'PA', N'Pará', N'North'),
 (N'RO', N'Rondônia', N'North'),
 (N'RR', N'Roraima', N'North'),
 (N'TO', N'Tocantins', N'North'),
 (N'AL', N'Alagoas', N'Northeast'),
 (N'BA', N'Bahia', N'Northeast'),
 (N'CE', N'Ceará', N'Northeast'),
 (N'MA', N'Maranhão', N'Northeast'),
 (N'PB', N'Paraíba', N'Northeast'),
 (N'PE', N'Pernambuco', N'Northeast'),
 (N'PI', N'Piauí', N'Northeast'),
 (N'RN', N'Rio Grande do Norte', N'Northeast'),
 (N'SE', N'Sergipe', N'Northeast'),
 (N'DF', N'Distrito Federal', N'Central-West'),
 (N'GO', N'Goiás', N'Central-West'),
 (N'MT', N'Mato Grosso', N'Central-West'),
 (N'MS', N'Mato Grosso do Sul', N'Central-West'),
 (N'ES', N'Espírito Santo', N'Southeast'),
 (N'MG', N'Minas Gerais', N'Southeast'),
 (N'RJ', N'Rio de Janeiro', N'Southeast'),
 (N'SP', N'São Paulo', N'Southeast'),
 (N'PR', N'Paraná', N'South'),
 (N'RS', N'Rio Grande do Sul', N'South'),
 (N'SC', N'Santa Catarina', N'South');

-- Reference: Categories missing from the translation file
CREATE TABLE stg.RefCategoryFix (
    [product_category_name] NVARCHAR(100) NOT NULL PRIMARY KEY,
    [product_category_name_english] NVARCHAR(100) NOT NULL
);

INSERT stg.RefCategoryFix (product_category_name, product_category_name_english) VALUES
 (N'pc_gamer', N'pc_gamer'),
 (N'portateis_cozinha_e_preparadores_de_alimentos', N'portable_kitchen_and_food_preparers');
GO

/* =====================  REJECTED ROWS  ===================== */

-- ETL log: One row per row refused by the ETL
CREATE TABLE etl.RejectedRows (
    [RejectID] INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    [TableName] NVARCHAR(50) NOT NULL,
    [BusinessKey] NVARCHAR(100) NULL,
    [Reason] NVARCHAR(200) NOT NULL,
    [RejectedAt] DATETIME NOT NULL DEFAULT GETDATE()
);

GO
/* =====================  DIMENSIONS  ===================== */

-- Dimension: One row per calendar day, 2016-01-01 to 2018-12-31
-- Hierarchy: Year > Quarter > Month > Day
CREATE TABLE dw.DimDate (
    [DateKey] INT NOT NULL PRIMARY KEY,
    [FullDate] DATETIME NOT NULL UNIQUE,
    [Year] SMALLINT NOT NULL,
    [Quarter] TINYINT NOT NULL,
    [QuarterName] NVARCHAR(2) NOT NULL,
    [Month] TINYINT NOT NULL,
    [MonthName] NVARCHAR(10) NOT NULL,
    [MonthShort] NVARCHAR(3) NOT NULL,
    [YearMonth] NVARCHAR(7) NOT NULL,
    [YearMonthNum] INT NOT NULL,
    [Day] TINYINT NOT NULL,
    [DayOfWeek] TINYINT NOT NULL,
    [DayName] NVARCHAR(10) NOT NULL,
    [WeekOfYear] TINYINT NOT NULL,
    [IsWeekend] BIT NOT NULL,
    [IsBlackFriday] BIT NOT NULL,
    [IsJanToAug] BIT NOT NULL
);

-- Dimension: One row per place (zip prefix + city + state) where a customer or a seller is located
-- Hierarchy: Region > State > City > Zip prefix
CREATE TABLE dw.DimGeography (
    [GeographyKey] INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    [ZipCodePrefix] NVARCHAR(5) NOT NULL,
    [City] NVARCHAR(60) NOT NULL,
    [StateCode] NVARCHAR(2) NOT NULL,
    [StateName] NVARCHAR(30) NOT NULL,
    [Region] NVARCHAR(20) NOT NULL,
    [Latitude] DECIMAL(9,6) NULL,
    [Longitude] DECIMAL(9,6) NULL,
    CONSTRAINT UQ_DimGeography UNIQUE ([ZipCodePrefix], [City], [StateCode])
);

-- Dimension: One row per customer_id (Olist creates one per order)
CREATE TABLE dw.DimCustomer (
    [CustomerKey] INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    [CustomerID] NVARCHAR(32) NOT NULL UNIQUE,
    [CustomerUniqueID] NVARCHAR(32) NOT NULL
);

-- Dimension: One row per seller
CREATE TABLE dw.DimSeller (
    [SellerKey] INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    [SellerID] NVARCHAR(32) NOT NULL UNIQUE
);

-- Dimension: One row per product
-- Hierarchy: CategoryEN > Product
CREATE TABLE dw.DimProduct (
    [ProductKey] INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    [ProductID] NVARCHAR(32) NOT NULL UNIQUE,
    [CategoryPT] NVARCHAR(60) NOT NULL,
    [CategoryEN] NVARCHAR(60) NOT NULL,
    [NameLength] SMALLINT NULL,
    [DescriptionLength] SMALLINT NULL,
    [PhotosQty] TINYINT NULL,
    [WeightG] INT NULL,
    [LengthCm] SMALLINT NULL,
    [HeightCm] SMALLINT NULL,
    [WidthCm] SMALLINT NULL,
    [VolumeCm3] INT NULL,
    [WeightClass] NVARCHAR(20) NOT NULL
);

-- Dimension: One row per order status
-- Hierarchy: StatusGroup > StatusLabel
CREATE TABLE dw.DimOrderStatus (
    [OrderStatusKey] INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    [StatusCode] NVARCHAR(20) NOT NULL UNIQUE,
    [StatusLabel] NVARCHAR(20) NOT NULL,
    [StatusGroup] NVARCHAR(20) NOT NULL,
    [IsDelivered] BIT NOT NULL,
    [IsFailed] BIT NOT NULL
);

-- Dimension: One row per payment type
CREATE TABLE dw.DimPaymentType (
    [PaymentTypeKey] INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    [PaymentTypeCode] NVARCHAR(20) NOT NULL UNIQUE,
    [PaymentTypeLabel] NVARCHAR(20) NOT NULL
);

CREATE INDEX IX_DimCustomer_UniqueID ON dw.DimCustomer (CustomerUniqueID);
GO

/* =====================  FACT  ===================== */

-- Fact: One row per order item (an order without any item has one row with OrderItemID = 0)
CREATE TABLE dw.FactOrderItems (
    [OrderID] NVARCHAR(32) NOT NULL,
    [OrderItemID] TINYINT NOT NULL,
    [PurchaseDateKey] INT NOT NULL CONSTRAINT FK_Fact_PurchaseDateKey REFERENCES dw.DimDate([DateKey]),
    [ApprovedDateKey] INT NULL CONSTRAINT FK_Fact_ApprovedDateKey REFERENCES dw.DimDate([DateKey]),
    [DeliveredDateKey] INT NULL CONSTRAINT FK_Fact_DeliveredDateKey REFERENCES dw.DimDate([DateKey]),
    [EstimatedDateKey] INT NOT NULL CONSTRAINT FK_Fact_EstimatedDateKey REFERENCES dw.DimDate([DateKey]),
    [CustomerKey] INT NOT NULL CONSTRAINT FK_Fact_CustomerKey REFERENCES dw.DimCustomer([CustomerKey]),
    [CustomerGeographyKey] INT NOT NULL CONSTRAINT FK_Fact_CustomerGeographyKey REFERENCES dw.DimGeography([GeographyKey]),
    [ProductKey] INT NOT NULL CONSTRAINT FK_Fact_ProductKey REFERENCES dw.DimProduct([ProductKey]),
    [SellerKey] INT NOT NULL CONSTRAINT FK_Fact_SellerKey REFERENCES dw.DimSeller([SellerKey]),
    [SellerGeographyKey] INT NOT NULL CONSTRAINT FK_Fact_SellerGeographyKey REFERENCES dw.DimGeography([GeographyKey]),
    [OrderStatusKey] INT NOT NULL CONSTRAINT FK_Fact_OrderStatusKey REFERENCES dw.DimOrderStatus([OrderStatusKey]),
    [PaymentTypeKey] INT NOT NULL CONSTRAINT FK_Fact_PaymentTypeKey REFERENCES dw.DimPaymentType([PaymentTypeKey]),
    [Quantity] TINYINT NOT NULL,
    [Price] DECIMAL(10,2) NOT NULL,
    [FreightValue] DECIMAL(10,2) NOT NULL,
    [AllocatedPayment] DECIMAL(10,2) NULL,
    [Installments] TINYINT NOT NULL,
    [ReviewScore] TINYINT NULL,
    [DeliveryDays] SMALLINT NULL,
    [DelayDays] SMALLINT NULL,
    [IsOnTime] BIT NULL,
    [ApprovalHours] DECIMAL(8,2) NULL,
    [CarrierDays] DECIMAL(8,2) NULL,
    [TransportDays] DECIMAL(8,2) NULL,
    [PurchaseHour] TINYINT NOT NULL,
    [CustomerOrderSeq] SMALLINT NOT NULL,
    [DQ_Flag] NVARCHAR(40) NULL,
    CONSTRAINT PK_FactOrderItems PRIMARY KEY ([OrderID], [OrderItemID])
);

CREATE INDEX IX_Fact_PurchaseDate ON dw.FactOrderItems (PurchaseDateKey);
CREATE INDEX IX_Fact_Customer ON dw.FactOrderItems (CustomerKey);
CREATE INDEX IX_Fact_CustomerGeography ON dw.FactOrderItems (CustomerGeographyKey);
GO

/* =====================  RESET (truncate step of the ETL)  =====================
   First task of 02_Load_Dimensions.dtsx: empties the fact and the dimensions with TRUNCATE
   (identity counters restart at 1 on every run, so the keys are the same each time),
   re-inserts the -1 Unknown members and re-creates the foreign keys.
   Running the ETL twice therefore never duplicates data.
   ==================================================================================== */
CREATE OR ALTER PROCEDURE dw.usp_ResetWarehouse
AS
BEGIN
    SET NOCOUNT ON;
    -- 1. drop the foreign keys of the fact (TRUNCATE is not allowed on a referenced table)
    IF OBJECT_ID(N'dw.FK_Fact_PurchaseDateKey', N'F') IS NOT NULL ALTER TABLE dw.FactOrderItems DROP CONSTRAINT FK_Fact_PurchaseDateKey;
    IF OBJECT_ID(N'dw.FK_Fact_ApprovedDateKey', N'F') IS NOT NULL ALTER TABLE dw.FactOrderItems DROP CONSTRAINT FK_Fact_ApprovedDateKey;
    IF OBJECT_ID(N'dw.FK_Fact_DeliveredDateKey', N'F') IS NOT NULL ALTER TABLE dw.FactOrderItems DROP CONSTRAINT FK_Fact_DeliveredDateKey;
    IF OBJECT_ID(N'dw.FK_Fact_EstimatedDateKey', N'F') IS NOT NULL ALTER TABLE dw.FactOrderItems DROP CONSTRAINT FK_Fact_EstimatedDateKey;
    IF OBJECT_ID(N'dw.FK_Fact_CustomerKey', N'F') IS NOT NULL ALTER TABLE dw.FactOrderItems DROP CONSTRAINT FK_Fact_CustomerKey;
    IF OBJECT_ID(N'dw.FK_Fact_CustomerGeographyKey', N'F') IS NOT NULL ALTER TABLE dw.FactOrderItems DROP CONSTRAINT FK_Fact_CustomerGeographyKey;
    IF OBJECT_ID(N'dw.FK_Fact_ProductKey', N'F') IS NOT NULL ALTER TABLE dw.FactOrderItems DROP CONSTRAINT FK_Fact_ProductKey;
    IF OBJECT_ID(N'dw.FK_Fact_SellerKey', N'F') IS NOT NULL ALTER TABLE dw.FactOrderItems DROP CONSTRAINT FK_Fact_SellerKey;
    IF OBJECT_ID(N'dw.FK_Fact_SellerGeographyKey', N'F') IS NOT NULL ALTER TABLE dw.FactOrderItems DROP CONSTRAINT FK_Fact_SellerGeographyKey;
    IF OBJECT_ID(N'dw.FK_Fact_OrderStatusKey', N'F') IS NOT NULL ALTER TABLE dw.FactOrderItems DROP CONSTRAINT FK_Fact_OrderStatusKey;
    IF OBJECT_ID(N'dw.FK_Fact_PaymentTypeKey', N'F') IS NOT NULL ALTER TABLE dw.FactOrderItems DROP CONSTRAINT FK_Fact_PaymentTypeKey;
    -- 2. empty the fact and the dimensions (TRUNCATE also restarts every IDENTITY at 1)
    TRUNCATE TABLE dw.FactOrderItems;
    TRUNCATE TABLE dw.DimDate;
    TRUNCATE TABLE dw.DimGeography;
    TRUNCATE TABLE dw.DimCustomer;
    TRUNCATE TABLE dw.DimSeller;
    TRUNCATE TABLE dw.DimProduct;
    TRUNCATE TABLE dw.DimOrderStatus;
    TRUNCATE TABLE dw.DimPaymentType;
    -- 3. Unknown members (key -1), used when a lookup finds no match.
    --    The explicit -1 does not move the IDENTITY, so the first real key is 1.
    --    (No DBCC CHECKIDENT RESEED: after TRUNCATE, RESEED 0 makes the first real key 0.)
    SET IDENTITY_INSERT dw.DimGeography ON;
    INSERT dw.DimGeography ([GeographyKey], [ZipCodePrefix], [City], [StateCode], [StateName], [Region], [Latitude], [Longitude])
    VALUES (-1, N'00000', N'Unknown', N'--', N'Unknown', N'Unknown', NULL, NULL);
    SET IDENTITY_INSERT dw.DimGeography OFF;
    SET IDENTITY_INSERT dw.DimCustomer ON;
    INSERT dw.DimCustomer ([CustomerKey], [CustomerID], [CustomerUniqueID])
    VALUES (-1, N'UNKNOWN', N'UNKNOWN');
    SET IDENTITY_INSERT dw.DimCustomer OFF;
    SET IDENTITY_INSERT dw.DimSeller ON;
    INSERT dw.DimSeller ([SellerKey], [SellerID])
    VALUES (-1, N'UNKNOWN');
    SET IDENTITY_INSERT dw.DimSeller OFF;
    SET IDENTITY_INSERT dw.DimProduct ON;
    INSERT dw.DimProduct ([ProductKey], [ProductID], [CategoryPT], [CategoryEN], [NameLength], [DescriptionLength], [PhotosQty], [WeightG], [LengthCm], [HeightCm], [WidthCm], [VolumeCm3], [WeightClass])
    VALUES (-1, N'UNKNOWN', N'desconhecido', N'Unknown', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, N'Unknown');
    SET IDENTITY_INSERT dw.DimProduct OFF;
    SET IDENTITY_INSERT dw.DimOrderStatus ON;
    INSERT dw.DimOrderStatus ([OrderStatusKey], [StatusCode], [StatusLabel], [StatusGroup], [IsDelivered], [IsFailed])
    VALUES (-1, N'unknown', N'Unknown', N'Unknown', 0, 0);
    SET IDENTITY_INSERT dw.DimOrderStatus OFF;
    SET IDENTITY_INSERT dw.DimPaymentType ON;
    INSERT dw.DimPaymentType ([PaymentTypeKey], [PaymentTypeCode], [PaymentTypeLabel])
    VALUES (-1, N'unknown', N'Unknown');
    SET IDENTITY_INSERT dw.DimPaymentType OFF;
    -- 4. re-create the foreign keys (the fact is empty, so this is instant)
    ALTER TABLE dw.FactOrderItems ADD CONSTRAINT FK_Fact_PurchaseDateKey FOREIGN KEY ([PurchaseDateKey]) REFERENCES dw.DimDate([DateKey]);
    ALTER TABLE dw.FactOrderItems ADD CONSTRAINT FK_Fact_ApprovedDateKey FOREIGN KEY ([ApprovedDateKey]) REFERENCES dw.DimDate([DateKey]);
    ALTER TABLE dw.FactOrderItems ADD CONSTRAINT FK_Fact_DeliveredDateKey FOREIGN KEY ([DeliveredDateKey]) REFERENCES dw.DimDate([DateKey]);
    ALTER TABLE dw.FactOrderItems ADD CONSTRAINT FK_Fact_EstimatedDateKey FOREIGN KEY ([EstimatedDateKey]) REFERENCES dw.DimDate([DateKey]);
    ALTER TABLE dw.FactOrderItems ADD CONSTRAINT FK_Fact_CustomerKey FOREIGN KEY ([CustomerKey]) REFERENCES dw.DimCustomer([CustomerKey]);
    ALTER TABLE dw.FactOrderItems ADD CONSTRAINT FK_Fact_CustomerGeographyKey FOREIGN KEY ([CustomerGeographyKey]) REFERENCES dw.DimGeography([GeographyKey]);
    ALTER TABLE dw.FactOrderItems ADD CONSTRAINT FK_Fact_ProductKey FOREIGN KEY ([ProductKey]) REFERENCES dw.DimProduct([ProductKey]);
    ALTER TABLE dw.FactOrderItems ADD CONSTRAINT FK_Fact_SellerKey FOREIGN KEY ([SellerKey]) REFERENCES dw.DimSeller([SellerKey]);
    ALTER TABLE dw.FactOrderItems ADD CONSTRAINT FK_Fact_SellerGeographyKey FOREIGN KEY ([SellerGeographyKey]) REFERENCES dw.DimGeography([GeographyKey]);
    ALTER TABLE dw.FactOrderItems ADD CONSTRAINT FK_Fact_OrderStatusKey FOREIGN KEY ([OrderStatusKey]) REFERENCES dw.DimOrderStatus([OrderStatusKey]);
    ALTER TABLE dw.FactOrderItems ADD CONSTRAINT FK_Fact_PaymentTypeKey FOREIGN KEY ([PaymentTypeKey]) REFERENCES dw.DimPaymentType([PaymentTypeKey]);
END;
GO

EXEC dw.usp_ResetWarehouse;
GO
SELECT s.name + '.' + t.name AS table_name FROM sys.tables t JOIN sys.schemas s ON s.schema_id = t.schema_id
WHERE s.name IN ('dw', 'etl') OR t.name LIKE 'Ref%' ORDER BY 1;
