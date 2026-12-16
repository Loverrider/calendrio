import { expect, test } from "@playwright/test";
import { completeOnboarding, resetAndLogin, settled, showWeek } from "./helpers";

test("crea, modifica ed elimina un evento; cambio vista", async ({ page }) => {
  await resetAndLogin(page);
  await completeOnboarding(page);
  await showWeek(page);

  await page.getByRole("button", { name: "Nuovo evento", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Titolo").fill("Cena con Giulia");
  await dialog.getByLabel("Inizio").fill("20:00");
  await dialog.getByLabel("Fine").fill("22:00");
  await dialog.getByRole("button", { name: "Salva" }).click();
  await expect(dialog).toBeHidden();

  const card = page.getByRole("button", { name: /Cena con Giulia/ });
  await expect(card).toBeVisible();
  await expect(card).toContainText("20:00 – 22:00");

  await card.click();
  await dialog.getByLabel("Titolo").fill("Cena con Giulia e Marco");
  await dialog.getByRole("button", { name: "Salva" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("button", { name: /Cena con Giulia e Marco/ })).toBeVisible();

  // vista mese e ritorno
  await page.getByRole("button", { name: "Mese" }).click();
  await expect(page.getByRole("button", { name: "Mese" })).toHaveAttribute("aria-pressed", "true");
  await settled(page);
  await page.getByRole("button", { name: "Settimana" }).click();
  await expect(page.getByRole("button", { name: "Settimana" })).toHaveAttribute("aria-pressed", "true");

  await page.getByRole("button", { name: /Cena con Giulia e Marco/ }).click();
  await dialog.getByRole("button", { name: "Elimina" }).click();
  await dialog.getByRole("button", { name: "Sì, elimina" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("button", { name: /Cena con Giulia/ })).toHaveCount(0);
});
