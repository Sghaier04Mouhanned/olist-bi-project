/* ============================================================
   01_create_database.sql
   Creates the OlistDW database and its three schemas:
     stg  staging area: raw copy of the 9 CSV files (text), reference and work tables
     dw   star schema used by Power BI (FactOrderItems + 6 dimensions)
     etl  ETL logs (row counts, rejected rows), source views and procedures
   Safe to re-run. Run in SSMS (Windows authentication).
   Script order: 01 -> 02 -> 04 -> 05, then SSIS 00_Master.dtsx, then 03 (profiling, optional).
   ============================================================ */
IF DB_ID(N'OlistDW') IS NULL
    CREATE DATABASE OlistDW;
GO
USE OlistDW;
GO
IF SCHEMA_ID(N'stg') IS NULL EXEC (N'CREATE SCHEMA stg AUTHORIZATION dbo;');
GO
IF SCHEMA_ID(N'dw')  IS NULL EXEC (N'CREATE SCHEMA dw AUTHORIZATION dbo;');
GO
IF SCHEMA_ID(N'etl') IS NULL EXEC (N'CREATE SCHEMA etl AUTHORIZATION dbo;');
GO
SELECT name AS schema_name FROM sys.schemas WHERE name IN (N'stg', N'dw', N'etl') ORDER BY name;  -- 3 rows
