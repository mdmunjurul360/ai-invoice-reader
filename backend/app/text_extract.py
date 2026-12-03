"""
text_extract.py — turn an uploaded file into plain text (+ table rows when the
file is a spreadsheet).

Supported inputs (per task requirement):
  PDF          -> pdfplumber (reads the embedded text layer, all pages)
  XLSX / XLS   -> pandas + openpyxl (every sheet)
  CSV          -> pandas
  JPG/PNG/TIFF -> Tesseract OCR via pytesseract (needs the `tesseract` binary)

Returns a dict:
  {
    "text":  str,                 # everything as plain text (for search + regex/LLM)
    "rows":  list[dict] | None,   # spreadsheet rows if the file was tabular
    "method": str,                # which extractor was used
  }

Corrupted / unreadable files raise ValueError with a human-readable message;
the pipeline stores that message on the document instead of crashing.
"""

import os
import shutil

import pandas as pd
import pdfplumber

SUPPORTED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".tiff", ".tif", ".xlsx", ".xls", ".csv"}


def _extract_pdf(path: str) -> dict:
    pages_text = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            pages_text.append(page.extract_text() or "")
    text = "\n".join(pages_text).strip()
    if not text:
        # A scanned PDF has no text layer. We do not fake OCR here: the caller
        # gets a clear message so the document is flagged for manual review.
        raise ValueError(
            "PDF has no embedded text layer (likely a scanned image). "
            "Upload the page as JPG/PNG so OCR can read it."
        )
    return {"text": text, "rows": None, "method": "pdfplumber"}


def _extract_spreadsheet(path: str, ext: str) -> dict:
    if ext == ".csv":
        frames = {"csv": pd.read_csv(path, dtype=str, keep_default_na=False)}
    else:
        frames = pd.read_excel(path, sheet_name=None, dtype=str)  # all sheets
        frames = {name: df.fillna("") for name, df in frames.items()}

    all_rows: list[dict] = []
    text_parts: list[str] = []
    for sheet_name, df in frames.items():
        # Normalise column names: lowercase, strip spaces -> predictable keys.
        df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]
        rows = df.to_dict(orient="records")
        all_rows.extend(rows)
        text_parts.append(f"[Sheet: {sheet_name}]")
        # Render each row as one clean line ("Supplier Fresh Food Suppliers",
        # "Rice (kg) 50 70 3500") so key-value layout sheets — invoices laid
        # out like a printed form instead of a flat table — still parse.
        for row in rows:
            line = " ".join(str(v).strip() for v in row.values() if str(v).strip())
            if line:
                text_parts.append(line)

    return {"text": "\n".join(text_parts), "rows": all_rows, "method": "pandas"}


def _extract_image_ocr(path: str) -> dict:
    if shutil.which("tesseract") is None:
        raise ValueError(
            "OCR unavailable: the 'tesseract' binary is not installed on this "
            "machine. Install tesseract-ocr (see README) to process images."
        )
    import pytesseract
    from PIL import Image

    with Image.open(path) as img:
        # Light preprocessing: grayscale + 2x upscale noticeably improves
        # Tesseract accuracy on small / low-resolution invoice text.
        img = img.convert("L")
        img = img.resize((img.width * 2, img.height * 2))
        text = pytesseract.image_to_string(img)
    text = text.strip()
    if not text:
        raise ValueError("OCR produced no text — the image may be blank or too low quality.")
    return {"text": text, "rows": None, "method": "tesseract-ocr"}


def extract_text(path: str) -> dict:
    ext = os.path.splitext(path)[1].lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"Unsupported file type '{ext}'. Supported: {sorted(SUPPORTED_EXTENSIONS)}")
    try:
        if ext == ".pdf":
            return _extract_pdf(path)
        if ext in {".csv", ".xlsx", ".xls"}:
            return _extract_spreadsheet(path, ext)
        return _extract_image_ocr(path)
    except ValueError:
        raise
    except Exception as exc:  # corrupted file, wrong format, etc.
        raise ValueError(f"Could not read file ({type(exc).__name__}: {exc})") from exc
