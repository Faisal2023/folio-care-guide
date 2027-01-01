# Folio · AI document intelligence

Folio extracts invoice fields and line items from digital and scanned PDFs, JPEG, PNG, multi-frame TIFF, Excel and CSV. Review uncertain records, compare two invoices or reconcile entire files, and search by text or meaning. The web interface and REST API share one backend. All inference runs locally after setup.

**Start here** — The default Compose file runs a local demo with individual accounts. Use [the production runbook](Deployment.md) for HTTPS, upload scanning, account lifecycle, monitoring, encrypted backups, retention and release gates. This is a single-organization, single-host deployment. Everyone with an account can read all extracted records. Do not share a workspace across clients.

[Architecture and data model](Architecture.md) · [SQL](schema.sql) · [Measured evaluation](Evaluation.md) · [Repeat the benchmarks](Reproduce.md) · [Test output](tests.txt) · [AI disclosure](AI.md) · [Captioned walkthrough](walkthrough.mp4)

## 1. Start with Docker

Use a Linux host, macOS with Docker Desktop or Windows with WSL2 and Docker Desktop. Commands use a POSIX shell. Install Git, Docker Engine with Compose v2 and BuildKit, OpenSSL and curl. Allow outbound downloads from Docker Hub, Debian, PyPI, npm and Hugging Face during build. For local mode start with 4 CPU cores, 8 GB RAM and several GB free disk. The tested host was x86-64 Linux.

1. Clone the GitHub repository after the owner has granted you access, then enter the project folder. No OpenAI key or other paid inference service is required. If you received the offline Git bundle instead, substitute `git clone folio.bundle folio`.

   ```sh
   git clone https://github.com/Faisal2023/folio-care-guide.git folio
   cd folio
   docker compose version
   ```

2. Build and start the local services. No shared access key or default user exists. The old FOLIO_KEY setting is ignored. Remove it from old deployments after migration.

   ```sh
   docker compose config -q
   docker compose build api
   docker compose up -d --no-build --wait
   docker compose ps
   curl -fsS http://127.0.0.1:8000/health
   ```

3. Create an individual account. Replace operator with your own lowercase username. Enter a unique 15–128 character password twice at the prompt.

   ```sh
   docker compose exec api python accounts.py set operator --role admin
   docker compose exec api python accounts.py list
   ```

4. Open **http://127.0.0.1:8000** and sign in. Use synthetic samples only on this HTTP demo. Sign out when done.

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

Use Bash, jq and curl. For production, replace the base URL with your HTTPS origin plus /api. The browser and API use the same HttpOnly cookie. Scripts must send the X-Folio-Request header on writes. Keep the temporary cookie jar private.

```bash
umask 077
base=http://127.0.0.1:8000/api
jar=$(mktemp)
trap 'unlink "$jar"' EXIT
auth="X-Folio-Request: 1"
read -rp "Username " user
read -rsp "Password " password
printf '%s' "$password" | jq -Rs --arg username "$user" '{username:$username,password:.}' |
  curl -fsS -c "$jar" -H "$auth" -H 'Content-Type: application/json' --data-binary @- "$base/login"
unset password
ids=$(curl -fsS -b "$jar" -H "$auth" -F files=@samples/Northwind.pdf -F files=@samples/Ledger.xlsx "$base/documents")
a=$(echo "$ids" | jq -r '.[0]')
b=$(echo "$ids" | jq -r '.[1]')
for id in "$a" "$b"; do
  while true; do
    state=$(curl -fsS -b "$jar" "$base/documents/$id" | jq -r .state)
    case "$state" in
      complete) break ;;
      queued|processing) sleep 1 ;;
      *) echo "Job unavailable or failed" ; break ;;
    esac
  done
done
curl -fsS -b "$jar" -H "$auth" "$base/documents/$b?index=1" | jq .record
curl -fsS -b "$jar" -H "$auth" "$base/reconcile?left=$a&right=$b" | jq
curl -fsS -b "$jar" -H "$auth" "$base/documents?semantic=true&q=paper%20supplier" | jq
curl -fsS -b "$jar" -H "$auth" "$base/openapi.json" | jq .paths
```

| Method and path under /api | Purpose |
|---|---|
| POST /login, GET /me, POST /logout | Login with username and password, inspect identity, revoke session. |
| GET /audit, GET /operations | Admin only. Recent security and document events, queue counts, scanner status and free space. |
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
doc=$(curl -fsS -b "$jar" -H "$auth" "$base/documents?q=Cafe.pdf" | jq -r '.items[0].id')
record=$(curl -fsS -b "$jar" -H "$auth" "$base/documents/$doc" | jq '.record')
rid=$(echo "$record" | jq -r .id)
echo "$record" | jq '{revision,data} | .data.customer_name="Bright Co"' |
  curl -fsS -b "$jar" -X PUT -H "$auth" -H 'Content-Type: application/json' --data-binary @- "$base/records/$rid" | jq
