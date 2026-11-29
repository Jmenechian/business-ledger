<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import {
  BookOpen,
  ChevronDown,
  Plus,
  ArrowDownLeft,
  RefreshCw,
  LogOut,
  Menu,
  Pencil,
  Trash2,
  X,
  LockKeyhole,
  Archive,
  Sun,
  Moon,
  Info,
  Check,
  ChevronRight,
  Download,
  Eye,
  TriangleAlert,
} from "@lucide/vue";
import ClientSidebar from "./components/ClientSidebar.vue";
import AccountsOverview from "./components/AccountsOverview.vue";
import LedgerTable from "./components/LedgerTable.vue";
import LoginView from "./components/LoginView.vue";
import MovementForm from "./components/MovementForm.vue";
import ClientForm from "./components/ClientForm.vue";
import FormDialog from "./components/FormDialog.vue";
import WorkSessionPanel from "./components/WorkSessionPanel.vue";
import WorkSessionSummary from "./components/WorkSessionSummary.vue";
import WorkSessionHistory from "./components/WorkSessionHistory.vue";
import { ApiError, httpAPI } from "./api/client";
import { savePDF, statementPDF, summaryFilename } from "./api/reports";
import { demoAPI } from "./demo/api";
import {
  detectViewer,
  readOnlyAPI,
  viewerBanner,
  type ViewerInfo,
} from "./api/viewer";
import { useLedger } from "./composables/useLedger";
import { balanceLabel, dateLabel, money } from "./utils/format";

const props = defineProps<{ viewer?: ViewerInfo | null }>();
const demo = new URLSearchParams(window.location.search).get("demo") === "1";
const encrypted = window.location.protocol === "https:";
// Read-only copy: no login and no write controls; the server has no write routes.
const readOnly = !demo && !!props.viewer;
const viewerInfo = ref<ViewerInfo | null>(props.viewer ?? null);
const banner = computed(() =>
  viewerInfo.value ? viewerBanner(viewerInfo.value) : null,
);
const api = demo ? demoAPI() : readOnly ? readOnlyAPI(httpAPI()) : httpAPI();
const ledger = useLedger(api);
const pdfBusy = ref(false);
const pdfError = ref("");
const {
  authenticated,
  loading,
  busy,
  sidebar,
  clients,
  rows,
  clientID,
  selectedID,
  error,
  formError,
  toast,
  editor,
  editorOpen,
  clientForm,
  deleting,
  current,
  selected,
  workSession,
  workHistory,
  summary,
  historyOpen,
} = ledger;
const dark = ref(true);
try {
  dark.value = localStorage.getItem("ledger-desktop-theme") !== "light";
} catch {
  /* Preference storage is optional. */
}
function applyTheme() {
  document.documentElement.dataset.desktopTheme = dark.value ? "dark" : "light";
}
function toggleTheme() {
  dark.value = !dark.value;
  applyTheme();
  try {
    localStorage.setItem("ledger-desktop-theme", dark.value ? "dark" : "light");
  } catch {
    /* Keep the in-memory preference. */
  }
}
applyTheme();
const disabled = computed(
  () =>
    loading.value || busy.value || !current.value || !!editor.value?.uncertain,
);
onMounted(() => ledger.refresh());
async function refresh(preferred?: number | null) {
  if (readOnly) viewerInfo.value = (await detectViewer()) ?? viewerInfo.value;
  await ledger.refresh(preferred);
}
function newClient() {
  formError.value = "";
  clientForm.value = true;
  sidebar.value = false;
}
function requestDelete() {
  formError.value = "";
  deleting.value = selected.value ?? null;
}
async function downloadPDF() {
  if (!current.value || !selected.value || pdfBusy.value) return;
  const client = current.value.id;
  const filename = summaryFilename(current.value.nombre);
  const movement = selected.value.id;
  pdfBusy.value = true;
  pdfError.value = "";
  try {
    savePDF(await statementPDF(client, movement), filename);
  } catch (error) {
    pdfError.value = (error as Error).message;
    if (error instanceof ApiError && error.status === 401)
      await ledger.refresh();
  } finally {
    pdfBusy.value = false;
  }
}
</script>

