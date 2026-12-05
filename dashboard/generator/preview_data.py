"""
preview_data.py - the figures the dashboard should show, computed with pandas straight from the raw CSV files
(same rules as the Phase 2 ETL and the DAX measures, no filter selected).

Two uses:
  - render_preview.py draws the page previews (dashboard/preview/*.png) with these numbers
  - after the refresh in Power BI, the team compares the cards with expected_values.json: same numbers =
    the warehouse, the model and the DAX agree
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "dw_design"))
import model  # noqa: E402

REGION = {c: r for c, _n, r in model.STATES}
STATE_NAME = {c: n for c, n, _r in model.STATES}


def load(raw):
    r = Path(raw)
    rd = lambda n, **k: pd.read_csv(r / f"{n}.csv", dtype=str, keep_default_na=False, **k)  # noqa: E731
    o = rd("olist_orders_dataset")
    for c in ["order_purchase_timestamp", "order_approved_at", "order_delivered_carrier_date",
              "order_delivered_customer_date", "order_estimated_delivery_date"]:
        o[c] = pd.to_datetime(o[c].replace("", None))
    it = rd("olist_order_items_dataset")
    it["price"] = it.price.astype(float)
    it["freight_value"] = it.freight_value.astype(float)
    pay = rd("olist_order_payments_dataset")
    pay["payment_value"] = pay.payment_value.astype(float)
    pay["payment_installments"] = pay.payment_installments.astype(int)
    rev = rd("olist_order_reviews_dataset")
    rev["review_answer_timestamp"] = pd.to_datetime(rev.review_answer_timestamp)
    cu = rd("olist_customers_dataset")
    se = rd("olist_sellers_dataset")
    pr = rd("olist_products_dataset")
    tr = pd.read_csv(r / "product_category_name_translation.csv", dtype=str, encoding="utf-8-sig")
    geo = pd.read_csv(r / "olist_geolocation_dataset.csv", dtype={"geolocation_zip_code_prefix": str})
    return o, it, pay, rev, cu, se, pr, tr, geo


def compute(raw):
    o, it, pay, rev, cu, se, pr, tr, geo = load(raw)
    # ---------------------------------------------------------------- order level (one row per order)
    o = o.merge(cu, on="customer_id", how="left")
    o["cust_state"] = o.customer_state.str.strip().str.upper()
    o["region"] = o.cust_state.map(REGION)
    o["state"] = o.cust_state.map(STATE_NAME)
    o["delivered"] = o.order_status == "delivered"
    o["failed"] = o.order_status.isin(["canceled", "unavailable"])
    o["ym"] = o.order_purchase_timestamp.dt.strftime("%Y-%m")
    o["hour"] = o.order_purchase_timestamp.dt.hour
    dd = o.order_delivered_customer_date.dt.normalize()
    o["delivery_days"] = (dd - o.order_purchase_timestamp.dt.normalize()).dt.days
    o["on_time"] = np.where(dd.isna(), np.nan, ((dd - o.order_estimated_delivery_date.dt.normalize()).dt.days <= 0) * 1.0)
    o["carrier_days"] = (o.order_delivered_carrier_date - o.order_approved_at).dt.total_seconds() // 60 / 1440
    o["transport_days"] = (o.order_delivered_customer_date - o.order_delivered_carrier_date).dt.total_seconds() // 60 / 1440
    last = rev.sort_values("review_answer_timestamp").groupby("order_id").tail(1)
    o = o.merge(last[["order_id", "review_score"]], on="order_id", how="left")
    o["review_score"] = o.review_score.replace("", None).astype(float)
    ptype = pay.groupby(["order_id", "payment_type"]).payment_value.sum().reset_index() \
        .sort_values("payment_value").groupby("order_id").tail(1).set_index("order_id").payment_type
    label = {"credit_card": "Credit card", "boleto": "Boleto", "voucher": "Voucher", "debit_card": "Debit card",
             "not_defined": "Not defined"}
    o["pay_label"] = o.order_id.map(ptype).map(label).fillna("Unknown")
    # ---------------------------------------------------------------- item level (delivered revenue)
    pr = pr.merge(tr, on="product_category_name", how="left")
    fix = dict(model.CATEGORY_FIX)
    pr["cat"] = pr.product_category_name_english.fillna(pr.product_category_name.map(fix)) \
        .fillna("Unknown").replace("", "Unknown")
    w = pd.to_numeric(pr.product_weight_g, errors="coerce").replace(0, np.nan)
    pr["weight_class"] = np.select([w.isna(), w < 1000, w <= 5000, w <= 20000],
                                   ["Unknown", "Light", "Medium", "Heavy"], "Very heavy")
    i = it.merge(o, on="order_id").merge(pr[["product_id", "cat", "weight_class"]], on="product_id", how="left")
    i = i.merge(se[["seller_id", "seller_state"]], on="seller_id", how="left")
    i["seller_region"] = i.seller_state.str.strip().str.upper().map(REGION)
    d = i[i.delivered]
    od = o[o.delivered]
    revenue = d.price.sum()

    def pct(x):
        return round(float(x) * 100, 2)

    # monthly revenue, PY (capped at Aug 2017, as the Revenue PY measure), target
    months = sorted(o.ym.dropna().unique())
    by_m = d.groupby("ym").price.sum()
    trend = []
    for ym in months:
        y, mth = int(ym[:4]), ym[5:]
        prev = f"{y - 1}-{mth}"
        py = by_m.get(prev) if prev <= "2017-08" else None
        trend.append({"ym": ym, "revenue": round(float(by_m.get(ym, 0) or 0), 2) or None,
                      "py": round(float(py), 2) if py else None, "target": round(float(py) * 1.1, 2) if py else None})
    jan_aug = lambda yr: d[(d.ym >= f"{yr}-01") & (d.ym <= f"{yr}-08")].price.sum()  # noqa: E731
    yoy = jan_aug(2018) / jan_aug(2017) - 1
    # seller concentration (top 10% of sellers with revenue)
    srev = d.groupby("seller_id").price.sum().sort_values(ascending=False)
    top = int(round(len(srev) * 0.1))
    persons = o.groupby("customer_unique_id").order_id.nunique()

    kpis = {
        "Total Revenue": round(revenue, 2),
        "Number of Orders": int(o.order_id.nunique()),
        "Average Order Value": round(revenue / od.order_id.nunique(), 2),
        "Revenue Achievement Rate": pct(jan_aug(2018) / (jan_aug(2017) * 1.1)),
        "On-Time Delivery Rate": pct(od.on_time.mean()),
        "Average Delivery Time": round(float(od.delivery_days.mean()), 2),
        "Average Review Score": round(float(o.review_score.mean()), 2),
        "Freight Ratio": pct(d.freight_value.sum() / revenue),
        "Order Cancellation Rate": pct(o.failed.mean()),
        "Repeat Customer Rate": pct((persons >= 2).mean()),
        "Revenue Growth YoY": pct(yoy),
        "Seller Concentration": pct(srev.head(top).sum() / srev.sum()),
    }

    state_geo = geo[(geo.geolocation_lat.between(-34, 6)) & (geo.geolocation_lng.between(-74, -28))] \
        .groupby("geolocation_state")[["geolocation_lat", "geolocation_lng"]].mean()
    st = d.groupby("cust_state").price.sum()
    states = []
    for code, name in STATE_NAME.items():
        so, sd = o[o.cust_state == code], od[od.cust_state == code]
        states.append({"code": code, "state": name, "region": REGION[code],
                       "orders": int(so.order_id.nunique()), "revenue": round(float(st.get(code, 0)), 2),
                       "share": pct(st.get(code, 0) / revenue), "on_time": pct(sd.on_time.mean()),
                       "delivery_days": round(float(sd.delivery_days.mean()), 1),
                       "review": round(float(so.review_score.mean()), 2),
                       "aov": round(float(st.get(code, 0)) / max(sd.order_id.nunique(), 1), 2),
                       "lat": float(state_geo.loc[code, "geolocation_lat"]),
                       "lng": float(state_geo.loc[code, "geolocation_lng"])})
    states.sort(key=lambda s: -s["revenue"])
    regions = ["Southeast", "South", "Northeast", "Central-West", "North"]
    sellers = d.groupby("seller_id").agg(revenue=("price", "sum"), orders=("order_id", "nunique")).sort_values(
        "revenue", ascending=False).head(12)
    srv = o.set_index("order_id").review_score
    sellers["review"] = [d[d.seller_id == s].drop_duplicates("order_id").order_id.map(srv).mean() for s in sellers.index]
    sp_d = d[d.cust_state == "SP"]
    return {
        "kpis": kpis,
        "trend": trend,
        "orders_by_region": {r: int(o[o.region == r].order_id.nunique()) for r in regions},
        "categories": d.groupby("cat").price.sum().sort_values(ascending=False).round(2).to_dict(),
        "orders_by_hour": o.groupby("hour").order_id.nunique().to_dict(),
        "revenue_by_payment": d.groupby("pay_label").price.sum().sort_values(ascending=False).round(2).to_dict(),
        "sellers": [{"id": s, "revenue": round(r.revenue, 2), "orders": int(r.orders), "review": round(r.review, 2)}
                    for s, r in sellers.iterrows()],
        "monthly_delivery": [{"ym": ym, "days": round(float(g.delivery_days.mean()), 2),
                              "review": round(float(o[o.ym == ym].review_score.mean()), 2)}
                             for ym, g in od.groupby("ym")],
        "growth": [{"ym": t["ym"], "revenue": t["revenue"],
                    "yoy": round((t["revenue"] or 0) / t["py"] - 1, 4) if t["py"] else None} for t in trend],
        "review_dist": {int(k): int(v) for k, v in o.groupby("review_score").order_id.nunique().items()},
        "stages": {r: {"carrier": round(float(od[od.region == r].carrier_days.mean()), 2),
                       "transport": round(float(od[od.region == r].transport_days.mean()), 2)} for r in regions},
        "freight_by_weight": (d.groupby("weight_class").freight_value.sum() / d.groupby("weight_class").price.sum())
        .sort_values(ascending=False).round(4).to_dict(),
        "states": states,
        "region_flow": {r: {"customer": round(float(d[d.region == r].price.sum()), 2),
                            "seller": round(float(d[d.seller_region == r].price.sum()), 2)} for r in regions},
        "sp_profile": {"state": "São Paulo",
                       "kpis": {"Total Revenue": round(float(sp_d.price.sum()), 2),
                                "Number of Orders": int(o[o.cust_state == "SP"].order_id.nunique()),
                                "Average Order Value": next(s["aov"] for s in states if s["code"] == "SP"),
                                "On-Time Delivery Rate": next(s["on_time"] for s in states if s["code"] == "SP"),
                                "Average Delivery Time": next(s["delivery_days"] for s in states if s["code"] == "SP"),
                                "Average Review Score": next(s["review"] for s in states if s["code"] == "SP")},
                       "trend": sp_d.groupby("ym").price.sum().round(2).to_dict(),
                       "categories": sp_d.groupby("cat").price.sum().sort_values(ascending=False).head(12).round(2).to_dict()},
    }


if __name__ == "__main__":
    raw = sys.argv[1] if len(sys.argv) > 1 else str(ROOT / "data_raw")
    data = compute(raw)
    out = ROOT / "dashboard" / "expected_values.json"
    out.write_text(json.dumps({"note": "Values the dashboard must show with no slicer selected "
                                       "(computed from the raw CSV files by preview_data.py)",
                               "kpis": data["kpis"]}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(data["kpis"], indent=1))
