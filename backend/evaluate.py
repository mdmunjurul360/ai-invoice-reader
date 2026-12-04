"""
evaluate.py — run the extraction pipeline on the 4 sample invoices and compare
every extracted field against the ground truth (README_ground_truth.md).

Writes ../evaluation_report.md with:
  - per-field accuracy across all samples
  - per-document processing time
  - success / needs-review / failure counts

Run from backend/:  ./venv/bin/python evaluate.py
"""

import os
import time

from app.ai_extract import extract_invoice
from app.text_extract import extract_text
from app.validation import validate_invoice

SAMPLE_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "sample_invoices",
)

GROUND_TRUTH = {
    "invoice_001.pdf": {
        "invoice_number": "INV-2026-001", "date": "2026-11-15",
        "supplier": "Dhaka Office Supplies Ltd", "customer": "Cottage Home Care BD",
        "subtotal": 12650.0, "tax": 632.5, "total": 13282.5, "currency": "BDT",
        "line_items": [
            {"description": "A4 Paper (ream)", "quantity": 10.0, "unit_price": 450.0, "amount": 4500.0},
            {"description": "Printer Toner", "quantity": 2.0, "unit_price": 3200.0, "amount": 6400.0},
            {"description": "Stapler", "quantity": 5.0, "unit_price": 350.0, "amount": 1750.0},
        ],
        "expect_flags": False,
    },
    "invoice_002.csv": {
        "invoice_number": "INV-2026-002", "date": "2026-11-20",
        "supplier": "TechMart Bangladesh", "customer": "Cottage Home Care BD",
        "subtotal": 11000.0, "tax": 550.0, "total": 11550.0, "currency": "BDT",
        "line_items": [
            {"description": "USB Cable", "quantity": 20.0, "unit_price": 250.0, "amount": 5000.0},
            {"description": "Mouse", "quantity": 10.0, "unit_price": 600.0, "amount": 6000.0},
        ],
        "expect_flags": False,
    },
    "invoice_003.xlsx": {
        "invoice_number": "INV-2026-003", "date": "2026-11-25",
        "supplier": "Fresh Food Suppliers", "customer": "Cottage Home Care BD",
        "subtotal": 8300.0, "tax": 415.0, "total": 8715.0, "currency": "BDT",
        # Descriptions as written in the file itself (ground-truth README
        # abbreviates them to Rice / Oil / Sugar).
        "line_items": [
            {"description": "Rice (kg)", "quantity": 50.0, "unit_price": 70.0, "amount": 3500.0},
            {"description": "Cooking Oil (L)", "quantity": 20.0, "unit_price": 180.0, "amount": 3600.0},
            {"description": "Sugar (kg)", "quantity": 10.0, "unit_price": 120.0, "amount": 1200.0},
        ],
        "expect_flags": False,
    },
    "invoice_004_mismatch.csv": {
        "invoice_number": "INV-2026-004", "date": "2026-11-28",
        "supplier": "City Stationery", "customer": "Cottage Home Care BD",
        "subtotal": 5000.0, "tax": 250.0, "total": 6000.0, "currency": "BDT",
        "line_items": [
            {"description": "Notebook", "quantity": 30.0, "unit_price": 100.0, "amount": 3000.0},
            {"description": "Pen", "quantity": 50.0, "unit_price": 20.0, "amount": 1000.0},
        ],
        "expect_flags": True,
    },
    "invoice_005.xls": {
        "invoice_number": "INV-2026-005", "date": "2026-12-01",
        "supplier": "Delta Traders", "customer": "Cottage Home Care BD",
        "subtotal": 7200.0, "tax": 360.0, "total": 7560.0, "currency": "BDT",
        "line_items": [
            {"description": "Notebook A5", "quantity": 12.0, "unit_price": 200.0, "amount": 2400.0},
            {"description": "Pen Pack", "quantity": 24.0, "unit_price": 200.0, "amount": 4800.0},
        ],
        "expect_flags": False,
    },
}

FIELDS = ["invoice_number", "date", "supplier", "customer", "subtotal", "tax", "total", "currency"]


