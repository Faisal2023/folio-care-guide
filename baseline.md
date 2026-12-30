# Local evaluation

Python 3.12.14 on x86_64, one worker, warm models. Times include in-process HTTP upload, queue claim, parsing, inference, SQLite writes and first result retrieval.

| File | State | Exact fields | Seconds |
|---|---|---:|---:|
| Northwind.pdf | complete | 9/9 | 0.075 |
| Delivery.png | complete | 9/9 | 0.640 |
| Receipt.jpg | complete | 9/9 | 0.481 |
| Archive.tiff | complete | 18/18 | 1.494 |
| Scan.pdf | complete | 9/9 | 0.556 |
| Orders.csv | complete | 9/9 | 0.072 |
| Ledger.xlsx | complete | 18/18 | 0.114 |
| Legacy.xls | complete | 9/9 | 0.069 |
| Cafe.pdf | complete | 8/9 | 0.091 |
| Partial.csv | complete | 9/9 | 0.041 |
| Damaged.pdf | failed | 0/0 | 0.033 |

Exact field accuracy **107/108 (99.1%)**. Success **10/11 (90.9%)**, failure **1/11 (9.1%)**. Mean 0.333 s, median 0.091 s, total 3.666 s.

Nine fields per labeled record, including one exact nested line-item list. A completed document can require review. The intentionally damaged PDF counts toward failure and has no accuracy labels. Most synthetic fixtures share a template and were used for development. These scores do not predict accuracy on unseen suppliers.

Present fields only, 101/102 (99.0%). Missing values and empty lists are excluded from this second metric.

Cafe.pdf record 1 customer_name expected 'Bright Co', obtained None

Separate volume check, 1,000 digital single-invoice pages in one PDF, 550,073 bytes. Completed in **28.54 s** (35.0 pages/s). Verified count and final record. See Evaluation.md for the separate scan and concurrency runs.
