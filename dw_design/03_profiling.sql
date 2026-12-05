/* ============================================================
   03_profiling.sql
   Data profiling of the raw data, run in SSMS on the staging tables
   after loading them: EXEC etl.usp_LoadStaging; (or SSIS package 01_Load_Staging.dtsx).
   Read-only (SELECT only). Results are written up in data_profiling.md
   (also produced from the CSV files by profile_data.py).
   ============================================================ */
USE OlistDW;
SET NOCOUNT ON;
GO

/* ---------- 1. Row counts and duplicate business keys ---------- */
SELECT 'stg.Orders' AS table_name, COUNT(*) AS rows_, COUNT(DISTINCT order_id) AS distinct_key FROM stg.Orders UNION ALL
SELECT 'stg.OrderItems', COUNT(*), COUNT(DISTINCT order_id + '|' + order_item_id) FROM stg.OrderItems UNION ALL
SELECT 'stg.Payments', COUNT(*), COUNT(DISTINCT order_id + '|' + payment_sequential) FROM stg.Payments UNION ALL
SELECT 'stg.Reviews', COUNT(*), COUNT(DISTINCT review_id) FROM stg.Reviews UNION ALL
SELECT 'stg.Customers', COUNT(*), COUNT(DISTINCT customer_id) FROM stg.Customers UNION ALL
SELECT 'stg.Sellers', COUNT(*), COUNT(DISTINCT seller_id) FROM stg.Sellers UNION ALL
SELECT 'stg.Products', COUNT(*), COUNT(DISTINCT product_id) FROM stg.Products UNION ALL
SELECT 'stg.Geolocation', COUNT(*), COUNT(DISTINCT geolocation_zip_code_prefix) FROM stg.Geolocation UNION ALL
SELECT 'stg.CategoryTranslation', COUNT(*), COUNT(DISTINCT product_category_name) FROM stg.CategoryTranslation;

/* ---------- 2. Missing values (NULL = blank in the CSV) ---------- */
SELECT 'orders' AS file_,
  SUM(CASE WHEN order_approved_at IS NULL THEN 1 ELSE 0 END)             AS approved_missing,
  SUM(CASE WHEN order_delivered_carrier_date IS NULL THEN 1 ELSE 0 END)  AS carrier_missing,
  SUM(CASE WHEN order_delivered_customer_date IS NULL THEN 1 ELSE 0 END) AS delivered_missing,
  SUM(CASE WHEN order_estimated_delivery_date IS NULL THEN 1 ELSE 0 END) AS estimated_missing
FROM stg.Orders;
SELECT 'products' AS file_,
  SUM(CASE WHEN product_category_name IS NULL THEN 1 ELSE 0 END) AS category_missing,
  SUM(CASE WHEN product_weight_g IS NULL THEN 1 ELSE 0 END)      AS weight_missing,
  SUM(CASE WHEN product_weight_g = '0' THEN 1 ELSE 0 END)        AS weight_zero,
  SUM(CASE WHEN product_length_cm IS NULL THEN 1 ELSE 0 END)     AS length_missing
FROM stg.Products;
SELECT 'reviews' AS file_,
  SUM(CASE WHEN review_comment_title IS NULL THEN 1 ELSE 0 END)   AS title_missing,
  SUM(CASE WHEN review_comment_message IS NULL THEN 1 ELSE 0 END) AS message_missing
FROM stg.Reviews;

/* ---------- 3. Data types: values that do not convert ---------- */
SELECT
  (SELECT COUNT(*) FROM stg.Orders WHERE order_purchase_timestamp IS NOT NULL AND TRY_CONVERT(DATETIME, order_purchase_timestamp, 120) IS NULL) AS bad_purchase_ts,
  (SELECT COUNT(*) FROM stg.OrderItems WHERE TRY_CONVERT(DECIMAL(10,2), price) IS NULL)                    AS bad_price,
  (SELECT COUNT(*) FROM stg.OrderItems WHERE TRY_CONVERT(DECIMAL(10,2), freight_value) IS NULL)            AS bad_freight,
  (SELECT COUNT(*) FROM stg.Payments WHERE TRY_CONVERT(DECIMAL(10,2), payment_value) IS NULL)              AS bad_payment,
  (SELECT COUNT(*) FROM stg.Geolocation WHERE TRY_CONVERT(FLOAT, geolocation_lat) IS NULL)                 AS bad_lat;

/* ---------- 4. Order status, period, orders without items ---------- */
SELECT order_status, COUNT(*) AS orders_ FROM stg.Orders GROUP BY order_status ORDER BY orders_ DESC;
SELECT LEFT(order_purchase_timestamp, 7) AS year_month, COUNT(*) AS orders_
FROM stg.Orders GROUP BY LEFT(order_purchase_timestamp, 7) ORDER BY year_month;
SELECT o.order_status, COUNT(*) AS orders_without_items
FROM stg.Orders o WHERE NOT EXISTS (SELECT 1 FROM stg.OrderItems i WHERE i.order_id = o.order_id)
GROUP BY o.order_status ORDER BY orders_without_items DESC;

