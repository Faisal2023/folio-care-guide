# Folio evaluation

The HTTPS deployment processed a **1,000-page scanned PDF in 227.11 seconds**, including network transfer, antivirus screening, queueing, OCR, extraction and polling. Two runs with eight concurrent clients each completed all **96 uploads** with **zero HTTP errors**. One customer name was missed in the separate mixed-format accuracy evaluation. Results apply to the synthetic samples and the tested host.

[Reproduction steps](Reproduce.md) · [Baseline measurements](baseline.md) · [Automated and browser tests](tests.txt) · [Production runbook](Deployment.md)

## Environment and scope

- Linux x86-64 cloud host, CPU quota equivalent to four cores and a 16 GiB memory limit. Rootless Docker reported limited cgroup enforcement, so the per-container memory limits were not independently verified. The machine was shared with development and other verification jobs.
- The HTTPS tests used a local, explicitly trusted certificate, NGINX, an authenticated FastAPI service, ClamAV 1.5.5 with signature database 28226, SQLite WAL and one network-isolated worker. OCR used English Tesseract with three page tasks and one OpenMP thread per call. MiniLM inference ran locally.
- Extraction labels are synthetic and include repeated templates. No real customer data, external WAN, long-duration soak or multi-host failover was tested. Financial sign-off and capacity targets require a representative, held-out customer corpus and target infrastructure.

## Scanned PDF

Each of 1,000 pages contains a 1,200 × 900 grayscale JPEG rendered from a labeled invoice with a distinct invoice ID. The fixture generator opens the saved PDF and verifies that **all pages contain images and no selectable text**. This is an image-only synthetic scan, without the skew, shadows and artifacts of physical paper handling.

| Measurement | Local worker | Full HTTPS path |
|---|---:|---:|
| File size | 66,233,696 bytes | 66,233,696 bytes |
| Records completed | 1,000 | 1,000 |
| Time to upload acceptance | Excluded | 11.17 s |
| Time to completion | 234.55 s | 227.11 s |
| Pages per second | 4.26 | 4.40 |
| OCR review flags | 1,000 | 1,000 |
| Label verification | 1,000 exact records | Five API spot checks and 1,000 stored records matched |

The local run matched all 9,000 field labels, treating the complete ordered item list as one field. This run started at worker claim and excluded fixture generation and upload. The HTTPS run used a separately generated copy of the same workload and polled every two seconds. It checked pages 1, 250, 500, 750, 1000. An independent [database comparison](tests.txt) then checked the complete HTTPS result against all 9,000 field labels. The two runs occurred under different background workloads, so their timing difference cannot isolate network or scanner overhead. All scans still require human review.

An earlier end-to-end attempt returned 503 during scanning at the old 30-second socket timeout. After increasing the scanner timeout to 180 seconds and the gateway read timeout to 420 seconds, the complete rerun succeeded. Failed scans still block the upload. This diagnostic failure is separate from the two small-file load runs below.

[Worker results](scan-results.json) · [HTTPS results](scan-https.json)

## Concurrent HTTPS load

Eight independently authenticated clients began their upload loops together after staggered login. Each submitted a CSV, digital PDF, JPEG, image-only PDF, two-sheet XLSX and XLS in rotating order. Each client polled every 600 ms and searched after each terminal response. At most eight files were in flight. Identical filenames and duplicate invoices are intentional. The second run retained the first run's data. These are development runs with shared resources. Signature-age enforcement was added between them, and the large-file timeout fix followed both runs.

| Run | Clients | Completed | Requests | HTTP errors | Wall time | Files/s | Median | p95 | Max |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 8 | 48/48 | 259 | 0 | 15.13 s | 3.17 | 2.37 s | 3.80 s | 4.18 s |
| 2 | 8 | 48/48 | 248 | 0 | 12.40 s | 3.87 | 1.93 s | 3.23 s | 3.90 s |

End-to-end latency starts before upload and ends at the first observed terminal status. Wall time excludes staged login and logout and includes searches. Request counts include authentication. The p95 is the nearest-rank observation. These short closed-loop tests do not establish sustained daily throughput or the behavior of eight simultaneous 1,000-page jobs.

### Second run by endpoint

| Operation | Requests | Median ms | p95 ms | Max ms |
|---|---:|---:|---:|---:|
| Keyword | 24 | 31.4 | 60.4 | 65.9 |
| Login | 8 | 409.2 | 699.9 | 699.9 |
| Logout | 8 | 19.8 | 32.0 | 32.0 |
| Semantic | 24 | 31.7 | 73.1 | 123.0 |
| Status | 136 | 28.3 | 81.1 | 226.3 |
| Upload | 48 | 61.6 | 286.6 | 335.8 |

[First run data](load-initial.json) · [Second run data](load-results.json)

## Security and recovery

- 28 automated tests passed. The browser recording includes sign-in, upload, correction, comparison, search and retry. Test coverage includes revocation, idle and absolute expiry, role restrictions, throttling, origin checks, tampered originals, scanner failure, stale definitions, audit attribution and retention.
- The live HTTPS smoke test verified anonymous rejection, secure HttpOnly cookies, HSTS, cross-origin rejection, logout and current signature availability. ClamAV rejected the harmless EICAR diagnostic and the accompanying clean CSV before either was published.
- A separate local drill encrypted a tar snapshot with a temporary GnuPG key and restored it into an isolated directory. Both database checks, two original hashes and the account count passed. This was a local recovery exercise. Production volumes, key escrow, and disaster recovery times remain site-specific.

## Labeled extraction and digital PDF run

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

Separate volume check, 1,000 digital single-invoice pages in one PDF, 550,073 bytes. Completed in **28.54 s** (35.0 pages/s). Verified count and final record.
