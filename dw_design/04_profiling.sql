/* ============================================================
   04_profiling.sql
   Data profiling of the raw Olist data (stg tables, all text).
   Read-only: only SELECTs. Each block answers one question.
   "Blank" = NULL or empty string (BULK INSERT may produce either).
   ============================================================ */
USE OlistDW;
SET NOCOUNT ON;
GO

PRINT '=== A. ORDERS ===';
-- A1 duplicates on the business key
SELECT 'A1 orders: rows / distinct order_id' AS check_name,
       COUNT(*) AS total, COUNT(DISTINCT order_id) AS distinct_keys FROM stg.Orders;
-- A2 status distribution
SELECT 'A2' AS c, order_status, COUNT(*) AS n,
       CAST(100.0 * COUNT(*) / SUM(COUNT(*)) OVER () AS DECIMAL(6,3)) AS pct
FROM stg.Orders GROUP BY order_status ORDER BY n DESC;
-- A3 blank counts per column
SELECT 'A3' AS c,
  SUM(CASE WHEN NULLIF(order_purchase_timestamp,'')      IS NULL THEN 1 ELSE 0 END) AS blank_purchase,
  SUM(CASE WHEN NULLIF(order_approved_at,'')             IS NULL THEN 1 ELSE 0 END) AS blank_approved,
  SUM(CASE WHEN NULLIF(order_delivered_carrier_date,'')  IS NULL THEN 1 ELSE 0 END) AS blank_carrier,
  SUM(CASE WHEN NULLIF(order_delivered_customer_date,'') IS NULL THEN 1 ELSE 0 END) AS blank_delivered,
  SUM(CASE WHEN NULLIF(order_estimated_delivery_date,'') IS NULL THEN 1 ELSE 0 END) AS blank_estimated
FROM stg.Orders;
-- A4 blank delivery date by status (is it explained by the status?)
SELECT 'A4' AS c, order_status,
  SUM(CASE WHEN NULLIF(order_delivered_customer_date,'') IS NULL THEN 1 ELSE 0 END) AS no_delivery_date,
  SUM(CASE WHEN NULLIF(order_delivered_customer_date,'') IS NOT NULL THEN 1 ELSE 0 END) AS has_delivery_date
FROM stg.Orders GROUP BY order_status ORDER BY no_delivery_date DESC;
-- A5 period covered + orders per month
SELECT 'A5' AS c, LEFT(order_purchase_timestamp,7) AS ym, COUNT(*) AS n
FROM stg.Orders GROUP BY LEFT(order_purchase_timestamp,7) ORDER BY ym;
-- A6 date logic problems
SELECT 'A6' AS c,
  SUM(CASE WHEN TRY_CAST(order_approved_at AS datetime2) < TRY_CAST(order_purchase_timestamp AS datetime2) THEN 1 ELSE 0 END) AS approved_before_purchase,
  SUM(CASE WHEN TRY_CAST(order_delivered_customer_date AS datetime2) < TRY_CAST(order_purchase_timestamp AS datetime2) THEN 1 ELSE 0 END) AS delivered_before_purchase,
  SUM(CASE WHEN TRY_CAST(order_delivered_customer_date AS datetime2) < TRY_CAST(order_delivered_carrier_date AS datetime2) THEN 1 ELSE 0 END) AS delivered_before_carrier,
  SUM(CASE WHEN NULLIF(order_purchase_timestamp,'') IS NOT NULL AND TRY_CAST(order_purchase_timestamp AS datetime2) IS NULL THEN 1 ELSE 0 END) AS unparseable_purchase
FROM stg.Orders;
-- A7 delivery days / delay days distribution (delivered orders)
WITH d AS (
  SELECT DATEDIFF(DAY, TRY_CAST(order_purchase_timestamp AS datetime2), TRY_CAST(order_delivered_customer_date AS datetime2)) AS delivery_days,
         DATEDIFF(DAY, TRY_CAST(order_estimated_delivery_date AS datetime2), TRY_CAST(order_delivered_customer_date AS datetime2)) AS delay_days
  FROM stg.Orders WHERE NULLIF(order_delivered_customer_date,'') IS NOT NULL)
