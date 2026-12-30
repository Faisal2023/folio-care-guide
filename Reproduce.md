# Reproduce the evaluation

Use only synthetic fixtures and disposable project volumes. The load generator sends real requests, saves originals and creates audit records. Never point it at a live company workspace. Use Bash on Linux. Install the dependencies and model from section 4 of [README.md](README.md). Docker Compose 2.24.4+, jq, OpenSSL and a working ClamAV update path are required for HTTPS tests.

## 1. Automated suite and local benchmarks

```bash
export OMP_THREAD_LIMIT=1 TOKENIZERS_PARALLELISM=false OCR_THREADS=3
.venv/bin/python -m pytest -q
.venv/bin/python evaluate.py
.venv/bin/python scan_benchmark.py
```

- The suite creates isolated databases and reads samples/labels.json. It never needs a company login. The baseline runner creates baseline.md including the digital PDF run. Run .venv/bin/python fixtures.py only to deliberately regenerate the samples and label file.
- The OCR runner builds 1,000 unique invoice images in a temporary folder, verifies absence of extractable PDF text on every page and starts timing at the durable worker queue. It checks 9,000 fields and writes scan-results.json. Leave several minutes for CPU OCR. The output PDF is temporary.
- Run the walkthrough as described in README.md. The UI test needs an empty workspace and a disposable demo account.

## 2. Isolated HTTPS test stack

Create a new Compose project and a short-lived certificate for localhost. This trust configuration applies to the test clients only. Keep certificate verification on. Use a different port if 8443 is already in use. Open no external firewall ports.

```bash
set -euo pipefail
umask 077
export COMPOSE_PROJECT_NAME="folioqa$(date +%s)"
export COMPOSE_FILE=compose.yaml:production.yaml
export TLS_DIR=$(mktemp -d)
export TLS_BIND=127.0.0.1:8443
export FOLIO_ORIGIN=https://localhost:8443
export BENCH_CA="$TLS_DIR/fullchain.pem"
openssl req -x509 -newkey rsa:2048 -nodes -days 3 -subj /CN=localhost \
  -addext subjectAltName=DNS:localhost \
  -keyout "$TLS_DIR/privkey.pem" -out "$BENCH_CA"
docker compose config -q
docker compose build api
docker compose up -d --no-build --wait --wait-timeout 240
curl -fsS --cacert "$BENCH_CA" "$FOLIO_ORIGIN/health"
docker compose exec -T scanner clamdscan --version
```

If the registry or signature service uses an approved network CA, follow [Deployment.md](Deployment.md). Confirm that definitions are current before proceeding.

## 3. Provision eight synthetic accounts

The helper refuses to initialize an existing account database. Only these isolated benchmarks use a common ephemeral test password. Use a separate admin credential for checking the scanner.

```bash
export BENCH_PASSWORD=$(openssl rand -hex 24)
printf '%s\n' "$BENCH_PASSWORD" | docker compose exec -T api python qa_accounts.py create-test-only
docker compose exec api python accounts.py set qaadmin --role admin
export CHECK_USER=qaadmin
read -rsp "QA admin password " CHECK_PASSWORD
export CHECK_PASSWORD
.venv/bin/python verify_https.py
unset CHECK_PASSWORD
```

The smoke test submits the standard harmless EICAR diagnostic in memory alongside a clean CSV. It expects HTTP 422, no new records and a scanner event. Run it without concurrent writers so record counts remain stable. Inform the security team before performing an antivirus test in a monitored network.

## 4. Concurrent HTTP and full-path OCR runs

```bash
.venv/bin/python benchmark_http.py
cp load-results.json load-initial.json
.venv/bin/python benchmark_http.py
.venv/bin/python scan_https.py
```

1. Each load run starts eight clients, staggers sign-in to respect the password-verification concurrency cap, then releases the clients together. Every client cycles through six file types in offset order, uploads one file at a time, polls every 600 ms until terminal state, alternates keyword and semantic queries, then signs out. Eight jobs can be in flight. Per-user elapsed times include polling delay. The wall interval starts after sign-in and ends after the last search. Request counts include authentication. Unexpected HTTP errors, empty search results and timeouts stop the script. Check the completed count independently.
2. The original first and second runs were taken during development, with signature-age enforcement added between them. Rerunning today uses the shipped checks for both runs. The second run retains the first set of documents. JSON files contain unrounded timings and per-file outcomes. A repeat run overwrites local results.
3. The HTTPS scan runner generates another image-only file, starts a timer after login, uploads through the gateway, then polls every two seconds. It checks that 1,000 records need review and verifies five distributed records against their labels. It writes scan-https.json. To reuse the same generated test file across experiments, supply SCAN_FIXTURE pointing only to an identical 1,000-page fixture.
4. Check [Evaluation.md](Evaluation.md) against your fresh outputs. Timing varies with resource limits, parallel work, scanner updates and I/O. Run longer tests on target hardware before committing to throughput or latency objectives.

## 5. Close the lab

```bash
docker compose exec -T api python qa_accounts.py disable
docker compose exec -T api python accounts.py disable qaadmin
unset BENCH_PASSWORD CHECK_USER
docker compose down
```

The named volumes remain private for inspection. Retire them and the temporary TLS directory according to your test-data policy. Clear the Compose environment variables or start a new shell before operating another deployment.

## Optional full database check

On the isolated deployment after exactly one successful HTTPS scan and before shutdown, compare every stored record in document order. The extra read occurs outside the measured interval.

```sh
docker compose exec -T api python - <<'PY'
from store import db
from fixtures import label
import json
with db() as c:
    documents = c.execute("select id from documents where units=1000 and state='complete'").fetchall()
    assert len(documents) == 1
    rows = c.execute("select data from records where doc=? order by id", (documents[0][0],)).fetchall()
    assert len(rows) == 1000
    exact = sum(json.loads(row[0]) == label(i) for i, row in enumerate(rows))
    fields = sum(json.loads(row[0])[k] == v for i,row in enumerate(rows) for k,v in label(i).items())
    print(exact, "of 1000 exact records,", fields, "of 9000 exact fields")
PY
```
