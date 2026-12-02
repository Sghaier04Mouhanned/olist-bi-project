# Data profiling findings (Olist raw data)

Source: `04_profiling.sql`, run on the `stg` tables loaded from the CSVs. Row counts match the Kaggle page for all 9 files.

## Row counts
| File | Rows |
|---|---|
| orders | 99,441 |
| order_items | 112,650 |
| order_payments | 103,886 |
| order_reviews | 99,224 |
| customers | 99,441 |
| sellers | 3,095 |
| products | 32,951 |
| geolocation | 1,000,163 |
| category translation | 71 |

## Findings and cleaning rule for each

| # | Finding | Decision |
|---|---|---|
| 1 | Orders: `order_id` is unique (99,441). Period 2016-09 to 2018-10. Only 4 + 324 + 1 orders in 2016; 16 + 4 in Sep/Oct 2018. | Keep all rows. Compare Jan-Aug 2017 with Jan-Aug 2018 only. |
| 2 | Status: delivered 97.02%, shipped 1.11%, canceled 0.63% (625), unavailable 0.61% (609), invoiced, processing, created, approved. | `DimOrderStatus` with a flag per status. |
| 3 | Blank timestamps: approved 160, carrier 1,783, delivered 2,965. | Store NULL. Never replace with a fake date. Delivery days stay NULL. |
| 4 | 8 `delivered` orders have no delivery date; 6 `canceled` orders do have one. | Keep, flag as data-quality exceptions. Exclude from delivery KPIs when the date is NULL. |
| 5 | 23 orders delivered to the customer before the carrier date. | Keep the order, flag it. Delivery days still use purchase to customer delivery. |
| 6 | Delivery days: min 0, avg 12.5, max 210. 298 orders took over 60 days. On-time rate 93.23%. | Real delays, keep. Do not remove outliers. |
| 7 | **Orders without items: 773** (603 unavailable, 164 canceled, 5 created, 2 invoiced, 1 shipped). | Cancellation rate must use the orders table, not the item fact. Keep an order-level fact (or count from DimOrder). |
| 8 | Items: no duplicate keys, no orphans (order, product, seller). Price 0.85 to 6,735, 25 items above 3,000. Freight 0 to 409.68, 383 zero-freight items. | Keep high prices (real luxury items). Zero freight is valid (free shipping). |
| 9 | Payments: 5 types incl. `not_defined` (3 rows, value 0). 1 order has no payment. 9 zero-value payments. Paid total differs from items+freight on 260 of 98,665 orders (installment interest, vouchers). | Separate payment fact at order level. Revenue is defined from items (price), not payments. |
| 10 | **Reviews: 99,224 rows but only 98,410 distinct `review_id`; 789 ids repeat. 547 orders have 2-3 reviews. 768 orders have no review.** | Keep one review per order (latest `review_answer_timestamp`). Average score uses that. |
| 11 | Scores are all 1 to 5. Mean skews high (57,328 five-star). | No cleaning needed. |
| 12 | Customers: 99,441 `customer_id` but only 96,096 `customer_unique_id`. 2,997 people ordered more than once (3.1% of customers). | Repeat rate uses `customer_unique_id`. Note: 3.1% is below the proposed 5% target. |
| 13 | Products: 610 without category (they appear on 1,603 sold items), 2 without weight, 4 with weight 0. 73 categories vs 71 translations: `pc_gamer` (3 products) and `portateis_cozinha_e_preparadores_de_alimentos` (10) are untranslated. | Category NULL becomes `Unknown`. Add the 2 missing translations by hand in the ETL. |
| 14 | Geolocation: 1,000,163 rows but only 19,015 distinct zip prefixes. 31 latitudes and 37 longitudes fall outside Brazil. 8,555 zips have more than one city spelling. | One row per zip (average lat/lng, most frequent city), after removing out-of-Brazil points. |
| 15 | 157 customer zips and 7 seller zips have no geolocation row. | Left join. Those customers/sellers get NULL coordinates and still count in revenue. |

## Implications for the KPI targets
- On-time delivery today is 93.2% and average delivery is 12.5 days, so the proposed targets (95%, 10 days) will show as "missed". That is a valid story, but it should be intentional.
- Cancellation: canceled only = 0.63% (meets the 1% target). Canceled + unavailable = 1.24% (misses it). Pick one definition and write it in the measure definitions.
- Repeat customer rate is 3.1%, below the proposed 5%.
