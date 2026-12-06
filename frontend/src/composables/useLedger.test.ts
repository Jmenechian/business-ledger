import { describe, expect, it, vi } from "vitest";
import { useLedger } from "./useLedger";
import { demoAPI } from "../demo/api";
import { ApiError } from "../api/client";

describe("ledger coordination and safe retries", () => {
  it("warns after finishing a transfer only when its backup failed", async () => {
    const api = demoAPI();
    const ledger = useLedger(api);
    await ledger.refresh(1);
    await ledger.startWorkSession();
    await ledger.finishWorkSession();
    expect(ledger.summary.value?.ended_at).toBeTruthy();
    expect(ledger.error.value).toBe("");
    api.backupStatus = async () => ({
      activo: true,
      ultimo: null,
      error: "no se pudo crear el backup local",
    });
    await ledger.startWorkSession();
    await ledger.finishWorkSession();
    expect(ledger.error.value).toBe(
      "Transferencia guardada, pero falló el backup: no se pudo crear el backup local.",
    );
  });
  it("reports a missing secure random source without locking the interface", async () => {
    const ledger = useLedger(demoAPI());
    await ledger.refresh(1);
    vi.stubGlobal("crypto", undefined);
    try {
      await ledger.startWorkSession();
      expect(ledger.busy.value).toBe(false);
      expect(ledger.error.value).toContain("clave segura");
      ledger.error.value = "";
      ledger.openEditor("delivery");
      expect(ledger.editor.value).toBeNull();
      expect(ledger.error.value).toContain("clave segura");
    } finally {
      vi.unstubAllGlobals();
    }
  });
  it("opens the overview without fetching history and keeps navigation explicit", async () => {
    const api = demoAPI();
    api.movements = vi.fn(api.movements);
    const ledger = useLedger(api);
    await ledger.refresh();
    expect(ledger.authenticated.value).toBe(true);
    expect(ledger.current.value).toBeUndefined();
    expect(api.movements).not.toHaveBeenCalled();
    await ledger.select(3);
    expect(ledger.current.value?.saldo).toBe(-5000);
    ledger.showOverview();
    expect(ledger.current.value).toBeUndefined();
    expect(ledger.rows.value).toEqual([]);
    await ledger.refresh();
    expect(ledger.current.value).toBeUndefined();
    await ledger.login("synthetic");
    expect(ledger.current.value).toBeUndefined();
  });
  it("ignores a pending history response after returning to the overview", async () => {
    const api = demoAPI();
    const ledger = useLedger(api);
    await ledger.refresh();
    const history = await api.movements(1);
    let resolve!: (rows: typeof history) => void;
    api.movements = vi.fn(
      () =>
        new Promise<typeof history>((done) => {
          resolve = done;
        }),
    );
    const selection = ledger.select(1);
    await vi.waitFor(() => expect(api.movements).toHaveBeenCalled());
    ledger.showOverview();
    resolve(history);
    await selection;
    await ledger.refresh();
    expect(ledger.current.value).toBeUndefined();
    expect(ledger.rows.value).toEqual([]);
  });
  it("retains one request and group after an uncertain response, even after closing the form", async () => {
    const api = demoAPI();
    const underlying = api.createMovement;
    const save = vi
      .fn(underlying)
      .mockRejectedValueOnce(new ApiError("Respuesta incierta"));
    api.createMovement = save;
    const ledger = useLedger(api);
    await ledger.refresh(1);
    await ledger.startWorkSession();
    ledger.openEditor("delivery");
    const input = {
      detalle: "Entrega sintética",
      cant: 1,
      precio_unitario: 100,
      n_remito: "",
      fecha: "",
    };
    await ledger.save(input);
    const key = ledger.editor.value!.key;
    expect(ledger.editor.value!.uncertain).toBe(true);
    ledger.closeEditor();
    expect(ledger.editor.value!.key).toBe(key);
    await ledger.save({ ...input, cant: 20 });
    expect(save.mock.calls[1][2]).toEqual(input);
    expect(save.mock.calls[1][3]).toBe(key);
    expect(ledger.workSession.value!.activity_count).toBe(1);
    expect(ledger.editor.value).toBeNull();
  });
  it("keeps a successful save confirmed when the later refresh fails", async () => {
    const api = demoAPI();
    const ledger = useLedger(api);
    await ledger.refresh(1);
    ledger.openEditor("payment");
    api.clients = vi.fn().mockRejectedValue(new ApiError("Sin conexión"));
    await ledger.save({
      detalle: "Pago sintético",
      haber: 10,
      n_remito: "",
      fecha: "2026-10-26",
    });
    expect(ledger.editor.value).toBeNull();
    expect(ledger.toast.value).toBe("Pago guardado.");
    expect(ledger.error.value).toBe("Sin conexión");
  });
  it("distinguishes the initial login screen from a rejected password", async () => {
    const api = demoAPI();
    api.clients = vi.fn().mockRejectedValue(new ApiError("inicie sesión", 401));
    const ledger = useLedger(api);
    await ledger.refresh();
    expect(ledger.error.value).toBe("");
    api.login = vi
      .fn()
      .mockRejectedValue(new ApiError("contraseña incorrecta", 401));
    await ledger.login("incorrecta");
    expect(ledger.error.value).toBe("contraseña incorrecta");
  });
});

it("keeps raw drafts per customer and clears both kinds only after a confirmed save", async () => {
  const api = demoAPI();
  const ledger = useLedger(api);
  await ledger.refresh(1);
  const fields = {
    detalle: "Sin terminar",
    cant: "002",
    precio: "",
    haber: "",
    n_remito: "R",
    fecha: "",
  };
  ledger.openEditor("delivery");
  ledger.rememberDraft(fields);
  ledger.closeEditor();
  ledger.openEditor("payment");
  ledger.rememberDraft({ ...fields, detalle: "Pago parcial", haber: "25" });
  ledger.closeEditor();
  await ledger.select(2);
  ledger.openEditor("delivery");
  expect(ledger.editor.value?.fields).toBeUndefined();
  ledger.closeEditor();
  await ledger.select(1);
  ledger.openEditor("delivery");
  expect(ledger.editor.value?.fields).toEqual(fields);
  const original = api.createMovement;
  api.createMovement = vi
    .fn()
    .mockRejectedValueOnce(new ApiError("Validacion", 400));
  await ledger.save({
    detalle: "Entrega",
    cant: 2,
    precio_unitario: 5,
    n_remito: "",
    fecha: "",
  });
  ledger.closeEditor();
  ledger.openEditor("delivery");
  expect(ledger.editor.value?.fields).toEqual(fields);
  api.createMovement = original;
  await ledger.save({
    detalle: "Entrega",
    cant: 2,
    precio_unitario: 5,
    n_remito: "",
    fecha: "",
  });
  ledger.openEditor("payment");
  expect(ledger.editor.value?.fields).toBeUndefined();
  ledger.closeEditor();
  ledger.openEditor("delivery");
  expect(ledger.editor.value?.fields).toBeUndefined();
});
