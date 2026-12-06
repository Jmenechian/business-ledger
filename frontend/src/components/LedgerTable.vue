<script setup lang="ts">
import { computed, nextTick, ref, watch } from "vue";
import { List, Table2, LockKeyhole } from "@lucide/vue";
import type { Movement } from "../types";
import { dateLabel, money, unitPrice, timestampLabel } from "../utils/format";

const props = defineProps<{
  clientId: number | null;
  rows: Movement[];
  selected: number | null;
  loading: boolean;
}>();
defineEmits<{ select: [id: number] }>();
const mode = ref<"summary" | "table">("summary");
const tableScroll = ref<HTMLElement | null>(null);
const cards = ref<HTMLElement | null>(null);
let lastClient: number | null = null;
let lastMode = "";
let lastElement: HTMLElement | null = null;
watch(
  [() => props.clientId, () => props.loading, mode],
  async ([client, loading, view]) => {
    if (loading || client === null) return;
    await nextTick();
    if (props.loading || props.clientId !== client || mode.value !== view)
      return;
    const visibleCards =
      cards.value && cards.value.offsetParent !== null ? cards.value : null;
    const element = visibleCards ?? tableScroll.value;
    if (client === lastClient && view === lastMode && element === lastElement)
      return;
    if (visibleCards) {
      visibleCards.lastElementChild?.scrollIntoView({
        block: "end",
        behavior: "auto",
      });
    } else if (tableScroll.value) {
      tableScroll.value.scrollTop = tableScroll.value.scrollHeight;
    }
    lastClient = client;
    lastMode = view;
    lastElement = element;
  },
  { immediate: true, flush: "post" },
);
const nativeCount = computed(
  () => props.rows.filter((row) => row.origin === "native").length,
);
</script>

