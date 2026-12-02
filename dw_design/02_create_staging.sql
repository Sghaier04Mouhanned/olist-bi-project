/* ============================================================
   02_create_staging.sql
   Staging tables: one per CSV, EVERY column is NVARCHAR (text).
   Why text: the raw load must never fail on a bad value
   (empty date, "NaN", stray quote). Types are applied later,
   when the ETL builds the dw tables.
   Re-runnable: drops and recreates the stg tables.
   ============================================================ */
USE OlistDW;
GO

DROP TABLE IF EXISTS stg.Orders, stg.OrderItems, stg.Payments, stg.Reviews,
                     stg.Customers, stg.Sellers, stg.Products,
                     stg.Geolocation, stg.CategoryTranslation;
GO

CREATE TABLE stg.Orders (
    order_id                       NVARCHAR(50),
    customer_id                    NVARCHAR(50),
    order_status                   NVARCHAR(30),
    order_purchase_timestamp       NVARCHAR(30),
    order_approved_at              NVARCHAR(30),
    order_delivered_carrier_date   NVARCHAR(30),
    order_delivered_customer_date  NVARCHAR(30),
    order_estimated_delivery_date  NVARCHAR(30)
);

CREATE TABLE stg.OrderItems (
    order_id             NVARCHAR(50),
    order_item_id        NVARCHAR(10),
    product_id           NVARCHAR(50),
    seller_id            NVARCHAR(50),
    shipping_limit_date  NVARCHAR(30),
    price                NVARCHAR(30),
    freight_value        NVARCHAR(30)
);

CREATE TABLE stg.Payments (
    order_id              NVARCHAR(50),
    payment_sequential    NVARCHAR(10),
    payment_type          NVARCHAR(30),
    payment_installments  NVARCHAR(10),
    payment_value         NVARCHAR(30)
);

CREATE TABLE stg.Reviews (
    review_id                NVARCHAR(50),
    order_id                 NVARCHAR(50),
    review_score             NVARCHAR(10),
    review_comment_title     NVARCHAR(500),
    review_comment_message   NVARCHAR(2000),
    review_creation_date     NVARCHAR(30),
    review_answer_timestamp  NVARCHAR(30)
);

CREATE TABLE stg.Customers (
    customer_id               NVARCHAR(50),
    customer_unique_id        NVARCHAR(50),
    customer_zip_code_prefix  NVARCHAR(10),
    customer_city             NVARCHAR(100),
    customer_state            NVARCHAR(10)
);

CREATE TABLE stg.Sellers (
    seller_id                NVARCHAR(50),
    seller_zip_code_prefix   NVARCHAR(10),
    seller_city              NVARCHAR(100),
    seller_state             NVARCHAR(10)
);

CREATE TABLE stg.Products (
    product_id                   NVARCHAR(50),
    product_category_name        NVARCHAR(100),
    product_name_lenght          NVARCHAR(10),   -- sic: typo is in the source
    product_description_lenght   NVARCHAR(10),   -- sic
    product_photos_qty           NVARCHAR(10),
    product_weight_g             NVARCHAR(20),
    product_length_cm            NVARCHAR(20),
    product_height_cm            NVARCHAR(20),
    product_width_cm             NVARCHAR(20)
);

CREATE TABLE stg.Geolocation (
    geolocation_zip_code_prefix  NVARCHAR(10),
    geolocation_lat              NVARCHAR(30),
    geolocation_lng              NVARCHAR(30),
    geolocation_city             NVARCHAR(100),
    geolocation_state            NVARCHAR(10)
);

CREATE TABLE stg.CategoryTranslation (
    product_category_name          NVARCHAR(100),
    product_category_name_english  NVARCHAR(100)
);
GO
