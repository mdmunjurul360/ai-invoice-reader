"""
pipeline.py — the processing pipeline for one document:

    uploaded file
      -> text extraction      (pdfplumber / pandas / Tesseract OCR)
      -> invoice extraction   (table rules / LLM / regex fallback)
      -> validation           (flags only, numbers are never "fixed")
      -> save to SQLite       (documents + extractions + line_items)
      -> status: done | needs_review | failed

Runs in a FastAPI BackgroundTask so /upload returns immediately.
"""

import time

from . import db
from .ai_extract import extract_invoice
from .text_extract import extract_text
from .validation import validate_invoice


def process_document(doc_id: int) -> None:
    doc = db.get_document(doc_id)
    if doc is None:
        return

    started = time.perf_counter()
    db.update_document(doc_id, status="processing", error=None)
    try:
        extracted = extract_text(doc["file_path"])
        invoice, method = extract_invoice(extracted["text"], extracted["rows"])

        existing = db.existing_invoice_keys(exclude_doc_id=doc_id)
        flags = validate_invoice(invoice, existing)

        db.save_extraction(doc_id, invoice, method, flags)
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        db.update_document(
            doc_id,
            status="needs_review" if flags else "done",
            raw_text=extracted["text"],
            processing_ms=elapsed_ms,
        )
    except Exception as exc:  # corrupted file, OCR missing, etc. -> stored, not crashed
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        db.update_document(doc_id, status="failed", error=str(exc), processing_ms=elapsed_ms)
