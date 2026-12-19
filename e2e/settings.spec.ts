import { expect, test } from "@playwright/test";
import { completeOnboarding, resetAndLogin } from "./helpers";

test.describe("impostazioni", () => {
  test.beforeEach(async ({ page }) => {
    await resetAndLogin(page);
    await completeOnboarding(page);
    await page.goto("/settings");
    await expect(page.getByRole("heading", { name: "Impostazioni" })).toBeVisible();
  });

  test("cambia il raggio dalla pagina zona", async ({ page }) => {
    await page.getByRole("link", { name: /Zona e raggio/ }).click();
    await expect(page.getByRole("heading", { name: "Zona e raggio" })).toBeVisible();
    await page.getByLabel("Raggio in chilometri").fill("80");
    await page.getByRole("button", { name: "Salva", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Impostazioni" })).toBeVisible();
    await expect(page.getByText("Milano · 80 km")).toBeVisible();
  });

  test("cambia il nome dalla pagina profilo", async ({ page }) => {
    await page.getByRole("link", { name: /Giulia Rossi/ }).click();
    await expect(page.getByRole("heading", { name: "Profilo" })).toBeVisible();
    await page.getByLabel("Nome", { exact: true }).fill("Marta");
    await page.getByRole("button", { name: "Salva", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Impostazioni" })).toBeVisible();
    await expect(page.getByText("Marta Rossi")).toBeVisible();
  });

  test("aggiunge e rimuove chi segui", async ({ page }) => {
    await page.getByRole("link", { name: /Chi segui/ }).click();
    await expect(page.getByRole("heading", { name: "Chi segui" })).toBeVisible();
    const follow = page.getByRole("combobox", { name: "Quali artisti vuoi seguire?" });
    await follow.fill("Marta Venti");
    await follow.press("Enter");
    const remove = page.getByRole("button", { name: "Rimuovi Marta Venti" });
    await expect(remove).toBeVisible();
    await remove.click();
    await expect(remove).toHaveCount(0);
  });
});
