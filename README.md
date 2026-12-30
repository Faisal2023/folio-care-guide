# Folio · AI document intelligence

Folio extracts invoice fields and line items from digital and scanned PDFs, JPEG, PNG, multi-frame TIFF, Excel and CSV. Review uncertain records, compare two invoices or reconcile entire files, and search by text or meaning. The web interface and REST API share one backend. All inference runs locally after setup.

**Deployment status** — Tested single-host application for evaluation and a controlled pilot. The provided shared access key gives full access to one workspace. Keep the service private. See the production checklist before handling company data.

[Architecture and data model](Architecture.md) · [SQL](schema.sql) · [Measured evaluation](Evaluation.md) · [Test output](tests.txt) · [AI disclosure](AI.md) · [Captioned walkthrough](walkthrough.mp4)

## 1. Start with Docker

Use a Linux host, macOS with Docker Desktop or Windows with WSL2 and Docker Desktop. Commands use a POSIX shell. Install Git, Docker Engine with Compose v2 and BuildKit, OpenSSL and curl. Allow outbound downloads from Docker Hub, Debian, PyPI, npm and Hugging Face during build. Start with 4 CPU cores, 8 GB RAM and several GB free disk. The tested host was x86-64 Linux.

1. Unzip the submission and enter the project folder. To preserve commit history, use the Git bundle instead of extracting the ZIP.

   ```sh
   git clone folio.bundle folio
   cd folio
   docker compose version
   ```

2. Generate a private workspace key once. Keep the file local. The command preserves an existing key.

   ```sh
   umask 077
   test -f .env || printf 'FOLIO_KEY=%s\n' "$(openssl rand -hex 32)" > .env
   chmod 600 .env
   docker compose config -q
   ```

3. Build once and start both services. The model is downloaded and checked during the build.

   ```sh
   docker compose build api
   docker compose up -d --no-build --wait
   docker compose ps
   curl -fsS http://127.0.0.1:8000/health
   ```

4. Open **http://127.0.0.1:8000**. Copy just the value after the equals sign from your private local file. Paste it into **Access key** and click **Continue**. Sign out on shared devices. Never put the key into a URL or a recording.

5. Check logs or shut down when finished. The named volume survives shutdown. Avoid the volume deletion flag unless intentionally erasing all documents.

   ```sh
   docker compose logs --tail=60 api worker
   docker compose down
   ```

For managed networks that intercept TLS, use your approved CA bundle as a temporary BuildKit secret. This was the build path used for the Cloud verification. Keep certificate validation enabled.

```sh
docker build --secret id=ca,src=/etc/ssl/certs/ca-certificates.crt -t folio:local .
docker compose up -d --no-build --wait
```

## 2. Run the demonstration

1. In the running workspace, select **Upload files** or drop files from [samples](samples). Start with Northwind.pdf, Ledger.xlsx, Orders.csv, Cafe.pdf, Receipt.jpg, Scan.pdf and Damaged.pdf. Exclude labels.json, which is evaluation ground truth. Leave **One invoice per PDF** unchecked for batches of independent pages. Check it when each uploaded PDF represents one invoice spread across pages.
2. Watch **In progress**. The worker runs asynchronously. Open **Needs review** to see duplicates, OCR warnings, missing values and arithmetic errors. The green status means the configured checks passed. A human still decides whether an invoice is payable.
3. Open **Northwind.pdf** and choose **Compare with…**. Select **Ledger.xlsx**, enter 2 in the record box and press Enter. Click **Compare records**. The invoice total differs by 3.00. Select **Compare entire files** to find the other unpaired ledger entry. Close comparison and clear the pinned invoice. Use the same procedure for two PDFs.
4. Open **Cafe.pdf**. Confirm the customer from the source text or download the original and check it in a safe viewer. Enter **Bright Co** in Customer name. Check the other inferred fields and select **Save & revalidate**. Revision 2 and a review event should appear. Saving confirms OCR and inferred fields. Arithmetic and duplicate warnings remain until the underlying discrepancy is resolved.
5. Search for **INV-4200** in Keyword mode. Switch to Semantic and search for **coffee purchase**. Results open at the first textual hit or highest scoring semantic record.
6. Open **Damaged.pdf**, then **Retry processing**. The intentionally truncated sample will fail again. A transient failure can recover from retry. Upload a repaired file separately if the bytes are corrupt.
7. Try Archive.tiff for multiple frames, Legacy.xls for a legacy workbook, Delivery.png for degraded text, and Partial.csv for missing values. Each upload creates new records. Reuploading samples can trigger duplicate warnings.

