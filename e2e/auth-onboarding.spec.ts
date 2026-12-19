import { expect, test } from "@playwright/test";
import { completeOnboarding, fillWho, ghosts, resetAndLogin, settled, showWeek } from "./helpers";

test("login, onboarding con artista seguito, avviso e calendario con suggerimenti", async ({ page }) => {
  await resetAndLogin(page);
  await completeOnboarding(page, { follow: "Radiohead" });

  // L'artista seguito ha un evento vicino: il foglio avvisi propone di aggiungerlo.
  const alert = page.getByRole("dialog");
  await expect(alert.getByText("Radiohead è vicino a te")).toBeVisible();
  await alert.getByRole("button", { name: "Aggiungi al calendario" }).click();
  await expect(alert).toBeHidden();

  await showWeek(page);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await settled(page);
  await expect(ghosts(page).first()).toBeVisible();
  await expect(page.getByText("Per te").first()).toBeVisible();
});

test("onboarding: errori inline su dati personali e categorie", async ({ page }) => {
  await resetAndLogin(page);
  await expect(page).toHaveURL(/\/onboarding/);

  await page.getByRole("button", { name: "Avanti" }).click();
  await expect(page.getByText("Inserisci il tuo nome.")).toBeVisible();
  await expect(page.getByText("Inserisci il tuo cognome.")).toBeVisible();
  await expect(page.getByText("Inserisci la data di nascita.")).toBeVisible();

  await page.getByLabel("Nome", { exact: true }).fill("Giulia");
  await page.getByLabel("Cognome", { exact: true }).fill("Rossi");
  await page.getByLabel("Data di nascita").fill(`${new Date().getFullYear() - 10}-06-15`);
  await page.getByRole("button", { name: "Avanti" }).click();
  await expect(page.getByText("Devi avere almeno 14 anni.")).toBeVisible();

  await page.getByLabel("Data di nascita").fill("1995-05-20");
  await page.getByRole("button", { name: "Avanti" }).click();
  await expect(page.getByRole("heading", { name: "Cosa ti piace?" })).toBeVisible();
  await page.getByRole("button", { name: "Avanti" }).click();
  await expect(page.getByText("Scegli almeno una categoria.")).toBeVisible();

  await page.getByRole("button", { name: "Indietro" }).click();
  await expect(page.getByLabel("Nome", { exact: true })).toHaveValue("Giulia");
});

test("onboarding: il suggerimento scelto diventa una scheda con sottotitolo", async ({ page }) => {
  await resetAndLogin(page);
  await fillWho(page);
  await page.getByRole("button", { name: /^Musica/ }).click();
  await page.getByRole("button", { name: "Avanti" }).click();
  // si scrive subito, senza aspettare la fine dell'animazione: il focus sul titolo non deve rubare il campo
  const follow = page.getByRole("combobox", { name: "Quali artisti vuoi seguire?" });
  await follow.click();
  await follow.pressSequentially("marta");
  const option = page.getByRole("option", { name: /Marta Venti/ });
  await expect(option).toBeVisible();
  await expect(option).toContainText("Artista · demo");
  await option.click();

  const card = page.getByRole("list", { name: "Che segui" }).getByRole("listitem");
  await expect(card).toContainText("Marta Venti");
  await expect(card).toContainText("Artista · demo");
  await expect(page.getByRole("button", { name: "Rimuovi Marta Venti" })).toBeVisible();
});
