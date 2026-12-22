import react from '@vitejs/plugin-react';
import { msw } from 'msw/vite';
import { loadEnv, type Plugin, type PluginOption } from 'vite';
import { defineConfig } from 'vitest/config';

/**
 * Starts the console from an entry outside src, so the real bundle contains none of it: `--mode mock` answers with
 * sample alarms through MSW, `--mode replay` with recorded ones and no server at all (ADR 0023).
 */
const entry = (file: string): Plugin => ({
  name: 'other-entry',
  transformIndexHtml: { order: 'pre', handler: (html) => html.replace('/src/app/main.tsx', file) },
});

/** Where GitHub Pages serves the replay. */
const REPLAY_BASE = '/grid-copilot/';
const REPLAY_DESCRIPTION =
  'Real alarms from recorded attacks on the HAI industrial testbed, played through an operator console you can use.';

const describeReplay: Plugin = {
  name: 'describe-replay',
  transformIndexHtml: () =>
    [
      { name: 'description', content: REPLAY_DESCRIPTION },
      { property: 'og:title', content: 'Grid copilot: recorded attacks, replayed' },
      { property: 'og:description', content: REPLAY_DESCRIPTION },
    ].map((attrs) => ({ tag: 'meta', attrs })),
};

const pluginsFor = (mode: string): PluginOption[] => {
  if (mode === 'mock') return [entry('/mocks/main.ts'), msw({ mode: 'worker-only' })];
  return mode === 'replay' ? [entry('/replay/main.tsx'), describeReplay] : [];
};

export default defineConfig(({ mode }) => {
  // The browser calls /api on its own origin and the server in front adds the token, so no secret reaches the
  // client bundle (standard 07). The token needs the `ack` scope; without tokens the service is loopback only.
  const env = loadEnv(mode, '.', 'ALERTS_');
  const proxy = {
    '/api': {
      target: env.ALERTS_URL ?? 'http://127.0.0.1:8080',
      rewrite: (path: string) => path.replace(/^\/api/, ''),
      ...(env.ALERTS_API_TOKEN ? { headers: { Authorization: `Bearer ${env.ALERTS_API_TOKEN}` } } : {}),
    },
  };
  return {
    base: mode === 'replay' ? REPLAY_BASE : '/',
    plugins: [react(), ...pluginsFor(mode)],
    publicDir: false as const,
    resolve: { alias: { '@': new URL('./src', import.meta.url).pathname } },
    server: { proxy },
    preview: { proxy },
    build: { manifest: true },
    test: {
      environment: 'jsdom',
      env: { TZ: 'UTC' },
      include: ['tests/unit/*.test.{ts,tsx}'],
      // Above what one findBy* may wait (tests/setup.ts), so that it is the one to say what was missing.
      testTimeout: 15_000,
      setupFiles: ['tests/setup.ts'],
      css: { modules: { classNameStrategy: 'non-scoped' as const } },
    },
  };
});
