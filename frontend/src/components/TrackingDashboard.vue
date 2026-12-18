<script setup>
import { computed, onMounted, onUnmounted, ref } from "vue";

import { fetchTracking } from "../api/tracking";
import {
  RANK_METRICS,
  WINDOW_OPTIONS,
  formatDate,
  formatMetric,
  formatTime,
  mediaTypeIcon,
  mediaTypeLabel,
  normalizeText,
  normalizeTrackingRows,
  platformIcon,
  platformLabel,
  sumWindowMetric,
} from "../utils/tracking";
import AppIcon from "./AppIcon.vue";
import KpiCard from "./KpiCard.vue";
import PieceDetail from "./PieceDetail.vue";
import WindowCell from "./WindowCell.vue";

const AUTO_REFRESH_MS = 60000;

const KPI_DEFINITIONS = [
  { key: "views", label: "Vistas", icon: "video", tone: "pink" },
  { key: "reach", label: "Alcance sumado", icon: "reach", tone: "blue" },
  { key: "engagements", label: "Interacciones", icon: "activity", tone: "orange" },
  { key: "comments", label: "Comentarios", icon: "message", tone: "violet" },
  { key: "shares", label: "Compartidos", icon: "share", tone: "green" },
  { key: "saves", label: "Guardados", icon: "bookmark", tone: "amber" },
];

const sortCollator = new Intl.Collator("es", { sensitivity: "base" });

const pieces = ref([]);
const loading = ref(true);
const refreshing = ref(false);
const error = ref("");
const lastUpdated = ref(null);
const cutoff = ref(24);
const rankMetric = ref("views");
const platformFilter = ref("all");
const formatFilter = ref("all");
const dateFrom = ref("");
const dateTo = ref("");
const search = ref("");
const autoRefresh = ref(true);
const expandedIds = ref([]);
const isCompact = ref(false);

let controller = null;
let requestId = 0;
let refreshTimer = null;
let mediaQuery = null;

const cutoffOption = computed(
  () => WINDOW_OPTIONS.find((option) => option.hours === cutoff.value) ?? WINDOW_OPTIONS[0],
);
const rankMetricOption = computed(
  () => RANK_METRICS.find((metric) => metric.key === rankMetric.value) ?? RANK_METRICS[0],
);

const activeFilterCount = computed(
  () =>
    [
      platformFilter.value !== "all",
      formatFilter.value !== "all",
      Boolean(dateFrom.value),
      Boolean(dateTo.value),
      Boolean(search.value.trim()),
    ].filter(Boolean).length,
);
const hasActiveFilters = computed(() => activeFilterCount.value > 0);

const filteredPieces = computed(() => {
  const term = normalizeText(search.value);
  const from = dateFrom.value ? new Date(`${dateFrom.value}T00:00:00`).getTime() : null;
  const to = dateTo.value ? new Date(`${dateTo.value}T23:59:59.999`).getTime() : null;

  return pieces.value.filter((piece) => {
    if (platformFilter.value !== "all" && piece.platform !== platformFilter.value) return false;
    if (formatFilter.value !== "all" && piece.mediaType !== formatFilter.value) return false;

    if (from !== null || to !== null) {
      if (!piece.publishedAt) return false;
      const time = piece.publishedAt.getTime();
      if (from !== null && time < from) return false;
      if (to !== null && time > to) return false;
    }

    if (term) {
      const haystack = normalizeText(`${piece.title} ${piece.pieceId ?? ""}`);
      if (!haystack.includes(term)) return false;
    }

    return true;
  });
});

const rankedPieces = computed(() => {
  const hours = cutoff.value;
  const metric = rankMetric.value;
  const list = [...filteredPieces.value].sort((a, b) => {
    const aValue = a.windows[hours]?.metrics?.[metric] ?? null;
    const bValue = b.windows[hours]?.metrics?.[metric] ?? null;
    if (aValue === null && bValue === null) return sortCollator.compare(a.title, b.title);
    if (aValue === null) return 1;
    if (bValue === null) return -1;
    return bValue - aValue || sortCollator.compare(a.title, b.title);
  });

  let rank = 0;
  return list.map((piece) => {
    const value = piece.windows[hours]?.metrics?.[metric] ?? null;
    if (value !== null) rank += 1;
    return { ...piece, rank: value !== null ? rank : null };
  });
});

