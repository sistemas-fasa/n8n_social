<script setup>
import { computed } from "vue";

import { formatMetric, formatNumber, statusMeta } from "../utils/tracking";

const props = defineProps({
  window: { type: Object, default: null },
  metric: { type: String, default: "engagements" },
  metricLabel: { type: String, default: "" },
  cutoff: { type: Boolean, default: false },
});

const status = computed(() => statusMeta(props.window?.status));
const hasMetrics = computed(() => Boolean(props.window?.hasMetrics));
const primary = computed(() => props.window?.metrics?.[props.metric] ?? null);
const reach = computed(() => props.window?.metrics?.reach ?? null);
</script>

<template>
  <div
    class="window-cell"
    :class="[`tone-${status.tone}`, { cutoff, empty: !window, 'has-data': hasMetrics }]"
  >
    <template v-if="window">
      <span
        class="value"
        :class="{ missing: primary === null }"
        :title="primary !== null ? formatNumber(primary) : undefined"
      >
        {{ formatMetric(primary) }}
      </span>
      <span class="caption" :class="{ 'status-caption': !hasMetrics }">
        <template v-if="hasMetrics">
          <template v-if="metric !== 'reach' && reach !== null">
            Alcance {{ formatMetric(reach) }}
          </template>
          <template v-else>{{ metricLabel }}</template>
        </template>
        <template v-else>{{ status.label }}</template>
      </span>
    </template>
    <template v-else>
      <span class="value missing">—</span>
      <span class="caption">Sin registro</span>
    </template>
  </div>
</template>

<style scoped>
.window-cell {
  display: flex;
  min-width: 84px;
  flex-direction: column;
  gap: 1px;
  padding: 5px 8px;
  border-left: 3px solid transparent;
  border-radius: 7px;
}

.window-cell.has-data {
  background: #fbfaf7;
}

.window-cell.cutoff {
  border-left-color: var(--brand);
  background: #fff7ef;
}

.window-cell.empty .caption {
  color: #a8b0ba;
}

.value {
  color: var(--ink);
  font-size: 1rem;
  font-variant-numeric: tabular-nums;
  font-weight: 800;
  line-height: 1.2;
}

.value.missing {
  color: #b8bfc9;
  font-weight: 700;
}

.caption {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  overflow: hidden;
  color: var(--muted);
  font-size: 0.68rem;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.caption.status-caption {
  color: var(--tone-color);
}

.caption.status-caption::before {
  width: 6px;
  height: 6px;
  flex: none;
  border-radius: 50%;
  background: currentColor;
  content: "";
}
</style>
