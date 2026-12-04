# Evaluation Report — AI-Powered Document Intelligence System

Dataset: 5 synthetic sample invoices reconstructed from ground-truth expectations embedded in the project tests. These are demonstration fixtures, not original assessment documents. See `sample_invoices/README_ground_truth.md`. One file (`invoice_004_mismatch.csv`) contains deliberate arithmetic errors and must be flagged for manual review.

## Per-document results

| File | Status (method) | Extraction result | Processing time |
|---|---|---|---|
| invoice_001.pdf | done (regex) | 8/8 fields, 3/3 items, no flags | 17 ms |
| invoice_002.csv | done (table) | 8/8 fields, 2/2 items, no flags | 4 ms |
| invoice_003.xlsx | done (table) | 8/8 fields, 3/3 items, no flags | 145 ms |
| invoice_004_mismatch.csv | needs_review (table) | 8/8 fields, 2/2 items, 2 flag(s) | 3 ms |
| invoice_005.xls | done (table) | 8/8 fields, 2/2 items, no flags | 12 ms |

## Per-field accuracy

| Field | Correct | Total | Accuracy |
|---|---|---|---|
| invoice_number | 5 | 5 | 100.0% |
| date | 5 | 5 | 100.0% |
| supplier | 5 | 5 | 100.0% |
| customer | 5 | 5 | 100.0% |
| subtotal | 5 | 5 | 100.0% |
| tax | 5 | 5 | 100.0% |
| total | 5 | 5 | 100.0% |
| currency | 5 | 5 | 100.0% |
| line_items (all 4 sub-fields) | 12 | 12 | 100.0% |

## Summary

- Overall field accuracy: **100.0%** (40/40 fields)
- Line-item accuracy: **100.0%** (12/12 items)
- Documents processed cleanly (done): 4
- Documents flagged for manual review (needs_review): 1 (the deliberate mismatch file — expected)
- Documents failed: 0

Notes: extraction ran with the built-in table/regex extractor (no LLM API key configured during evaluation). With a Gemini/Groq key in `.env`, free-text documents use the LLM path instead; the schema and validation stay identical.
