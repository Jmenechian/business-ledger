import type { LedgerAPI } from "../types";
import { ApiError } from "./client";
import { timestampLabel } from "../utils/format";

export interface ViewerInfo {
  solo_lectura: boolean;
  publicado: string | null;
  descargado: string | null;
  desactualizado: boolean;
  sin_copia: boolean;
  error: string | null;
}

// The read-only viewer is recognized at runtime: only its server answers
// /api/viewer/info. The writer server requires login there (401) and the
// development server returns HTML, so both keep the normal application.
export async function detectViewer(
  fetcher: typeof fetch = fetch,
): Promise<ViewerInfo | null> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 5000);
  try {
    const response = await fetcher("/api/viewer/info", {
      credentials: "same-origin",
      signal: controller.signal,
    });
    if (!response.ok) return null;
    const info = await response.json();
    return info?.solo_lectura === true ? (info as ViewerInfo) : null;
  } catch {
    return null;
  } finally {
    clearTimeout(timeout);
  }
}

function readOnly(): Promise<never> {
  return Promise.reject(new ApiError("Esta copia es de solo lectura.", 405));
}

// Reads go to the viewer; writes never leave the browser. The server rejects
// them anyway because the viewer registers no write routes.
export function readOnlyAPI(base: LedgerAPI): LedgerAPI {
  return {
    clients: () => base.clients(),
    movements: (id) => base.movements(id),
    activeWorkSession: async () => null,
    priceSuggestions: async () => [],
    workSessions: async () => [],
    backupStatus: async () => ({ activo: false, ultimo: null, error: null }),
    login: readOnly,
    logout: readOnly,
    createClient: readOnly,
    archiveClient: readOnly,
    createMovement: readOnly,
    editMovement: readOnly,
    deleteMovement: readOnly,
    startWorkSession: readOnly,
    finishWorkSession: readOnly,
  };
}

export interface ViewerBanner {
  text: string;
  warning: string;
}

export function viewerBanner(info: ViewerInfo): ViewerBanner {
  const updated = info.publicado
    ? `actualizada el ${timestampLabel(info.publicado).replace(" · ", " ")}`
    : "sin fecha de actualización";
  if (info.sin_copia)
    return {
      text: "Copia de solo lectura · todavía no hay ninguna copia",
      warning: "No se pudo actualizar y todavía no hay una copia disponible.",
    };
  if (info.error)
    return { text: `Copia de solo lectura · ${updated}`, warning: info.error };
  return {
    text: `Copia de solo lectura · ${updated}`,
    warning: info.desactualizado
      ? "No se pudo actualizar; mostrando la última copia disponible."
      : "",
  };
}