const kpis = computed(() =>
  KPI_DEFINITIONS.map((definition) => {
    const { total, contributors } = sumWindowMetric(
      filteredPieces.value,
      cutoff.value,
      definition.key,
    );
    return {
      ...definition,
      value: formatMetric(total),
      hint: contributors
        ? `${contributors} ${contributors === 1 ? "publicación" : "publicaciones"} con dato`
        : `Sin datos a ${cutoffOption.value.label}`,
    };
  }),
);

const coverage = computed(() => {
  const counts = { captured: 0, pending: 0, due: 0, missed: 0, error: 0, none: 0, measured: 0 };
  for (const piece of filteredPieces.value) {
    const window = piece.windows[cutoff.value];
    if (!window) {
      counts.none += 1;
      continue;
    }
    counts[window.status] = (counts[window.status] ?? 0) + 1;
    if (window.hasMetrics) counts.measured += 1;
  }
  const total = filteredPieces.value.length;
  return {
    ...counts,
    total,
    percent: total ? Math.round((counts.measured / total) * 100) : 0,
  };
});

const coverageChips = computed(() =>
  [
    { key: "captured", label: "Capturadas", count: coverage.value.captured, tone: "ok" },
    { key: "pending", label: "Pendientes", count: coverage.value.pending, tone: "neutral" },
    { key: "due", label: "A medir", count: coverage.value.due, tone: "warn" },
    { key: "missed", label: "Sin captura", count: coverage.value.missed, tone: "danger" },
    { key: "error", label: "Con error", count: coverage.value.error, tone: "danger" },
    { key: "none", label: "Sin registro", count: coverage.value.none, tone: "neutral" },
  ].filter((chip) => chip.count > 0),
);

const lastUpdatedLabel = computed(() => formatTime(lastUpdated.value));

function detailId(piece, view) {
  return `tracking-${view}-${String(piece.id).replace(/[^a-zA-Z0-9_-]/g, "-")}`;
}

function rankClass(rank) {
  if (!rank) return "rank-none";
  return rank <= 3 ? `rank-${rank}` : "rank-more";
}

function isExpanded(id) {
  return expandedIds.value.includes(id);
}

function toggleExpanded(id) {
  expandedIds.value = isExpanded(id)
    ? expandedIds.value.filter((value) => value !== id)
    : [...expandedIds.value, id];
}

function clearFilters() {
  platformFilter.value = "all";
  formatFilter.value = "all";
  dateFrom.value = "";
  dateTo.value = "";
  search.value = "";
}

async function load({ silent = false } = {}) {
  const id = (requestId += 1);
  controller?.abort();
  controller = new AbortController();

  if (silent && pieces.value.length) refreshing.value = true;
  else loading.value = true;
  error.value = "";

  try {
    const data = await fetchTracking({ signal: controller.signal });
    if (id !== requestId) return;
    pieces.value = normalizeTrackingRows(data);
    lastUpdated.value = new Date();
  } catch (caught) {
    if (caught?.name === "AbortError" || id !== requestId) return;
    if (caught instanceof TypeError) {
      error.value = "No se pudo conectar con la API. Verificá que el backend esté disponible.";
    } else {
      error.value =
        caught instanceof Error ? caught.message : "Error desconocido al consultar la API.";
    }
  } finally {
    if (id === requestId) {
      loading.value = false;
      refreshing.value = false;
    }
  }
}

function handleVisibilityChange() {
  if (document.visibilityState !== "visible" || !autoRefresh.value) return;
  const stale =
    !lastUpdated.value || Date.now() - lastUpdated.value.getTime() > AUTO_REFRESH_MS;
  if (stale) load({ silent: true });
}

function handleMediaQuery(event) {
  isCompact.value = event.matches;
}

onMounted(() => {
  load();
  refreshTimer = window.setInterval(() => {
    if (autoRefresh.value && document.visibilityState === "visible") {
      load({ silent: true });
    }
  }, AUTO_REFRESH_MS);
  document.addEventListener("visibilitychange", handleVisibilityChange);
  mediaQuery = window.matchMedia("(max-width: 900px)");
  isCompact.value = mediaQuery.matches;
  mediaQuery.addEventListener("change", handleMediaQuery);
});

onUnmounted(() => {
  window.clearInterval(refreshTimer);
  controller?.abort();
  document.removeEventListener("visibilitychange", handleVisibilityChange);
  mediaQuery?.removeEventListener("change", handleMediaQuery);
});
</script>

