<script setup lang="ts">
import { computed, ref } from "vue";
import { ChevronRight, Plus, RefreshCw, Search } from "@lucide/vue";
import type { Client } from "../types";
import { balanceLabel, money } from "../utils/format";

const props = defineProps<{
  clients: Client[];
  loading: boolean;
  readOnly?: boolean;
}>();
defineEmits<{ select: [id: number]; refresh: []; create: [] }>();
const query = ref("");
const filtered = computed(() =>
  props.clients.filter(
    (client) =>
      !client.archived &&
      client.nombre
        .toLocaleLowerCase("es")
        .includes(query.value.toLocaleLowerCase("es")),
  ),
);
const archived = computed(() =>
  props.clients.filter(
    (client) =>
      client.archived &&
      client.nombre
        .toLocaleLowerCase("es")
        .includes(query.value.toLocaleLowerCase("es")),
  ),
);
</script>

<template>
  <section class="accounts-overview" aria-labelledby="accounts-title">
    <div class="workspace-title">
      <div>
        <p class="eyebrow">CUENTAS CORRIENTES</p>
        <h1 id="accounts-title">Todos los clientes</h1>
        <p class="subtitle">
          Saldos actuales. Seleccioná un cliente para ver su historial.
        </p>
      </div>
      <button
        class="button secondary refresh-button"
        :disabled="loading"
        aria-label="Actualizar saldos"
        @click="$emit('refresh')"
      >
        <RefreshCw :size="16" :class="{ spinning: loading }" />
        <span class="desktop-only">Actualizar</span>
      </button>
    </div>
    <div class="accounts-tools">
      <label class="search-box"
        ><Search :size="17" /><input
          v-model="query"
          type="search"
          placeholder="Buscar cliente…"
          aria-label="Buscar en todos los clientes"
      /></label>
      <button
        v-if="!readOnly"
        class="button secondary"
        @click="$emit('create')"
      >
        <Plus :size="17" /> Nuevo cliente
      </button>
    </div>
    <p v-if="loading" class="muted" role="status">Actualizando saldos…</p>
    <p v-if="!filtered.length && !loading" class="empty-state muted">
      {{
        query
          ? "No hay coincidencias."
          : readOnly
            ? "No hay clientes en esta copia."
            : "Todavía no hay clientes. Creá una cuenta para empezar."
      }}
    </p>
    <ul class="accounts-list" aria-label="Saldos por cliente">
      <li v-for="client in filtered" :key="client.id">
        <button
          class="account-item"
          :disabled="loading"
          @click="$emit('select', client.id)"
        >
          <strong class="account-name">{{ client.nombre }}</strong>
          <span class="account-balance">
            <span>{{ balanceLabel(client.saldo) }}</span>
            <strong class="mono" :class="{ 'credit-text': client.saldo < 0 }">{{
              money(client.saldo)
            }}</strong>
          </span>
          <ChevronRight :size="18" />
        </button>
      </li>
    </ul>
    <details class="archive-list">
      <summary>
        Archivo <span class="count">{{ archived.length }}</span>
      </summary>
      <p v-if="!archived.length" class="muted sidebar-empty">
        No hay clientes archivados.
      </p>
      <ul class="accounts-list" aria-label="Clientes archivados">
        <li v-for="client in archived" :key="client.id">
          <button
            class="account-item"
            :disabled="loading"
            @click="$emit('select', client.id)"
          >
            <strong class="account-name">{{ client.nombre }}</strong>
            <span class="account-balance"
              ><span>{{ balanceLabel(client.saldo) }}</span
              ><strong
                class="mono"
                :class="{ 'credit-text': client.saldo < 0 }"
                >{{ money(client.saldo) }}</strong
              ></span
            ><ChevronRight :size="18" />
          </button>
        </li>
      </ul>
    </details>
  </section>
</template>
