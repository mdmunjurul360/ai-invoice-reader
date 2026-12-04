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
from datetime import date as _date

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

# Primary Gemini model (overridable via GEMINI_MODEL) and its fallback.
# gemini-2.0-flash was hardcoded before; if Google returns 404 / model-not-found
# for it, _extract_with_llm() retries with the fallback instead of silently
# dropping to regex.
GEMINI_MODEL_DEFAULT = "gemini-2.0-flash"
GEMINI_MODEL_FALLBACK = "gemini-2.5-flash"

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
For "customer", include both the person's name and the organisation when both
appear in the BILL TO block, joined with ", " (e.g. "Munjurul Islam, Care Guide BD").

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


# ------------------------------------------------------------------ dates
_MONTHS = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}
_MONTH_NAMES = "|".join(sorted(_MONTHS, key=len, reverse=True))

# One date token in any format we accept.
_DATE_TOKEN = (
    r"(?:\d{4}-\d{2}-\d{2}"  # 2026-12-04
    r"|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}"  # 04/12/2026, 04-12-2026 (day first)
    rf"|\d{{1,2}}\s+(?:{_MONTH_NAMES})\.?\s+\d{{4}}"  # 04 December 2026, 4 Dec 2026
    rf"|(?:{_MONTH_NAMES})\.?\s+\d{{1,2}},?\s+\d{{4}})"  # December 4, 2026
)


def _normalise_date_token(token: str) -> str | None:
    """Normalise one date token to YYYY-MM-DD, or None if not a real date."""
    token = token.strip().rstrip(".")
    # ISO
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", token)
    if m:
        try:
            return _date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError:
            return None
    # Numeric day-first: DD/MM/YYYY or DD-MM-YYYY
    m = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})", token)
    if m:
        day, month, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if year < 100:
            year += 2000
        try:
            return _date(year, month, day).isoformat()
        except ValueError:
            return None
    # "04 December 2026" / "4 Dec 2026"
    m = re.fullmatch(rf"(\d{{1,2}})\s+({_MONTH_NAMES})\.?\s+(\d{{4}})", token, flags=re.I)
    if m:
        try:
            return _date(int(m.group(3)), _MONTHS[m.group(2).lower()], int(m.group(1))).isoformat()
        except ValueError:
            return None
    # "December 4, 2026"
    m = re.fullmatch(rf"({_MONTH_NAMES})\.?\s+(\d{{1,2}}),?\s+(\d{{4}})", token, flags=re.I)
    if m:
        try:
            return _date(int(m.group(3)), _MONTHS[m.group(1).lower()], int(m.group(2))).isoformat()
        except ValueError:
            return None
    return None


def _extract_date(text: str) -> str | None:
    """Invoice date, normalised to YYYY-MM-DD.

    Priority: an explicit "Invoice Date:" label first, then any other
    "Date:" label, then the first date token in the text. A "Due Date:"
    is NEVER returned as the invoice date.
    """
    # 1) Explicit "Invoice Date:" label (may sit mid-line in a collapsed
    #    two-column layout, e.g. "Care Guide BD Invoice Date: 04 December 2026").
    m = re.search(rf"invoice\s*date\s*[:\-]?\s*({_DATE_TOKEN})", text, flags=re.I)
    if m:
        normalised = _normalise_date_token(m.group(1))
        if normalised:
            return normalised
    # 2) Any other "Date:" label that is not a due date.
    for m in re.finditer(rf"([A-Za-z ]*date)\s*[:\-]?\s*({_DATE_TOKEN})", text, flags=re.I):
        if "due" in m.group(1).lower():
            continue
        normalised = _normalise_date_token(m.group(2))
        if normalised:
            return normalised
    # 3) First date token anywhere, skipping tokens on a due-date line.
    for m in re.finditer(_DATE_TOKEN, text, flags=re.I):
        line_start = text.rfind("\n", 0, m.start()) + 1
        line_end = text.find("\n", m.start())
        line = text[line_start:line_end if line_end != -1 else len(text)].lower()
        if "due" in line and "date" in line:
            continue
        normalised = _normalise_date_token(m.group(0))
        if normalised:
            return normalised
    return None


