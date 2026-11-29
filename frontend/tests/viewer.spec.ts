import { expect, test } from "@playwright/test";
import { readFile } from "node:fs/promises";

// Synthetic read-only viewer over a freshly generated snapshot.
test.use({ baseURL: "http://127.0.0.1:4178" });

test("browses the read-only copy and downloads a statement from a row", async ({
  page,
}, info) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const writes: string[] = [];
  page.on("request", (request) => {
    if (!["GET", "HEAD"].includes(request.method()))
      writes.push(`${request.method()} ${request.url()}`);
  });
  await page.goto("/");
  await expect(
    page.getByText("Copia de solo lectura · actualizada el 27-Nov-2026 18:30", {
      exact: true,
    }),
  ).toBeVisible();
  await expect(page.getByText(/No se pudo actualizar/)).toHaveCount(0);
  await expect(
    page.getByRole("heading", { name: "Todos los clientes", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Bienvenido de nuevo" }),
  ).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Cerrar sesión" })).toHaveCount(
    0,
  );
  await expect(page.getByRole("button", { name: /Nuevo cliente/ })).toHaveCount(
    0,
  );
  await page.getByLabel("Buscar en todos los clientes").fill("ñandú");
  await page
    .locator(".accounts-list")
    .getByRole("button", { name: /Cuenta sintética Ñandú/ })
    .click();
  await expect(
    page.getByRole("heading", { name: "Cuenta sintética Ñandú", exact: true }),
  ).toBeVisible();
  for (const name of [
    "Nueva entrega",
    "Registrar pago",
    "Iniciar transferencia",
    "Archivar cliente",
    "Restaurar cliente",
  ])
    await expect(page.getByRole("button", { name })).toHaveCount(0);
  if (info.project.name === "mobile")
    await expect(
      page.getByRole("button", { name: "Cambiar cliente" }),
    ).toBeVisible();
  await page
    .getByRole("button", {
      name: /Seleccionar movimiento 2: Entrega sintética/,
    })
    .filter({ visible: true })
    .click();
  await expect(page.getByRole("button", { name: /Editar/ })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Eliminar/ })).toHaveCount(0);
  const downloaded = page.waitForEvent("download");
  await page
    .getByRole("button", { name: "Descargar PDF desde aquí", exact: true })
    .click();
  const file = await downloaded;
  expect(await file.failure()).toBeNull();
  expect(file.suggestedFilename()).toBe("Resumen Cuenta sintética Ñandú.pdf");
  const content = await readFile((await file.path())!);
  expect(content.subarray(0, 5).toString()).toBe("%PDF-");
  // Archived accounts stay available for consultation, as on the PC.
  await page.getByRole("button", { name: "Todos los clientes" }).click();
  await page.locator(".accounts-overview .archive-list summary").click();
  await expect(
    page
      .getByRole("list", { name: "Clientes archivados" })
      .getByRole("button", { name: /Cuenta archivada/ }),
  ).toBeVisible();
  expect(writes).toEqual([]);
  expect(errors).toEqual([]);
});

test("rejects writes on the server and warns when the copy is stale", async ({
  page,
}) => {
  const origin = { Origin: "http://127.0.0.1:4178" };
  for (const [method, path] of [
    ["POST", "/api/clients"],
    ["PUT", "/api/clients/1/archive"],
    ["POST", "/api/clients/1/deliveries"],
    ["DELETE", "/api/clients/1/movements/2"],
    ["POST", "/api/work-sessions"],
  ])
    expect([404, 405]).toContain(
      (
        await page.request.fetch(path, {
          method,
          headers: origin,
          data: { nombre: "Cuenta" },
        })
      ).status(),
    );
  await page.route("**/api/viewer/info", async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: { ...(await response.json()), desactualizado: true },
    });
  });
  await page.goto("/");
  await expect(
    page.getByText(
      "No se pudo actualizar; mostrando la última copia disponible.",
      { exact: true },
    ),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Todos los clientes", exact: true }),
  ).toBeVisible();
});
