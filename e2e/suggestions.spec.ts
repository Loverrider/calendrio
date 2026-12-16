import { expect, test } from "@playwright/test";
import { calendar, completeOnboarding, ghosts, resetAndLogin, settled, showWeek } from "./helpers";

test("accetta un suggerimento, poi li scarta fino alla pausa e riattiva", async ({ page }) => {
  await resetAndLogin(page);
  await completeOnboarding(page);
  await showWeek(page);
  await settled(page);

  // accetta il primo
  const first = ghosts(page).first();
  await expect(first).toBeVisible();
  const label = (await first.getAttribute("aria-label")) ?? "";
  const title = label.replace(/^Suggerimento per te: /, "").replace(/, [^,]+$/, "");
  await first.click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "Aggiungi al calendario" }).click();
  await expect(dialog).toBeHidden();
  await settled(page);
  await expect(calendar(page).getByRole("button", { name: new RegExp(`^(?!Suggerimento).*${title.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`) }).first()).toBeVisible();
  await expect(page.getByRole("button", { name: new RegExp(`^Suggerimento per te: ${title.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")},`) })).toHaveCount(0);

  // scarta finché compare il banner di pausa
  const banner = page.getByRole("region", { name: "Suggerimenti in pausa" });
  let dismissed = 0;
  while (!(await banner.isVisible())) {
    expect(dismissed).toBeLessThanOrEqual(15);
    if ((await ghosts(page).count()) === 0) {
      await page.getByRole("button", { name: "Periodo successivo" }).click();
      await settled(page);
      continue;
    }
    await ghosts(page).first().click();
    const d = page.getByRole("dialog");
    await d.getByRole("button", { name: "Non mi interessa" }).click();
    await expect(d).toBeHidden();
    await settled(page);
    dismissed++;
  }
  await expect(banner).toBeVisible();
  expect(dismissed).toBeLessThanOrEqual(15);

  await banner.getByRole("button", { name: "Riattiva" }).click();
  await expect(banner).toBeHidden();
  await settled(page);
  await expect(ghosts(page).first()).toBeVisible();
});