def _strip_leading_row_number(desc: str) -> str:
    """Strip a leading table row number: "1 Wireless Keyboard" -> "Wireless Keyboard"."""
    return re.sub(r"^\d+[.)]?\s+", "", desc.strip())


def _clean_company_name(value: str | None) -> str | None:
    """Clean a supplier/customer company name; never return a Payment Method line."""
    if value is None:
        return None
    v = value.strip().strip(",")
    if not v or v.lower().startswith("payment method"):
        return None
    # Cut off anything after a phone/email label that leaked onto the same line.
    v = re.split(r"\s+(?:phone|email|account)\s*:", v, flags=re.I)[0].strip()
    # "Dhaka Tech Supplies Ltd. Dhaka, Bangladesh" -> keep up to "Ltd."
    # (the trailing period matters: "Ltd." is the company name as printed).
    m = re.search(r"^(.*?\bLtd\.)(?:\s|$)", v, flags=re.I)
    if m:
        v = m.group(1).strip()
    else:
        m = re.search(r"^(.*?\b(?:Limited|Inc\.|Co\.|Ltd))(?:\s|$)", v, flags=re.I)
        if m:
            v = m.group(1).strip()
    # Drop a trailing city/country that leaked in ("TechMart Bangladesh" is a
    # real name, so only drop it after a Ltd./Limited company name — handled above).
    if not v:
        return None
    return v


def _sanitise(data: dict) -> dict:
    """Keep only schema keys and coerce types. Anything unknown becomes null."""
    out = dict(EMPTY_SCHEMA)
    for key in ("invoice_number", "supplier", "customer", "currency"):
        v = data.get(key)
        out[key] = str(v).strip() if v not in (None, "") else None
    # Date: normalise textual dates ("04 December 2026") to YYYY-MM-DD when possible.
    raw_date = data.get("date")
    if raw_date not in (None, ""):
        raw_date = str(raw_date).strip()
        out["date"] = _normalise_date_token(raw_date) or raw_date
    else:
        out["date"] = None
    # Never let a "Payment Method: ..." line through as the supplier.
    if out["supplier"] and out["supplier"].lower().startswith("payment method"):
        out["supplier"] = None
    for key in ("subtotal", "tax", "total"):
        out[key] = _to_number(data.get(key))
    items = []
    for item in data.get("line_items") or []:
        if not isinstance(item, dict):
            continue
        desc = str(item.get("description") or "").strip()
        desc = _strip_leading_row_number(desc) if desc else desc
        items.append(
            {
                "description": desc or None,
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
def _parse_llm_json(raw: str) -> dict:
    """Parse LLM output, tolerating ```json fences, extra prose and whitespace."""
    s = raw.strip()
    # Strip a leading ```json / ``` fence and a trailing ``` fence.
    s = re.sub(r"^```(?:json|JSON)?[ \t]*\r?\n?", "", s)
    s = re.sub(r"[ \t]*```[ \t]*$", "", s)
    s = s.strip()
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        # Fall back to the first {...} block in the text.
        start, end = s.find("{"), s.rfind("}")
        if start != -1 and end > start:
            return json.loads(s[start:end + 1])
        raise


def _call_gemini(text: str, api_key: str, model: str | None = None) -> dict:
    # NOTE: use .replace(), never .format(), on LLM_PROMPT — the prompt itself
    # contains literal JSON braces, and .format() raises KeyError on them,
    # which used to kill every Gemini call before any HTTP request was made.
    model = model or os.environ.get("GEMINI_MODEL", "").strip() or GEMINI_MODEL_DEFAULT
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={api_key}"
    )
    resp = httpx.post(
        url,
        json={"contents": [{"parts": [{"text": LLM_PROMPT.replace("{text}", text[:12000])}]}]},
        timeout=60,
    )
    resp.raise_for_status()
    raw = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
    return _parse_llm_json(raw)


def _call_groq(text: str, api_key: str) -> dict:
    resp = httpx.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"},
        json={
            "model": "llama-3.3-70b-versatile",
            "messages": [{"role": "user", "content": LLM_PROMPT.replace("{text}", text[:12000])}],
            "response_format": {"type": "json_object"},
        },
        timeout=60,
    )
    resp.raise_for_status()
    return _parse_llm_json(resp.json()["choices"][0]["message"]["content"])


