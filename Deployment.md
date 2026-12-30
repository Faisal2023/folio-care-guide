# Production deployment and operations

This runbook targets a **single Linux host and one trusted organization**. All users see the same extracted records and search results. An administrator can inspect audit events. Operating-system access controls who can administer users. There is no public enrollment, email reset, MFA or tenant isolation. Integrate an organization-approved identity gateway if those features are required. Do not expose this system to anonymous internet traffic.

## 1. Prepare the host

1. Install supported Docker Engine and Compose **2.24.4 or later**. Use Bash, Git, curl, OpenSSL, jq and GnuPG. Use a patched x86-64 Linux host with cgroup limits enabled. Budget at least four cores, 12–16 GiB RAM and enough disk for originals, text, models, signatures, temporary uploads and backups. The default original-file quota is 50 GiB. Choose disk capacity independently of this limit.
2. Use encrypted storage for Docker's data root, temporary files and swap. Restrict host and Docker access. Place the service behind a private firewall. Allow outbound scanner signature updates from ClamAV. The OCR worker needs no network.
3. Obtain a certificate from a trusted CA. Put the full chain and matching private key in a dedicated directory outside the repository as fullchain.pem and privkey.pem. Limit access to the host operator and the gateway. Do not commit certificates, cookies, private keys, backups or real invoices.
4. Clone the Git bundle or extract the ZIP as in README.md. Run all commands from the project root. Export these variables in each operations shell, replacing the example values. The origin must match the browser origin exactly, including a nondefault port and no trailing slash. Set TLS_BIND to an approved private interface. The default is loopback.

```bash
export COMPOSE_PROJECT_NAME=folio
export COMPOSE_FILE=compose.yaml:production.yaml
export TLS_DIR=/etc/folio/tls
export FOLIO_ORIGIN=https://invoices.example.org
export TLS_BIND=10.0.0.20:443
docker compose config -q
docker compose config --services
```

Check that the services include gateway, scanner, api and worker. Only the gateway should publish a port. The production overlay removes the API's HTTP binding. Never start a production workspace using the base Compose file alone.

## 2. Deploy

1. For an upgrade, drain active jobs, stop the old services, snapshot the old volumes and test recovery first. Keep the previous image and Compose project name. The old shared key no longer grants access. Historical events receive the actor legacy. New user accounts live in a separate volume. Scan any older files before attaching the volume and review outstanding jobs before restarting. A new deployment starts empty.
2. Build and run the stack.

```bash
docker compose build api
docker compose up -d --no-build --wait --wait-timeout 240
docker compose ps
docker compose exec -T scanner clamdscan --version
curl -fsS "$FOLIO_ORIGIN/health"
curl -sS -o /dev/null -w '%{http_code}\n' "$FOLIO_ORIGIN/api/documents"
```

Expect healthy API and worker containers, a running gateway and scanner, a successful health response and HTTP 401 for anonymous document access. After recreating api independently, restart gateway to refresh the upstream address. For certificate rotation, update the two files, run docker compose exec gateway nginx -t and then docker compose exec gateway nginx -s reload. Monitor certificate expiry.

3. On a TLS-inspecting network use the BuildKit CA instructions in README.md. The scanner also needs the approved trust store at runtime. If needed add an override to the end of COMPOSE_FILE containing the following mount, then recreate the scanner. Do not turn off TLS verification.

```yaml
services:
  scanner:
    volumes:
      - /etc/ssl/certs/ca-certificates.crt:/etc/ssl/certs/ca-certificates.crt:ro
```

Use docker compose logs scanner to confirm FreshClam updates. If the signature version is stale, fix DNS, trust or egress, allow FreshClam to update, then run docker compose exec scanner clamdscan --reload and verify the version. The application refuses scans with an unreachable scanner, an unexpected response or definitions older than seven days. Alert earlier than that cutoff.

## 3. Create and manage accounts

Use unique usernames of 3–64 lowercase letters, digits, periods, underscores or hyphens beginning with a letter or digit. Use a password manager and a different 15–128 character password for each person. The CLI prompts twice without echoing.

```bash
docker compose exec api python accounts.py set operations --role admin
docker compose exec api python accounts.py set reviewer1 --role reviewer
docker compose exec api python accounts.py set analyst1 --role viewer
docker compose exec api python accounts.py list
```

| Permission | Viewer | Reviewer | Admin |
|---|---|---|---|
| Search, read extracted text and history, compare | Yes | Yes | Yes |
| Upload, download originals, correct and retry | No | Yes | Yes |
| Audit and operations API | No | No | Yes |
| Manage accounts | Host operator only | Host operator only | Host operator only |

- To reset a password, change a role or reactivate a user, repeat set with the intended role. All sessions for the account are revoked. Verify the username before replacing an existing account.
- To revoke access immediately, run docker compose exec api python accounts.py disable reviewer1 using the intended account name. Retain names for accountability. Do not reassign old names.
- Sign in at the configured origin. Sessions expire after 30 minutes of inactivity or eight hours total. Scheduled browser refreshes do not extend the idle timer. A login uses a unique opaque HttpOnly, Secure, SameSite=Strict cookie. Logout deletes the server session. Only the token digest is stored. Passwords use per-user random salts and scrypt with N=32768, r=8 and p=3.
- The API requires X-Folio-Request set to 1 for writes and rejects mismatched Origin headers. Never share the cookie jar or copy it into an issue. Login throttles count attempts including successful ones, eight per username per five minutes and 25 per source IP per minute. Three parallel scrypt operations are allowed. If many users share a proxy, validate these values and the proxy trust boundary before deployment.