```

Sign out after your requests.

```sh
curl -fsS -b "$jar" -H "$auth" -d '' "$base/logout"
```

## 4. Develop, test and reproduce the evaluation

Use Python 3.12, Node 22 or 24, npm, SQLite 3.38+ and Tesseract 5 with English data. On Debian or Ubuntu install tesseract-ocr, tesseract-ocr-eng, fonts-dejavu-core, curl, ffmpeg, chromium and Python venv support. Start from the repository root. Stop Compose first if using the same port.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
sh setup-model.sh
npm ci
npm run build
.venv/bin/python accounts.py set operator --role admin
sh local.sh
```

1. Open the same loopback address. Local mode stores files in data/ and starts one worker. Use Ctrl+C to stop it. Rerun npm run build after UI changes.
2. In a second terminal, run the automated tests and benchmark. Both use temporary databases and read the committed samples. The benchmark also generates a temporary 1,000-page digital PDF. Tests exercise authentication, OCR, parsing, comparison, correction conflicts, queue recovery, duplicates and corrupt inputs.

   ```sh
   .venv/bin/python -m pytest -q
   .venv/bin/python evaluate.py
   cat baseline.md
   ```

3. To reproduce the walkthrough safely, start a separate empty local instance in another terminal. Use only synthetic files in this instance.

   ```sh
   export DATA=$(mktemp -d)
   .venv/bin/python accounts.py set demo --role admin
   PORT=8091 sh local.sh
   ```

4. With that instance ready, run the following in the project folder. Set CHROMIUM to a different executable path if needed. The script records the real Chromium UI with explanatory captions, then converts the video to H.264. It overwrites walkthrough.mp4.

   ```sh
   npx playwright install ffmpeg
   read -rsp "Demo password " DEMO_PASSWORD
   export DEMO_PASSWORD
   CHROMIUM=/usr/bin/chromium npm test
   unset DEMO_PASSWORD
   ```

## 5. Input contract and limits

- Up to 20 files, 100 MiB per file and 201 MiB per full request including multipart overhead. Larger batches should be split. Filenames are limited to 200 characters. Oversized, empty or unsupported uploads reject the batch. Parse failures are isolated by file.
- PDF and image limit 3,000 pages or frames, 32 megapixels per image, 90 seconds per OCR operation. Page text with fewer than 16 alphanumeric characters triggers OCR. Mixed image and digital regions, skewed scans, handwriting and multiple invoices on a single page can be missed. A default page is a separate invoice. Combined mode is limited to 250,000 characters across one PDF. There is no automatic segmentation of arbitrary multi-invoice bundles.
- UTF-8 CSV, XLS and XLSX support key/value sheets and tabular exports. Prefer the headers shown in Orders.csv. Use a separate sheet for repeated invoice numbers belonging to different suppliers. Only cached Excel formula values are read. Recalculate and save externally if required. No macro execution. Limits include 50,000 rows, 256 columns per sheet, 128 MiB expanded XLSX and 5,000 ZIP entries.
- One document can contain 10,000 records or 50 million extracted characters. A record can contain 250,000 characters and 5,000 line items. Labels and values work best on one line. Text items use description, quantity, unit price and amount in that order. Missing labels can yield null and absent items yield an empty array. Very long lines require manual review.
- Validation expects ISO dates, three uppercase currency letters and nonnegative decimals with a period separator. Use separate currency fields. Tax is an amount. Discounts, credits, rounding policies and tax-inclusive pricing need business-specific rules. Duplicate flags identify repeated supplier and invoice pairs, including corroborating ledger entries. Retain both files for investigation.

## 6. Production deployment and benchmarks

Follow [Deployment.md](Deployment.md) in order for the TLS gateway, ClamAV, role provisioning, monitoring, backups, restore validation and retention. [Evaluation.md](Evaluation.md) includes measured results and reproduction commands. Local mode disables signature scanning unless CLAMD_HOST is configured. Enable the production overlay for real documents and complete the site checks first.

## 7. Review the assessment

- Read [Architecture.md](Architecture.md) and [schema.sql](schema.sql) for the design and persistence model.
- Use the [recorded walkthrough](walkthrough.mp4) and the sample workflow in section 2 to review the implemented features. Download the video from GitHub if it does not play inline.
- [Evaluation.md](Evaluation.md) reports the measured synthetic-data runs: 107/108 exact fields (99.1%) across labeled mixed formats, 28/28 tests passed, a 1,000-page digital PDF in 28.54 s, and a scanned 1,000-page PDF in 227.11 s. These are development test results and are not guarantees on unseen documents or other hardware.
- See [Reproduce.md](Reproduce.md) to repeat the evaluation and [AI.md](AI.md) for tool and model disclosure.

The repository is private; the reviewer must be granted access, or receive the authorized offline package. No publicly hosted environment is required to run the documented local demonstration. Do not use real financial data in the local HTTP demo. Production use requires the checks in [Deployment.md](Deployment.md).