<template>
  <section class="tracking" :aria-busy="loading || refreshing">
    <header class="board-head">
      <div class="board-title">
        <p class="eyebrow">Rendimiento social</p>
        <h1>Seguimiento</h1>
        <p class="lede">
          Compará cada publicación a 24 h, 72 h y 7 días para detectar qué piezas rinden mejor.
        </p>
      </div>
      <div class="board-actions">
        <span v-if="lastUpdatedLabel" class="updated">
          <AppIcon name="clock" :size="14" /> Actualizado {{ lastUpdatedLabel }}
        </span>
        <label class="auto-toggle" title="Actualizar automáticamente cada 60 segundos">
          <input v-model="autoRefresh" type="checkbox" />
          <span>Auto</span>
        </label>
        <button
          type="button"
          class="btn ghost"
          :disabled="loading || refreshing"
          @click="load({ silent: pieces.length > 0 })"
        >
          <AppIcon name="refresh" :size="16" :class="{ spin: loading || refreshing }" />
          Actualizar
        </button>
      </div>
    </header>

    <div v-if="error && !pieces.length" class="state-card">
      <span class="state-icon danger"><AppIcon name="alert" :size="28" /></span>
      <h2>No pudimos cargar el seguimiento</h2>
      <p>{{ error }}</p>
      <p class="state-hint">Revisá que la API esté disponible y volvé a intentar.</p>
      <button type="button" class="btn primary" @click="load()">Reintentar</button>
    </div>

    <div v-else-if="loading && !pieces.length" class="skeleton-block">
      <div class="skeleton-kpis" aria-hidden="true">
        <div v-for="n in 6" :key="n" class="skeleton skeleton-kpi" />
      </div>
      <div class="skeleton-panel" aria-hidden="true">
        <div class="skeleton skeleton-head" />
        <div v-for="n in 5" :key="n" class="skeleton skeleton-row" />
      </div>
      <p class="sr-only" role="status">Cargando métricas de seguimiento…</p>
    </div>

    <div v-else-if="!pieces.length" class="state-card">
      <span class="state-icon"><AppIcon name="inbox" :size="28" /></span>
      <h2>Todavía no hay datos de seguimiento</h2>
      <p>
        Cuando n8n capture las primeras métricas de tus publicaciones, vas a ver acá el ranking
        por corte, los indicadores y el detalle de cada pieza.
      </p>
      <button type="button" class="btn primary" @click="load()">Actualizar ahora</button>
    </div>

    <template v-else>
      <div v-if="error" class="inline-error" role="alert">
        <AppIcon name="alert" :size="18" />
        <span>{{ error }} Se muestran los últimos datos disponibles.</span>
        <button type="button" class="btn ghost" @click="load({ silent: true })">Reintentar</button>
      </div>

      <section class="toolbar" aria-label="Filtros y corte de comparación">
        <div class="filters">
          <div class="field search-field">
            <label for="tracking-search">Buscar</label>
            <div class="input-shell">
              <AppIcon name="search" :size="16" />
              <input
                id="tracking-search"
                v-model="search"
                type="search"
                placeholder="Título o ID de pieza"
              />
            </div>
          </div>
          <div class="field">
            <label for="tracking-platform">Canal</label>
            <select id="tracking-platform" v-model="platformFilter">
              <option value="all">Todos</option>
              <option value="instagram">Instagram</option>
              <option value="facebook">Facebook</option>
            </select>
          </div>
          <div class="field">
            <label for="tracking-format">Formato</label>
            <select id="tracking-format" v-model="formatFilter">
              <option value="all">Todos</option>
              <option value="image">Imagen</option>
              <option value="video">Video</option>
            </select>
          </div>
          <div class="field">
            <label for="tracking-from">Publicado desde</label>
            <input id="tracking-from" v-model="dateFrom" type="date" />
          </div>
          <div class="field">
            <label for="tracking-to">Hasta</label>
            <input id="tracking-to" v-model="dateTo" type="date" />
          </div>
          <button
            v-if="hasActiveFilters"
            type="button"
            class="btn clear-btn"
            @click="clearFilters"
          >
            Limpiar ({{ activeFilterCount }})
          </button>
        </div>
        <div class="cutoff-control">
          <span class="control-label">Corte</span>
          <div class="segmented" role="group" aria-label="Corte de comparación">
            <button
              v-for="option in WINDOW_OPTIONS"
              :key="option.hours"
              type="button"
              :class="{ active: cutoff === option.hours }"
              :aria-pressed="cutoff === option.hours"
              @click="cutoff = option.hours"
            >
              {{ option.label }}
            </button>
          </div>
        </div>
      </section>

      <section class="kpis" aria-label="Indicadores del corte seleccionado">
        <div class="section-head">
          <h2>Indicadores</h2>
          <p>
            {{ cutoffOption.label }} ·
            {{ filteredPieces.length }}
            {{ filteredPieces.length === 1 ? "publicación" : "publicaciones" }}
          </p>
        </div>
        <div class="kpi-grid">
          <KpiCard
            v-for="kpi in kpis"
            :key="kpi.key"
            :label="kpi.label"
            :value="kpi.value"
            :hint="kpi.hint"
            :icon="kpi.icon"
            :tone="kpi.tone"
          />
        </div>
        <p class="kpi-note">
          Los indicadores suman valores por pieza: no equivalen a personas únicas. Los cortes son
          acumulados: 24 h, 72 h y 7 días incluyen lo medido desde la publicación hasta ese momento.
        </p>

        <div v-if="filteredPieces.length" class="coverage">
          <div class="coverage-copy">
            <span>Cobertura de medición a {{ cutoffOption.label.toLowerCase() }}</span>
            <strong>{{ coverage.measured }} de {{ coverage.total }} · {{ coverage.percent }} %</strong>
          </div>
          <div
            class="coverage-bar"
            role="img"
            :aria-label="`Cobertura de medición: ${coverage.percent} %`"
          >
            <span :style="{ width: `${coverage.percent}%` }" />
          </div>
          <div class="coverage-chips">
            <span
              v-for="chip in coverageChips"
              :key="chip.key"
              class="status-chip"
              :class="`tone-${chip.tone}`"
            >
              {{ chip.label }} <strong>{{ chip.count }}</strong>
            </span>
          </div>
        </div>
      </section>

      <section class="ranking" aria-label="Ranking de publicaciones">
        <header class="ranking-head">
          <div>
            <h2>Ranking de publicaciones</h2>
            <p>
              Ordenado por {{ rankMetricOption.label.toLowerCase() }} a
              {{ cutoffOption.label.toLowerCase() }}. Las columnas comparan 24 h, 72 h y 7 días.
            </p>
          </div>
          <div class="ranking-tools">
            <label for="rank-metric">Métrica</label>
            <select id="rank-metric" v-model="rankMetric">
              <option v-for="metric in RANK_METRICS" :key="metric.key" :value="metric.key">
                {{ metric.label }}
              </option>
            </select>
          </div>
        </header>

        <div v-if="!rankedPieces.length" class="state-inline">
          <AppIcon name="search" :size="22" />
          <div>
            <p>No hay publicaciones que coincidan con los filtros.</p>
            <button v-if="hasActiveFilters" type="button" class="link-btn" @click="clearFilters">
              Limpiar filtros
            </button>
          </div>
        </div>

        <template v-else>
          <div v-if="!isCompact" class="table-wrap">
            <table class="ranking-table">
              <thead>
                <tr>
                  <th class="rank-col" scope="col">#</th>
                  <th scope="col">Pieza</th>
                  <th scope="col">Publicado</th>
                  <th
                    v-for="option in WINDOW_OPTIONS"
                    :key="option.hours"
                    scope="col"
                    :class="{ 'is-cutoff': cutoff === option.hours }"
                  >
                    {{ option.label }}
                    <small>{{ rankMetricOption.label }}</small>
                  </th>
                  <th class="expand-col" scope="col"><span class="sr-only">Detalle</span></th>
                </tr>
              </thead>
              <tbody>
                <template v-for="piece in rankedPieces" :key="piece.id">
                  <tr
                    :class="{ 'is-expanded': isExpanded(piece.id) }"
                    @click="toggleExpanded(piece.id)"
                  >
                    <td class="rank-cell" :class="rankClass(piece.rank)">{{ piece.rank ?? "–" }}</td>
                    <td class="piece-cell">
                      <p class="piece-title">{{ piece.title }}</p>
                      <div class="piece-meta">
                        <span class="badge" :class="`platform-${piece.platform}`">
                          <AppIcon :name="platformIcon(piece.platform)" :size="12" />
                          {{ platformLabel(piece.platform) }}
                        </span>
                        <span class="badge format-badge">
                          <AppIcon :name="mediaTypeIcon(piece.mediaType)" :size="12" />
                          {{ mediaTypeLabel(piece.mediaType) }}
                        </span>
                        <span v-if="piece.pieceId !== null" class="piece-id">
                          #{{ piece.pieceId }}
                        </span>
                        <a
                          v-if="piece.permalink"
                          class="permalink"
                          :href="piece.permalink"
                          target="_blank"
                          rel="noopener noreferrer"
                          :title="`Abrir publicación: ${piece.title}`"
                          @click.stop
                        >
                          <AppIcon name="external" :size="13" /> Ver
                        </a>
                      </div>
                    </td>
                    <td class="published-cell">{{ formatDate(piece.publishedAt) }}</td>
                    <td
                      v-for="option in WINDOW_OPTIONS"
                      :key="option.hours"
                      class="window-td"
                      :class="{ 'is-cutoff': cutoff === option.hours }"
                    >
                      <WindowCell
                        :window="piece.windows[option.hours]"
                        :metric="rankMetric"
                        :metric-label="rankMetricOption.label"
                        :cutoff="cutoff === option.hours"
                      />
                    </td>
                    <td class="expand-cell">
                      <button
                        type="button"
                        class="expand-btn"
                        :aria-expanded="isExpanded(piece.id)"
                        :aria-controls="
                          isExpanded(piece.id) ? detailId(piece, 'table') : undefined
                        "
                        :title="isExpanded(piece.id) ? 'Ocultar detalle' : 'Ver detalle'"
                        @click.stop="toggleExpanded(piece.id)"
                      >
                        <AppIcon
                          name="chevron"
                          :size="16"
                          :class="{ rotated: isExpanded(piece.id) }"
                        />
                      </button>
                    </td>
                  </tr>
                  <tr v-if="isExpanded(piece.id)" :id="detailId(piece, 'table')" class="detail-row">
                    <td colspan="7">
                      <PieceDetail :piece="piece" />
                    </td>
                  </tr>
                </template>
              </tbody>
            </table>
          </div>

          <div v-else class="piece-cards">
            <article
              v-for="piece in rankedPieces"
              :key="piece.id"
              class="piece-card"
              :class="{ 'is-expanded': isExpanded(piece.id) }"
            >
              <div class="card-head" @click="toggleExpanded(piece.id)">
                <span class="rank-badge" :class="rankClass(piece.rank)">{{ piece.rank ?? "–" }}</span>
                <div class="card-title">
                  <p>{{ piece.title }}</p>
                  <div class="piece-meta">
                    <span class="badge" :class="`platform-${piece.platform}`">
                      <AppIcon :name="platformIcon(piece.platform)" :size="12" />
                      {{ platformLabel(piece.platform) }}
                    </span>
                    <span class="badge format-badge">
                      <AppIcon :name="mediaTypeIcon(piece.mediaType)" :size="12" />
                      {{ mediaTypeLabel(piece.mediaType) }}
                    </span>
                    <a
                      v-if="piece.permalink"
                      class="permalink"
                      :href="piece.permalink"
                      target="_blank"
                      rel="noopener noreferrer"
                      @click.stop
                    >
                      <AppIcon name="external" :size="13" /> Ver
                    </a>
                  </div>
                </div>
                <button
                  type="button"
                  class="expand-btn"
                  :aria-expanded="isExpanded(piece.id)"
                  :aria-controls="isExpanded(piece.id) ? detailId(piece, 'card') : undefined"
                  :title="isExpanded(piece.id) ? 'Ocultar detalle' : 'Ver detalle'"
                  @click.stop="toggleExpanded(piece.id)"
                >
                  <AppIcon name="chevron" :size="16" :class="{ rotated: isExpanded(piece.id) }" />
                </button>
              </div>
              <div class="mini-windows">
                <div
                  v-for="option in WINDOW_OPTIONS"
                  :key="option.hours"
                  :class="{ 'is-cutoff': cutoff === option.hours }"
                >
                  <span class="mini-label">{{ option.label }}</span>
                  <WindowCell
                    :window="piece.windows[option.hours]"
                    :metric="rankMetric"
                    :metric-label="rankMetricOption.label"
                  />
                </div>
              </div>
              <div v-if="isExpanded(piece.id)" :id="detailId(piece, 'card')" class="card-detail">
                <PieceDetail :piece="piece" />
              </div>
            </article>
          </div>
        </template>
      </section>
    </template>
  </section>