def _is_model_error(exc: Exception) -> bool:
    """True for 404 / model-not-found errors, where a fallback model is worth trying."""
    text = str(exc).lower()
    if isinstance(exc, httpx.HTTPStatusError) and exc.response is not None:
        if exc.response.status_code == 404:
            return True
    return "404" in text or "not_found" in text or "model not found" in text or (
        "model" in text and ("not supported" in text or "not available" in text or "unavailable" in text)
    )


def _extract_with_llm(text: str) -> dict | None:
    """Try Gemini then Groq if keys are configured. Returns None if no key / failure.

    LLM failures are LOGGED (print to stdout, "[llm] ..." prefix) instead of
    being swallowed silently, so a dead model is visible in the Railway logs.
    A failure never crashes the pipeline — the caller falls back to regex.
    """
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    groq_key = os.environ.get("GROQ_API_KEY", "").strip()
    if gemini_key:
        primary = os.environ.get("GEMINI_MODEL", "").strip() or GEMINI_MODEL_DEFAULT
        try:
            return _sanitise(_call_gemini(text, gemini_key, model=primary))
        except Exception as exc:  # noqa: BLE001 — log, then try fallback / Groq / regex
            print(f"[llm] Gemini failed (model={primary}): {exc}", flush=True)
            if _is_model_error(exc):
                fallback = GEMINI_MODEL_FALLBACK if primary != GEMINI_MODEL_FALLBACK else GEMINI_MODEL_DEFAULT
                try:
                    print(f"[llm] Gemini retrying with fallback model={fallback}", flush=True)
                    return _sanitise(_call_gemini(text, gemini_key, model=fallback))
                except Exception as exc2:  # noqa: BLE001
                    print(f"[llm] Gemini failed (model={fallback}): {exc2}", flush=True)
    if groq_key:
        try:
            return _sanitise(_call_groq(text, groq_key))
        except Exception as exc:  # noqa: BLE001
            print(f"[llm] Groq failed: {exc}", flush=True)
    return None


# --------------------------------------------------------------- 3) REGEX
def _search(pattern: str, text: str) -> str | None:
    m = re.search(pattern, text, flags=re.I | re.M)
    return m.group(1).strip() if m else None


def _extract_supplier(text: str) -> str | None:
    """Supplier, in priority order.

    (1) First line if it is a company name before "INVOICE"
        ("Dhaka Tech Supplies Ltd. INVOICE").
    (2) A line that is exactly "SUPPLIER" followed by a real company line.
    (3) A "Supplier:" label on the same line.
    Never returns a value starting with "Payment Method:" — the old regex
    matched "SUPPLIER" at the end of "PAYMENT DETAILS SUPPLIER" and then
    crossed the line break to grab "Payment Method: Bank transfer ...".
    """
    lines = [line.strip() for line in text.splitlines()]
    non_empty = [line for line in lines if line]

    # (1) First line: "<Company> INVOICE"
    if non_empty:
        first = non_empty[0]
        m = re.split(r"\bINVOICE\b", first, flags=re.I, maxsplit=1)
        if len(m) > 1:
            candidate = _clean_company_name(m[0])
            # A real company name: at least 2 words, or a Ltd/Limited/Co name.
            if candidate and (len(candidate.split()) >= 2 or re.search(r"\b(Ltd|Limited|Co|Inc)\b", candidate, flags=re.I)):
                return candidate

    # (2) A line that is exactly "SUPPLIER", next line is the company.
    for i, line in enumerate(lines):
        if line.upper() == "SUPPLIER":
            for nxt in lines[i + 1:]:
                if not nxt:
                    continue
                if nxt.lower().startswith("payment method"):
                    break
                candidate = _clean_company_name(nxt)
                if candidate and not re.match(r"^(phone|email|account|currency)\s*:", candidate, flags=re.I):
                    return candidate
                break

    # (3) "Supplier:" label — same line only ([ \t]*, never \s* across lines).
    m = re.search(r"supplier[ \t]*:[ \t]*(.+)", text, flags=re.I | re.M)
    if m:
        candidate = _clean_company_name(m.group(1))
        if candidate:
            return candidate
    return None


