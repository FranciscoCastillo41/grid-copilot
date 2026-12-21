import { defineConfig } from '@playwright/test';

/** The built console against mocked data: `ui` is visual snapshots and axe, `perf` the budgets. No Docker. */
export default defineConfig({
  testDir: 'tests',
  fullyParallel: true,
  forbidOnly: true,
  reporter: [['list']],
  // One baseline per screenshot: they are rendered on Linux only (docs/standards/07-dashboard.md, Testing).
  snapshotPathTemplate: '{testDir}/{testFileDir}/snapshots/{arg}{ext}',
  use: {
    baseURL: 'http://127.0.0.1:4173',
    viewport: { width: 1440, height: 900 },
    locale: 'en-GB',
    timezoneId: 'UTC',
    // Text drawn the same on every Linux machine: whatever its fontconfig says about hinting and colour fringes.
    launchOptions: {
      args: ['--font-render-hinting=none', '--disable-lcd-text', '--force-color-profile=srgb'],
    },
  },
  webServer: {
    command:
      'pnpm exec vite preview --mode mock --outDir dist-mock --host 127.0.0.1 --port 4173 --strictPort',
    url: 'http://127.0.0.1:4173',
  },
  projects: [
    { name: 'ui', testDir: 'tests/ui' },
    // Timings need the machine to themselves: after the rest, one at a time.
    { name: 'perf', testDir: 'tests/perf', dependencies: ['ui'], fullyParallel: false },
  ],
});
