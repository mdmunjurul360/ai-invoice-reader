# Synthetic sample invoice ground truth

These fixtures were reconstructed from expected values already embedded in
`backend/tests/test_pipeline.py` and `backend/evaluate.py`, because the original
assessment sample files were not present in the workspace. They are synthetic
demonstration inputs, not copies of the original assessment documents.

| File | Invoice | Supplier | Subtotal | Tax | Total | Expected status |
|---|---|---|---:|---:|---:|---|
| `invoice_001.pdf` | INV-2026-001 | Dhaka Office Supplies Ltd | 12650.00 | 632.50 | 13282.50 | `done` |
| `invoice_002.csv` | INV-2026-002 | TechMart Bangladesh | 11000.00 | 550.00 | 11550.00 | `done` |
| `invoice_003.xlsx` | INV-2026-003 | Fresh Food Suppliers | 8300.00 | 415.00 | 8715.00 | `done` |
| `invoice_004_mismatch.csv` | INV-2026-004 | City Stationery | 5000.00 | 250.00 | 6000.00 | `needs_review` |
| `invoice_005.xls` | INV-2026-005 | Delta Traders | 7200.00 | 360.00 | 7560.00 | `done` |

The fourth invoice intentionally has line items totaling 4000.00, not its stated
subtotal of 5000.00, and a total of 6000.00, not subtotal plus tax (5250.00). It
should therefore receive validation flags.

Expected line items:

- `invoice_001.pdf`: A4 Paper (ream), 10 × 450 = 4500; Printer Toner,
  2 × 3200 = 6400; Stapler, 5 × 350 = 1750.
- `invoice_002.csv`: USB Cable, 20 × 250 = 5000; Mouse, 10 × 600 = 6000.
- `invoice_003.xlsx`: Rice (kg), 50 × 70 = 3500; Cooking Oil (L),
  20 × 180 = 3600; Sugar (kg), 10 × 120 = 1200.
- `invoice_004_mismatch.csv`: Notebook, 30 × 100 = 3000; Pen,
  50 × 20 = 1000.
- `invoice_005.xls`: Notebook A5, 12 × 200 = 2400; Pen Pack,
  24 × 200 = 4800. Old `.xls` (BIFF) format, to prove the `xlrd`
  dependency path works.
