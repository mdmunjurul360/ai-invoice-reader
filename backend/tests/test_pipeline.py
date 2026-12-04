"""
End-to-end tests using the 4 synthetic sample invoices and their ground truth
(see sample_invoices/README_ground_truth.md).

Run from backend/:  ./venv/bin/python -m pytest tests/ -v
"""

import os
import time

from fastapi.testclient import TestClient

from app.main import app
from tests.conftest import SAMPLE_DIR

client = TestClient(app)

GROUND_TRUTH = {
    "invoice_001.pdf": {
        "invoice_number": "INV-2026-001", "date": "2026-11-15",
        "supplier": "Dhaka Office Supplies Ltd", "customer": "Cottage Home Care BD",
        "subtotal": 12650.0, "tax": 632.5, "total": 13282.5, "currency": "BDT",
        "items": 3, "expect_flags": False,
    },
    "invoice_002.csv": {
        "invoice_number": "INV-2026-002", "date": "2026-11-20",
        "supplier": "TechMart Bangladesh", "customer": "Cottage Home Care BD",
        "subtotal": 11000.0, "tax": 550.0, "total": 11550.0, "currency": "BDT",
        "items": 2, "expect_flags": False,
    },
    "invoice_003.xlsx": {
        "invoice_number": "INV-2026-003", "date": "2026-11-25",
        "supplier": "Fresh Food Suppliers", "customer": "Cottage Home Care BD",
        "subtotal": 8300.0, "tax": 415.0, "total": 8715.0, "currency": "BDT",
        "items": 3, "expect_flags": False,
    },
    "invoice_004_mismatch.csv": {
        "invoice_number": "INV-2026-004", "date": "2026-11-28",
        "supplier": "City Stationery", "customer": "Cottage Home Care BD",
        "subtotal": 5000.0, "tax": 250.0, "total": 6000.0, "currency": "BDT",
        "items": 2, "expect_flags": True,  # deliberate arithmetic mismatch
    },
    "invoice_005.xls": {
        "invoice_number": "INV-2026-005", "date": "2026-12-01",
        "supplier": "Delta Traders", "customer": "Cottage Home Care BD",
        "subtotal": 7200.0, "tax": 360.0, "total": 7560.0, "currency": "BDT",
        "items": 2, "expect_flags": False,  # old .xls (BIFF) format, needs xlrd
    },
}

_uploaded_ids: dict[str, int] = {}


def _upload(filename: str) -> int:
    path = os.path.join(SAMPLE_DIR, filename)
    with open(path, "rb") as fh:
        resp = client.post("/upload", files={"files": (filename, fh, "application/octet-stream")})
    assert resp.status_code == 200, resp.text
    doc_id = resp.json()["documents"][0]["id"]
    _uploaded_ids[filename] = doc_id
    return doc_id


def _wait_done(doc_id: int) -> dict:
    for _ in range(50):
        data = client.get(f"/documents/{doc_id}").json()
        if data["document"]["status"] in {"done", "needs_review", "failed"}:
            return data
        time.sleep(0.2)
    raise AssertionError(f"Document {doc_id} never finished processing")


def test_health():
    assert client.get("/").json()["status"] == "ok"


def test_all_samples_extract_correctly():
    for filename, truth in GROUND_TRUTH.items():
        doc_id = _upload(filename)
        data = _wait_done(doc_id)
        doc, ext = data["document"], data["extraction"]

        assert doc["status"] != "failed", f"{filename} failed: {doc['error']}"
        assert ext is not None, f"{filename}: no extraction stored"

        for field in ("invoice_number", "date", "supplier", "customer", "currency"):
            assert ext[field] == truth[field], f"{filename}.{field}: {ext[field]!r} != {truth[field]!r}"
        for field in ("subtotal", "tax", "total"):
            assert ext[field] == truth[field], f"{filename}.{field}: {ext[field]!r} != {truth[field]!r}"
        assert len(ext["line_items"]) == truth["items"], f"{filename}: wrong line item count"

        if truth["expect_flags"]:
            assert doc["status"] == "needs_review", f"{filename} should need review"
            assert ext["validation_flags"], f"{filename} should have validation flags"
        else:
            assert doc["status"] == "done", f"{filename} flags: {ext['validation_flags']}"
            assert ext["validation_flags"] == []


def test_mismatch_file_is_flagged_with_arithmetic_errors():
    doc_id = _uploaded_ids["invoice_004_mismatch.csv"]
    ext = client.get(f"/documents/{doc_id}").json()["extraction"]
    joined = " | ".join(ext["validation_flags"])
    assert "subtotal" in joined and "total" in joined


def test_keyword_search_finds_document():
    results = client.get("/search", params={"q": "TechMart"}).json()
    assert any(r["invoice_number"] == "INV-2026-002" for r in results)


def test_semantic_search_returns_ranked_results():
    results = client.get("/search/semantic", params={"q": "office paper and toner supplies"}).json()
    assert results, "semantic search returned nothing"
    assert results[0]["score"] > 0


def test_manual_correction_is_stored_and_audited():
    doc_id = _uploaded_ids["invoice_001.pdf"]
    resp = client.post(f"/documents/{doc_id}/correct", json={"field": "customer", "value": "Cottage Home Care BD (HQ)"})
    assert resp.status_code == 200
    data = client.get(f"/documents/{doc_id}").json()
    assert data["extraction"]["customer"] == "Cottage Home Care BD (HQ)"
    assert any(c["field"] == "customer" for c in data["corrections"])


def test_unsupported_file_type_is_rejected():
    resp = client.post("/upload", files={"files": ("notes.txt", b"hello", "text/plain")})
    assert resp.status_code == 200
    assert "error" in resp.json()["documents"][0]


def test_corrupted_file_is_marked_failed_with_error():
    resp = client.post(
        "/upload",
        files={"files": ("broken.pdf", b"this is not a pdf at all", "application/pdf")},
    )
    assert resp.status_code == 200
    doc_id = resp.json()["documents"][0]["id"]
    data = _wait_done(doc_id)
    assert data["document"]["status"] == "failed", data["document"]
    assert data["document"]["error"], "failed document must store the error message"