</template>

<style scoped>
.tracking {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.board-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
}

.eyebrow {
  margin: 0 0 6px;
  color: var(--brand-strong);
  font-size: 0.7rem;
  font-weight: 800;
  letter-spacing: 0.12em;
  text-transform: uppercase;
}

.board-title h1 {
  margin: 0;
  color: var(--ink);
  font-size: clamp(1.8rem, 4vw, 2.6rem);
  letter-spacing: -0.02em;
  line-height: 1.05;
}

.lede {
  max-width: 62ch;
  margin: 8px 0 0;
  color: var(--muted);
}

.board-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.updated {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--muted);
  font-size: 0.75rem;
}

.auto-toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--muted);
  cursor: pointer;
  font-size: 0.78rem;
  font-weight: 700;
  user-select: none;
}

.auto-toggle input {
  width: 15px;
  height: 15px;
  accent-color: var(--brand);
}

.toolbar {
  display: flex;
  align-items: flex-end;
  gap: 16px;
  flex-wrap: wrap;
  padding: 14px 16px;
  border: 1px solid var(--line);
  border-radius: 16px;
  background: var(--surface);
  box-shadow: var(--shadow-sm);
}

.filters {
  display: flex;
  flex: 1;
  align-items: flex-end;
  gap: 10px;
  flex-wrap: wrap;
  min-width: 0;
}

