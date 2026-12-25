# Data profiling - Olist raw data

Profiling of the 9 CSV files in `data_raw/` (queries in `03_profiling.sql`). All files are UTF-8 CSV with a header row and double-quote text qualifier; every value is read as text.

## 1. Files

| File | Rows | Columns | Business key | Duplicate keys | Line ending |
|---|---:|---:|---|---:|---|
| olist_orders_dataset.csv | 99,441 | 8 | order_id | 0 | LF |
| olist_order_items_dataset.csv | 112,650 | 7 | order_id, order_item_id | 0 | LF |
| olist_order_payments_dataset.csv | 103,886 | 5 | order_id, payment_sequential | 0 | LF |
| olist_order_reviews_dataset.csv | 99,224 | 7 | review_id | 814 | CRLF |
| olist_customers_dataset.csv | 99,441 | 5 | customer_id | 0 | LF |
| olist_sellers_dataset.csv | 3,095 | 4 | seller_id | 0 | LF |
| olist_products_dataset.csv | 32,951 | 9 | product_id | 0 | LF |
| olist_geolocation_dataset.csv | 1,000,163 | 5 | geolocation_zip_code_prefix | 981,148 | LF |
| product_category_name_translation.csv | 71 | 2 | product_category_name | 0 | CRLF |

## 2. Columns: type, missing values, distinct values, numeric range and outliers

Outliers = values outside [Q1 - 3 IQR, Q3 + 3 IQR] (extreme values only).

