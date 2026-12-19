import { expect, type Page } from "@playwright/test";

export async function resetAndLogin(page: Page) {
  await page.request.post("/api/dev/reset");
  await page.goto("/");
  await expect(page).toHaveURL(/\/login/);
  await page.getByLabel("Email", { exact: true }).fill("giulia@example.com");
  await page.getByLabel("Password", { exact: true }).fill("password-di-prova");
  await page.getByRole("button", { name: "Accedi", exact: true }).click();
}

/** "Chi sei": nome, cognome, data di nascita (età minima 14 anni). */
export async function fillWho(page: Page) {
  await expect(page.getByRole("heading", { name: "Come ti chiami?" })).toBeVisible();
  await page.getByLabel("Nome", { exact: true }).fill("Giulia");
  await page.getByLabel("Cognome", { exact: true }).fill("Rossi");
  await page.getByLabel("Data di nascita").fill("1995-05-20");
  await page.getByRole("button", { name: "Avanti" }).click();
}

/**
 * Onboarding completo: chi sei, categorie (Musica + Sport), capitoli, zona (Milano, 50 km).
 * `follow`: nome di un artista da seguire nel capitolo Musica (in mock genera un evento vicino → avviso).
 */
export async function completeOnboarding(page: Page, opts: { follow?: string } = {}) {
  await expect(page).toHaveURL(/\/onboarding/);
  await fillWho(page);

  await expect(page.getByRole("heading", { name: "Cosa ti piace?" })).toBeVisible();
  await page.getByRole("button", { name: /^Musica/ }).click();
  await page.getByRole("button", { name: /^Sport/ }).click();
  await page.getByRole("button", { name: "Avanti" }).click();

  await expect(page.getByRole("heading", { name: "Che musica ascolti?" })).toBeVisible();
  await page.getByRole("button", { name: "Techno / Elettronica" }).click();
  if (opts.follow) {
    await page.getByRole("button", { name: "Rock", exact: true }).click();
    const follow = page.getByRole("combobox", { name: "Quali artisti vuoi seguire?" });
    await follow.fill(opts.follow);
    await follow.press("Enter");
    await expect(page.getByRole("button", { name: `Rimuovi ${opts.follow}` })).toBeVisible();
  }
  await page.getByRole("button", { name: "Avanti" }).click();

  await expect(page.getByRole("heading", { name: "Quali sport segui?" })).toBeVisible();
  await page.getByRole("button", { name: "Avanti" }).click();

  await expect(page.getByRole("heading", { name: "Da dove parti?" })).toBeVisible();
  await page.getByLabel("Cerca città").fill("Mila");
  await page.getByRole("button", { name: "Milano", exact: true }).click();
  await page.getByLabel("Raggio in chilometri").fill("50");
  await expect(page.getByText("50 km", { exact: true }).first()).toBeVisible();
  await page.getByRole("button", { name: "Apri il calendario" }).click();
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