.field {
  display: flex;
  min-width: 128px;
  flex-direction: column;
  gap: 4px;
}

.field label,
.control-label {
  color: var(--muted);
  font-size: 0.66rem;
  font-weight: 800;
  letter-spacing: 0.07em;
  text-transform: uppercase;
}

.field input,
.field select,
.ranking-tools select {
  height: 38px;
  padding: 0 10px;
  border: 1px solid var(--line);
  border-radius: 9px;
  background: #fbfaf7;
  color: var(--ink);
  font-size: 0.85rem;
}

.field input:focus-visible,
.field select:focus-visible,
.ranking-tools select:focus-visible {
  border-color: var(--brand);
  outline: 3px solid rgb(234 88 12 / 16%);
}

.search-field {
  flex: 1 1 210px;
  min-width: 190px;
}

.input-shell {
  position: relative;
  display: flex;
  align-items: center;
}

.input-shell svg {
  position: absolute;
  left: 10px;
  color: #98a2b3;
  pointer-events: none;
}

.input-shell input {
  width: 100%;
  padding-left: 32px;
}

.clear-btn {
  height: 38px;
}

.cutoff-control {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.segmented {
  display: inline-flex;
  padding: 3px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: #f1efe9;
}

.segmented button {
  padding: 7px 12px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--muted);
  cursor: pointer;
  font-size: 0.8rem;
  font-weight: 700;
  white-space: nowrap;
}