def _extract_customer(text: str) -> str | None:
    """Customer from a collapsed two-column "BILL TO INVOICE DETAILS" layout.

    Takes the name/org lines after BILL TO, stripping anything from
    "Invoice Number:" / "Invoice Date:" / "Due Date:" onwards on each line,
    skipping a bare "INVOICE DETAILS" line and stopping at an address line
    ("Dhaka, Bangladesh") or a due-date line.
    """
    lines = [line.strip() for line in text.splitlines()]
    for i, line in enumerate(lines):
        if not re.search(r"bill\s*to", line, flags=re.I):
            continue
        parts: list[str] = []
        # Anything after "BILL TO" on the same line (other than INVOICE DETAILS).
        after = re.split(r"bill\s*to", line, flags=re.I, maxsplit=1)[1]
        after = re.sub(r"^[:\- \t]*", "", after).strip()
        after = re.sub(r"(?i)^invoice\s*details\s*", "", after).strip()
        if after and after.lower() != "invoice details":
            parts.append(after)
        # Lines after BILL TO.
        for nxt in lines[i + 1:i + 5]:
            if not nxt:
                continue
            if re.match(r"(?i)due\s*date", nxt):
                break
            if re.match(r"(?i)currency\s*:", nxt):
                break
            # Strip "Invoice Number: ...", "Invoice Date: ...", "Due Date: ..." suffixes.
            cleaned = re.split(
                r"(?i)\s*(?:invoice\s*number|invoice\s*date|due\s*date)\s*[:\-]?\s*",
                nxt,
            )[0].strip()
            if not cleaned:
                continue
            if cleaned.lower() == "invoice details":
                continue
            # Address line, not a name/org: "Dhaka, Bangladesh".
            if re.fullmatch(r"[A-Za-z][A-Za-z .]+,\s*Bangladesh", cleaned, flags=re.I):
                break
            parts.append(cleaned)
            if len(parts) >= 2:
                break
        if parts:
            return ", ".join(parts)

    # Fallback: "Customer:" / "Buyer:" / "Bill To:" label on the same line.
    m = re.search(r"(?:customer|buyer|bill\s*to)[ \t]*:[ \t]*(.+)", text, flags=re.I | re.M)
    if m:
        candidate = m.group(1).strip()
        if candidate and candidate.lower() != "invoice details":
            return candidate
    return None


def _extract_with_regex(text: str) -> dict:
    data = dict(EMPTY_SCHEMA)
    data["invoice_number"] = _search(r"invoice\s*(?:no\.?|number|#)\s*[:\-]?\s*([A-Za-z0-9\-/]+)", text)
    data["date"] = _extract_date(text)
    data["supplier"] = _extract_supplier(text)
    data["customer"] = _extract_customer(text)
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
                    "description": _strip_leading_row_number(m.group(1).strip()),
                    "quantity": m.group(2),
                    "unit_price": m.group(3),
                    "amount": m.group(4),
                }
            )
    data["line_items"] = items
    return _sanitise(data)


# -------------------------------------------------------------- public API
def _prefer_fuller_customer(llm_customer: str | None, regex_customer: str | None) -> str | None:
    """If the regex customer strictly extends the LLM one (same start, plus an
    organisation the LLM dropped, e.g. "Munjurul Islam" -> "Munjurul Islam,
    Care Guide BD"), prefer the fuller regex value. Otherwise keep the LLM's."""
    if not llm_customer or not regex_customer:
        return llm_customer
    if len(regex_customer) > len(llm_customer) and regex_customer.startswith(llm_customer):
        return regex_customer
    return llm_customer


def extract_invoice(text: str, rows: list[dict] | None = None) -> tuple[dict, str]:
    """Returns (invoice_dict, method_name)."""
    if rows:
        table_result = _extract_from_rows(rows)
        if table_result is not None:
            return table_result, "table"

    llm_result = _extract_with_llm(text)
    if llm_result is not None:
        llm_result["customer"] = _prefer_fuller_customer(
            llm_result.get("customer"), _extract_customer(text)
        )
        return llm_result, "llm"

    return _extract_with_regex(text), "regex"