SELECT 'A7' AS c, COUNT(*) AS n, MIN(delivery_days) AS min_d, AVG(delivery_days*1.0) AS avg_d, MAX(delivery_days) AS max_d,
       SUM(CASE WHEN delivery_days > 60 THEN 1 ELSE 0 END) AS over_60d,
       SUM(CASE WHEN delay_days > 0 THEN 1 ELSE 0 END) AS late_orders,
       CAST(100.0*SUM(CASE WHEN delay_days <= 0 THEN 1 ELSE 0 END)/COUNT(*) AS DECIMAL(5,2)) AS on_time_pct
FROM d;

PRINT '=== B. ORDER ITEMS ===';
-- B1 duplicate (order_id, order_item_id)
SELECT 'B1 duplicate item keys' AS c, COUNT(*) AS dup_groups FROM
 (SELECT order_id, order_item_id FROM stg.OrderItems GROUP BY order_id, order_item_id HAVING COUNT(*) > 1) x;
-- B2 orders with NO items, by status (matters for the cancellation rate)
SELECT 'B2 orders without items' AS c, o.order_status, COUNT(*) AS n
FROM stg.Orders o WHERE NOT EXISTS (SELECT 1 FROM stg.OrderItems i WHERE i.order_id = o.order_id)
GROUP BY o.order_status ORDER BY n DESC;
-- B3 orphans: items whose order / product / seller does not exist
SELECT 'B3 orphans' AS c,
  (SELECT COUNT(*) FROM stg.OrderItems i WHERE NOT EXISTS (SELECT 1 FROM stg.Orders o WHERE o.order_id = i.order_id))   AS items_no_order,
  (SELECT COUNT(*) FROM stg.OrderItems i WHERE NOT EXISTS (SELECT 1 FROM stg.Products p WHERE p.product_id = i.product_id)) AS items_no_product,
  (SELECT COUNT(*) FROM stg.OrderItems i WHERE NOT EXISTS (SELECT 1 FROM stg.Sellers s WHERE s.seller_id = i.seller_id))    AS items_no_seller;
-- B4 price / freight stats and outliers
SELECT 'B4' AS c, COUNT(*) AS n,
  MIN(TRY_CAST(price AS DECIMAL(12,2))) AS min_price, AVG(TRY_CAST(price AS DECIMAL(12,2))) AS avg_price, MAX(TRY_CAST(price AS DECIMAL(12,2))) AS max_price,
  SUM(CASE WHEN TRY_CAST(price AS DECIMAL(12,2)) <= 0 THEN 1 ELSE 0 END) AS price_le_0,
  SUM(CASE WHEN TRY_CAST(price AS DECIMAL(12,2)) > 3000 THEN 1 ELSE 0 END) AS price_gt_3000,
  MIN(TRY_CAST(freight_value AS DECIMAL(12,2))) AS min_freight, MAX(TRY_CAST(freight_value AS DECIMAL(12,2))) AS max_freight,
  SUM(CASE WHEN TRY_CAST(freight_value AS DECIMAL(12,2)) = 0 THEN 1 ELSE 0 END) AS freight_zero,
  SUM(CASE WHEN TRY_CAST(price AS DECIMAL(12,2)) IS NULL OR TRY_CAST(freight_value AS DECIMAL(12,2)) IS NULL THEN 1 ELSE 0 END) AS unparseable
FROM stg.OrderItems;
-- B5 items per order
SELECT 'B5 items per order' AS c, items, COUNT(*) AS orders FROM
 (SELECT order_id, COUNT(*) AS items FROM stg.OrderItems GROUP BY order_id) x GROUP BY items ORDER BY items;

