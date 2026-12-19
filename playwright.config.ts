import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { defineConfig, devices } from "@playwright/test";

// Chromium preinstallato: se quello di default non è trovato, impostare
// launchOptions.executablePath: '/opt/pw-browsers/chromium'.
const fallbackChromium = "/opt/pw-browsers/chromium";
const launchOptions = !process.env.CI && fs.existsSync(fallbackChromium) && fs.statSync(fallbackChromium).isFile() ? { executablePath: fallbackChromium } : {};
const dataDir = path.join(os.tmpdir(), `orbit-e2e-${Date.now()}`);

export default defineConfig({
  testDir: "e2e",
  workers: 1,
  fullyParallel: false,
  use: { baseURL: "http://localhost:3110", launchOptions },
  webServer: {
    command: "npm run build && npm run start -- -p 3110",
    url: "http://localhost:3110/api/health",
    reuseExistingServer: false,
    timeout: 300_000,
    env: { MOCK_PROVIDERS: "1", SUGGEST_SOURCES: "off", ORBIT_MOCK_DATA_DIR: dataDir },
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    { name: "mobile", use: { ...devices["iPhone 14"], browserName: "chromium" } },
  ],
});
