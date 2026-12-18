// VITE_API_BASE_URL is set at build time (Vercel env var in production).
// Falls back to localhost so local `npm run dev` keeps working with no
// .env file needed.
const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

async function request(path, { method = "GET", body, formData, token, signal, pdf = false } = {}) {
  const headers = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  if (pdf) headers.Accept = "application/pdf";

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

  const header = res.headers.get("X-Request-ID");
  const requestId = /^[a-f0-9]{32}$/.test(header ?? "") ? header : null;
  if (!res.ok) {
    let detail = "Something went wrong. Please try again.";
    if (res.status >= 500) {
      detail = res.status === 503
        ? "InCite is temporarily unavailable. Please try again later."
        : "InCite encountered an unexpected error.";
      throw Object.assign(new Error(detail), { status: res.status, requestId });
    }
    try {
      const data = await res.json();
      if (typeof data.detail === "string") detail = data.detail;
      else if (path.startsWith("/auth/") && Array.isArray(data.detail)) {
        detail = data.detail.map((issue) => issue.msg).filter(Boolean).join(" ") || detail;
      }
    } catch {
      // response wasn't JSON — keep the generic message
    }
    throw Object.assign(new Error(detail), { status: res.status, requestId });
  }

  if (res.status === 204) return null;
  if (pdf) {
    if (res.headers.get("Content-Type")?.split(";")[0].trim().toLowerCase() !== "application/pdf") {
      throw new Error("The server did not return a PDF.");
    }
    return res.blob();
  }
  const data = await res.json();
  return data?.confidence === "error" && requestId ? { ...data, requestId } : data;
}

export const api = {
  register: (email, password, fullName) =>
    request("/auth/register", { method: "POST", body: { email, password, full_name: fullName } }),
  login: (email, password) =>
    request("/auth/login", { method: "POST", body: { email, password } }),
  me: (token) => request("/auth/me", { token }),
  updateProfile: (token, fullName) =>
    request("/auth/me", { method: "PATCH", body: { full_name: fullName }, token }),
  changePassword: (token, { currentPassword, newPassword, confirmPassword }) =>
    request("/auth/me/password", {
      method: "POST", token,
      body: { current_password: currentPassword, new_password: newPassword, confirm_password: confirmPassword },
    }),

  listCollections: (token) => request("/collections", { token }),
  createCollection: (token, name) =>
    request("/collections", { method: "POST", body: { name }, token }),
  getCollection: (token, collectionId, signal) => request(`/collections/${collectionId}`, { token, signal }),
  renameCollection: (token, collectionId, name) =>
    request(`/collections/${collectionId}`, { method: "PATCH", token, body: { name } }),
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
  getDocumentPdf: (token, documentId, signal) =>
    request(`/documents/${documentId}/content`, { token, signal, pdf: true }),
  deleteDocument: (token, documentId, signal) =>
    request(`/documents/${documentId}`, { method: "DELETE", token, signal }),

  sendMessage: (token, collectionId, message, sessionId, signal, visual) =>
    request(`/collections/${collectionId}/chat`, {
      method: "POST",
      body: { message, session_id: sessionId, ...(visual ? { visual } : {}) },
      token,
      signal,
    }),
  listSessions: (token, signal) => request("/sessions", { token, signal }),
  getSessionMessages: (token, sessionId, signal) => request(`/sessions/${sessionId}/messages`, { token, signal }),
  renameSession: (token, sessionId, title, signal) =>
    request(`/sessions/${sessionId}`, { method: "PATCH", token, body: { title }, signal }),
  deleteSession: (token, sessionId, signal) =>
    request(`/sessions/${sessionId}`, { method: "DELETE", token, signal }),
};
