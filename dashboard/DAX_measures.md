# DAX measures - Olist BI dashboard

All 55 measures of the Power BI model `OlistBI.SemanticModel` (table `_Measures`), generated from `generator/measures.py`. They run on the Phase 2 star schema (`FactOrderItems` + 7 dimensions, `DimDate` marked as the date table).

Project requirements: at least 5 measures (**55**), at least one time-intelligence measure (**3** call time-intelligence functions: Revenue PY with SAMEPERIODLASTYEAR, Revenue YTD with TOTALYTD, Revenue MoM % with DATEADD; Revenue Growth YoY, Revenue Achievement Rate and Revenue Target build on Revenue PY), at least one ratio with DIVIDE (**10**).

## The 12 KPIs of Phase 1

| # | KPI | Target (Phase 1) | Measure | Page |
|---|---|---|---|---|
| 1 | Total Revenue | growing | `[Total Revenue]` | Executive, Sales, Geography, State profile |
| 2 | Number of Orders | growing | `[Number of Orders]` | Executive, Sales, Delivery, Geography, State profile |
| 3 | Average Order Value | > R$ 140 | `[Average Order Value]` | Executive, Sales, Geography, State profile |
| 4 | Revenue Achievement Rate | ≥ 100% | `[Revenue Achievement Rate]` | Executive |
| 5 | On-Time Delivery Rate | > 92% | `[On-Time Delivery Rate]` | Executive, Delivery, Geography, State profile |
| 6 | Average Delivery Time | < 10 days | `[Average Delivery Time]` | Executive, Delivery, Geography, State profile |
| 7 | Average Review Score | ≥ 4.2 | `[Average Review Score]` | Executive, Sales, Delivery, Geography, State profile |
| 8 | Freight Ratio | < 20% | `[Freight Ratio]` | Executive, Delivery |
| 9 | Order Cancellation Rate | < 1% | `[Order Cancellation Rate]` | Executive, Delivery |
| 10 | Repeat Customer Rate | > 5% | `[Repeat Customer Rate]` | Executive, Sales |
| 11 | Revenue Growth YoY | > 0% | `[Revenue Growth YoY]` | Executive |
| 12 | Seller Concentration | < 60% | `[Seller Concentration]` | Executive, Sales |

Cards turn **green** when the KPI meets its target and **red** when it does not (measures in folder *7. Status colours*).

## 1. Sales

### Total Revenue

KPI 1. Value of the items of delivered orders, freight excluded (Phase 1 definition of revenue).

*KPI 1 · used on: Executive, Sales, Geography, State profile*

```dax
Total Revenue =
CALCULATE ( SUM ( FactOrderItems[Price] ), DimOrderStatus[IsDelivered] = TRUE () )
```

### Number of Orders

KPI 2. Orders placed, all statuses. The fact grain is the order item, so orders are counted distinctly.

*KPI 2 · used on: Executive, Sales, Delivery, Geography, State profile*

```dax
Number of Orders =
DISTINCTCOUNT ( FactOrderItems[OrderID] )
```

### Delivered Orders

Orders with status delivered. Denominator of the average order value.

*used on: Sales*

```dax
Delivered Orders =
CALCULATE ( DISTINCTCOUNT ( FactOrderItems[OrderID] ), DimOrderStatus[IsDelivered] = TRUE () )
```

### Average Order Value

KPI 3. Revenue per delivered order. Ratio with DIVIDE (no error when there is no order).

*KPI 3, ratio (DIVIDE) · used on: Executive, Sales, Geography, State profile*

```dax
Average Order Value =
DIVIDE ( [Total Revenue], [Delivered Orders] )
```

### Total Freight

Freight charged on delivered orders.


```dax
Total Freight =
CALCULATE ( SUM ( FactOrderItems[FreightValue] ), DimOrderStatus[IsDelivered] = TRUE () )
```

### Freight Ratio

KPI 8. Freight as a share of the item value: how heavy shipping is in what the customer pays.

