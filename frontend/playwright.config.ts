import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./tests",
  workers: 1,
  timeout: 60000,
  use: {
    baseURL: "http://127.0.0.1:18902",
    headless: true,
    channel: process.env.PLAYWRIGHT_CHANNEL || "chrome",
    viewport: { width: 1440, height: 1000 },
    screenshot: "only-on-failure",
  },
  webServer: [
    {
      command: "cd .. && .venv/bin/python -m scripts.test_server",
      url: "http://127.0.0.1:18901/api/health",
      reuseExistingServer: false,
    },
    {
      command: "LEAGUE_API=http://127.0.0.1:18901 npm run dev -- --port 18902",
      url: "http://127.0.0.1:18902",
      reuseExistingServer: false,
    },
  ],
});
