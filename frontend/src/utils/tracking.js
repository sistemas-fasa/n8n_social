export const WINDOW_OPTIONS = [
  { hours: 24, label: "24 h", short: "24h" },
  { hours: 72, label: "72 h", short: "72h" },
  { hours: 168, label: "7 días", short: "7d" },
];

export const METRIC_DEFINITIONS = [
  { key: "views", label: "Vistas" },
  { key: "reach", label: "Alcance" },
  { key: "impressions", label: "Impresiones" },
  { key: "likes", label: "Me gusta" },
  { key: "reactions", label: "Reacciones" },
  { key: "comments", label: "Comentarios" },
  { key: "shares", label: "Compartidos" },
  { key: "saves", label: "Guardados" },
  { key: "engagements", label: "Interacciones" },
];

export const RANK_METRICS = [
  { key: "engagements", label: "Interacciones" },
  { key: "reach", label: "Alcance" },
  { key: "views", label: "Vistas" },
  { key: "likes", label: "Me gusta" },
];

const STATUS_META = {
  pending: { label: "Pendiente", tone: "neutral" },
  due: { label: "A medir", tone: "warn" },
  missed: { label: "Sin captura", tone: "danger" },
  captured: { label: "Capturado", tone: "ok" },
  error: { label: "Error", tone: "danger" },
};

export function statusMeta(status) {
  return STATUS_META[status] ?? { label: status ? String(status) : "Sin registro", tone: "neutral" };
}

const numberFormatter = new Intl.NumberFormat("es-AR", { maximumFractionDigits: 0 });
const compactFormatter = new Intl.NumberFormat("es-AR", {
  notation: "compact",
  maximumFractionDigits: 1,
});
const dateFormatter = new Intl.DateTimeFormat("es-AR", {
  day: "2-digit",
  month: "short",
  year: "numeric",
});
const dateTimeFormatter = new Intl.DateTimeFormat("es-AR", {
  day: "2-digit",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});
const timeFormatter = new Intl.DateTimeFormat("es-AR", { hour: "2-digit", minute: "2-digit" });

export function formatNumber(value) {
  if (value === null || value === undefined) return "—";
  return numberFormatter.format(value);
}

export function formatMetric(value) {
  if (value === null || value === undefined) return "—";
  return Math.abs(value) >= 10000 ? compactFormatter.format(value) : numberFormatter.format(value);
}

export function formatDate(value, { withTime = false } = {}) {
  if (!(value instanceof Date) || Number.isNaN(value.getTime())) return "—";
  return withTime ? dateTimeFormatter.format(value) : dateFormatter.format(value);
}

export function formatTime(value) {
  if (!(value instanceof Date) || Number.isNaN(value.getTime())) return "";
  return timeFormatter.format(value);
}

export function normalizeText(value) {
  return String(value ?? "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .trim();
}

function parseDate(value) {
  if (!value) return null;
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

function toMetricNumber(value) {
  if (value === null || value === undefined || value === "") return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

function normalizePlatform(value) {
  const raw = String(value ?? "").trim().toLowerCase();
  if (raw === "instagram" || raw === "ig") return "instagram";
  if (raw === "facebook" || raw === "fb") return "facebook";
  return raw || "unknown";
}

function normalizeMediaType(value) {
  const raw = String(value ?? "").trim().toLowerCase();
  if (["image", "photo", "foto", "imagen"].includes(raw)) return "image";
  if (["video", "reel", "reels", "videos"].includes(raw)) return "video";
  return raw || "unknown";
}

export function platformLabel(platform) {
  if (platform === "instagram") return "Instagram";
  if (platform === "facebook") return "Facebook";
  return "Otro canal";
}

export function platformIcon(platform) {
  if (platform === "instagram") return "instagram";
  if (platform === "facebook") return "facebook";
  return "reach";
}

export function mediaTypeLabel(mediaType) {
  if (mediaType === "image") return "Imagen";
  if (mediaType === "video") return "Video";
  return "Sin formato";
}

export function mediaTypeIcon(mediaType) {
  return mediaType === "video" ? "video" : "image";
}

function normalizeWindow(raw, hours) {
  const metrics = {};
  for (const definition of METRIC_DEFINITIONS) {
    metrics[definition.key] = toMetricNumber(raw?.[definition.key]);
  }
  const hasMetrics = Object.values(metrics).some((value) => value !== null);
  let status = String(raw?.status ?? "").toLowerCase();
  if (!STATUS_META[status]) status = hasMetrics ? "captured" : "pending";
  return {
    hours,
    dueAt: parseDate(raw?.due_at),
    capturedAt: parseDate(raw?.captured_at),
    status,
    metrics,
    hasMetrics,
  };
}

function normalizeWindows(rawWindows) {
  const byHours = {};
  if (Array.isArray(rawWindows)) {
    for (const raw of rawWindows) {
      const hours = Number(raw?.hours);
      if (!WINDOW_OPTIONS.some((option) => option.hours === hours)) continue;
      const candidate = normalizeWindow(raw, hours);
      const current = byHours[hours];
      const better =
        !current ||
        (candidate.hasMetrics && !current.hasMetrics) ||
        (candidate.hasMetrics === current.hasMetrics &&
          !current.capturedAt &&
          Boolean(candidate.capturedAt));
      if (better) byHours[hours] = candidate;
    }
  }
  const windows = {};
  for (const option of WINDOW_OPTIONS) {
    windows[option.hours] = byHours[option.hours] ?? null;
  }
  return windows;
}

export function normalizeTrackingRows(rows) {
  return (Array.isArray(rows) ? rows : []).map((row, index) => {
    const platform = normalizePlatform(row?.platform);
    const mediaType = normalizeMediaType(row?.media_type);
    const pieceId = row?.piece_id ?? null;
    return {
      id: `${pieceId ?? "pieza"}-${platform}-${index}`,
      pieceId,
      title:
        String(row?.title ?? "").trim() ||
        (pieceId !== null ? `Pieza #${pieceId}` : "Pieza sin título"),
      platform,
      mediaType,
      publishedAt: parseDate(row?.published_at),
      permalink:
        typeof row?.permalink === "string" && row.permalink.trim() ? row.permalink.trim() : "",
      windows: normalizeWindows(row?.windows),
    };
  });
}

export function windowMetric(piece, hours, metricKey) {
  return piece?.windows?.[hours]?.metrics?.[metricKey] ?? null;
}

export function sumWindowMetric(pieces, hours, metricKey) {
  let total = null;
  let contributors = 0;
  for (const piece of pieces) {
    const value = windowMetric(piece, hours, metricKey);
    if (value === null) continue;
    total = (total ?? 0) + value;
    contributors += 1;
  }
  return { total, contributors };
}
