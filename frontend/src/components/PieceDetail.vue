<script setup>
import AppIcon from "./AppIcon.vue";
import {
  METRIC_DEFINITIONS,
  WINDOW_OPTIONS,
  formatDate,
  formatNumber,
  mediaTypeIcon,
  mediaTypeLabel,
  platformIcon,
  platformLabel,
  statusMeta,
} from "../utils/tracking";

const props = defineProps({
  piece: { type: Object, required: true },
});

function windowAt(hours) {
  return props.piece.windows?.[hours] ?? null;
}

function valueAt(window, metricKey) {
  return window?.metrics?.[metricKey] ?? null;
}

function statusFor(window) {
  return statusMeta(window?.status);
}
</script>

<template>
  <div class="piece-detail">
    <div class="detail-head">
      <p class="detail-eyebrow">Detalle de métricas</p>
      <h3>{{ piece.title }}</h3>
      <div class="detail-meta">
        <span class="detail-badge">
          <AppIcon :name="platformIcon(piece.platform)" :size="13" />
          {{ platformLabel(piece.platform) }}
        </span>
        <span class="detail-badge">
          <AppIcon :name="mediaTypeIcon(piece.mediaType)" :size="13" />
          {{ mediaTypeLabel(piece.mediaType) }}
        </span>
        <span v-if="piece.pieceId !== null" class="detail-id">Pieza #{{ piece.pieceId }}</span>
        <span v-if="piece.publishedAt" class="detail-date">
          <AppIcon name="clock" :size="13" />
          Publicado {{ formatDate(piece.publishedAt, { withTime: true }) }}
        </span>
        <a
          v-if="piece.permalink"
          class="detail-link"
          :href="piece.permalink"
          target="_blank"
          rel="noopener noreferrer"
        >
          Ver publicación <AppIcon name="external" :size="13" />
        </a>
      </div>
    </div>

    <div class="window-grid">
      <article v-for="option in WINDOW_OPTIONS" :key="option.hours" class="window-card">
        <header>
          <h4>{{ option.label }}</h4>
          <span class="status-badge" :class="`tone-${statusFor(windowAt(option.hours)).tone}`">
            {{ statusFor(windowAt(option.hours)).label }}
          </span>
        </header>
        <p class="window-meta">
          <span>Vence: {{ formatDate(windowAt(option.hours)?.dueAt, { withTime: true }) }}</span>
          <span>Medido: {{ formatDate(windowAt(option.hours)?.capturedAt, { withTime: true }) }}</span>
        </p>
        <dl class="metric-grid">
          <div
            v-for="metric in METRIC_DEFINITIONS"
            :key="metric.key"
            :class="{ missing: valueAt(windowAt(option.hours), metric.key) === null }"
          >
            <dt>{{ metric.label }}</dt>
            <dd>{{ formatNumber(valueAt(windowAt(option.hours), metric.key)) }}</dd>
          </div>
        </dl>
      </article>
    </div>

    <p class="detail-note">
      «—» indica que Meta no devolvió ese dato para la ventana. No se muestran ceros inventados.
    </p>
  </div>
</template>

<style scoped>
.piece-detail {
  padding: 16px 2px 6px;
}

.detail-eyebrow {
  margin: 0;
  color: var(--brand-strong);
  font-size: 0.66rem;
  font-weight: 800;
  letter-spacing: 0.09em;
  text-transform: uppercase;
}

.detail-head h3 {
  margin: 3px 0 8px;
  color: var(--ink);
  font-size: 1.05rem;
  line-height: 1.3;
}

.detail-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 12px;
  margin-bottom: 14px;
  color: var(--muted);
  font-size: 0.78rem;
}

.detail-badge,
.detail-date {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.detail-badge {
  padding: 2px 8px;
  border: 1px solid var(--line);
  border-radius: 999px;
  background: #fff;
  color: #475569;
  font-weight: 700;
}

.detail-id {
  color: #98a2b3;
  font-variant-numeric: tabular-nums;
}

.detail-link {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--brand-strong);
  font-weight: 700;
  text-decoration: none;
}

.detail-link:hover {
  text-decoration: underline;
}

.window-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
  gap: 12px;
}

.window-card {
  min-width: 0;
  padding: 12px 14px;
  border: 1px solid var(--line);
  border-radius: 13px;
  background: #fff;
}

.window-card header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.window-card h4 {
  margin: 0;
  color: var(--ink);
  font-size: 0.9rem;
}

.status-badge {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border: 1px solid var(--tone-border);
  border-radius: 999px;
  background: var(--tone-bg);
  color: var(--tone-color);
  font-size: 0.66rem;
  font-weight: 800;
  letter-spacing: 0.02em;
}

.window-meta {
  display: flex;
  flex-direction: column;
  gap: 1px;
  margin: 6px 0 10px;
  color: var(--muted);
  font-size: 0.7rem;
}

.metric-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 12px;
  margin: 0;
}

.metric-grid > div {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  padding: 3px 0;
  border-bottom: 1px dashed #eef0f2;
  font-size: 0.78rem;
}

.metric-grid dt {
  overflow: hidden;
  color: var(--muted);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.metric-grid dd {
  margin: 0;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
  font-weight: 700;
}

.metric-grid .missing dd {
  color: #b8bfc9;
  font-weight: 600;
}

.detail-note {
  margin: 12px 0 0;
  color: #98a2b3;
  font-size: 0.7rem;
}
</style>
