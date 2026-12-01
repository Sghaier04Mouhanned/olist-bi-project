/* ============================================================
   01_create_database.sql
   Creates the OlistDW data warehouse database and its two schemas.
   Safe to re-run: it only creates what does not exist yet.
   Run in SSMS connected to localhost (Windows Authentication).
   ============================================================ */

-- 1. Create the database (default file locations, default collation)
IF DB_ID(N'OlistDW') IS NULL
    CREATE DATABASE OlistDW;
GO

-- 2. Switch to it. Everything below runs inside OlistDW.
USE OlistDW;
GO

-- 3. stg = staging area: raw copy of the CSV files, loaded by SSIS.
--    No cleaning here, no keys. Wiped (TRUNCATE) at every ETL run.
IF SCHEMA_ID(N'stg') IS NULL
    EXEC (N'CREATE SCHEMA stg AUTHORIZATION dbo;');
GO

-- 4. dw = the star schema: dimension tables + fact tables used by Power BI.
IF SCHEMA_ID(N'dw') IS NULL
    EXEC (N'CREATE SCHEMA dw AUTHORIZATION dbo;');
GO

-- 5. Check: should return 2 rows (dw, stg)
SELECT name FROM sys.schemas WHERE name IN (N'stg', N'dw');
