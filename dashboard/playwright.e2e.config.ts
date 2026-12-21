import { defineConfig } from '@playwright/test';

/** The built console against the real alert service replaying committed fixtures (`just e2e` builds both). */
export default defineConfig({
  testDir: 'tests/e2e',
  forbidOnly: true,
  reporter: [['list']],
  use: { baseURL: 'http://127.0.0.1:4174', viewport: { width: 1440, height: 900 }, timezoneId: 'UTC' },
  webServer: [
    {
      command: 'bin/alerts serve -config serve/alerts/configs/e2e.json',
      cwd: '..',
      url: 'http://127.0.0.1:8099/healthz',
    },
    {
      command: 'pnpm exec vite preview --host 127.0.0.1 --port 4174 --strictPort',
      env: { ALERTS_URL: 'http://127.0.0.1:8099' },
      url: 'http://127.0.0.1:4174',
    },
  ],
});
