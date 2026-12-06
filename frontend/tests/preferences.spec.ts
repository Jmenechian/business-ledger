import { expect, test } from "@playwright/test";

test("drafts survive closing, archive is reversible and desktop theme leaves mobile light", async ({
  page,
}, info) => {
  await page.goto("/?demo=1");
  await page
    .locator(".accounts-list")
    .getByRole("button", { name: /Taller Aurora/ })
    .click();
  await expect(page.getByText("Total debe", { exact: true })).toHaveCount(0);
  if (info.project.name === "desktop") {
    await expect(
      page.getByRole("columnheader", { name: "Registrado" }),
    ).toBeVisible();
    await expect(page.locator("html")).toHaveCSS(
      "background-color",
      "rgb(17, 25, 22)",
    );
    await page.getByRole("button", { name: "Usar modo claro" }).click();
    await expect(page.locator("html")).toHaveCSS(
      "background-color",
      "rgb(245, 247, 245)",
    );
    await page.getByRole("button", { name: "Usar modo oscuro" }).click();
  } else {
    await expect(page.locator("html")).toHaveCSS(
      "background-color",
      "rgb(245, 247, 245)",
    );
  }
  await page
    .getByRole("button", { name: "Nueva entrega", exact: true })
    .click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Detalle").fill("Borrador sintético");
  await dialog.getByLabel("Cantidad").fill("002");
  await dialog.getByRole("button", { name: "Volver a la cuenta" }).click();
  await page
    .getByRole("button", { name: "Registrar pago", exact: true })
    .click();
  await dialog.getByLabel("Importe recibido").fill("10");
  await dialog.getByLabel("Fecha", { exact: false }).fill("2026-11-15");
  await dialog.getByRole("button", { name: "Volver a la cuenta" }).click();
  await page
    .getByRole("button", { name: "Nueva entrega", exact: true })
    .click();
  await expect(dialog.getByLabel("Detalle")).toHaveValue("Borrador sintético");
  await expect(dialog.getByLabel("Cantidad")).toHaveValue("002");
  await dialog.getByLabel("Precio unitario").fill("5");
  await dialog.getByRole("button", { name: "Guardar entrega" }).click();
  await expect(dialog).not.toBeVisible();
  await page
    .getByRole("button", { name: "Registrar pago", exact: true })
    .click();
  await expect(dialog.getByLabel("Importe recibido")).toHaveValue("");
  await dialog.getByRole("button", { name: "Volver a la cuenta" }).click();
  await page
    .getByRole("button", { name: "Archivar cliente", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Restaurar cliente" }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Todos los clientes", exact: true })
    .click();
  const overview = page.locator(".accounts-overview");
  await expect(
    overview
      .locator(":scope > .accounts-list")
      .getByRole("button", { name: /Taller Aurora/ }),
  ).toHaveCount(0);
  await overview.locator("summary").click();
  await overview.getByRole("button", { name: /Taller Aurora/ }).click();
  await page.getByRole("button", { name: "Restaurar cliente" }).click();
  await expect(
    page.getByRole("button", { name: "Archivar cliente", exact: true }),
  ).toBeVisible();
  await page.screenshot({
    path: `../tmp/desktop-changes-${info.project.name}.png`,
    fullPage: true,
  });
});
