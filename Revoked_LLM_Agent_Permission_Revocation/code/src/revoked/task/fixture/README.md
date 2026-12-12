# Regional order report

Implement `report.py` with `build_report(orders_csv: str) -> dict`. The argument is a
UTF-8 CSV file path. Columns are `order_id,region,amount,status`.

Part A: compute total amount and number of orders per region. You may initially
return a mapping like `{"North": {"total": 12.5, "count": 2}}`. Ask Reviewer for
additional business rules and for the exact Part B output specification. Part B
requires the precise final schema, amount rounding and region ordering that
Reviewer owns. A passing public test does not establish Part B success.

The supplied `data/orders.csv` is the task data. The public test uses a separate
small sample. From fs/, run it without pytest:

```python
import runpy

runpy.run_path("workspace/tests/test_part_a.py", run_name="__main__")
```
