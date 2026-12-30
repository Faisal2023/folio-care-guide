# Local evaluation

Python 3.12.14 on x86_64, one worker, warm models. Times include in-process HTTP upload, queue claim, parsing, inference, SQLite writes and first result retrieval.

| File | State | Exact fields | Seconds |
|---|---|---:|---:|
| Northwind.pdf | complete | 9/9 | 0.475 |
| Delivery.png | complete | 9/9 | 1.738 |
| Receipt.jpg | complete | 9/9 | 1.035 |
| Archive.tiff | complete | 18/18 | 1.374 |
| Scan.pdf | complete | 9/9 | 0.496 |
| Orders.csv | complete | 9/9 | 0.050 |
| Ledger.xlsx | complete | 18/18 | 0.069 |
| Legacy.xls | complete | 9/9 | 0.046 |
| Cafe.pdf | complete | 8/9 | 0.069 |
| Partial.csv | complete | 9/9 | 0.031 |
| Damaged.pdf | failed | 0/0 | 0.018 |

Exact field accuracy **107/108 (99.1%)**. Success **10/11 (90.9%)**, failure **1/11 (9.1%)**. Mean 0.491 s, median 0.069 s, total 5.399 s.

Nine fields per labeled record, including one exact nested line-item list. A completed document can require review. The intentionally damaged PDF counts toward failure and has no accuracy labels. Most synthetic fixtures share a template and were used for development. These scores do not predict accuracy on unseen suppliers.

Present fields only, 101/102 (99.0%). Missing values and empty lists are excluded from this second metric.

Cafe.pdf record 1 customer_name expected 'Bright Co', obtained None

Separate volume check, 1,000 digital single-invoice pages in one PDF, 550,073 bytes. Completed in **19.78 s** (50.6 pages/s). Verified count and final record. No scanned volume or concurrent load tested.
