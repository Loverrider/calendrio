import { defineConfig, devices } from "@playwright/test";

// Nota: si usa il Chromium di default di Playwright. Se non e' installato,
// impostare launchOptions.executablePath: '/opt/pw-browsers/chromium'.
export default defineConfig({
  testDir: "e2e",
  use: { baseURL: "http://localhost:3100" },
  webServer: {
    command: "npm run build && npm run start -- -p 3100",
    url: "http://localhost:3100/api/health",
    reuseExistingServer: !process.env.CI,
    timeout: 240_000,
    env: { MOCK_PROVIDERS: "1" },
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    {
      name: "mobile",
      use: { ...devices["iPhone 14"], defaultBrowserType: "chromium" },
    },
  ],
});
