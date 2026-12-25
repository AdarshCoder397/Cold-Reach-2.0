export const API = import.meta.env.VITE_API_URL || "/api";

// ─── API helpers ─────────────────────────────────────────────────────────────
export const getToken = () => localStorage.getItem("token");
export const api = async (method, path, body) => {
  const res = await fetch(`${API}${path}`, {
    method,
    headers: {
      "Content-Type": "application/json",
      ...(getToken() ? { Authorization: `Bearer ${getToken()}` } : {}),
    },
    ...(body ? { body: JSON.stringify(body) } : {}),
  });
  if (res.status === 401 && getToken() && !path.startsWith("/auth/")) {
    // The session ended: sign in again rather than leave a broken screen.
    localStorage.removeItem("token");
    window.location.reload();
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(
      Array.isArray(err.detail)
        ? err.detail.map((x) => x.msg).join(", ")
        : err.detail || "Request failed",
    );
  }
  return res.status === 204 ? null : res.json();
};

export const ws = (path = "", method = "GET", body) =>
  api(method, "/workspace" + path, body);
