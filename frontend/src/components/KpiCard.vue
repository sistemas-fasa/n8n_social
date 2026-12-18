<script setup>
import AppIcon from "./AppIcon.vue";

defineProps({
  label: { type: String, required: true },
  value: { type: String, required: true },
  hint: { type: String, default: "" },
  icon: { type: String, default: "activity" },
  tone: { type: String, default: "blue" },
});
</script>

<template>
  <article class="kpi-card" :class="`kpi-${tone}`">
    <span class="kpi-icon"><AppIcon :name="icon" :size="19" /></span>
    <div class="kpi-body">
      <p class="kpi-label">{{ label }}</p>
      <p class="kpi-value">{{ value }}</p>
      <p class="kpi-hint">{{ hint }}</p>
    </div>
  </article>
</template>

<style scoped>
.kpi-card {
  --tone: #2563eb;
  --tone-soft: #eff6ff;
  display: flex;
  align-items: flex-start;
  gap: 12px;
  min-width: 0;
  padding: 16px;
  border: 1px solid var(--line);
  border-radius: 16px;
  background: var(--surface);
  box-shadow: var(--shadow-sm);
}

.kpi-blue {
  --tone: #1d4ed8;
  --tone-soft: #eff6ff;
}

.kpi-orange {
  --tone: #c2410c;
  --tone-soft: #fff4e8;
}

.kpi-pink {
  --tone: #be185d;
  --tone-soft: #fdf2f8;
}

.kpi-violet {
  --tone: #6d28d9;
  --tone-soft: #f5f3ff;
}

.kpi-green {
  --tone: #047857;
  --tone-soft: #ecfdf5;
}

.kpi-amber {
  --tone: #b45309;
  --tone-soft: #fffbeb;
}

.kpi-icon {
  display: grid;
  flex: none;
  width: 36px;
  height: 36px;
  place-items: center;
  border-radius: 11px;
  color: var(--tone);
  background: var(--tone-soft);
}

.kpi-body {
  min-width: 0;
}

.kpi-label {
  margin: 0;
  overflow: hidden;
  color: var(--muted);
  font-size: 0.72rem;
  font-weight: 800;
  letter-spacing: 0.06em;
  text-overflow: ellipsis;
  text-transform: uppercase;
  white-space: nowrap;
}

.kpi-value {
  margin: 3px 0 0;
  color: var(--ink);
  font-size: clamp(1.4rem, 2.4vw, 1.8rem);
  font-variant-numeric: tabular-nums;
  font-weight: 800;
  letter-spacing: -0.02em;
  line-height: 1.1;
}

.kpi-hint {
  margin: 4px 0 0;
  color: var(--muted);
  font-size: 0.72rem;
  line-height: 1.3;
}
</style>
