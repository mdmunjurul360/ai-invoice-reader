# AI-Powered Document Intelligence System

Upload an invoice or document (PDF, JPG, PNG, TIFF, XLSX, XLS, CSV) and the
system reads it, extracts the invoice fields into structured JSON, validates
the numbers, stores everything in a database, and lets you search, review and
correct the results from a web UI.

Built for the Care Guide BD AI Engineer assessment task.

## What it does

```
Upload ──► Text extraction ──► Invoice extraction ──► Validation ──► SQLite DB
            (pdfplumber /       (table rules / LLM /    (flags only,     │
             pandas / OCR)       regex fallback)        never "fixes")  │
                                                                          ▼
                              React UI ◄── REST API ◄── keyword + semantic search
```

- **Text extraction** — `pdfplumber` for PDFs, `pandas`/`openpyxl` for
  Excel/CSV (all sheets), **Tesseract OCR** for images (JPG/PNG/TIFF) with
  light preprocessing (grayscale + 2× upscale).
- **Invoice extraction** into a fixed JSON schema:
  `invoice_number, date, supplier, customer, subtotal, tax, total, currency,
  line_items[{description, quantity, unit_price, amount}]`.
  Missing values stay `null` — the system never invents data.
  Three strategies, in order:
  1. **Table rules** for spreadsheets with recognisable columns (exact).
  2. **LLM API** (Gemini or Groq) when a key is set in `.env` — the model
     returns strict JSON, which is sanitised against the schema.
  3. **Regex fallback** so the system works end-to-end with no API key.
- **Validation** — missing required fields, negative/non-numeric amounts,
  per-line `qty × unit_price ≠ amount`, line-sum vs subtotal, `subtotal + tax
  ≠ total`, and duplicate invoices (same number + supplier). Any problem sets
  the document to `needs_review` with human-readable flags. Numbers are never
  silently changed.
- **Storage & search** — SQLite tables for documents, extractions, line items
  and an audit trail of manual corrections. SQLite was chosen over
  PostgreSQL/MongoDB for zero-setup assessment scale (the schema maps 1:1 to
  PostgreSQL); the full reasoning, including the Railway redeploy trade-off,
  is in `architecture.md` ("Design decisions"). Keyword search (SQL `LIKE`) plus
  **semantic search** using TF-IDF vectors + cosine similarity (see the honest
  note in `architecture.md`).
- **Frontend** — React (Vite): multi-file upload with live status, document
  list, detail view with editable fields (corrections are audited), validation
  flags, line items, raw text, and keyword/semantic search.

## Setup

### Prerequisites
- Python 3.10+
- Node.js 18+
- Tesseract OCR binary (only needed for image files):
  - Ubuntu/Debian: `sudo apt install tesseract-ocr`
  - macOS: `brew install tesseract`
  - Windows: install from the UB-Mannheim Tesseract builds and add to PATH.

### Backend
```bash
cd backend
python -m venv venv
# Windows: venv\Scripts\activate   |   Linux/macOS: source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # optional: add GEMINI_API_KEY or GROQ_API_KEY
uvicorn app.main:app --reload --port 8000
```
API docs (Swagger): http://localhost:8000/docs

### Frontend
```bash
cd frontend
npm install
npm run dev        # http://localhost:5173
```
Production build: `npm run build` (output in `frontend/dist/`).

## Deployment

### Backend (Railway)

Set the Railway service root directory to `backend/`; the `Procfile` there
starts the API on Railway's `$PORT`. Set `GEMINI_API_KEY` in Railway's service
variables only if LLM extraction is needed.

Railway's local filesystem is temporary. SQLite data and uploaded files are
stored on that filesystem, so they can be lost when the service restarts or is
redeployed. This is acceptable for the assessment demo; use persistent storage
before relying on the service for real documents.

### Frontend (Vercel)

Set the Vercel project root directory to `frontend/`, build command to
`npm run build`, and output directory to `dist`. Set `VITE_API_URL` in the
Vercel project environment variables to the deployed Railway backend URL.
The backend currently allows requests from any origin for this demo.

## API

| Method | Endpoint | Description |
|---|---|---|
| GET | `/` | Health check |
| POST | `/upload` | Upload 1..n files (`files` form field); processing runs in the background |
| GET | `/documents` | List documents with status + key fields |
| GET | `/documents/{id}` | Status, extraction, line items, corrections, raw text |
| POST | `/documents/{id}/correct` | Manual correction `{field, value}` (audited, re-validated) |
| POST | `/documents/{id}/reprocess` | Run the pipeline again on the stored file |
| GET | `/search?q=` | Keyword search over text + fields |
| GET | `/search/semantic?q=` | TF-IDF semantic search with scores |

Document status flow: `uploaded → processing → done | needs_review | failed`.
A `failed` document stores the exact error (e.g. corrupted file, missing OCR
binary) instead of crashing the pipeline.

## Tests & evaluation

The four included invoices are synthetic fixtures reconstructed from the
ground-truth expectations in the tests because the original assessment sample
files were not present in the workspace. They verify the extraction and
validation paths, but do not replace evaluation on the original documents.
See `sample_invoices/README_ground_truth.md`.

```bash
cd backend
./venv/bin/python -m pytest tests/ -v   # 8 tests, all sample invoices
./venv/bin/python evaluate.py           # writes ../evaluation_report.md
```

Evaluation on the 5 synthetic sample invoices (one with deliberate arithmetic
errors): **100% field accuracy (40/40), 100% line-item accuracy (12/12),
4 done / 1 needs_review (the mismatch file, as expected) / 0 failed.**
Full numbers: `evaluation_report.md`.

## AI prompts used + AI-use disclosure

The only prompt sent to an LLM at runtime is the extraction prompt in
`backend/app/ai_extract.py` (`LLM_PROMPT`): it asks the model to return strict
JSON with the exact schema keys, `null` for anything absent, and plain numbers
without symbols. The response is sanitised in code (unknown keys dropped,
types coerced), so a hallucinating model cannot inject extra fields.

Disclosure: this project was developed with AI assistance (Muse) for code
generation and documentation, as permitted by the task ("AI prompts + AI-use
disclosure" deliverable). The design decisions — schema, validation rules,
fallback strategy, and the choice of TF-IDF over neural embeddings — are
documented in `architecture.md`. No model was trained; OCR is the ready-made
Tesseract engine and extraction uses either deterministic rules or a hosted
LLM API.

## Project structure

```
careguide-doc-intelligence/
├── backend/
│   ├── app/
│   │   ├── main.py          FastAPI endpoints
│   │   ├── pipeline.py      upload → extract → validate → store
│   │   ├── text_extract.py  PDF / spreadsheet / OCR readers
│   │   ├── ai_extract.py    table rules / LLM / regex invoice extraction
│   │   ├── validation.py    arithmetic + completeness checks
│   │   ├── search.py        keyword + TF-IDF semantic search
│   │   └── db.py            SQLite layer
│   ├── tests/               pytest end-to-end tests
│   ├── evaluate.py          accuracy report generator
│   ├── requirements.txt
│   └── .env.example
├── frontend/                React + Vite UI
├── sample_invoices/         Synthetic test fixtures, not original documents
├── architecture.md
├── evaluation_report.md
└── README.md
```