*KPI 8, ratio (DIVIDE) · used on: Executive, Delivery*

```dax
Freight Ratio =
DIVIDE ( [Total Freight], [Total Revenue] )
```

### Customers

Real customers (CustomerUniqueID: Olist gives a new customer_id to every order) who ordered in the current filter context.


```dax
Customers =
CALCULATE ( DISTINCTCOUNT ( DimCustomer[CustomerUniqueID] ), FactOrderItems )
```

### Repeat Customer Rate

KPI 10. Share of real customers with two orders or more in the selected period.

*KPI 10, ratio (DIVIDE) · used on: Executive, Sales*

```dax
Repeat Customer Rate =
DIVIDE (
    COUNTROWS (
        FILTER (
            VALUES ( DimCustomer[CustomerUniqueID] ),
            CALCULATE ( DISTINCTCOUNT ( FactOrderItems[OrderID] ) ) >= 2
        )
    ),
    [Customers]
)
```

### Seller Concentration

KPI 12. Revenue share of the top 10% of sellers (sellers with revenue). High = dependence on a few sellers.

*KPI 12, ratio (DIVIDE) · used on: Executive, Sales*

```dax
Seller Concentration =
DIVIDE (
    CALCULATE (
        [Total Revenue],
        TOPN (
            ROUND ( COUNTROWS ( FILTER ( VALUES ( DimSeller[SellerKey] ), [Total Revenue] > 0 ) ) * 0.1, 0 ),
            VALUES ( DimSeller[SellerKey] ),
            [Total Revenue]
        )
    ),
    [Total Revenue]
)
```

### Revenue by Seller Region