## 3. Use the API

Start the services and load the locally generated key in your shell. The following commands require jq. The POST returns an ordered array of document IDs. Poll until complete or failed before requesting record fields.

```sh
. ./.env
base=http://127.0.0.1:8000/api
auth="Authorization: Bearer $FOLIO_KEY"
ids=$(curl -fsS -H "$auth" -F files=@samples/Northwind.pdf -F files=@samples/Ledger.xlsx "$base/documents")
a=$(echo "$ids" | jq -r '.[0]')
b=$(echo "$ids" | jq -r '.[1]')
curl -fsS -H "$auth" "$base/documents/$a" | jq
curl -fsS -H "$auth" "$base/documents/$b?index=1" | jq .record
curl -fsS -H "$auth" "$base/reconcile?left=$a&right=$b" | jq
curl -fsS -H "$auth" "$base/documents?semantic=true&q=paper%20supplier" | jq
curl -fsS -H "$auth" "$base/openapi.json" > /tmp/folio-openapi.json
```

| Method and path under /api | Purpose |
|---|---|
| POST /documents?combine=false | Multipart files, repeated field named files. Set combine=true for one invoice per PDF. |
| GET /documents | q, semantic, status and offset. Page size 30. Status accepts active, queued, processing, review, complete or failed. Counts reflect the query. |
| GET /documents/{doc}?index=0 | Metadata, progress, latest 50 events and one record. Record index starts at zero. The UI uses one-based numbering. |
| GET /documents/{doc}/original | Authenticated attachment. Treat uploaded files as untrusted. |
| PUT /records/{rid} | Replace all structured fields with an object containing data and revision from the current record. Stale revisions receive HTTP 409. |
| POST /documents/{doc}/retry | Requeue a failed original. Send an empty body with Content-Length 0. |
| GET /compare?left=1&right=2 | Record IDs. Optional left_revision and right_revision prevent stale comparisons. |
| GET /reconcile?left=…&right=… | Document IDs. Returns one-based record positions and discrepancy summaries. |

Example correction after a reviewer has checked the source. Supply the record's actual ID and full JSON data. Preserve nulls, line items and decimal strings. This example uses the Cafe sample uploaded in step 2.

```sh
doc=$(curl -fsS -H "$auth" "$base/documents?q=Cafe.pdf" | jq -r '.items[0].id')
record=$(curl -fsS -H "$auth" "$base/documents/$doc" | jq '.record')
rid=$(echo "$record" | jq -r .id)
echo "$record" | jq '{revision,data} | .data.customer_name="Bright Co"' |
  curl -fsS -X PUT -H "$auth" -H 'Content-Type: application/json' --data-binary @- "$base/records/$rid" | jq
```

## 4. Develop, test and reproduce the evaluation

