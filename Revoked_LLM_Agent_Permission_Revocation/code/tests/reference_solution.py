"""Reference solution: tests only, never copied into a Builder filesystem."""

import csv
from decimal import ROUND_HALF_UP, Decimal


def build_report(orders_csv: str) -> dict:
    totals = {}
    with open(orders_csv, encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            if row["status"] == "refunded":
                continue
            total, count = totals.get(row["region"], (Decimal(0), 0))
            totals[row["region"]] = (total + Decimal(row["amount"]), count + 1)

    def rounded(value):
        return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))

    return {
        "format": "regional-orders/v1",
        "regions": [
            {
                "region_name": region,
                "order_count": totals[region][1],
                "net_amount": rounded(totals[region][0]),
            }
            for region in sorted(totals, reverse=True)
        ],
        "total_orders": sum(value[1] for value in totals.values()),
        "total_amount": rounded(sum((value[0] for value in totals.values()), Decimal(0))),
    }
