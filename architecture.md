# Architecture — Doc Intelligence System

## Overview

The browser UI is a React/Vite application that calls a FastAPI backend. The
backend accepts documents, processes each upload in a background task, validates
the extracted invoice fields, and stores the result and correction history in
SQLite.

```text
React + Vite
    │ HTTP / JSON, multipart file upload
    ▼
FastAPI (CORS enabled for demo)
    │ BackgroundTasks
    ▼
Processing pipeline
    ├── Text extraction
    │     ├── PDF: pdfplumber
    │     ├── CSV / XLSX / XLS: pandas + openpyxl
    │     └── Images: Pillow preprocessing + Tesseract OCR
    ├── Invoice extraction
    │     ├── Spreadsheet table rules
    │     ├── Gemini / Groq when configured
    │     └── Regex fallback
    ├── Validation: completeness, arithmetic, duplicate invoice checks
    └── SQLite persistence
          ├── documents
          ├── extractions
          ├── line_items
          └── corrections

FastAPI search endpoints ── keyword SQL search + TF-IDF cosine similarity
```

```mermaid
flowchart LR
    U[User — React + Vite] -->|multipart upload| API[FastAPI]
    API -->|BackgroundTasks| P[Processing pipeline]
    P --> T[Text extraction<br/>pdfplumber / pandas / Tesseract OCR]
    P --> E[Invoice extraction<br/>table rules / Gemini LLM / regex]
    P --> V[Validation<br/>missing fields, arithmetic, duplicates]
    P --> DB[(SQLite<br/>documents, extractions,<br/>line items, corrections)]
    API --> S[Search<br/>keyword LIKE + TF-IDF semantic]
    S --> DB
```

## Processing and status flow

1. `POST /upload` stores each supported file and creates a `documents` row in
   the `uploaded` state.
2. FastAPI schedules `process_document` as a background task and returns the
   upload result.
3. Text extraction reads the file. Image OCR needs the Tesseract executable;
   PDFs need an embedded text layer.
4. Extraction tries spreadsheet table rules first, then a configured LLM, and
   finally the deterministic regex fallback.
5. Validation records problems as flags. It does not silently change invoice
   amounts.
6. The document becomes `done`, `needs_review`, or `failed`. Processing errors
   are saved on the document.
7. Manual corrections are audited and trigger validation again.

## SQLite schema

| Table | Purpose | Relationship |
|---|---|---|
| `documents` | Original filename/path/type, processing status, error, raw text, elapsed time | Parent of `extractions` and `corrections` |
| `extractions` | Structured invoice fields, extraction method, and JSON validation flags | References `documents.id` |
| `line_items` | Description, quantity, unit price, and amount | References `extractions.id` |
| `corrections` | Audit history with field, old/new values, and timestamp | References `documents.id` |

Foreign-key enforcement is enabled for each SQLite connection. `DB_PATH` can
override the database file, and `UPLOAD_DIR` can override uploaded-file storage.

## Design decisions — why these alternatives

The assignment suggests PostgreSQL/MongoDB, Redis/BullMQ and a vector
database, and explicitly allows alternatives with an explanation. These are
the choices made here, and why:

- **SQLite instead of PostgreSQL / MongoDB.** The assessment workload is a
  handful of documents processed one at a time. SQLite is a single file built
  into Python, so the system runs anywhere with zero database-server setup,
  zero cost, and no extra service to keep alive on Railway. The schema
  (documents / extractions / line_items / corrections) maps 1:1 to
  PostgreSQL tables, so migrating later is a mechanical port, not a redesign.
  MongoDB would add a hosted cluster for a workload that is naturally
  relational (invoice + line items + audit trail). Trade-off, stated plainly:
  Railway's default filesystem is temporary, so SQLite data is lost on
  redeploy — acceptable for this demo, and the fix is a Railway volume or a
  move to PostgreSQL, not a code change.
- **FastAPI BackgroundTasks instead of Redis / BullMQ.** One worker process
  handles the expected load (seconds per document). BackgroundTasks gives
  true background processing — `/upload` returns immediately while OCR/AI
  work runs — with no Redis server to provision, pay for, or keep in sync
  between Railway and local development. If concurrent volume grew, the
  swap-in point is `process_document` in `pipeline.py`, which is already a
  standalone function that a queue worker could call unchanged.
- **TF-IDF + cosine similarity instead of a vector database.** Stated in
  `search.py`: a neural embedding model would need a ~100 MB download and a
  heavier runtime, while TF-IDF gives useful same-topic ranking with zero
  downloads. The search interface (query -> ranked documents with scores) is
  identical, so swapping in embeddings later is a one-function change.
  Keyword search is plain SQLite `LIKE` over the raw text and structured
  fields — exact, fast enough at this scale, and needs no extra index.

## Deployment and limitations

Railway starts the API with `backend/Procfile` and its injected `PORT`. The
Vercel frontend uses `VITE_API_URL` to find the API. CORS allows all origins for
this demo. Railway's default local filesystem is temporary, so SQLite data and
uploaded files can be lost when the service restarts or is redeployed. This is
acceptable for the assessment demo, not durable production storage.

Keyword search uses SQLite `LIKE`. Semantic search uses TF-IDF vectors and
cosine similarity, not a hosted embedding model.
