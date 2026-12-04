import { useCallback, useEffect, useRef, useState } from "react";
import {
  correctField,
  getDocument,
  listDocuments,
  reprocess,
  searchKeyword,
  searchSemantic,
  uploadFiles,
} from "./api.js";

const EDITABLE_FIELDS = [
  "invoice_number",
  "date",
  "supplier",
  "customer",
  "subtotal",
  "tax",
  "total",
  "currency",
];

function StatusBadge({ status }) {
  return <span className={`badge badge-${status}`}>{status}</span>;
}

export default function App() {
  const [documents, setDocuments] = useState([]);
  const [selected, setSelected] = useState(null); // full detail of one document
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState("");
  const [query, setQuery] = useState("");
  const [semantic, setSemantic] = useState(false);
  const [searchResults, setSearchResults] = useState(null);
  const fileInput = useRef(null);

  const refresh = useCallback(async () => {
    try {
      setDocuments(await listDocuments());
    } catch (e) {
      setError(`Could not reach the backend. Check the backend URL (VITE_API_URL) and that the backend is running. (${e.message})`);
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  // While anything is still processing, poll the list every 2 seconds.
  useEffect(() => {
    const busy = documents.some((d) => ["uploaded", "processing"].includes(d.status));
    if (!busy) return undefined;
    const timer = setInterval(refresh, 2000);
    return () => clearInterval(timer);
  }, [documents, refresh]);

  async function onUpload(event) {
    const files = event.target.files;
    if (!files.length) return;
    setUploading(true);
    setError("");
    try {
      await uploadFiles(files);
      await refresh();
    } catch (e) {
      setError(e.message);
    } finally {
      setUploading(false);
      event.target.value = "";
    }
  }

  async function openDocument(id) {
    setError("");
    try {
      setSelected(await getDocument(id));
    } catch (e) {
      setError(e.message);
    }
  }

  async function onSearch(event) {
    event.preventDefault();
    if (!query.trim()) return;
    try {
      const results = semantic ? await searchSemantic(query) : await searchKeyword(query);
      setSearchResults(results);
    } catch (e) {
      setError(e.message);
    }
  }

  return (
    <div className="layout">
      <header>
        <h1>AI-Powered Document Intelligence</h1>
        <p>Upload invoices — the system extracts, validates and stores them. Supported formats: PDF, JPG, PNG, TIFF, XLSX, XLS, CSV.</p>
      </header>

      {error && <div className="error">{error}</div>}

      <section className="card">
        <h2>Upload Invoice (PDF, JPG, PNG, TIFF, XLSX, XLS, CSV)</h2>
        <input
          ref={fileInput}
          type="file"
          multiple
          accept=".pdf,.jpg,.jpeg,.png,.tiff,.tif,.xlsx,.xls,.csv"
          onChange={onUpload}
          disabled={uploading}
        />
        {uploading && <span className="muted"> Uploading…</span>}
      </section>

      <section className="card">
        <h2>Search</h2>
        <form onSubmit={onSearch} className="search-row">
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="e.g. TechMart, or 'office supplies paper'"
          />
          <label className="toggle">
            <input
              type="checkbox"
              checked={semantic}
              onChange={(e) => setSemantic(e.target.checked)}
            />
            Semantic
          </label>
          <button type="submit">Search</button>
          {searchResults && (
            <button type="button" onClick={() => setSearchResults(null)}>
              Clear
            </button>
          )}
        </form>
        {searchResults && (
          <ul className="results">
            {searchResults.length === 0 && <li>No matches.</li>}
            {searchResults.map((r) => (
              <li key={r.id}>
                <button className="link" onClick={() => openDocument(r.id)}>
                  {r.filename}
                </button>{" "}
                — {r.invoice_number || "no invoice no."} · {r.supplier || "-"} ·{" "}
                {r.total ?? "-"} {r.currency || ""}
                {r.score !== undefined && <span className="muted"> (score {r.score})</span>}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="card">
        <h2>Documents</h2>
        {documents.length === 0 ? (
          <p className="muted">No documents yet. Upload one above.</p>
        ) : (
          <table>
            <thead>
              <tr>
                <th>File</th>
                <th>Invoice</th>
                <th>Supplier</th>
                <th>Total</th>
                <th>Status</th>
                <th>Time</th>
              </tr>
            </thead>
            <tbody>
              {documents.map((d) => (
                <tr key={d.id} onClick={() => openDocument(d.id)} className="clickable">
                  <td>{d.filename}</td>
                  <td>{d.invoice_number || "-"}</td>
                  <td>{d.supplier || "-"}</td>
                  <td>
                    {d.total ?? "-"} {d.currency || ""}
                  </td>
                  <td>
                    <StatusBadge status={d.status} />
                  </td>
                  <td>{d.processing_ms != null ? `${d.processing_ms} ms` : "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      {selected && (
        <DocumentDetail
          detail={selected}
          onClose={() => setSelected(null)}
          onChanged={async (id) => {
            await refresh();
            setSelected(await getDocument(id));
          }}
        />
      )}
    </div>
  );
}

function DocumentDetail({ detail, onClose, onChanged }) {
  const { document: doc, extraction, corrections } = detail;
  const [draft, setDraft] = useState({});
  const [saving, setSaving] = useState("");

  useEffect(() => {
    if (extraction) {
      const initial = {};
      for (const f of EDITABLE_FIELDS) initial[f] = extraction[f] ?? "";
      setDraft(initial);
    }
  }, [extraction]);

  async function saveField(field) {
    setSaving(field);
    try {
      const raw = draft[field];
      const value = ["subtotal", "tax", "total"].includes(field) && raw !== "" ? Number(raw) : raw;
      await correctField(doc.id, field, value);
      await onChanged(doc.id);
    } finally {
      setSaving("");
    }
  }

  return (
    <section className="card detail">
      <div className="detail-head">
        <h2>{doc.filename}</h2>
        <StatusBadge status={doc.status} />
        <button onClick={onClose}>Close</button>
        <button
          onClick={async () => {
            await reprocess(doc.id);
            await onChanged(doc.id);
          }}
        >
          Reprocess
        </button>
      </div>

      {doc.error && <div className="error">Processing error: {doc.error}</div>}

      {extraction ? (
        <>
          <p className="muted">
            Extraction method: <strong>{extraction.extraction_method}</strong>
          </p>

          {extraction.validation_flags.length > 0 && (
            <div className="flags">
              <strong>Validation flags (needs manual review):</strong>
              <ul>
                {extraction.validation_flags.map((f, i) => (
                  <li key={i}>{f}</li>
                ))}
              </ul>
            </div>
          )}

          <h3>Extracted fields (editable — corrections are audited)</h3>
          <div className="fields">
            {EDITABLE_FIELDS.map((field) => (
              <label key={field}>
                {field}
                <span className="field-row">
                  <input
                    value={draft[field] ?? ""}
                    onChange={(e) => setDraft({ ...draft, [field]: e.target.value })}
                  />
                  <button onClick={() => saveField(field)} disabled={saving === field}>
                    Save
                  </button>
                </span>
              </label>
            ))}
          </div>

          <h3>Line items</h3>
          <table>
            <thead>
              <tr>
                <th>Description</th>
                <th>Qty</th>
                <th>Unit price</th>
                <th>Amount</th>
              </tr>
            </thead>
            <tbody>
              {extraction.line_items.map((item, i) => (
                <tr key={i}>
                  <td>{item.description}</td>
                  <td>{item.quantity}</td>
                  <td>{item.unit_price}</td>
                  <td>{item.amount}</td>
                </tr>
              ))}
            </tbody>
          </table>

          {corrections.length > 0 && (
            <>
              <h3>Correction history</h3>
              <ul>
                {corrections.map((c) => (
                  <li key={c.id}>
                    {c.field}: {c.old_value ?? "(empty)"} → {c.new_value} ({c.created_at})
                  </li>
                ))}
              </ul>
            </>
          )}

          <h3>Raw extracted text</h3>
          <pre className="raw">{doc.raw_text || "(none)"}</pre>
        </>
      ) : (
        <p className="muted">No extraction yet (status: {doc.status}).</p>
      )}
    </section>
  );
}
