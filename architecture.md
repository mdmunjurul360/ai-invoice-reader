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

## Deployment and limitations

Railway starts the API with `backend/Procfile` and its injected `PORT`. The
Vercel frontend uses `VITE_API_URL` to find the API. CORS allows all origins for
this demo. Railway's default local filesystem is temporary, so SQLite data and
uploaded files can be lost when the service restarts or is redeployed. This is
acceptable for the assessment demo, not durable production storage.

Keyword search uses SQLite `LIKE`. Semantic search uses TF-IDF vectors and
cosine similarity, not a hosted embedding model.
