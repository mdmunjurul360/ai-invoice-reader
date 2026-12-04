"""
validation.py — rule-based checks on an extracted invoice.

The validator NEVER changes numbers. It only produces human-readable flags;
any flag means the document needs manual review (status = needs_review).

Checks
------
1. Required fields present: invoice_number, date, supplier, customer, total.
2. Numeric sanity: amounts must be >= 0; quantity must be > 0.
3. Line arithmetic: quantity * unit_price should equal amount (per line).
4. Sum of line amounts should equal subtotal.
5. subtotal + tax should equal total.
6. Duplicate: same (invoice_number, supplier) already stored for another document.

Money comparisons use a small tolerance (1.0) to absorb rounding.
"""

TOLERANCE = 1.0
REQUIRED_FIELDS = ("invoice_number", "date", "supplier", "customer", "total")


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= TOLERANCE


def validate_invoice(data: dict, existing_keys: set[tuple[str, str]]) -> list[str]:
    flags: list[str] = []

    # 1) Required fields
    for field in REQUIRED_FIELDS:
        if data.get(field) in (None, ""):
            flags.append(f"Missing required field: {field}")

    # 2) Numeric sanity
    for field in ("subtotal", "tax", "total"):
        v = data.get(field)
        if v is not None and v < 0:
            flags.append(f"Negative value in {field}: {v}")

    items = data.get("line_items") or []
    if not items:
        flags.append("No line items found")

    # 3) Per-line arithmetic + quantity sanity
    for i, item in enumerate(items, start=1):
        qty, price, amount = item.get("quantity"), item.get("unit_price"), item.get("amount")
        if qty is not None and qty <= 0:
            flags.append(f"Line {i}: quantity must be positive (got {qty})")
        if None not in (qty, price, amount) and not _close(qty * price, amount):
            flags.append(
                f"Line {i} ({item.get('description')}): quantity x unit_price = {qty * price:.2f} "
                f"but amount = {amount:.2f}"
            )

    # 4) Sum of lines vs subtotal
    subtotal, tax, total = data.get("subtotal"), data.get("tax"), data.get("total")
    line_sum = sum(i["amount"] for i in items if i.get("amount") is not None)
    if items and subtotal is not None and not _close(line_sum, subtotal):
        flags.append(f"Line items sum to {line_sum:.2f} but subtotal is {subtotal:.2f}")

    # 5) subtotal + tax vs total (tax may legitimately be absent -> treat as 0 only if total == subtotal)
    if subtotal is not None and total is not None:
        expected = subtotal + (tax or 0.0)
        if not _close(expected, total):
            flags.append(f"subtotal + tax = {expected:.2f} but total is {total:.2f}")

    # 6) Duplicate detection
    key = (data.get("invoice_number"), data.get("supplier"))
    if key[0] and key in existing_keys:
        flags.append(f"Possible duplicate: invoice {key[0]} from {key[1]} already exists")

    return flags
