import { defineConfig } from "@playwright/test";

const port = 13007;
const baseURL = process.env.TWIGGY_PLAYWRIGHT_WEB ?? `http://127.0.0.1:${port}`;

export default defineConfig({
  testDir: "./tests",
  timeout: 75000,
  expect: { timeout: 15000 },
  workers: 1,
  use: {
    baseURL,
    channel: process.env.TWIGGY_BROWSER_CHANNEL || undefined,
    viewport: { width: 1440, height: 900 },
    trace: "off",
  },
  webServer: process.env.TWIGGY_PLAYWRIGHT_WEB
    ? undefined
    : {
        command: `npm run dev -- --hostname 127.0.0.1 --port ${port}`,
        url: baseURL,
        reuseExistingServer: false,
        timeout: 45000,
        env: {
          TWIGGY_WEB_ORIGIN: baseURL,
          TWIGGY_API_URL: process.env.TWIGGY_API_URL ?? "http://127.0.0.1:18007",
          MCP_PUBLIC_URL: process.env.MCP_PUBLIC_URL ?? "http://127.0.0.1:18007/mcp",
        },
      },
});