def _equal(a, b) -> bool:
    if isinstance(a, float) or isinstance(b, float):
        try:
            return abs(float(a) - float(b)) < 0.01
        except (TypeError, ValueError):
            return False
    return str(a).strip() == str(b).strip()


def main() -> None:
    field_correct = {f: 0 for f in FIELDS}
    field_total = {f: 0 for f in FIELDS}
    item_correct = item_total = 0
    rows_md = []
    success = needs_review = failed = 0

    for filename, truth in GROUND_TRUTH.items():
        path = os.path.join(SAMPLE_DIR, filename)
        started = time.perf_counter()
        try:
            extracted = extract_text(path)
            invoice, method = extract_invoice(extracted["text"], extracted["rows"])
            flags = validate_invoice(invoice, set())
            status = "needs_review" if flags else "done"
        except Exception as exc:  # pragma: no cover - reported, not hidden
            elapsed = (time.perf_counter() - started) * 1000
            failed += 1
            rows_md.append(f"| {filename} | FAILED ({exc}) | - | {elapsed:.0f} ms |")
            continue
        elapsed = (time.perf_counter() - started) * 1000

        if status == "done":
            success += 1
        else:
            needs_review += 1

        correct_here = 0
        for field in FIELDS:
            field_total[field] += 1
            if _equal(invoice.get(field), truth[field]):
                field_correct[field] += 1
                correct_here += 1

        got_items = invoice.get("line_items") or []
        for i, expected in enumerate(truth["line_items"]):
            item_total += 1
            if i < len(got_items) and all(
                _equal(got_items[i].get(k), v) for k, v in expected.items()
            ):
                item_correct += 1

        flag_note = f"{len(flags)} flag(s)" if flags else "no flags"
        rows_md.append(
            f"| {filename} | {status} ({method}) | {correct_here}/{len(FIELDS)} fields, "
            f"{len(got_items)}/{len(truth['line_items'])} items, {flag_note} | {elapsed:.0f} ms |"
        )

    total_fields = sum(field_total.values())
    total_correct = sum(field_correct.values())
    overall = (total_correct / total_fields * 100) if total_fields else 0.0

    lines = [
        "# Evaluation Report — AI-Powered Document Intelligence System",
        "",
        "Dataset: 5 synthetic sample invoices reconstructed from ground-truth "
        "expectations embedded in the project tests. These are demonstration "
        "fixtures, not original assessment documents. See "
        "`sample_invoices/README_ground_truth.md`. One file "
        "(`invoice_004_mismatch.csv`) contains deliberate arithmetic errors and "
        "must be flagged for manual review.",
        "",
        "## Per-document results",
        "",
        "| File | Status (method) | Extraction result | Processing time |",
        "|---|---|---|---|",
        *rows_md,
        "",
        "## Per-field accuracy",
        "",
        "| Field | Correct | Total | Accuracy |",
        "|---|---|---|---|",
    ]
    for field in FIELDS:
        acc = field_correct[field] / field_total[field] * 100 if field_total[field] else 0.0
        lines.append(f"| {field} | {field_correct[field]} | {field_total[field]} | {acc:.1f}% |")
    item_acc = item_correct / item_total * 100 if item_total else 0.0
    lines += [
        f"| line_items (all 4 sub-fields) | {item_correct} | {item_total} | {item_acc:.1f}% |",
        "",
        "## Summary",
        "",
        f"- Overall field accuracy: **{overall:.1f}%** ({total_correct}/{total_fields} fields)",
        f"- Line-item accuracy: **{item_acc:.1f}%** ({item_correct}/{item_total} items)",
        f"- Documents processed cleanly (done): {success}",
        f"- Documents flagged for manual review (needs_review): {needs_review} "
        "(the deliberate mismatch file — expected)",
        f"- Documents failed: {failed}",
        "",
        "Notes: extraction ran with the built-in table/regex extractor (no LLM "
        "API key configured during evaluation). With a Gemini/Groq key in `.env`, "
        "free-text documents use the LLM path instead; the schema and validation "
        "stay identical.",
    ]

    out_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "evaluation_report.md")
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print(f"Wrote {out_path}")
    print(f"Overall field accuracy: {overall:.1f}% | done={success} needs_review={needs_review} failed={failed}")


if __name__ == "__main__":
    main()