<template>
  <section class="ledger-panel" aria-labelledby="history-title">
    <div class="panel-heading">
      <div>
        <h2 id="history-title">Historial de movimientos</h2>
        <span class="muted"
          >{{ rows.length }} movimientos
          <span class="desktop-only">· Orden de registro</span></span
        >
      </div>
      <div class="view-switch mobile-only" aria-label="Vista del historial">
        <button
          :class="{ active: mode === 'summary' }"
          aria-label="Vista resumida"
          :aria-pressed="mode === 'summary'"
          @click="mode = 'summary'"
        >
          <List :size="18" /></button
        ><button
          :class="{ active: mode === 'table' }"
          aria-label="Tabla completa"
          :aria-pressed="mode === 'table'"
          @click="mode = 'table'"
        >
          <Table2 :size="18" />
        </button>
      </div>
      <span class="record-order desktop-only"
        ><span class="status-dot"></span> Libro actualizado</span
      >
    </div>
    <div v-if="loading && !rows.length" class="empty-state" role="status">
      <span class="spinner"></span>
      <h3>Cargando cuenta…</h3>
    </div>
    <div v-else-if="!rows.length" class="empty-state">
      <Table2 :size="32" />
      <h3>Una cuenta lista para empezar</h3>
      <p>
        Registrá la primera entrega o un pago.<br />Cada movimiento quedará en
        este historial.
      </p>
    </div>
    <template v-else>
      <div
        ref="tableScroll"
        class="table-scroll"
        :class="{ 'mobile-table': mode === 'table' }"
        tabindex="0"
        aria-label="Libro completo; desplazamiento horizontal disponible"
      >
        <table>
          <caption class="sr-only">
            Cuenta corriente en orden contable. Seleccioná un movimiento para
            consultar sus acciones.
          </caption>
          <thead>
            <tr>
              <th class="row-number" scope="col">#</th>
              <th scope="col" class="numeric">Cant</th>
              <th scope="col">Detalle</th>
              <th scope="col" class="numeric">P. Unit</th>
              <th scope="col">N° Rem</th>
              <th scope="col">Fecha</th>
              <th
                scope="col"
                class="desktop-only"
                title="Fecha original de alta · Buenos Aires"
              >
                Registrado
              </th>
              <th scope="col" class="numeric">Debe</th>
              <th scope="col" class="numeric">Haber</th>
              <th scope="col" class="numeric">Saldo</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="(row, index) in rows"
              :key="row.id"
              :class="{
                'payment-row': row.haber > 0,
                'selected-row': selected === row.id,
              }"
            >
              <td class="row-number">{{ index + 1 }}</td>
              <td class="numeric mono">{{ row.cant ?? "—" }}</td>
              <td class="description-cell">
                <button
                  class="row-select"
                  :aria-label="`Seleccionar movimiento ${index + 1}: ${row.detalle}`"
                  :aria-pressed="selected === row.id"
                  @click="$emit('select', row.id)"
                >
                  <span v-if="row.haber > 0" class="payment-tag">PAGO</span
                  >{{ row.detalle
                  }}<LockKeyhole
                    v-if="row.origin === 'imported'"
                    :size="12"
                    aria-label="Histórico protegido"
                  />
                </button>
              </td>
              <td
                class="numeric mono"
                :title="
                  row.precio_unitario === null && unitPrice(row) !== null
                    ? 'Precio calculado para consulta; el historial no se modifica'
                    : undefined
                "
              >
                {{ unitPrice(row) === null ? "—" : money(unitPrice(row)!)
                }}<span
                  v-if="row.precio_unitario === null && unitPrice(row) !== null"
                  class="derived-mark"
                  >*</span
                >
              </td>
              <td class="reference-cell">{{ row.n_remito || "—" }}</td>
              <td class="date-cell">{{ dateLabel(row.fecha) }}</td>
              <td class="date-cell desktop-only">
                {{ timestampLabel(row.added_date, false) }}
              </td>
              <td class="numeric mono">
                {{ row.debe ? money(row.debe) : "—" }}
              </td>
              <td class="numeric mono payment-amount">
                {{ row.haber ? money(row.haber) : "—" }}
              </td>
              <td
                class="numeric mono balance-cell"
                :class="{ 'credit-text': row.saldo < 0 }"
              >
                {{ money(row.saldo) }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div
        v-if="mode === 'summary'"
        ref="cards"
        class="movement-cards mobile-only"
      >
        <button
          v-for="(row, index) in rows"
          :key="row.id"
          class="movement-card"
          :class="{ selected: selected === row.id }"
          :aria-label="`Seleccionar movimiento ${index + 1}: ${row.detalle}`"
          :aria-pressed="selected === row.id"
          @click="$emit('select', row.id)"
        >
          <span class="movement-card-top">
            <span class="movement-card-description">
              <span class="movement-card-title">
                <span v-if="row.cant !== null" class="movement-card-quantity">{{
                  row.cant
                }}</span>
                <strong>{{ row.detalle }}</strong>
              </span>
              <small>
                <template v-if="row.cant !== null">
                  {{ unitPrice(row) === null ? "—" : money(unitPrice(row)!) }} /
                  unidad ·
                </template>
                {{ dateLabel(row.fecha) }}
              </small>
            </span>
            <span
              class="movement-card-amount"
              :class="{ 'payment-amount': row.haber > 0 }"
            >
              <small>{{ row.haber > 0 ? "Pago" : "Total" }}</small>
              <strong
                >{{ row.haber > 0 ? "− " : ""
                }}{{ money(row.haber || row.debe) }}</strong
              >
            </span>
          </span>
          <span class="movement-card-bottom">
            <span
              >Saldo
              <b :class="{ 'credit-text': row.saldo < 0 }">{{
                money(row.saldo)
              }}</b></span
            >
          </span>
        </button>
      </div>
    </template>
    <div class="table-foot">
      <span><LockKeyhole :size="13" /> El historial importado se conserva.</span
      ><span class="desktop-only"
        >{{ nativeCount }} movimientos nuevos · * Precio calculado</span
      >
    </div>
  </section>
</template>
