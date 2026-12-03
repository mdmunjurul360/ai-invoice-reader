# Evaluation Report — AI-Powered Document Intelligence System

Dataset: 4 synthetic sample invoices reconstructed from ground-truth expectations embedded in the project tests. These are demonstration fixtures, not original assessment documents. See `sample_invoices/README_ground_truth.md`. One file (`invoice_004_mismatch.csv`) contains deliberate arithmetic errors and must be flagged for manual review.

## Per-document results

| File | Status (method) | Extraction result | Processing time |
|---|---|---|---|
| invoice_001.pdf | done (regex) | 8/8 fields, 3/3 items, no flags | 41 ms |
| invoice_002.csv | done (table) | 8/8 fields, 2/2 items, no flags | 41 ms |
| invoice_003.xlsx | done (table) | 8/8 fields, 3/3 items, no flags | 524 ms |
| invoice_004_mismatch.csv | needs_review (table) | 8/8 fields, 2/2 items, 2 flag(s) | 3 ms |

## Per-field accuracy

| Field | Correct | Total | Accuracy |
|---|---|---|---|
| invoice_number | 4 | 4 | 100.0% |
| date | 4 | 4 | 100.0% |
| supplier | 4 | 4 | 100.0% |
| customer | 4 | 4 | 100.0% |
| subtotal | 4 | 4 | 100.0% |
| tax | 4 | 4 | 100.0% |
| total | 4 | 4 | 100.0% |
| currency | 4 | 4 | 100.0% |
| line_items (all 4 sub-fields) | 10 | 10 | 100.0% |

## Summary

- Overall field accuracy: **100.0%** (32/32 fields)
- Line-item accuracy: **100.0%** (10/10 items)
- Documents processed cleanly (done): 3
- Documents flagged for manual review (needs_review): 1 (the deliberate mismatch file — expected)
- Documents failed: 0

Notes: extraction ran with the built-in table/regex extractor (no LLM API key configured during evaluation). With a Gemini/Groq key in `.env`, free-text documents use the LLM path instead; the schema and validation stay identical.