.segmented button.active {
  background: #fff;
  box-shadow: 0 1px 3px rgb(15 23 42 / 12%);
  color: var(--brand-strong);
}

.section-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
}

.section-head h2 {
  margin: 0;
  color: var(--ink);
  font-size: 1.05rem;
}

.section-head p {
  margin: 0;
  color: var(--muted);
  font-size: 0.8rem;
}

.kpi-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 12px;
}

.kpi-note {
  margin: 10px 0 0;
  color: var(--muted);
  font-size: 0.76rem;
  line-height: 1.45;
}

.coverage {
  margin-top: 14px;
  padding: 12px 16px;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: var(--surface);
}

.coverage-copy {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  color: var(--muted);
  font-size: 0.78rem;
}

.coverage-copy strong {
  color: var(--ink);
}

.coverage-bar {
  height: 7px;
  margin: 8px 0 10px;
  overflow: hidden;
  border-radius: 999px;
  background: #f1efe9;
}

.coverage-bar span {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: linear-gradient(90deg, #f59e0b, #ea580c);
  transition: width 0.4s ease;
}

.coverage-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.status-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 9px;
  border: 1px solid var(--tone-border);
  border-radius: 999px;
  background: var(--tone-bg);
  color: var(--tone-color);
  font-size: 0.7rem;
  font-weight: 600;
}

.status-chip strong {
  font-weight: 800;
}

.ranking {
  overflow: hidden;
  border: 1px solid var(--line);
  border-radius: 18px;
  background: var(--surface);
  box-shadow: var(--shadow-sm);
}

.ranking-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
  padding: 18px 20px;
  border-bottom: 1px solid var(--line-soft);
}

.ranking-head h2 {
  margin: 0;
  color: var(--ink);
  font-size: 1.15rem;
}

.ranking-head p {
  max-width: 68ch;
  margin: 4px 0 0;
  color: var(--muted);
  font-size: 0.82rem;
}

.ranking-tools {
  display: flex;
  align-items: center;
  gap: 8px;
}

.ranking-tools label {
  color: var(--muted);
  font-size: 0.68rem;
  font-weight: 800;
  letter-spacing: 0.06em;
  text-transform: uppercase;
}

.ranking-tools select {
  height: 34px;
}

.table-wrap {
  overflow-x: auto;
}

.ranking-table {
  width: 100%;
  min-width: 880px;
  border-collapse: separate;
  border-spacing: 0;
  font-size: 0.88rem;
}

