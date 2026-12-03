"""
main.py — FastAPI application: the REST API of the Document Intelligence System.

Endpoints
---------
GET  /                          health check
POST /upload                    upload 1..n files -> background processing
GET  /documents                 list all documents
GET  /documents/{id}            one document: status + extraction + corrections
POST /documents/{id}/correct    manual correction {field, value} (audited)
POST /documents/{id}/reprocess  run the pipeline again on the stored file
GET  /search?q=...              keyword search
GET  /search/semantic?q=...     TF-IDF semantic search

Run:  uvicorn app.main:app --reload --port 8000   (from the backend/ folder)
Docs: http://localhost:8000/docs
"""

import os
import uuid

from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from . import db, search
from .pipeline import process_document
from .text_extract import SUPPORTED_EXTENSIONS
from .validation import validate_invoice

load_dotenv()

UPLOAD_DIR = os.environ.get(
    "UPLOAD_DIR",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "uploads"),
)
os.makedirs(UPLOAD_DIR, exist_ok=True)

app = FastAPI(title="AI-Powered Document Intelligence System", version="1.0.0")

# The React frontend runs on a different port (5173) during development.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def _startup() -> None:
    db.init_db()


@app.get("/")
def health() -> dict:
    return {"status": "ok", "service": "document-intelligence"}


@app.post("/upload")
async def upload(files: list[UploadFile] = File(...), background: BackgroundTasks = None) -> dict:
    results = []
    for upload_file in files:
        ext = os.path.splitext(upload_file.filename or "")[1].lower()
        if ext not in SUPPORTED_EXTENSIONS:
            results.append(
                {"filename": upload_file.filename, "error": f"Unsupported file type '{ext}'"}
            )
            continue

        stored_name = f"{uuid.uuid4().hex}{ext}"
        stored_path = os.path.join(UPLOAD_DIR, stored_name)
        with open(stored_path, "wb") as fh:
            fh.write(await upload_file.read())

        doc_id = db.create_document(upload_file.filename, stored_path, ext.lstrip("."))
        background.add_task(process_document, doc_id)
        results.append({"id": doc_id, "filename": upload_file.filename, "status": "uploaded"})

    return {"documents": results}


@app.get("/documents")
def list_documents() -> list[dict]:
    docs = []
    for doc in db.list_documents():
        ext = db.get_extraction(doc["id"]) or {}
        docs.append(
            {
                "id": doc["id"],
                "filename": doc["filename"],
                "file_type": doc["file_type"],
                "status": doc["status"],
                "error": doc["error"],
                "processing_ms": doc["processing_ms"],
                "created_at": doc["created_at"],
                "invoice_number": ext.get("invoice_number"),
                "supplier": ext.get("supplier"),
                "total": ext.get("total"),
                "currency": ext.get("currency"),
                "validation_flags": ext.get("validation_flags", []),
            }
        )
    return docs


@app.get("/documents/{doc_id}")
def get_document(doc_id: int) -> dict:
    doc = db.get_document(doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return {
        "document": doc,
        "extraction": db.get_extraction(doc_id),
        "corrections": db.list_corrections(doc_id),
    }


class CorrectionRequest(BaseModel):
    field: str
    value: str | float | None


@app.post("/documents/{doc_id}/correct")
def correct_document(doc_id: int, body: CorrectionRequest) -> dict:
    doc = db.get_document(doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    ext = db.get_extraction(doc_id)
    if ext is None:
        raise HTTPException(status_code=400, detail="Document has no extraction yet")

    old_value = ext.get(body.field)
    try:
        db.update_extraction_field(doc_id, body.field, body.value)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.add_correction(doc_id, body.field, old_value, body.value)

    # Re-validate after the correction so flags/status stay truthful.
    updated = db.get_extraction(doc_id)
    flags = validate_invoice(updated, db.existing_invoice_keys(exclude_doc_id=doc_id))
    db.set_validation_flags(doc_id, flags)
    db.update_document(doc_id, status="needs_review" if flags else "done")

    return {"document": db.get_document(doc_id), "extraction": db.get_extraction(doc_id)}


@app.post("/documents/{doc_id}/reprocess")
def reprocess_document(doc_id: int, background: BackgroundTasks) -> dict:
    doc = db.get_document(doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Document not found")
    background.add_task(process_document, doc_id)
    return {"id": doc_id, "status": "reprocessing"}


@app.get("/search")
def keyword_search(q: str) -> list[dict]:
    return search.keyword_search(q)


@app.get("/search/semantic")
def semantic_search(q: str) -> list[dict]:
    return search.semantic_search(q)