/* ---------- 5. Date anomalies and delivery time ---------- */
SELECT
  SUM(CASE WHEN order_status = 'delivered' AND order_delivered_customer_date IS NULL THEN 1 ELSE 0 END)     AS delivered_without_date,
  SUM(CASE WHEN order_status = 'canceled'  AND order_delivered_customer_date IS NOT NULL THEN 1 ELSE 0 END) AS canceled_with_date,
  SUM(CASE WHEN CONVERT(DATETIME, order_delivered_customer_date, 120) < CONVERT(DATETIME, order_delivered_carrier_date, 120) THEN 1 ELSE 0 END) AS delivered_before_carrier
FROM stg.Orders;
WITH d AS (
  SELECT DATEDIFF(DAY, CONVERT(DATETIME, order_purchase_timestamp, 120), CONVERT(DATETIME, order_delivered_customer_date, 120)) AS delivery_days,
         DATEDIFF(DAY, CONVERT(DATETIME, order_estimated_delivery_date, 120), CONVERT(DATETIME, order_delivered_customer_date, 120)) AS delay_days
  FROM stg.Orders WHERE order_delivered_customer_date IS NOT NULL)
SELECT COUNT(*) AS delivered_orders, MIN(delivery_days) AS min_days, AVG(delivery_days * 1.0) AS avg_days,
       MAX(delivery_days) AS max_days, SUM(CASE WHEN delivery_days > 60 THEN 1 ELSE 0 END) AS over_60_days,
       CAST(100.0 * SUM(CASE WHEN delay_days <= 0 THEN 1 ELSE 0 END) / COUNT(*) AS DECIMAL(5,2)) AS on_time_pct
FROM d;

/* ---------- 6. Outliers on prices and freight ---------- */
SELECT MIN(TRY_CONVERT(DECIMAL(10,2), price)) AS min_price, MAX(TRY_CONVERT(DECIMAL(10,2), price)) AS max_price,
       SUM(CASE WHEN TRY_CONVERT(DECIMAL(10,2), price) > 3000 THEN 1 ELSE 0 END) AS items_over_3000,
       SUM(CASE WHEN TRY_CONVERT(DECIMAL(10,2), freight_value) = 0 THEN 1 ELSE 0 END) AS free_shipping_items
FROM stg.OrderItems;

/* ---------- 7. Payments ---------- */
SELECT payment_type, COUNT(*) AS rows_, SUM(TRY_CONVERT(DECIMAL(12,2), payment_value)) AS value_
FROM stg.Payments GROUP BY payment_type ORDER BY rows_ DESC;
SELECT COUNT(*) AS orders_mixing_payment_types FROM
  (SELECT order_id FROM stg.Payments GROUP BY order_id HAVING COUNT(DISTINCT payment_type) > 1) x;
SELECT SUM(CASE WHEN payment_installments = '0' THEN 1 ELSE 0 END) AS zero_installments,
       (SELECT COUNT(*) FROM stg.Orders o WHERE NOT EXISTS (SELECT 1 FROM stg.Payments p WHERE p.order_id = o.order_id)) AS orders_without_payment
FROM stg.Payments;

/* ---------- 8. Reviews: duplicates ---------- */
SELECT reviews_per_order, COUNT(*) AS orders_ FROM
  (SELECT order_id, COUNT(*) AS reviews_per_order FROM stg.Reviews GROUP BY order_id) x
GROUP BY reviews_per_order ORDER BY reviews_per_order;
SELECT COUNT(*) AS orders_without_review FROM stg.Orders o
WHERE NOT EXISTS (SELECT 1 FROM stg.Reviews r WHERE r.order_id = o.order_id);

/* ---------- 9. Customers: real persons, repeat buyers ---------- */
SELECT COUNT(DISTINCT customer_id) AS customer_ids, COUNT(DISTINCT customer_unique_id) AS persons FROM stg.Customers;
SELECT COUNT(*) AS persons_with_2_or_more_orders FROM
  (SELECT c.customer_unique_id FROM stg.Orders o JOIN stg.Customers c ON c.customer_id = o.customer_id
   GROUP BY c.customer_unique_id HAVING COUNT(*) > 1) x;

/* ---------- 10. Products: categories without translation ---------- */
SELECT p.product_category_name, COUNT(*) AS products
FROM stg.Products p
WHERE p.product_category_name IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM stg.CategoryTranslation t WHERE t.product_category_name = p.product_category_name)
GROUP BY p.product_category_name;

/* ---------- 11. Geolocation: duplicates, points outside Brazil ---------- */
SELECT COUNT(*) AS rows_, COUNT(DISTINCT geolocation_zip_code_prefix) AS zips,
  SUM(CASE WHEN TRY_CONVERT(FLOAT, geolocation_lat) NOT BETWEEN -34 AND 6
             OR TRY_CONVERT(FLOAT, geolocation_lng) NOT BETWEEN -74 AND -28 THEN 1 ELSE 0 END) AS points_outside_brazil
FROM stg.Geolocation;

/* ---------- 12. Cities typed by hand (sellers) -> city cleaning rule of DimGeography ---------- */
SELECT seller_city, COUNT(*) AS sellers
FROM stg.Sellers
WHERE seller_city LIKE N'%[/\]%' OR seller_city NOT LIKE N'%[a-zA-Z]%'
GROUP BY seller_city ORDER BY sellers DESC;
SELECT COUNT(*) AS distinct_places FROM etl.vw_SrcGeography;   -- after 05_create_etl_views.sql: 15,235
