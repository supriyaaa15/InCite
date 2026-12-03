// VITE_API_BASE_URL is set at build time (Vercel env var in production).
// Falls back to localhost so local `npm run dev` keeps working with no
// .env file needed.
const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

async function request(path, { method = "GET", body, formData, token, signal } = {}) {
  const headers = {};
  if (token) headers.Authorization = `Bearer ${token}`;

  let requestBody;
  if (formData) {
    requestBody = formData; // browser sets Content-Type (with boundary) automatically — don't set it ourselves
  } else if (body) {
    headers["Content-Type"] = "application/json";
    requestBody = JSON.stringify(body);
  }

  const res = await fetch(`${API_BASE_URL}${path}`, { method, headers, body: requestBody, signal });

  if (res.status === 401 && token) {
    // Only authenticated requests can expire a session. Login errors stay on the form.
    localStorage.removeItem("incite_token");
    window.location.href = "/login";
    throw new Error("Session expired. Please log in again.");
  }

  if (!res.ok) {
    let detail = "Something went wrong. Please try again.";
    try {
      const data = await res.json();
      detail = data.detail || detail;
    } catch {
      // response wasn't JSON — keep the generic message
    }
    throw new Error(detail);
  }

  if (res.status === 204) return null;
  return res.json();
}

export const api = {
  register: (email, password) =>
    request("/auth/register", { method: "POST", body: { email, password } }),
  login: (email, password) =>
    request("/auth/login", { method: "POST", body: { email, password } }),
  me: (token) => request("/auth/me", { token }),

  listCollections: (token) => request("/collections", { token }),
  createCollection: (token, name) =>
    request("/collections", { method: "POST", body: { name }, token }),
  getCollection: (token, collectionId, signal) => request(`/collections/${collectionId}`, { token, signal }),
  deleteCollection: (token, collectionId) =>
    request(`/collections/${collectionId}`, { method: "DELETE", token }),

  listDocuments: (token, collectionId, signal) =>
    request(`/collections/${collectionId}/documents`, { token, signal }),
  uploadDocument: (token, collectionId, file, signal) => {
    const formData = new FormData();
    formData.append("file", file);
    return request(`/collections/${collectionId}/documents`, {
      method: "POST",
      formData,
      token,
      signal,
    });
  },
  getDocument: (token, documentId) => request(`/documents/${documentId}`, { token }),
  deleteDocument: (token, documentId, signal) =>
    request(`/documents/${documentId}`, { method: "DELETE", token, signal }),

  sendMessage: (token, collectionId, message, sessionId, signal) =>
    request(`/collections/${collectionId}/chat`, {
      method: "POST",
      body: { message, session_id: sessionId },
      token,
      signal,
    }),
  listSessions: (token, signal) => request("/sessions", { token, signal }),
  getSessionMessages: (token, sessionId, signal) => request(`/sessions/${sessionId}/messages`, { token, signal }),
  deleteSession: (token, sessionId, signal) =>
    request(`/sessions/${sessionId}`, { method: "DELETE", token, signal }),
};
