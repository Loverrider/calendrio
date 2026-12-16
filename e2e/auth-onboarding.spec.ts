import { expect, test } from "@playwright/test";
import { completeOnboarding, ghosts, resetAndLogin, settled, showWeek } from "./helpers";

test("login demo, onboarding e calendario con suggerimenti", async ({ page }) => {
  await resetAndLogin(page);
  await completeOnboarding(page);
  await showWeek(page);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await settled(page);
  await expect(ghosts(page).first()).toBeVisible();
  await expect(page.getByText("Per te").first()).toBeVisible();
});
