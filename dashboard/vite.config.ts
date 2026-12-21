import react from '@vitejs/plugin-react';
import { msw } from 'msw/vite';
import { loadEnv, type Plugin } from 'vite';
import { defineConfig } from 'vitest/config';

/** `--mode mock` starts MSW before the app, from an entry outside src, so the real bundle never contains it. */
const mockEntry: Plugin = {
  name: 'mock-entry',
  transformIndexHtml: {
    order: 'pre',
    handler: (html) => html.replace('/src/app/main.tsx', '/mocks/main.ts'),
  },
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
    plugins: [react(), ...(mode === 'mock' ? [mockEntry, msw({ mode: 'worker-only' })] : [])],
    publicDir: false as const,
    resolve: { alias: { '@': new URL('./src', import.meta.url).pathname } },
    server: { proxy },
    preview: { proxy },
    build: { manifest: true },
    test: {
      environment: 'jsdom',
      include: ['tests/unit/*.test.{ts,tsx}'],
      setupFiles: ['tests/setup.ts'],
      css: { modules: { classNameStrategy: 'non-scoped' as const } },
    },
  };
});
