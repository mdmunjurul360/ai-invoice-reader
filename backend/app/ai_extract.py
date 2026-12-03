"""
ai_extract.py — turn raw document text into the fixed invoice JSON schema.

Schema (every field may be null — missing values are NEVER invented):
{
  "invoice_number": str | null,
  "date":           str | null,          # YYYY-MM-DD when recognisable
  "supplier":       str | null,
  "customer":       str | null,
  "subtotal":       float | null,
  "tax":            float | null,
  "total":          float | null,
  "currency":       str | null,
  "line_items": [ {"description": str, "quantity": float|null,
                   "unit_price": float|null, "amount": float|null} ]
}

Three extraction strategies, in priority order:
  1. TABLE  — spreadsheet rows with recognisable columns (deterministic, exact).
  2. LLM    — Gemini or Groq API, ONLY when a key exists in .env. The model is
              asked for strict JSON; the response is sanitised against the schema.
  3. REGEX  — rule-based fallback so the system works end-to-end with no API key.
"""

import json
import os
import re

import httpx

EMPTY_SCHEMA = {
    "invoice_number": None,
    "date": None,
    "supplier": None,
    "customer": None,
    "subtotal": None,
    "tax": None,
    "total": None,
    "currency": None,
    "line_items": [],
}

# The exact prompt sent to the LLM (also documented in README as required by the task).
LLM_PROMPT = """You are an invoice data extraction engine. Read the document text below and
return ONLY a JSON object with exactly these keys:
{"invoice_number": string|null, "date": "YYYY-MM-DD"|null, "supplier": string|null,
 "customer": string|null, "subtotal": number|null, "tax": number|null,
 "total": number|null, "currency": string|null,
 "line_items": [{"description": string, "quantity": number|null,
                 "unit_price": number|null, "amount": number|null}]}
Rules: use null for anything not present in the text. Never guess or invent values.
Numbers must be plain numbers without currency symbols or commas.

DOCUMENT TEXT:
---
{text}
---"""


