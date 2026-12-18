const DEFAULT_API_BASE_URL = "http://localhost:8000";

function apiBaseUrl() {
  const configured = import.meta.env.VITE_API_BASE_URL || DEFAULT_API_BASE_URL;
  return String(configured).replace(/\/+$/, "");
}

export async function fetchTracking({ signal } = {}) {
  const response = await fetch(`${apiBaseUrl()}/metrics/tracking`, {
    headers: { Accept: "application/json" },
    signal,
  });

  if (!response.ok) {
    throw new Error(`La API respondió con estado ${response.status}.`);
  }

  const payload = await response.json();
  if (Array.isArray(payload)) return payload;
  if (Array.isArray(payload?.items)) return payload.items;
  throw new Error("La API devolvió un formato inesperado para el seguimiento.");
}
