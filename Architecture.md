# Folio architecture

```mermaid
flowchart LR
    UI["React review workspace"] -->|Same origin, Bearer token| API["FastAPI"]
    Client["Internal REST clients"] --> API
    API -->|Upload bytes under random ID| Disk[("Private files")]
    API -->|Queue, search, revisions| DB[("SQLite WAL")]
    DB -->|Atomic lease| W["Worker process"]
    Disk --> W
    W --> PDF["PyMuPDF page text"]
    W --> IMG["Pillow frames"]
    PDF -->|Sparse text| OCR["Tesseract OCR"]
    IMG --> OCR
    W --> Tab["CSV / openpyxl / xlrd"]
    PDF --> Extract["Field extraction"]
    Tab --> Extract
    OCR --> Extract
    Extract <-->|Label similarity| ML["Local MiniLM ONNX"]
    Extract --> Rules["Decimal rules and review flags"]
    Rules -->|Records and events| DB
    ML -->|Normalized embeddings| DB
    API <-->|Query vectors and corrections| ML
    API -->|Pair and file reconciliation| Rules
```

The queue is durable in the same database as the results. A short immediate transaction claims a document. Workers release the lock before parsing, use a random lease to fence stale writes and commit progress every 32 records or about one second while processing. A worker can reclaim a job after 300 seconds without a heartbeat. Three expired attempts terminate the job. Ordinary parser errors fail immediately. Retry starts over using the original file. Jobs with unreadable content do not expose partial results.

## Physical schema

[Executable DDL](schema.sql) runs idempotently at startup. Times are UTC. File extensions come from the stored name and objects use a generated UUID, never the submitted path.

```mermaid
erDiagram
  DOCUMENTS ||--o{ RECORDS : yields
  DOCUMENTS ||--o{ EVENTS : logs
  DOCUMENTS ||--o| COMBINED : configures
  DOCUMENTS {
    text id PK
    text name
    integer size
    text digest
    text created
    text state
    integer done
    integer units
    text error
    text lease
    integer heartbeat
    integer attempt
  }
  RECORDS {
    integer id PK
    text doc FK
    text source
    text raw
    text data
    text notes
    text errors
    text identity
    blob vector
    integer revision
  }
  EVENTS {
    integer id PK
    text doc FK
    text created
    text action
    text details
  }
  COMBINED {
    text doc PK,FK
  }
```

- A document moves through queued, processing and complete or failed. Review is calculated on read. Each record has raw text or normalized spreadsheet text, JSON fields, JSON errors and a 384-dimensional float32 embedding. The reviewed view checks other completed records for a normalized supplier and invoice number. Correcting either side updates duplicate status on the next read.
- Record IDs stay stable through corrections. Conditional updates on revision prevent overwriting concurrent edits. An event stores before and after JSON. The shared key cannot identify individual reviewers.
- Each page or TIFF frame normally yields one record. Combined PDF mode joins all pages before extraction. A spreadsheet with an invoice number header and other known columns groups rows by invoice number within each sheet. Other nonempty sheets become one record each. Source spreadsheets are preserved unchanged.
- Single-record verification compares each field, including ordered line items, with decimal and whitespace normalization. File reconciliation joins by supplier and invoice number, reports unmatched and repeated keys and avoids many-to-many guesses. Different supplier spellings require a manual pairing.
- Keyword queries scan filenames, extracted text and corrected JSON. Semantic search computes cosine similarity over stored vectors, returns the best record per file, then the best 100 files scoring at least 0.20. Only the leading 256 tokens of field values plus source context feed each embedding. Use keyword search for exact IDs and text late in a long record.

## Deployment boundary

FastAPI and Python keep the parsing, model and validation code in one language. Tesseract and a small quantized encoder run offline. SQLite WAL and local storage make a single-host install reproducible. Reads can overlap writes, but there is only one writer. Search uses exact scans and list counts are computed from live records. At larger scale, measure these costs before migration to PostgreSQL with indexed full text and pgvector, durable object storage, and a distributed queue with per-tenant quotas and idempotent writes. Do not share SQLite over a network filesystem.
