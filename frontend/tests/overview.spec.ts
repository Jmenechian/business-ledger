import { expect, test } from "@playwright/test";

test("overview labels, navigation and signed red balances", async ({
  page,
}, info) => {
  const creditColor =
    info.project.name === "desktop" ? "rgb(255, 155, 150)" : "rgb(180, 35, 24)";
  await page.goto("/?demo=1");
  const overview = page.getByRole("region", { name: "Todos los clientes" });
  await expect(overview).toBeVisible();
  await expect(overview.getByText("Nos debe", { exact: true })).toHaveCount(2);
  await expect(overview.getByText("A su favor", { exact: true })).toBeVisible();
  await expect(overview.getByText("Al día", { exact: true })).toBeVisible();
  const credit = overview.getByRole("button", { name: /Textiles del Sur/ });
  await expect(credit).toContainText("$ -5.000");
  await expect(credit.locator("strong.mono")).toHaveCSS("color", creditColor);
  await expect(
    overview.getByRole("button", { name: /Cuenta al día/ }),
  ).toContainText("$ 0");
  await page.screenshot({
    path: `../tmp/ui/overview-${info.project.name}.png`,
    fullPage: true,
  });
  await credit.click();
  await expect(page.locator(".balance-summary strong")).toHaveText("$ -5.000");
  await expect(page.locator(".balance-summary strong")).toHaveCSS(
    "color",
    creditColor,
  );
  await expect(page.locator(".balance-summary")).toContainText("A su favor");
  if (info.project.name === "mobile") {
    const saldo = page.locator(".movement-card-bottom b").last();
    await expect(saldo).toHaveText("$ -5.000");
    await expect(saldo).toHaveCSS("color", creditColor);
    await page.screenshot({
      path: "../tmp/ui/credit-mobile.png",
      fullPage: true,
    });
    await page
      .getByRole("button", { name: "Tabla completa", exact: true })
      .click();
  }
  await expect(page.locator(".balance-cell").last()).toHaveText("$ -5.000");
  await expect(page.locator(".balance-cell").last()).toHaveCSS(
    "color",
    creditColor,
  );
  if (info.project.name === "mobile")
    await page.getByRole("button", { name: "Cambiar cliente" }).click();
  await expect(
    page
      .locator(".client-item")
      .filter({ hasText: "Textiles del Sur" })
      .locator(".credit-text"),
  ).toHaveCSS("color", creditColor);
  if (info.project.name === "mobile")
    await page
      .getByRole("button", { name: "Cerrar clientes", exact: true })
      .click();
  await page
    .getByRole("button", { name: "Todos los clientes", exact: true })
    .click();
  await expect(overview).toBeVisible();
  await page
    .getByRole("button", { name: "Actualizar saldos", exact: true })
    .click();
  await expect(overview).toBeVisible();
  await overview.getByRole("button", { name: /Cuenta al día/ }).click();
  await expect(page.locator(".balance-summary strong")).toHaveText("$ 0");
  await expect(page.locator(".balance-summary")).toContainText("Al día");
  await page
    .getByRole("button", { name: "Todos los clientes", exact: true })
    .click();
  await overview.getByRole("button", { name: /Taller Aurora/ }).click();
  await expect(page.locator(".balance-summary")).toContainText("Nos debe");
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
});

test("overview remains readable at 320px with long client names", async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 740 });
  await page.goto("/?demo=1");
  await page
    .locator(".accounts-tools")
    .getByRole("button", { name: "Nuevo cliente" })
    .click();
  const name =
    "Cliente sintético con un nombre muy largo para comprobar el teléfono";
  await page.getByLabel("Nombre del cliente").fill(name);
  await page
    .getByRole("button", { name: "Crear cliente", exact: true })
    .click();
  await expect(page.getByRole("heading", { name, exact: true })).toBeVisible();
  await page
    .getByRole("button", { name: "Todos los clientes", exact: true })
    .click();
  await page.getByLabel("Buscar en todos los clientes").fill(name);
  await expect(page.locator(".accounts-list .account-item")).toHaveCount(1);
  await expect(
    page.getByRole("list", { name: "Saldos por cliente" }),
  ).toContainText("Al día");
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await page.screenshot({ path: "../tmp/ui/overview-320.png", fullPage: true });
});