.ranking-table thead th {
  position: sticky;
  top: 0;
  z-index: 1;
  padding: 10px 14px;
  border-bottom: 1px solid var(--line);
  background: #faf9f6;
  color: var(--muted);
  font-size: 0.7rem;
  font-weight: 800;
  letter-spacing: 0.06em;
  text-align: left;
  text-transform: uppercase;
  white-space: nowrap;
}

.ranking-table thead th small {
  display: block;
  color: #98a2b3;
  font-size: 0.63rem;
  font-weight: 600;
  letter-spacing: 0;
  text-transform: none;
}

.ranking-table thead th.is-cutoff {
  border-bottom-color: var(--brand);
  color: var(--brand-strong);
}

.ranking-table tbody td {
  padding: 12px 14px;
  border-bottom: 1px solid var(--line-soft);
  vertical-align: middle;
}

.ranking-table tbody tr {
  cursor: pointer;
  transition: background 0.15s ease;
}

.ranking-table tbody tr:hover {
  background: #fbfaf7;
}

.ranking-table tbody tr.is-expanded {
  background: #fff8f1;
}

.ranking-table .detail-row {
  cursor: default;
}

.ranking-table .detail-row:hover {
  background: transparent;
}

.ranking-table .detail-row td {
  padding: 0 14px 18px;
  border-bottom: 1px solid var(--line);
  background: #fdfcf9;
}

.rank-col {
  width: 54px;
}

.rank-cell {
  color: #94a3b8;
  font-variant-numeric: tabular-nums;
  font-weight: 800;
}

.rank-1 {
  color: #b45309;
}

.rank-2 {
  color: #475569;
}

.rank-3 {
  color: #9a3412;
}

.piece-cell {
  min-width: 250px;
}

.piece-title {
  max-width: 46ch;
  margin: 0 0 4px;
  color: var(--ink);
  font-weight: 650;
  line-height: 1.35;
}

.piece-meta {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 7px;
  border: 1px solid transparent;
  border-radius: 999px;
  font-size: 0.68rem;
  font-weight: 700;
  white-space: nowrap;
}

.platform-instagram {
  border-color: #f3d6fa;
  background: #fdf2ff;
  color: #a21caf;
}

.platform-facebook {
  border-color: #dbeafe;
  background: #eff6ff;
  color: #1d4ed8;
}

.platform-unknown {
  border-color: #e2e8f0;
  background: #f8fafc;
  color: #475569;
}

.format-badge {
  border-color: #e2e8f0;
  background: #f1f5f9;
  color: #475569;
}

.piece-id {
  color: #98a2b3;
  font-size: 0.7rem;
  font-variant-numeric: tabular-nums;
}

.permalink {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  color: var(--brand-strong);
  font-size: 0.7rem;
  font-weight: 700;
  text-decoration: none;
}

.permalink:hover {
  text-decoration: underline;
}

.published-cell {
  color: var(--muted);
  font-size: 0.8rem;
  white-space: nowrap;
}

.window-td {
  min-width: 108px;
}

.window-td.is-cutoff {
  background: rgb(234 88 12 / 5%);
}

.expand-col {
  width: 46px;
}

.expand-cell {
  text-align: right;
}

.expand-btn {
  display: inline-grid;
  width: 30px;
  height: 30px;
  place-items: center;
  border: 1px solid var(--line);
  border-radius: 9px;
  background: #fff;
  color: var(--muted);
  cursor: pointer;
  transition: border-color 0.15s ease, color 0.15s ease;
}

.expand-btn:hover {
  border-color: #c9c2b6;
  color: var(--ink);
}

.expand-btn svg {
  transition: transform 0.18s ease;
}

.expand-btn svg.rotated {
  transform: rotate(180deg);
}

.piece-cards {
  display: grid;
  gap: 12px;
  padding: 14px;
}

.piece-card {
  overflow: hidden;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: #fff;
}

.piece-card.is-expanded {
  border-color: #f3c9a8;
  background: #fffaf5;
}

.card-head {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 12px 14px 10px;
  cursor: pointer;
}

.rank-badge {
  display: grid;
  width: 28px;
  height: 28px;
  flex: none;
  place-items: center;
  border: 1px solid var(--line);
  border-radius: 9px;
  background: #faf9f6;
  color: #94a3b8;
  font-size: 0.78rem;
  font-weight: 800;
  font-variant-numeric: tabular-nums;
}

.rank-badge.rank-1 {
  border-color: #fde3b0;
  background: #fff7e6;
  color: #b45309;
}

