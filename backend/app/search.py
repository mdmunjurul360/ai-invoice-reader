"""
search.py — keyword search and semantic search over processed documents.

Keyword search: SQL LIKE over the raw extracted text and the structured fields.
Simple, exact, and fast enough at this scale.

Semantic search: TF-IDF vectors + cosine similarity (scikit-learn).
Honest note: this is a classic lexical-semantic method, not a neural embedding
model. It was chosen deliberately: sentence-transformers would need a ~100 MB
model download and a heavier runtime, while TF-IDF gives useful "documents
about the same topic" ranking with zero downloads and runs anywhere. The
interface (query -> ranked documents with scores) is identical, so swapping in
neural embeddings later is a one-function change.
"""

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from . import db


def _doc_summary(doc: dict) -> dict:
    ext = db.get_extraction(doc["id"]) or {}
    return {
        "id": doc["id"],
        "filename": doc["filename"],
        "status": doc["status"],
        "invoice_number": ext.get("invoice_number"),
        "supplier": ext.get("supplier"),
        "total": ext.get("total"),
        "currency": ext.get("currency"),
        "created_at": doc["created_at"],
    }


def keyword_search(query: str) -> list[dict]:
    q = f"%{query}%"
    conn = db.get_conn()
    rows = conn.execute(
        """
        SELECT DISTINCT d.* FROM documents d
        LEFT JOIN extractions e ON e.document_id = d.id
        WHERE d.raw_text LIKE ? OR e.invoice_number LIKE ? OR e.supplier LIKE ?
           OR e.customer LIKE ? OR d.filename LIKE ?
        ORDER BY d.id DESC
        """,
        (q, q, q, q, q),
    ).fetchall()
    conn.close()
    return [_doc_summary(dict(r)) for r in rows]


def semantic_search(query: str, top_k: int = 10) -> list[dict]:
    docs = [d for d in db.list_documents() if d.get("raw_text")]
    if not docs or not query.strip():
        return []

    corpus = [d["raw_text"] for d in docs] + [query]
    try:
        matrix = TfidfVectorizer(stop_words="english").fit_transform(corpus)
    except ValueError:  # empty vocabulary (e.g. only stop words)
        return []

    scores = cosine_similarity(matrix[-1], matrix[:-1]).flatten()
    ranked = sorted(zip(docs, scores), key=lambda pair: pair[1], reverse=True)

    results = []
    for doc, score in ranked[:top_k]:
        if score <= 0:
            continue
        summary = _doc_summary(doc)
        summary["score"] = round(float(score), 4)
        results.append(summary)
    return results