| File | Column | Inferred type | Missing | Missing % | Distinct | Min | Median | Max | Outliers |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| orders | order_id | text | 0 | 0.00 | 99,441 |  |  |  |  |
| orders | customer_id | text | 0 | 0.00 | 99,441 |  |  |  |  |
| orders | order_status | text | 0 | 0.00 | 8 |  |  |  |  |
| orders | order_purchase_timestamp | datetime (text) | 0 | 0.00 | 98,875 |  |  |  |  |
| orders | order_approved_at | datetime (text) | 160 | 0.16 | 90,733 |  |  |  |  |
| orders | order_delivered_carrier_date | datetime (text) | 1,783 | 1.79 | 81,018 |  |  |  |  |
| orders | order_delivered_customer_date | datetime (text) | 2,965 | 2.98 | 95,664 |  |  |  |  |
| orders | order_estimated_delivery_date | datetime (text) | 0 | 0.00 | 459 |  |  |  |  |
| order_items | order_id | text | 0 | 0.00 | 98,666 |  |  |  |  |
| order_items | order_item_id | integer | 0 | 0.00 | 21 |  |  |  |  |
| order_items | product_id | text | 0 | 0.00 | 32,951 |  |  |  |  |
| order_items | seller_id | text | 0 | 0.00 | 3,095 |  |  |  |  |
| order_items | shipping_limit_date | datetime (text) | 0 | 0.00 | 93,318 |  |  |  |  |
| order_items | price | decimal | 0 | 0.00 | 5,968 | 0.85 | 74.99 | 6,735.00 | 4,074 |
| order_items | freight_value | decimal | 0 | 0.00 | 6,999 | 0.00 | 16.26 | 409.68 | 5,538 |
| order_payments | order_id | text | 0 | 0.00 | 99,440 |  |  |  |  |
| order_payments | payment_sequential | integer | 0 | 0.00 | 29 | 1.00 | 1.00 | 29.00 | 4,526 |
| order_payments | payment_type | text | 0 | 0.00 | 5 |  |  |  |  |
| order_payments | payment_installments | integer | 0 | 0.00 | 24 | 0.00 | 1.00 | 24.00 | 169 |
| order_payments | payment_value | decimal | 0 | 0.00 | 29,077 | 0.00 | 100.00 | 13,664.08 | 4,046 |
| order_reviews | review_id | text | 0 | 0.00 | 98,410 |  |  |  |  |
| order_reviews | order_id | text | 0 | 0.00 | 98,673 |  |  |  |  |
| order_reviews | review_score | integer | 0 | 0.00 | 5 | 1.00 | 5.00 | 5.00 | 0 |
| order_reviews | review_comment_title | text | 87,656 | 88.34 | 4,527 |  |  |  |  |
| order_reviews | review_comment_message | text | 58,247 | 58.70 | 36,159 |  |  |  |  |
| order_reviews | review_creation_date | datetime (text) | 0 | 0.00 | 636 |  |  |  |  |
| order_reviews | review_answer_timestamp | datetime (text) | 0 | 0.00 | 98,248 |  |  |  |  |
| customers | customer_id | text | 0 | 0.00 | 99,441 |  |  |  |  |
| customers | customer_unique_id | text | 0 | 0.00 | 96,096 |  |  |  |  |
| customers | customer_zip_code_prefix | integer | 0 | 0.00 | 14,994 |  |  |  |  |
| customers | customer_city | text | 0 | 0.00 | 4,119 |  |  |  |  |
| customers | customer_state | text | 0 | 0.00 | 27 |  |  |  |  |
| sellers | seller_id | text | 0 | 0.00 | 3,095 |  |  |  |  |
| sellers | seller_zip_code_prefix | integer | 0 | 0.00 | 2,246 |  |  |  |  |
| sellers | seller_city | text | 0 | 0.00 | 611 |  |  |  |  |
| sellers | seller_state | text | 0 | 0.00 | 23 |  |  |  |  |
| products | product_id | text | 0 | 0.00 | 32,951 |  |  |  |  |
| products | product_category_name | text | 610 | 1.85 | 73 |  |  |  |  |
| products | product_name_lenght | integer | 610 | 1.85 | 66 | 5.00 | 51.00 | 76.00 | 0 |
| products | product_description_lenght | integer | 610 | 1.85 | 2,960 | 4.00 | 595.00 | 3,992.00 | 565 |
| products | product_photos_qty | integer | 610 | 1.85 | 19 | 1.00 | 1.00 | 20.00 | 209 |
| products | product_weight_g | integer | 2 | 0.01 | 2,204 | 0.00 | 700.00 | 40,425.00 | 3,073 |
| products | product_length_cm | integer | 2 | 0.01 | 99 | 7.00 | 25.00 | 105.00 | 349 |
| products | product_height_cm | integer | 2 | 0.01 | 102 | 2.00 | 13.00 | 105.00 | 559 |
| products | product_width_cm | integer | 2 | 0.01 | 95 | 6.00 | 20.00 | 118.00 | 108 |
| geolocation | geolocation_zip_code_prefix | integer | 0 | 0.00 | 19,015 |  |  |  |  |
| geolocation | geolocation_lat | decimal | 0 | 0.00 | 717,372 | -36.61 | -22.92 | 45.07 | 67,990 |
| geolocation | geolocation_lng | decimal | 0 | 0.00 | 717,615 | -101.47 | -46.64 | 121.11 | 3,348 |
| geolocation | geolocation_city | text | 0 | 0.00 | 8,011 |  |  |  |  |
| geolocation | geolocation_state | text | 0 | 0.00 | 27 |  |  |  |  |
| product_category_name_translation | product_category_name | text | 0 | 0.00 | 71 |  |  |  |  |
| product_category_name_translation | product_category_name_english | text | 0 | 0.00 | 71 |  |  |  |  |

## 3. Findings and cleaning decisions