.rank-badge.rank-2 {
  border-color: #dbe3ec;
  background: #f1f5f9;
  color: #475569;
}

.rank-badge.rank-3 {
  border-color: #fbd5b5;
  background: #fff1e6;
  color: #9a3412;
}

.card-title {
  flex: 1;
  min-width: 0;
}

.card-title > p {
  margin: 3px 0 5px;
  color: var(--ink);
  font-weight: 650;
  line-height: 1.3;
}

.mini-windows {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
  padding: 0 14px 14px;
}

.mini-windows > div {
  padding: 8px 6px;
  border: 1px solid var(--line-soft);
  border-radius: 10px;
  background: #faf9f6;
}

.mini-windows > div.is-cutoff {
  border-color: #f3c9a8;
  background: #fff7ef;
}

.mini-label {
  display: block;
  padding-left: 8px;
  margin-bottom: 3px;
  color: var(--muted);
  font-size: 0.62rem;
  font-weight: 800;
  letter-spacing: 0.06em;
  text-transform: uppercase;
}

.mini-windows :deep(.window-cell) {
  padding: 2px 8px;
  border-left-width: 0;
  background: transparent;
}

.mini-windows :deep(.caption) {
  white-space: normal;
}

.card-detail {
  padding: 0 14px 12px;
  border-top: 1px solid var(--line-soft);
}

.state-card {
  display: flex;
  align-items: center;
  flex-direction: column;
  gap: 10px;
  padding: clamp(28px, 6vw, 56px);
  border: 1px dashed #d8d2c6;
  border-radius: 18px;
  background: var(--surface);
  text-align: center;
}

.state-icon {
  display: grid;
  width: 52px;
  height: 52px;
  place-items: center;
  border-radius: 16px;
  background: #fff4e8;
  color: var(--brand-strong);
}

.state-icon.danger {
  background: #fef1f0;
  color: #b42318;
}

.state-card h2 {
  margin: 6px 0 0;
  color: var(--ink);
  font-size: 1.15rem;
}

.state-card p {
  max-width: 56ch;
  margin: 0;
  color: var(--muted);
}

.state-card .state-hint {
  color: #98a2b3;
  font-size: 0.8rem;
}

.state-card .btn {
  margin-top: 8px;
}

.inline-error {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding: 10px 14px;
  border: 1px solid #fbd5d1;
  border-radius: 12px;
  background: #fef1f0;
  color: #7a271a;
  font-size: 0.85rem;
}

.inline-error .btn {
  margin-left: auto;
}

.state-inline {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 28px 22px;
  color: var(--muted);
}

.state-inline p {
  margin: 0 0 4px;
  color: var(--ink);
  font-weight: 600;
}

.link-btn {
  padding: 0;
  border: 0;
  background: none;
  color: var(--brand-strong);
  cursor: pointer;
  font-weight: 700;
  text-decoration: underline;
}

.skeleton-block {
  display: grid;
  gap: 16px;
}

.skeleton-kpis {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 12px;
}

.skeleton {
  position: relative;
  overflow: hidden;
  border-radius: 14px;
  background: #eceae4;
}

.skeleton::after {
  position: absolute;
  inset: 0;
  background: linear-gradient(90deg, transparent, rgb(255 255 255 / 65%), transparent);
  content: "";
  transform: translateX(-100%);
  animation: shimmer 1.4s infinite;
}

.skeleton-kpi {
  height: 104px;
}

.skeleton-panel {
  padding: 16px;
  border: 1px solid var(--line);
  border-radius: 18px;
  background: var(--surface);
}

.skeleton-head {
  height: 48px;
  margin-bottom: 12px;
}

.skeleton-row {
  height: 54px;
  margin-bottom: 8px;
}

@keyframes shimmer {
  100% {
    transform: translateX(100%);
  }
}

@media (max-width: 900px) {
  .toolbar {
    align-items: stretch;
  }

  .cutoff-control {
    width: 100%;
  }

  .segmented {
    display: flex;
    width: 100%;
  }

  .segmented button {
    flex: 1;
  }

  .board-head {
    align-items: flex-start;
  }
}

@media (max-width: 560px) {
  .field {
    flex: 1 1 calc(50% - 10px);
    min-width: 0;
  }

  .search-field {
    flex-basis: 100%;
  }

  .ranking-head {
    padding: 16px;
  }

  .ranking-tools {
    width: 100%;
    justify-content: space-between;
  }

  .mini-windows {
    grid-template-columns: 1fr;
  }

  .updated {
    width: 100%;
  }
}
</style>
