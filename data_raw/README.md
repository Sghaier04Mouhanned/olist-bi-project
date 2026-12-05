# data_raw

Source: Brazilian E-Commerce Public Dataset by Olist
https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce

Download the 9 CSV files and extract them into this folder:
olist_orders_dataset, olist_order_items_dataset, olist_order_payments_dataset,
olist_order_reviews_dataset, olist_customers_dataset, olist_sellers_dataset,
olist_products_dataset, olist_geolocation_dataset, product_category_name_translation.

The CSVs are git-ignored (about 135 MB).

For the ETL, also copy them to `C:\Users\Public\olist_data\`: SQL Server reads the files itself
(BULK INSERT in `etl.usp_LoadStaging`), so they must be in a folder its service account can read.
Another folder: change the default of `@Folder` in `dw_design/02_create_staging.sql`.