PRINT '=== C. PAYMENTS ===';
SELECT 'C1 payment types' AS c, payment_type, COUNT(*) AS n, SUM(TRY_CAST(payment_value AS DECIMAL(12,2))) AS total_value
FROM stg.Payments GROUP BY payment_type ORDER BY n DESC;
SELECT 'C2' AS c,
  (SELECT COUNT(*) FROM stg.Orders o WHERE NOT EXISTS (SELECT 1 FROM stg.Payments p WHERE p.order_id = o.order_id)) AS orders_without_payment,
  (SELECT COUNT(*) FROM stg.Payments WHERE TRY_CAST(payment_value AS DECIMAL(12,2)) = 0) AS zero_value_payments,
  (SELECT COUNT(DISTINCT order_id) FROM stg.Payments) AS distinct_orders_paid,
  (SELECT COUNT(*) FROM stg.Payments) AS payment_rows;
-- C3 does order payment total match items (price+freight)? (tells us if revenue = price or price+freight)
WITH pay AS (SELECT order_id, SUM(TRY_CAST(payment_value AS DECIMAL(12,2))) AS paid FROM stg.Payments GROUP BY order_id),
     itm AS (SELECT order_id, SUM(TRY_CAST(price AS DECIMAL(12,2)) + TRY_CAST(freight_value AS DECIMAL(12,2))) AS billed FROM stg.OrderItems GROUP BY order_id)
SELECT 'C3 paid vs items+freight' AS c, COUNT(*) AS orders_compared,
  SUM(CASE WHEN ABS(paid - billed) < 0.05 THEN 1 ELSE 0 END) AS matches,
  SUM(CASE WHEN ABS(paid - billed) >= 0.05 THEN 1 ELSE 0 END) AS mismatches
FROM pay JOIN itm ON itm.order_id = pay.order_id;

PRINT '=== D. REVIEWS ===';
SELECT 'D1' AS c, COUNT(*) AS rows_, COUNT(DISTINCT review_id) AS distinct_review_id, COUNT(DISTINCT order_id) AS distinct_orders,
  SUM(CASE WHEN TRY_CAST(review_score AS INT) NOT BETWEEN 1 AND 5 OR TRY_CAST(review_score AS INT) IS NULL THEN 1 ELSE 0 END) AS bad_score
FROM stg.Reviews;
SELECT 'D2 score distribution' AS c, review_score, COUNT(*) AS n FROM stg.Reviews GROUP BY review_score ORDER BY review_score;
-- D3 orders with more than one review
SELECT 'D3 reviews per order' AS c, reviews, COUNT(*) AS orders FROM
 (SELECT order_id, COUNT(*) AS reviews FROM stg.Reviews GROUP BY order_id) x GROUP BY reviews ORDER BY reviews;
-- D4 review_ids repeated (same id, different order)
SELECT 'D4 repeated review_id' AS c, COUNT(*) AS review_ids_repeated FROM
 (SELECT review_id FROM stg.Reviews GROUP BY review_id HAVING COUNT(*) > 1) x;
SELECT 'D5 orders without review' AS c, COUNT(*) AS n FROM stg.Orders o WHERE NOT EXISTS (SELECT 1 FROM stg.Reviews r WHERE r.order_id = o.order_id);

PRINT '=== E. CUSTOMERS / SELLERS ===';
SELECT 'E1 customers' AS c, COUNT(*) AS rows_, COUNT(DISTINCT customer_id) AS distinct_customer_id,
       COUNT(DISTINCT customer_unique_id) AS distinct_unique_id FROM stg.Customers;
-- E2 repeat customers (more than 1 order for the same real person)
SELECT 'E2 orders per unique customer' AS c, orders_, COUNT(*) AS customers FROM
 (SELECT c.customer_unique_id, COUNT(*) AS orders_ FROM stg.Orders o JOIN stg.Customers c ON c.customer_id = o.customer_id GROUP BY c.customer_unique_id) x
