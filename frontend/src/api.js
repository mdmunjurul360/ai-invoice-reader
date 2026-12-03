// All backend calls live here so components stay clean.
// The production backend URL comes from the VITE_API_URL environment variable.
export const API_BASE = import.meta.env.VITE_API_URL || "http://localhost:8000";

async function request(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, options);
  if (!res.ok) {
    const body = await res.text();
    throw new Error(`API ${res.status}: ${body}`);
  }
  return res.json();
}

export function uploadFiles(fileList) {
  const form = new FormData();
  for (const file of fileList) form.append("files", file);
  return request("/upload", { method: "POST", body: form });
}

export function listDocuments() {
  return request("/documents");
}

export function getDocument(id) {
  return request(`/documents/${id}`);
}

export function correctField(id, field, value) {
  return request(`/documents/${id}/correct`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ field, value }),
  });
}

export function reprocess(id) {
  return request(`/documents/${id}/reprocess`, { method: "POST" });
}

export function searchKeyword(q) {
  return request(`/search?q=${encodeURIComponent(q)}`);
}

export function searchSemantic(q) {
  return request(`/search/semantic?q=${encodeURIComponent(q)}`);
}
