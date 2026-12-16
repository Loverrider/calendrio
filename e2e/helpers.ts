import { expect, type Page } from "@playwright/test";

export async function resetAndLogin(page: Page) {
  await page.request.post("/api/dev/reset");
  await page.goto("/");
  await expect(page).toHaveURL(/\/login/);
  await page.getByRole("button", { name: "Entra in modalità demo" }).click();
}

export async function completeOnboarding(page: Page) {
  await expect(page).toHaveURL(/\/onboarding/);
  await page.getByRole("button", { name: "Musica", exact: true }).click();
  await page.getByRole("button", { name: "Techno / Elettronica" }).click();
  await page.getByRole("button", { name: "Sport", exact: true }).click();
  await page.getByRole("button", { name: "Avanti" }).click();
  await page.getByLabel("Cerca città").fill("Mila");
  await page.getByRole("button", { name: "Milano", exact: true }).click();
  await page.getByRole("button", { name: "Avanti" }).click();
  await page.getByLabel("Raggio di viaggio in chilometri").fill("50");
  await expect(page.getByText("Fino a 50 km")).toBeVisible();
  await page.getByRole("button", { name: "Fine" }).click();
  await expect(page).toHaveURL(/localhost:3110\/($|\?)/);
}

/** Vista settimana esplicita (su desktop il default senza ?v è il mese). */
export async function showWeek(page: Page) {
  await page.goto("/?v=week");
  const week = page.getByRole("button", { name: "Settimana" });
  await expect(week).toHaveAttribute("aria-pressed", "true");
}

export const ghosts = (page: Page) => page.getByRole("button", { name: /^Suggerimento per te/ });
export const calendar = (page: Page) => page.getByRole("region", { name: "Calendario" });
export async function settled(page: Page) {
  await expect(calendar(page)).toHaveAttribute("aria-busy", "false");
}
