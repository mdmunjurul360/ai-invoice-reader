"""
db.py — SQLite database layer.

Why SQLite: it is a single-file database built into Python, so the whole
system runs anywhere with zero database server setup. Good enough for this
assessment scale, and the schema below maps 1:1 to PostgreSQL tables if the
system ever needs to scale.

Tables
------
documents   : one row per uploaded file (status, raw extracted text, timing)
extractions : one row per document with the structured invoice fields (JSON schema)
line_items  : the invoice rows belonging to an extraction
corrections : audit trail of every manual correction made from the frontend
"""

import json
import os
import sqlite3
from datetime import datetime, timezone

# DB file lives next to the backend folder unless DB_PATH overrides it.
DB_PATH = os.environ.get(
    "DB_PATH",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docintel.db"),
)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    """Create tables if they do not exist yet."""
    conn = get_conn()
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS documents (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            filename      TEXT NOT NULL,
            file_path     TEXT NOT NULL,
            file_type     TEXT NOT NULL,
            status        TEXT NOT NULL DEFAULT 'uploaded',
            error         TEXT,
            raw_text      TEXT,
            processing_ms INTEGER,
            created_at    TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS extractions (
            id                INTEGER PRIMARY KEY AUTOINCREMENT,
            document_id       INTEGER NOT NULL REFERENCES documents(id),
            invoice_number    TEXT,
            date              TEXT,
            supplier          TEXT,
            customer          TEXT,
            subtotal          REAL,
            tax               REAL,
            total             REAL,
            currency          TEXT,
            extraction_method TEXT,
            validation_flags  TEXT NOT NULL DEFAULT '[]',
            created_at        TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS line_items (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            extraction_id INTEGER NOT NULL REFERENCES extractions(id),
            description   TEXT,
            quantity      REAL,
            unit_price    REAL,
            amount        REAL
        );

        CREATE TABLE IF NOT EXISTS corrections (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            document_id INTEGER NOT NULL REFERENCES documents(id),
            field       TEXT NOT NULL,
            old_value   TEXT,
            new_value   TEXT,
            created_at  TEXT NOT NULL
        );
        """
    )
    conn.commit()
    conn.close()


# ---------------------------------------------------------------- documents
def create_document(filename: str, file_path: str, file_type: str) -> int:
    conn = get_conn()
    cur = conn.execute(
        "INSERT INTO documents (filename, file_path, file_type, status, created_at) VALUES (?, ?, ?, 'uploaded', ?)",
        (filename, file_path, file_type, now_iso()),
    )
    conn.commit()
    doc_id = cur.lastrowid
    conn.close()
    return doc_id


def update_document(doc_id: int, **fields) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k} = ?" for k in fields)
    conn = get_conn()
    conn.execute(f"UPDATE documents SET {cols} WHERE id = ?", (*fields.values(), doc_id))
    conn.commit()
    conn.close()


def get_document(doc_id: int) -> dict | None:
    conn = get_conn()
    row = conn.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
    conn.close()
    return dict(row) if row else None


def list_documents() -> list[dict]:
    conn = get_conn()
    rows = conn.execute("SELECT * FROM documents ORDER BY id DESC").fetchall()
    conn.close()
    return [dict(r) for r in rows]


# -------------------------------------------------------------- extractions
def save_extraction(doc_id: int, data: dict, method: str, flags: list[str]) -> int:
    """Replace any previous extraction for this document (used by reprocess)."""
    conn = get_conn()
    old = conn.execute("SELECT id FROM extractions WHERE document_id = ?", (doc_id,)).fetchone()
    if old:
        conn.execute("DELETE FROM line_items WHERE extraction_id = ?", (old["id"],))
        conn.execute("DELETE FROM extractions WHERE id = ?", (old["id"],))

    cur = conn.execute(
        """INSERT INTO extractions
           (document_id, invoice_number, date, supplier, customer, subtotal, tax,
            total, currency, extraction_method, validation_flags, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            doc_id,
            data.get("invoice_number"),
            data.get("date"),
            data.get("supplier"),
            data.get("customer"),
            data.get("subtotal"),
            data.get("tax"),
            data.get("total"),
            data.get("currency"),
            method,
            json.dumps(flags),
            now_iso(),
        ),
    )
    ext_id = cur.lastrowid
    for item in data.get("line_items") or []:
        conn.execute(
            "INSERT INTO line_items (extraction_id, description, quantity, unit_price, amount) VALUES (?, ?, ?, ?, ?)",
            (ext_id, item.get("description"), item.get("quantity"), item.get("unit_price"), item.get("amount")),
        )
    conn.commit()
    conn.close()
    return ext_id


def get_extraction(doc_id: int) -> dict | None:
    conn = get_conn()
    row = conn.execute("SELECT * FROM extractions WHERE document_id = ?", (doc_id,)).fetchone()
    if not row:
        conn.close()
        return None
    ext = dict(row)
    ext["validation_flags"] = json.loads(ext["validation_flags"] or "[]")
    items = conn.execute(
        "SELECT description, quantity, unit_price, amount FROM line_items WHERE extraction_id = ? ORDER BY id",
        (ext["id"],),
    ).fetchall()
    ext["line_items"] = [dict(i) for i in items]
    conn.close()
    return ext


def update_extraction_field(doc_id: int, field: str, value) -> None:
    allowed = {"invoice_number", "date", "supplier", "customer", "subtotal", "tax", "total", "currency"}
    if field not in allowed:
        raise ValueError(f"Field '{field}' cannot be corrected directly")
    conn = get_conn()
    conn.execute(f"UPDATE extractions SET {field} = ? WHERE document_id = ?", (value, doc_id))
    conn.commit()
    conn.close()


def set_validation_flags(doc_id: int, flags: list[str]) -> None:
    conn = get_conn()
    conn.execute(
        "UPDATE extractions SET validation_flags = ? WHERE document_id = ?",
        (json.dumps(flags), doc_id),
    )
    conn.commit()
    conn.close()


def existing_invoice_keys(exclude_doc_id: int) -> set[tuple[str, str]]:
    """(invoice_number, supplier) pairs already stored — used for duplicate detection."""
    conn = get_conn()
    rows = conn.execute(
        "SELECT invoice_number, supplier FROM extractions WHERE document_id != ? AND invoice_number IS NOT NULL",
        (exclude_doc_id,),
    ).fetchall()
    conn.close()
    return {(r["invoice_number"], r["supplier"]) for r in rows}


# -------------------------------------------------------------- corrections
def add_correction(doc_id: int, field: str, old_value, new_value) -> None:
    conn = get_conn()
    conn.execute(
        "INSERT INTO corrections (document_id, field, old_value, new_value, created_at) VALUES (?, ?, ?, ?, ?)",
        (doc_id, field, None if old_value is None else str(old_value),
         None if new_value is None else str(new_value), now_iso()),
    )
    conn.commit()
    conn.close()


def list_corrections(doc_id: int) -> list[dict]:
    conn = get_conn()
    rows = conn.execute(
        "SELECT * FROM corrections WHERE document_id = ? ORDER BY id", (doc_id,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]