def _to_number(value) -> float | None:
    """Coerce '1,250.50' / 'BDT 500' / 500 -> 1250.5 / 500.0 / 500.0; else None."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    cleaned = re.sub(r"[^0-9.\-]", "", str(value).replace(",", ""))
    try:
        return float(cleaned) if cleaned not in {"", "-", "."} else None
    except ValueError:
        return None


def _sanitise(data: dict) -> dict:
    """Keep only schema keys and coerce types. Anything unknown becomes null."""
    out = dict(EMPTY_SCHEMA)
    for key in ("invoice_number", "date", "supplier", "customer", "currency"):
        v = data.get(key)
        out[key] = str(v).strip() if v not in (None, "") else None
    for key in ("subtotal", "tax", "total"):
        out[key] = _to_number(data.get(key))
    items = []
    for item in data.get("line_items") or []:
        if not isinstance(item, dict):
            continue
        items.append(
            {
                "description": str(item.get("description") or "").strip() or None,
                "quantity": _to_number(item.get("quantity")),
                "unit_price": _to_number(item.get("unit_price")),
                "amount": _to_number(item.get("amount")),
            }
        )
    out["line_items"] = items
    return out


# --------------------------------------------------------------- 1) TABLE
def _extract_from_rows(rows: list[dict]) -> dict | None:
    """Spreadsheet path: columns like invoice_no/date/supplier/item/qty/..."""
    if not rows:
        return None
    first = rows[0]
    # Accept a few common header spellings.
    def pick(row, *names):
        for n in names:
            if n in row and str(row[n]).strip() != "":
                return row[n]
        return None

    if pick(first, "invoice_no", "invoice_number") is None and pick(first, "total") is None:
        return None  # not recognisably an invoice table

    data = dict(EMPTY_SCHEMA)
    data["invoice_number"] = pick(first, "invoice_no", "invoice_number")
    data["date"] = pick(first, "date", "invoice_date")
    data["supplier"] = pick(first, "supplier", "vendor")
    data["customer"] = pick(first, "customer", "buyer", "bill_to")
    data["subtotal"] = pick(first, "subtotal", "sub_total")
    data["tax"] = pick(first, "tax", "vat")
    data["total"] = pick(first, "total", "grand_total")
    data["currency"] = pick(first, "currency")

    items = []
    for row in rows:
        desc = pick(row, "item", "description", "product")
        if desc is None:
            continue
        items.append(
            {
                "description": desc,
                "quantity": pick(row, "qty", "quantity"),
                "unit_price": pick(row, "unit_price", "price", "rate"),
                "amount": pick(row, "amount", "line_total"),
            }
        )
    data["line_items"] = items
    return _sanitise(data)


# ----------------------------------------------------------------- 2) LLM
def _call_gemini(text: str, api_key: str) -> dict:
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.0-flash:generateContent?key={api_key}"
    )
    resp = httpx.post(
        url,
        json={"contents": [{"parts": [{"text": LLM_PROMPT.format(text=text[:12000])}]}]},
        timeout=60,
    )
    resp.raise_for_status()
    raw = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
    return json.loads(re.sub(r"^```(json)?|```$", "", raw.strip(), flags=re.M))


def _call_groq(text: str, api_key: str) -> dict:
    resp = httpx.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"},
        json={
            "model": "llama-3.3-70b-versatile",
            "messages": [{"role": "user", "content": LLM_PROMPT.format(text=text[:12000])}],
            "response_format": {"type": "json_object"},
        },
        timeout=60,
    )
    resp.raise_for_status()
    return json.loads(resp.json()["choices"][0]["message"]["content"])


def _extract_with_llm(text: str) -> dict | None:
    """Try Gemini then Groq if keys are configured. Returns None if no key / failure."""
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    groq_key = os.environ.get("GROQ_API_KEY", "").strip()
    try:
        if gemini_key:
            return _sanitise(_call_gemini(text, gemini_key))
        if groq_key:
            return _sanitise(_call_groq(text, groq_key))
    except Exception:
        return None  # fall through to regex — system must never hard-fail on the LLM
    return None


# --------------------------------------------------------------- 3) REGEX
def _search(pattern: str, text: str) -> str | None:
    m = re.search(pattern, text, flags=re.I | re.M)
    return m.group(1).strip() if m else None


def _extract_with_regex(text: str) -> dict:
    data = dict(EMPTY_SCHEMA)
    data["invoice_number"] = _search(r"invoice\s*(?:no\.?|number|#)\s*[:\-]?\s*([A-Za-z0-9\-/]+)", text)
    data["date"] = _search(r"date\s*[:\-]?\s*(\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})", text)
    data["supplier"] = _search(r"supplier\s*[:\-]?\s*(.+)", text)
    data["customer"] = _search(r"(?:customer|bill\s*to|buyer)\s*[:\-]?\s*(.+)", text)
    data["subtotal"] = _search(r"subtotal\s*[:\-]?\s*([\d,]+\.?\d*)", text)
    data["tax"] = _search(r"(?:tax|vat)(?:\s*\([^)]*\))?\s*[:\-]?\s*([\d,]+\.?\d*)", text)
    # \b before "total" prevents matching the "total" inside "Subtotal".
    data["total"] = _search(r"\b(?:grand\s+)?total\s*[:\-]?\s*([\d,]+\.?\d*)", text)
    data["currency"] = _search(r"currency\s*[:\-]?\s*([A-Za-z]{3})", text)

    # Line items: "<description>  <qty>  <unit price>  <amount>" on one line.
    # pdfplumber collapses column spacing to single spaces, so \s+ (not \s{2,}).
    item_re = re.compile(r"^(.+?)\s+(\d+(?:\.\d+)?)\s+([\d,]+(?:\.\d+)?)\s+([\d,]+(?:\.\d+)?)\s*$")
    items = []
    for line in text.splitlines():
        m = item_re.match(line.strip())
        if m and not re.search(r"subtotal|total|tax", m.group(1), flags=re.I):
            items.append(
                {
                    "description": m.group(1).strip(),
                    "quantity": m.group(2),
                    "unit_price": m.group(3),
                    "amount": m.group(4),
                }
            )
    data["line_items"] = items
    return _sanitise(data)


# -------------------------------------------------------------- public API
def extract_invoice(text: str, rows: list[dict] | None = None) -> tuple[dict, str]:
    """Returns (invoice_dict, method_name)."""
    if rows:
        table_result = _extract_from_rows(rows)
        if table_result is not None:
            return table_result, "table"

    llm_result = _extract_with_llm(text)
    if llm_result is not None:
        return llm_result, "llm"

    return _extract_with_regex(text), "regex"