<template>
  <LoginView
    v-if="!authenticated && !readOnly"
    :busy="busy || loading"
    :error="error"
    @login="ledger.login"
  />
  <div v-else class="app-shell" :class="{ 'read-only': readOnly }">
    <header class="topbar">
      <a class="brand" :href="demo ? '/?demo=1' : '/'"
        ><span class="brand-mark"><BookOpen :size="21" /></span
        ><span>Business <b>Ledger</b></span></a
      ><span class="topbar-divider desktop-only"></span
      ><span class="topbar-section desktop-only">Cuentas corrientes</span>
      <div class="topbar-right">
        <button
          class="icon-button desktop-only"
          :aria-label="dark ? 'Usar modo claro' : 'Usar modo oscuro'"
          @click="toggleTheme"
        >
          <Sun v-if="dark" :size="18" /><Moon v-else :size="18" />
        </button>
        <span v-if="demo" class="demo-badge"
          >DEMO <span class="desktop-only">· Datos ficticios</span></span
        ><span v-else-if="readOnly" class="private-badge"
          ><Eye :size="15" /> Solo lectura</span
        ><span v-else class="private-badge"
          ><LockKeyhole :size="13" /> Acceso privado</span
        ><button
          v-if="!demo && !readOnly"
          class="icon-button"
          aria-label="Cerrar sesión"
          :disabled="busy"
          @click="ledger.logout"
        >
          <LogOut :size="18" /></button
        ><span class="account-avatar desktop-only" aria-label="Libro de cuentas"
          >BL</span
        >
      </div>
    </header>
    <ClientSidebar
      :clients="clients"
      :selected="clientID"
      :open="sidebar"
      :loading="loading"
      :read-only="readOnly"
      @select="ledger.select"
      @create="newClient"
      @close="sidebar = false"
    />
    <main class="workspace" id="main-content">
      <div
        v-if="banner"
        class="viewer-banner"
        :class="{ 'viewer-warning': banner.warning }"
        role="status"
      >
        <span class="viewer-banner-title"
          ><Eye :size="20" />{{ banner.text }}</span
        ><span v-if="banner.warning" class="viewer-banner-warning"
          ><TriangleAlert :size="20" />{{ banner.warning }}</span
        >
      </div>
      <div class="breadcrumb">
        <button class="overview-link" @click="ledger.showOverview">
          Todos los clientes
        </button>
        <template v-if="current"
          ><ChevronRight :size="13" /><span>Cuenta corriente</span></template
        ><span v-if="demo" class="demo-explanation desktop-only"
          >Los cambios se guardan solo en esta pestaña.</span
        >
      </div>
      <p v-if="error" class="notice error-notice" role="alert">
        {{ error
        }}<button :disabled="loading" @click="refresh()">
          Actualizar cuenta
        </button>
      </p>
      <p v-if="editor?.uncertain && !editorOpen" class="notice">
        <Info :size="18" /> Hay un envío sin confirmar para
        {{ editor.client.nombre }}.<button @click="editorOpen = true">
          Retomar envío
        </button>
      </p>
      <AccountsOverview
        v-if="!current"
        :clients="clients"
        :loading="loading"
        :read-only="readOnly"
        @select="ledger.select"
        @refresh="refresh()"
        @create="newClient"
      />
      <div v-else class="workspace-title">
        <div>
          <button
            class="mobile-client-select mobile-only"
            @click="sidebar = true"
          >
            <Menu :size="18" /> Cambiar cliente<ChevronDown :size="15" />
          </button>
          <p class="eyebrow desktop-only">CUENTA CORRIENTE</p>
          <h1>{{ current?.nombre || "Tu libro de cuentas" }}</h1>
          <p class="subtitle">
            {{
              current
                ? "Cada entrega y cada pago, en orden."
                : "Creá un cliente para empezar a registrar movimientos."
            }}
          </p>
        </div>
        <button
          class="button secondary refresh-button"
          :disabled="loading || busy"
          @click="refresh()"
        >
          <RefreshCw :size="16" :class="{ spinning: loading }" /><span
            class="desktop-only"
            >Actualizar</span
          >
        </button>
      </div>
      <WorkSessionPanel
        v-if="!readOnly"
        :session="workSession"
        :disabled="busy || loading"
        :pending="!!editor?.uncertain"
        :demo="demo"
        @start="ledger.startWorkSession"
        @finish="ledger.finishWorkSession"
        @history="ledger.showWorkHistory"
      />
      <template v-if="current"
        ><section class="account-overview" aria-label="Resumen de la cuenta">
          <div class="balance-summary" :class="{ credit: current.saldo < 0 }">
            <span class="section-label">{{ balanceLabel(current.saldo) }}</span
            ><strong>{{ money(current.saldo) }}</strong
            ><span class="balance-note"
              ><span class="status-dot"></span
              >{{
                current.saldo > 0
                  ? "El cliente tiene un saldo pendiente"
                  : current.saldo < 0
                    ? "Crédito disponible en esta cuenta"
                    : "No hay deuda pendiente"
              }}</span
            >
          </div>
          <button
            v-if="!readOnly"
            class="button secondary archive-client"
            :disabled="disabled"
            @click="ledger.archiveClient"
          >
            <Archive :size="16" />{{
              current.archived ? "Restaurar cliente" : "Archivar cliente"
            }}
          </button>
        </section>
        <div class="ledger-toolbar">
          <div class="toolbar-label">
            <span class="status-dot"></span> Movimientos
            <span class="count">{{ rows.length }}</span>
          </div>
          <div v-if="!readOnly" class="entry-actions">
            <button
              class="button secondary payment-button"
              :disabled="disabled"
              @click="ledger.openEditor('payment')"
            >
              <ArrowDownLeft :size="18" /> Registrar pago</button
            ><button
              class="button primary"
              :disabled="disabled"
              @click="ledger.openEditor('delivery')"
            >
              <Plus :size="19" /> Nueva entrega
            </button>
          </div>
        </div>
        <LedgerTable
          :client-id="clientID"
          :rows="rows"
          :selected="selectedID"
          :loading="loading"
          @select="(id) => (selectedID = selectedID === id ? null : id)"
        />
        <section
          v-if="selected"
          class="selection-panel"
          aria-label="Movimiento seleccionado"
        >
          <div class="selection-info">
            <span class="selection-index"
              >#{{ rows.findIndex((row) => row.id === selected!.id) + 1 }}</span
            ><span
              ><strong>{{ selected.detalle }}</strong
              ><small
                >{{ dateLabel(selected.fecha) }} ·
                {{
                  selected.origin === "imported"
                    ? "Histórico importado · protegido"
                    : selected.modified_at
                      ? "Movimiento nuevo · modificado"
                      : "Movimiento nuevo"
                }}</small
              ></span
            >
          </div>
          <div class="selection-actions">
            <button
              class="button compact secondary pdf-download"
              :disabled="disabled || pdfBusy || demo"
              :title="
                demo
                  ? 'Disponible en la aplicación; esta demo no genera PDF.'
                  : 'Desde esta fila hasta el final del historial'
              "
              @click="downloadPDF"
            >
              <Download :size="15" />
              {{ pdfBusy ? "Generando PDF…" : "Descargar PDF desde aquí" }}
            </button>
            <template v-if="!readOnly && selected.origin === 'native'"
              ><button
                class="button compact secondary"
                :disabled="disabled"
                @click="
                  ledger.openEditor(
                    selected.tipo as 'delivery' | 'payment',
                    selected,
                  )
                "
              >
                <Pencil :size="15" /> Editar</button
              ><button
                class="button compact danger-quiet"
                :disabled="disabled"
                @click="requestDelete"
              >
                <Trash2 :size="15" /> Eliminar
              </button></template
            ><span v-else-if="!readOnly" class="protected-label"
              ><LockKeyhole :size="15" /> Historial protegido</span
            ><button
              class="icon-button"
              aria-label="Deseleccionar movimiento"
              @click="selectedID = null"
            >
              <X :size="17" />
            </button>
          </div>
        </section>
        <p v-if="pdfError" class="notice error-notice" role="alert">
          {{ pdfError }}
        </p>
        <p v-if="readOnly" class="workspace-note">
          <Info :size="14" /> Para descargar un resumen, tocá un movimiento y
          después «Descargar PDF desde aquí».
        </p>
        <p v-else class="workspace-note">
          <Info :size="14" /> Los movimientos se guardan al confirmarlos. Las
          fechas no cambian el orden del libro.
        </p></template
      >
      <footer class="workspace-footer">
        <span
          >Business Ledger <span class="footer-dot">·</span> Tu trabajo, en
          orden.</span
        ><span>{{
          demo
            ? "Demostración con datos sintéticos"
            : readOnly
              ? "Copia de consulta · No se pueden hacer cambios"
              : encrypted
                ? "Libro privado · Conexión segura"
                : "Red local · Acceso con contraseña"
        }}</span>
      </footer>
    </main>
    <div v-if="toast" class="toast" role="status">
      <Check :size="18" />{{ toast
      }}<button
        class="icon-button"
        aria-label="Cerrar aviso"
        @click="toast = ''"
      >
        <X :size="15" />
      </button>
    </div>
    <WorkSessionSummary
      v-if="summary"
      :session="summary"
      :demo="demo"
      @close="summary = null"
    />
    <WorkSessionHistory
      v-if="historyOpen && !summary"
      :sessions="workHistory"
      @close="historyOpen = false"
      @select="
        (session) => {
          historyOpen = false;
          summary = session;
        }
      "
    />
    <MovementForm
      v-if="editor && editorOpen"
      :key="editor.key"
      :client="editor.client"
      :kind="editor.kind"
      :row="editor.row"
      :input="editor.input"
      :draft="editor.uncertain ? undefined : editor.fields"
      @draft-change="ledger.rememberDraft"
      :busy="busy"
      :error="formError"
      :uncertain="editor.uncertain"
      :load-suggestions="api.priceSuggestions"
      @save="ledger.save"
      @close="ledger.closeEditor"
    />
    <ClientForm
      v-if="clientForm"
      :busy="busy"
      :error="formError"
      @save="ledger.createClient"
      @close="clientForm = false"
    />
    <FormDialog
      v-if="deleting"
      title="¿Eliminar este movimiento?"
      subtitle="CORRECCIÓN DE LA CUENTA"
      :busy="busy"
      @close="deleting = null"
      ><div class="dialog-body">
        <p class="delete-description">{{ deleting.detalle }}</p>
        <p class="muted">
          Se quitará del historial visible y se actualizarán los saldos
          posteriores. El historial importado se conserva.
        </p>
        <p v-if="formError" class="form-error" role="alert">{{ formError }}</p>
      </div>
      <footer class="dialog-footer">
        <button
          class="button secondary"
          :disabled="busy"
          @click="deleting = null"
        >
          Cancelar</button
        ><button class="button danger" :disabled="busy" @click="ledger.remove">
          {{ busy ? "Eliminando…" : "Eliminar movimiento" }}
        </button>
      </footer></FormDialog
    >
  </div>
</template>