GROUP BY orders_ ORDER BY orders_;
SELECT 'E3 sellers' AS c, COUNT(*) AS rows_, COUNT(DISTINCT seller_id) AS distinct_ids FROM stg.Sellers;
-- E4 state codes + case/whitespace problems in city names
SELECT 'E4 customer states' AS c, COUNT(DISTINCT customer_state) AS states,
  SUM(CASE WHEN customer_city <> LTRIM(RTRIM(customer_city)) THEN 1 ELSE 0 END) AS city_untrimmed,
  SUM(CASE WHEN customer_city <> LOWER(customer_city) COLLATE Latin1_General_BIN THEN 1 ELSE 0 END) AS city_not_lowercase
FROM stg.Customers;

PRINT '=== F. PRODUCTS ===';
SELECT 'F1' AS c, COUNT(*) AS rows_, COUNT(DISTINCT product_id) AS distinct_ids,
  SUM(CASE WHEN NULLIF(product_category_name,'') IS NULL THEN 1 ELSE 0 END) AS no_category,
  SUM(CASE WHEN NULLIF(product_weight_g,'') IS NULL THEN 1 ELSE 0 END) AS no_weight,
  SUM(CASE WHEN TRY_CAST(product_weight_g AS DECIMAL(12,2)) = 0 THEN 1 ELSE 0 END) AS weight_zero,
  SUM(CASE WHEN NULLIF(product_photos_qty,'') IS NULL THEN 1 ELSE 0 END) AS no_photos_qty
FROM stg.Products;
-- F2 categories with no English translation
SELECT 'F2 untranslated categories' AS c, p.product_category_name, COUNT(*) AS products
FROM stg.Products p LEFT JOIN stg.CategoryTranslation t ON t.product_category_name = p.product_category_name
WHERE NULLIF(p.product_category_name,'') IS NOT NULL AND t.product_category_name IS NULL
GROUP BY p.product_category_name;
SELECT 'F3 distinct categories' AS c, COUNT(DISTINCT product_category_name) AS pt_categories,
       (SELECT COUNT(*) FROM stg.CategoryTranslation) AS translation_rows FROM stg.Products;
-- F4 do the 610 category-less products matter? (how many sold items)
SELECT 'F4 items of products without category' AS c, COUNT(*) AS items
FROM stg.OrderItems i JOIN stg.Products p ON p.product_id = i.product_id WHERE NULLIF(p.product_category_name,'') IS NULL;

PRINT '=== G. GEOLOCATION ===';
SELECT 'G1' AS c, COUNT(*) AS rows_, COUNT(DISTINCT geolocation_zip_code_prefix) AS distinct_zip,
  SUM(CASE WHEN TRY_CAST(geolocation_lat AS FLOAT) NOT BETWEEN -34 AND 6 THEN 1 ELSE 0 END) AS lat_outside_brazil,
  SUM(CASE WHEN TRY_CAST(geolocation_lng AS FLOAT) NOT BETWEEN -74 AND -34 THEN 1 ELSE 0 END) AS lng_outside_brazil
FROM stg.Geolocation;
-- G2 zip prefixes used by customers/sellers but absent from geolocation
SELECT 'G2 zips without geolocation' AS c,
  (SELECT COUNT(DISTINCT customer_zip_code_prefix) FROM stg.Customers c WHERE NOT EXISTS (SELECT 1 FROM stg.Geolocation g WHERE g.geolocation_zip_code_prefix = c.customer_zip_code_prefix)) AS customer_zips,
  (SELECT COUNT(DISTINCT seller_zip_code_prefix) FROM stg.Sellers s WHERE NOT EXISTS (SELECT 1 FROM stg.Geolocation g WHERE g.geolocation_zip_code_prefix = s.seller_zip_code_prefix)) AS seller_zips;
-- G3 same zip, several city spellings (why we reduce to 1 row per zip)
SELECT 'G3 zips with >1 city spelling' AS c, COUNT(*) AS zips FROM
 (SELECT geolocation_zip_code_prefix FROM stg.Geolocation GROUP BY geolocation_zip_code_prefix HAVING COUNT(DISTINCT geolocation_city) > 1) x;