Revenue placed where the seller is. Activates the inactive SellerGeographyKey relationship (the active one is the customer's place).

*inactive relationship · used on: Geography*

```dax
Revenue by Seller Region =
CALCULATE (
    [Total Revenue],
    USERELATIONSHIP ( FactOrderItems[SellerGeographyKey], DimGeography[GeographyKey] )
)
```

### Total Payments

Amount paid by customers (items + freight, all statuses), allocated to the items by the ETL.


```dax
Total Payments =
SUM ( FactOrderItems[AllocatedPayment] )
```

### Average Installments

Average number of payment installments per order.


```dax
Average Installments =
AVERAGEX ( VALUES ( FactOrderItems[OrderID] ), CALCULATE ( MAX ( FactOrderItems[Installments] ) ) )
```

## 2. Time intelligence

### Last Delivered Date

Helper: purchase date of the last delivered order in the warehouse (29 Aug 2018). Turns the yyyymmdd key back into a date.

*hidden helper*

```dax
Last Delivered Date =
VAR LastKey =
    CALCULATE ( MAX ( FactOrderItems[PurchaseDateKey] ), REMOVEFILTERS (), DimOrderStatus[IsDelivered] = TRUE () )
RETURN
    DATE ( INT ( LastKey / 10000 ), MOD ( INT ( LastKey / 100 ), 100 ), MOD ( LastKey, 100 ) )
```

### Latest Data Year

Helper: year of the last delivered order (2018). Used when no period is selected.

*hidden helper*

```dax
Latest Data Year =
YEAR ( [Last Delivered Date] )
```

### Revenue PY

Time intelligence. Revenue of the same period one year earlier (SAMEPERIODLASTYEAR on the marked date table). The data stops in Aug 2018, so the previous year is cut at the same month: 2018 is compared with Jan-Aug 2017, not with all of 2017.

*time intelligence · used on: Executive*

```dax
Revenue PY =
VAR Cutoff = EOMONTH ( [Last Delivered Date], 0 )
RETURN
    CALCULATE (
        [Total Revenue],
        SAMEPERIODLASTYEAR ( DimDate[FullDate] ),
        DimDate[FullDate] <= EDATE ( Cutoff, -12 )
    )
```

### Revenue Target

Phase 1 revenue target: previous year + 10%.

*time intelligence (via Revenue PY) · used on: Executive*

```dax
Revenue Target =
[Revenue PY] * 1.10
```

### YoY Growth (period)

Helper: growth of the filtered period versus the same period last year.

*time intelligence (via Revenue PY), ratio (DIVIDE) · hidden helper*

```dax
YoY Growth (period) =
DIVIDE ( [Total Revenue] - [Revenue PY], [Revenue PY] )
```

### Revenue Growth YoY

KPI 11. Time intelligence. Revenue growth versus the same period of the previous year. With a year, month or chart axis it uses that period; with no date filter it shows the latest year (Jan-Aug 2018 vs Jan-Aug 2017), so the card is never a meaningless all-years figure.

*KPI 11, time intelligence (via Revenue PY) · used on: Executive*

```dax
Revenue Growth YoY =
VAR LatestYear = [Latest Data Year]
RETURN
    IF (
        ISCROSSFILTERED ( DimDate ),
        [YoY Growth (period)],
        CALCULATE ( [YoY Growth (period)], DimDate[Year] = LatestYear )
    )
```

### Achievement (period)

Helper: revenue of the filtered period divided by its target.

*time intelligence (via Revenue PY), ratio (DIVIDE) · hidden helper*

```dax
Achievement (period) =
DIVIDE ( [Total Revenue], [Revenue Target] )
```

### Revenue Achievement Rate

KPI 4. Actual revenue divided by the target (previous year + 10%). 100% or more = target reached. Same period logic as Revenue Growth YoY.

*KPI 4, time intelligence (via Revenue PY) · used on: Executive*

```dax
Revenue Achievement Rate =
VAR LatestYear = [Latest Data Year]
RETURN
    IF (
        ISCROSSFILTERED ( DimDate ),
        [Achievement (period)],
        CALCULATE ( [Achievement (period)], DimDate[Year] = LatestYear )
    )
```

### Revenue YTD

Time intelligence. Revenue from 1 January to the end of the period on the axis (cumulative line).

*time intelligence · used on: State profile*

```dax
Revenue YTD =
TOTALYTD ( [Total Revenue], DimDate[FullDate] )
```

### Revenue MoM %

Time intelligence. Revenue change versus the previous month.

*time intelligence, ratio (DIVIDE)*

```dax
Revenue MoM % =
VAR PrevMonth = CALCULATE ( [Total Revenue], DATEADD ( DimDate[FullDate], -1, MONTH ) )
RETURN
    DIVIDE ( [Total Revenue] - PrevMonth, PrevMonth )
```

## 3. Delivery

### On-Time Delivery Rate

KPI 5. Delivered orders that arrived on or before the estimated date, among delivered orders.

*KPI 5, ratio (DIVIDE) · used on: Executive, Delivery, Geography, State profile*

```dax
On-Time Delivery Rate =
DIVIDE (
    CALCULATE ( DISTINCTCOUNT ( FactOrderItems[OrderID] ), FactOrderItems[IsOnTime] = TRUE () ),
    CALCULATE ( DISTINCTCOUNT ( FactOrderItems[OrderID] ), NOT ISBLANK ( FactOrderItems[IsOnTime] ) )
)
```

### Average Delivery Time

KPI 6. Days from purchase to delivery, averaged per order (not per item, so big orders do not weigh more).

*KPI 6 · used on: Executive, Delivery, Geography, State profile*

```dax
Average Delivery Time =
AVERAGEX ( VALUES ( FactOrderItems[OrderID] ), CALCULATE ( MAX ( FactOrderItems[DeliveryDays] ) ) )
```

### Average Approval Hours

Hours from purchase to payment approval, per order.


```dax
Average Approval Hours =
AVERAGEX ( VALUES ( FactOrderItems[OrderID] ), CALCULATE ( MAX ( FactOrderItems[ApprovalHours] ) ) )
```

### Average Carrier Days

Days from approval to hand-over to the carrier (seller preparation), per order.

*used on: Delivery*

```dax
Average Carrier Days =
AVERAGEX ( VALUES ( FactOrderItems[OrderID] ), CALCULATE ( MAX ( FactOrderItems[CarrierDays] ) ) )
```

### Average Transport Days

Days from the carrier to the customer, per order.

*used on: Delivery*

```dax
Average Transport Days =
AVERAGEX ( VALUES ( FactOrderItems[OrderID] ), CALCULATE ( MAX ( FactOrderItems[TransportDays] ) ) )
```

### Late Orders

Delivered orders that arrived after the estimated date.


```dax
Late Orders =
CALCULATE ( DISTINCTCOUNT ( FactOrderItems[OrderID] ), FactOrderItems[IsOnTime] = FALSE () )
```

## 4. Satisfaction

### Average Review Score

KPI 7. Score (1-5) of the latest review, averaged per order. Orders without review are ignored.

*KPI 7 · used on: Executive, Sales, Delivery, Geography, State profile*

```dax
Average Review Score =
AVERAGEX ( VALUES ( FactOrderItems[OrderID] ), CALCULATE ( MAX ( FactOrderItems[ReviewScore] ) ) )
```

### Failed Orders

Orders canceled or unavailable.


```dax
Failed Orders =
CALCULATE ( DISTINCTCOUNT ( FactOrderItems[OrderID] ), DimOrderStatus[IsFailed] = TRUE () )
```

### Order Cancellation Rate

KPI 9. Canceled + unavailable orders among all orders.

*KPI 9, ratio (DIVIDE) · used on: Executive, Delivery*

```dax
Order Cancellation Rate =
DIVIDE ( [Failed Orders], [Number of Orders] )
```

## 5. Geography

### Average Latitude

Centre of the selected places, used to position the map bubbles (no geocoding needed).

*used on: Geography*

```dax
Average Latitude =
AVERAGE ( DimGeography[Latitude] )
```

### Average Longitude

Centre of the selected places, used to position the map bubbles.

*used on: Geography*

```dax
Average Longitude =
AVERAGE ( DimGeography[Longitude] )
```

### Selected State

Name of the state shown on the State profile drill-through page.

*used on: State profile*

```dax
Selected State =
SELECTEDVALUE ( DimGeography[StateName], "All states" )
```

### Revenue Share

Share of the revenue made by the place on the row (state, region...).

*ratio (DIVIDE) · used on: Geography*

```dax
Revenue Share =
DIVIDE ( [Total Revenue], CALCULATE ( [Total Revenue], REMOVEFILTERS ( DimGeography ) ) )
```

## 6. Targets

### AOV Target

Phase 1 target of Average Order Value (> 140).


```dax
AOV Target =
140
```

### Achievement Target

Phase 1 target of Revenue Achievement Rate (>= 1).


```dax
Achievement Target =
1
```

### On-Time Target

Phase 1 target of On-Time Delivery Rate (> 0.92).

*used on: Delivery*

```dax
On-Time Target =
0.92
```

### Delivery Time Target

Phase 1 target of Average Delivery Time (< 10).


```dax
Delivery Time Target =
10
```

### Review Score Target

Phase 1 target of Average Review Score (>= 4.2).


```dax
Review Score Target =
4.2
```

### Freight Ratio Target

Phase 1 target of Freight Ratio (< 0.2).


```dax
Freight Ratio Target =
0.2
```

### Cancellation Target

Phase 1 target of Order Cancellation Rate (< 0.01).


```dax
Cancellation Target =
0.01
```

### Repeat Customer Target

Phase 1 target of Repeat Customer Rate (> 0.05).


```dax
Repeat Customer Target =
0.05
```

### Growth Target

Phase 1 target of Revenue Growth YoY (> 0).


```dax
Growth Target =
0
```

### Concentration Target

Phase 1 target of Seller Concentration (< 0.6).


```dax
Concentration Target =
0.6
```

## 7. Status colours

### Color Average Order Value

Green when Average Order Value meets its target, red otherwise. Drives the card colour.

*hidden helper · used on: Executive, Sales, State profile*

```dax
Color Average Order Value =
VAR v = [Average Order Value]
RETURN
    IF ( ISBLANK ( v ), "#5B6478", IF ( v > [AOV Target], "#0B8457", "#D1495B" ) )
```

### Color Revenue Achievement Rate

Green when Revenue Achievement Rate meets its target, red otherwise. Drives the card colour.

*hidden helper · used on: Executive*

```dax
Color Revenue Achievement Rate =
VAR v = [Revenue Achievement Rate]
RETURN
    IF ( ISBLANK ( v ), "#5B6478", IF ( v >= [Achievement Target], "#0B8457", "#D1495B" ) )
```

### Color On-Time Delivery Rate

Green when On-Time Delivery Rate meets its target, red otherwise. Drives the card colour.

*hidden helper · used on: Executive, Delivery, State profile*

```dax
Color On-Time Delivery Rate =
VAR v = [On-Time Delivery Rate]
RETURN
    IF ( ISBLANK ( v ), "#5B6478", IF ( v > [On-Time Target], "#0B8457", "#D1495B" ) )
```

### Color Average Delivery Time

Green when Average Delivery Time meets its target, red otherwise. Drives the card colour.

*hidden helper · used on: Executive, Delivery, State profile*

```dax
Color Average Delivery Time =
VAR v = [Average Delivery Time]
RETURN
    IF ( ISBLANK ( v ), "#5B6478", IF ( v < [Delivery Time Target], "#0B8457", "#D1495B" ) )
```

### Color Average Review Score

Green when Average Review Score meets its target, red otherwise. Drives the card colour.

*hidden helper · used on: Executive, Delivery, State profile*

```dax
Color Average Review Score =
VAR v = [Average Review Score]
RETURN
    IF ( ISBLANK ( v ), "#5B6478", IF ( v >= [Review Score Target], "#0B8457", "#D1495B" ) )
```

### Color Freight Ratio

Green when Freight Ratio meets its target, red otherwise. Drives the card colour.

*hidden helper · used on: Executive, Delivery*

```dax
Color Freight Ratio =
VAR v = [Freight Ratio]
RETURN
    IF ( ISBLANK ( v ), "#5B6478", IF ( v < [Freight Ratio Target], "#0B8457", "#D1495B" ) )
```

### Color Order Cancellation Rate

Green when Order Cancellation Rate meets its target, red otherwise. Drives the card colour.

*hidden helper · used on: Executive, Delivery*

```dax
Color Order Cancellation Rate =
VAR v = [Order Cancellation Rate]
RETURN
    IF ( ISBLANK ( v ), "#5B6478", IF ( v < [Cancellation Target], "#0B8457", "#D1495B" ) )
```

### Color Repeat Customer Rate

Green when Repeat Customer Rate meets its target, red otherwise. Drives the card colour.

*hidden helper · used on: Executive, Sales*

```dax
Color Repeat Customer Rate =
VAR v = [Repeat Customer Rate]
RETURN
    IF ( ISBLANK ( v ), "#5B6478", IF ( v > [Repeat Customer Target], "#0B8457", "#D1495B" ) )
```

### Color Revenue Growth YoY

Green when Revenue Growth YoY meets its target, red otherwise. Drives the card colour.

*hidden helper · used on: Executive*

```dax
Color Revenue Growth YoY =
VAR v = [Revenue Growth YoY]
RETURN
    IF ( ISBLANK ( v ), "#5B6478", IF ( v > [Growth Target], "#0B8457", "#D1495B" ) )
```

### Color Seller Concentration

Green when Seller Concentration meets its target, red otherwise. Drives the card colour.

*hidden helper · used on: Executive, Sales*

```dax
Color Seller Concentration =
VAR v = [Seller Concentration]
RETURN
    IF ( ISBLANK ( v ), "#5B6478", IF ( v < [Concentration Target], "#0B8457", "#D1495B" ) )
```