| # | Check | Result | Decision in the ETL |
|---|---|---|---|
| 1 | Orders: period | 2016-09-04 to 2018-10-17; 329 orders in 2016, 20 in the last 2 months (Sep-Oct 2018) | Keep all rows; compare years on January-August only (edge months are incomplete) |
| 2 | Orders: status | delivered 96,478, shipped 1,107, canceled 625, unavailable 609, invoiced 314, processing 301, created 5, approved 2 | DimOrderStatus with IsDelivered / IsFailed (canceled + unavailable) |
| 3 | Orders: missing timestamps | approved 160, carrier 1,783, delivered 2,965, estimated 0 | NULL in the warehouse, never a fake date; delivery measures ignore NULL |
| 4 | Orders: date anomalies | 8 delivered without delivery date; 6 canceled with a delivery date; 23 delivered before the carrier date; 0 approved before purchase | Keep the rows, flag them in DQ_Flag |
| 5 | Orders: delivery time | 96,476 delivered orders, 0 to 210 days, average 12.50; 298 over 60 days; on time 93.23% | Long deliveries are real: keep (outliers not removed) |
| 6 | Orders without items | 775 (unavailable 603, canceled 164, created 5, invoiced 2, shipped 1) | Keep them in the fact with one row OrderItemID = 0, price 0, Unknown product/seller (needed for the cancellation rate) |
| 7 | Items | 112,650 rows for 98,666 orders; 9,803 orders have several items; no orphan order/product/seller (0/0/0) | Grain of the fact table = one order item |
| 8 | Items: price / freight | price 0.85 to 6,735.00 BRL, 25 items above 3,000; freight 0 to 409.68, 383 items with free shipping | Real values: keep; reject only missing or negative values |
| 9 | Payments | 103,886 rows for 99,440 orders; types: credit_card 76,795, boleto 19,784, voucher 5,775, debit_card 1,529, not_defined 3; 2,246 orders mix several types; 2 rows with 0 installments; 1 order without payment | Payment total allocated to the items of the order (pro rata of price + freight); main payment type = the largest; 0 installments -> 1 |
| 10 | Payments vs items | paid total differs from price + freight on 260 of 98,665 orders (interest, vouchers) | Revenue is measured from item prices, payments are analysed separately |
| 11 | Reviews | 99,224 rows, 98,410 distinct review_id; 547 orders have 2-3 reviews; 768 orders without review; scores: 1: 11,424, 2: 3,151, 3: 8,179, 4: 19,142, 5: 57,328; 58,247 reviews without comment; 3,852 comments contain line breaks | Keep the latest review of each order (review_answer_timestamp); comments are not loaded in the warehouse |
| 12 | Customers | 99,441 customer_id but 96,096 real persons (customer_unique_id); 2,997 persons ordered more than once (3.12%) | Repeat-customer KPI uses customer_unique_id |
| 13 | Cities | customer cities are lower case without accents (e.g. 'franca'); 16 seller cities typed by hand with a state or a second name after '/' or '\' (e.g. 'auriflama/sp', 'sao paulo / sao paulo', 'cariacica / es'), 1 with no letter ('04482255'); zip prefixes have 5 digits with leading zeros | City cleaning (etl.fn_CleanCity): keep the text before '/' or '\', no letter -> 'Unknown', trim, title case; zip kept as text |
| 14 | Places (Geography) | 15,235 distinct places (zip prefix + clean city + state) for customers and sellers, in 15,078 zip prefixes and 27 states | DimGeography: one row per place, linked to the fact twice (customer location, seller location) |
| 15 | Products | 610 without category, 2 without weight, 4 with weight 0; 73 categories vs 71 translations, untranslated: portateis_cozinha_e_preparadores_de_alimentos (10), pc_gamer (3); column names misspelled (product_name_lenght) | No category -> 'sem_categoria' / 'Unknown'; weight 0 -> NULL; the 2 missing translations added by hand |
| 16 | Geolocation | 1,000,163 rows for 19,015 zip prefixes (261,831 fully duplicated rows); 31 points outside Brazil; 8,556 zips with several city spellings | Reject points outside Brazil (lat -34..6, lng -74..-28: -28 keeps the islands such as Fernando de Noronha), then one row per zip (average lat/lng) |
| 17 | Zips without coordinates | 279 customers and 7 sellers have a zip with no valid point | Latitude / longitude NULL; the customer or seller is still loaded |

