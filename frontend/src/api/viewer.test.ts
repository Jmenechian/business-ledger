import { describe, expect, it, vi } from "vitest";
import {
  detectViewer,
  readOnlyAPI,
  viewerBanner,
  type ViewerInfo,
} from "./viewer";
import { demoAPI } from "../demo/api";
import { useLedger } from "../composables/useLedger";

const fresh: ViewerInfo = {
  solo_lectura: true,
  publicado: "2026-11-27T21:30:00+00:00",
  descargado: "2026-11-28T09:00:00+00:00",
  desactualizado: false,
  sin_copia: false,
  error: null,
};

function reply(body: unknown, status = 200, type = "application/json") {
  return vi.fn(
    async () =>
      new Response(typeof body === "string" ? body : JSON.stringify(body), {
        status,
        headers: { "Content-Type": type },
      }),
  ) as unknown as typeof fetch;
}

describe("read-only viewer mode", () => {
  it("is detected only from a viewer info response", async () => {
    expect(await detectViewer(reply(fresh))).toEqual(fresh);
    expect(
      await detectViewer(reply({ error: "inicie sesión" }, 401)),
    ).toBeNull();
    expect(
      await detectViewer(reply("<html></html>", 200, "text/html")),
    ).toBeNull();
    expect(
      await detectViewer(reply({ ...fresh, solo_lectura: false })),
    ).toBeNull();
    const offline = vi.fn(async () => {
      throw new TypeError("sin conexión");
    }) as unknown as typeof fetch;
    expect(await detectViewer(offline)).toBeNull();
  });

  it("shows the publication date and warns about stale or missing copies", () => {
    expect(viewerBanner(fresh)).toEqual({
      text: "Copia de solo lectura · actualizada el 27-Nov-2026 18:30",
      warning: "",
    });
    expect(viewerBanner({ ...fresh, desactualizado: true }).warning).toBe(
      "No se pudo actualizar; mostrando la última copia disponible.",
    );
    const missing = viewerBanner({
      ...fresh,
      publicado: null,
      sin_copia: true,
      desactualizado: true,
    });
    expect(missing.warning).toMatch(/No se pudo actualizar/);
    expect(
      viewerBanner({ ...fresh, desactualizado: true, error: "Copia dañada." })
        .warning,
    ).toBe("Copia dañada.");
  });

  it("reads through the viewer and never sends writes", async () => {
    const base = demoAPI();
    const writes = [
      "createClient",
      "archiveClient",
      "createMovement",
      "editMovement",
      "deleteMovement",
      "startWorkSession",
      "finishWorkSession",
      "login",
      "logout",
    ] as const;
    for (const name of writes) base[name] = vi.fn(base[name]) as never;
    base.activeWorkSession = vi.fn(base.activeWorkSession);
    const api = readOnlyAPI(base);
    const ledger = useLedger(api);
    await ledger.refresh();
    expect(ledger.authenticated.value).toBe(true);
    expect(ledger.clients.value.length).toBeGreaterThan(0);
    await ledger.select(ledger.clients.value[0].id);
    expect(ledger.rows.value.length).toBeGreaterThan(0);
    expect(ledger.workSession.value).toBeNull();
    const row = ledger.rows.value[0];
    await expect(api.createClient("Cuenta")).rejects.toMatchObject({
      status: 405,
      message: "Esta copia es de solo lectura.",
    });
    await expect(api.deleteMovement(row.client_id, row)).rejects.toMatchObject({
      status: 405,
    });
    await ledger.archiveClient();
    await ledger.startWorkSession();
    expect(await api.priceSuggestions(row.client_id, "x")).toEqual([]);
    for (const name of writes) expect(base[name]).not.toHaveBeenCalled();
    expect(base.activeWorkSession).not.toHaveBeenCalled();
  });
});
