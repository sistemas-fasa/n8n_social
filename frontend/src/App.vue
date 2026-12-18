<script setup>
import TrackingDashboard from "./components/TrackingDashboard.vue";
</script>

<template>
  <div class="app">
    <header class="app-header">
      <div class="brand">
        <span class="brand-mark" aria-hidden="true">F</span>
        <div class="brand-text">
          <strong>FASA</strong>
          <span>Ferretería Avenida</span>
        </div>
      </div>
      <nav class="app-nav" aria-label="Secciones">
        <span class="nav-link is-active" aria-current="page">Seguimiento</span>
      </nav>
    </header>

    <main class="app-main">
      <TrackingDashboard />
    </main>

    <footer class="app-footer">
      <span>FASA · Tablero gerencial</span>
      <span>Métricas de Meta recolectadas por n8n</span>
    </footer>
  </div>
</template>