## 4. Monitor and respond

1. Sign in as an admin using the README curl example with the HTTPS base. Inspect recent activity and operational status.

```bash
curl -fsS -b "$jar" "$FOLIO_ORIGIN/api/audit" | jq
curl -fsS -b "$jar" "$FOLIO_ORIGIN/api/operations" | jq
docker compose ps
docker compose logs --tail=80 api worker scanner
```

2. Connect the endpoints to the organization's monitoring system. Alert on expired leases, unexpected restarts, unhealthy workers, repeated failed logins, rejected uploads, sustained queue age, stale signatures, certificate expiry and low disk. The API health check does not prove OCR capacity. Verify the worker heartbeat and process a known sample after every release. The audit API returns the latest 500 security events and 500 document events. Host account actions use the actor host. Export audit events to protected external storage if immutable records are required.
3. The gateway permits 20 requests/s per IP with a burst of 60 and 40 connections. Per-account limits are 600 requests/minute, 120 uploaded files/minute and 2 GiB/hour. Observe HTTP 429 and use bounded backoff. HTTP 507 indicates storage pressure or quota. Monitor disk beyond the original-file quota. Gateway buffering and temporary files need space too.
4. Upload bytes stay outside the visible document collection until scanning succeeds. Invalid signatures or malware cause batch rejection. Scan failures return HTTP 503. The scanner timeout is 180 seconds per stream and the gateway allows 420 seconds for an upstream response. Split large batches if needed. Never bypass scanning after a timeout. Review and retry only after checking whether a request already committed. Originals are hash-checked before parsing, download and retry. Downloads and retries repeat malware screening.
5. One worker uses up to three concurrent OCR calls per PDF. Increase workers only after measuring memory and CPU. To run two workers, use docker compose up -d --no-build --scale worker=2. A single SQLite writer and linear search limit horizontal scale. Keep volumes on local disk. See Architecture.md for migration options.

## 5. Encrypted backup and recovery

Use Bash with pipefail and a verified public-key fingerprint belonging to the authorized backup recipient. Keep the recovery private key separate. The commands assume named Docker volumes and a prepared external encrypted backup directory. Record the release commit and volume names. Back up configuration and certificate material separately under your organization's secrets policy.

1. Drain work. Stop the gateway, API and workers before collecting both volumes. During maintenance use the same production Compose environment.

```bash
set -euo pipefail
umask 077
: "${BACKUP_RECIPIENT:?Set a verified GPG fingerprint}"
archive="/secure-backups/folio-$(date -u +%Y%m%dT%H%M%SZ).tar.gpg"
docker compose stop gateway worker api
docker compose run --rm --no-deps -T api python maintenance.py check
docker compose run --rm --no-deps -T api tar -C / -cf - data auth |
  gpg --encrypt --recipient "$BACKUP_RECIPIENT" --output "$archive"
docker compose up -d --no-build --wait --wait-timeout 240
```

2. If backup fails, keep the last verified backup. Inspect the cause and restart the stopped services when safe. Store encrypted copies separately and schedule recovery drills. Confirm the archive corresponds to the intended deployment before restoring.
3. Restore first to a new isolated project with empty volumes. Use a trusted archive only. Never extract over live data. restore-check verifies both SQLite databases and every source file digest, then revokes all restored sessions.

```bash
set -euo pipefail
restore_project="folio-restore-$(date +%s)"
gpg --decrypt "$archive" |
  docker compose -p "$restore_project" run --rm --no-deps -T api tar -C / --no-same-owner -xf -
docker compose -p "$restore_project" run --rm --no-deps -T api python maintenance.py restore-check
```

4. Compare the reported counts with the snapshot. Verify account disablements since the snapshot, test login and retrieval under an isolated origin, and record recovery time. Do not direct traffic to a restored instance until sign-off.
5. Obtain written retention and legal-hold rules. The example below previews completed and failed files older than 90 days by upload date. Choose the actual policy period. Run offline. When authorized, append --apply to this command to irreversibly delete matched originals, records, revisions and document events. The security audit and historical backups have separate retention requirements. Do not apply a global cutoff when any matching file is under legal hold.

```bash
docker compose run --rm --no-deps -T api python maintenance.py expire --days 90
```

## 6. Release gates

Before real finance traffic, verify effective resource enforcement on the target host, private network access, per-user roles and revocation, approved TLS, disk encryption, signature updates, monitoring and a successful backup restore. Review dependencies and licensing, including PyMuPDF. Run acceptance tests on independent supplier documents and measure production-like sustained and peak traffic against agreed latency and review thresholds. The bundled benchmarks cover a finite local workload. No company-specific approval or service-level guarantee is implied.