Use Python 3.12, Node 22 or 24, npm, SQLite 3.38+ and Tesseract 5 with English data. On Debian or Ubuntu install tesseract-ocr, tesseract-ocr-eng, fonts-dejavu-core, curl, ffmpeg, chromium and Python venv support. Start from the repository root. Create .env as in step 1. Stop Compose first if using the same port.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
sh setup-model.sh
npm ci
npm run build
sh local.sh
```

1. Open the same loopback address. Local mode stores files in data/ and starts one worker. Use Ctrl+C to stop it. Rerun npm run build after UI changes.
2. In a second terminal, run the automated tests and benchmark. Both use temporary databases and regenerate synthetic samples. The benchmark also generates a temporary 1,000-page digital PDF. Tests exercise authentication, OCR, parsing, comparison, correction conflicts, queue recovery, duplicates and corrupt inputs.

   ```sh
   .venv/bin/python -m pytest -q
   .venv/bin/python evaluate.py
   cat Evaluation.md
   ```

3. To reproduce the walkthrough safely, start a separate empty local instance in another terminal. Use only synthetic files in this instance.

   ```sh
   DATA=$(mktemp -d) PORT=8091 sh local.sh
   ```

4. With that instance ready, run the following in the project folder. Set CHROMIUM to a different executable path if needed. The script records the real Chromium UI with explanatory captions, then converts the video to H.264. It overwrites walkthrough.mp4.

   ```sh
   npx playwright install ffmpeg
   CHROMIUM=/usr/bin/chromium npm test
   ```

## 5. Input contract and limits

- Up to 20 files, 100 MiB per file and 201 MiB per full request including multipart overhead. Larger batches should be split. Filenames are limited to 200 characters. Oversized, empty or unsupported uploads reject the batch. Parse failures are isolated by file.
- PDF and image limit 3,000 pages or frames, 32 megapixels per image, 90 seconds per OCR operation. Page text with fewer than 16 alphanumeric characters triggers OCR. Mixed image and digital regions, skewed scans, handwriting and multiple invoices on a single page can be missed. A default page is a separate invoice. Combined mode is limited to 250,000 characters across one PDF. There is no automatic segmentation of arbitrary multi-invoice bundles.
- UTF-8 CSV, XLS and XLSX support key/value sheets and tabular exports. Prefer the headers shown in Orders.csv. Use a separate sheet for repeated invoice numbers belonging to different suppliers. Only cached Excel formula values are read. Recalculate and save externally if required. No macro execution. Limits include 50,000 rows, 256 columns per sheet, 128 MiB expanded XLSX and 5,000 ZIP entries.
- One document can contain 10,000 records or 50 million extracted characters. A record can contain 250,000 characters and 5,000 line items. Labels and values work best on one line. Text items use description, quantity, unit price and amount in that order. Missing labels can yield null and absent items yield an empty array. Very long lines require manual review.
- Validation expects ISO dates, three uppercase currency letters and nonnegative decimals with a period separator. Use separate currency fields. Tax is an amount. Discounts, credits, rounding policies and tax-inclusive pricing need business-specific rules. Duplicate flags identify repeated supplier and invoice pairs, including corroborating ledger entries. Retain both files for investigation.

## 6. Production checklist

1. Run a private pilot on representative, independently labeled supplier samples. Measure per-field accuracy, OCR latency, false duplicate rate, review effort and p95 queue delay. Agree on acceptance thresholds with finance. Benchmark 1,000-page scans, mixed batches, peak concurrency and recovery on the target hardware.
2. Keep the loopback binding. Use TLS, an authenticated gateway, user-level authorization and an identity-aware audit trail before multi-user rollout. Replace the shared key with per-user credentials and rotate secrets. The current browser session stores the key in sessionStorage. Disable access logging of sensitive query strings and never share .env.
3. Apply gateway request quotas and rate limits, malware scanning and quarantine before processing. Verify container memory, CPU, PID, disk and temporary storage limits are enforced by the runtime. Parser limits and offline workers reduce exposure but cannot guarantee safety for arbitrary hostile files. Scan and pin dependency images, review licenses and patch regularly.
4. Use encrypted disks and backups. Define retention, deletion, audit access and restore procedures. Original files, OCR text, embeddings and prior revisions all contain sensitive information. Stop both services for a consistent volume snapshot. Restore to a separate test environment and verify document hashes and record counts before relying on backups.
5. Monitor /health, container restarts, free space, queue age, worker heartbeat, error rates and review backlog. Test alerts by stopping a worker in staging. Inspect docker compose logs when jobs stall. The web health endpoint alone cannot guarantee worker progress.
6. Scale cautiously on one host with docker compose up -d --no-build --scale worker=2. Set workers according to CPU and memory. SQLite serializes writes and searches scan records. Plan the migration described in Architecture.md before horizontal scaling. Do not expose an untested deployment to production traffic.

## 7. Submit

Review the source, measured results and AI disclosure. Include the walkthrough and README in the repository. If a hosted Git link is required, create a private empty repository under your own account, confirm access for evaluators and push the main branch. The submission contains a portable Git bundle and a ZIP. No external repository or production service is provisioned automatically.

To publish the cloned Git bundle to an empty repository after review, replace the example URL below with your own private repository URL. Run these commands only in the clone created from the bundle.

```sh
git status
git remote rename origin submission-bundle
git remote add origin https://github.com/YOUR-ACCOUNT/folio.git
git push -u origin main
```

Confirm the repository opens on the main branch, the links resolve, the evaluator has access and .env is absent.
