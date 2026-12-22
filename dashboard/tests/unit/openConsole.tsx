import { QueryClient } from '@tanstack/react-query';
import { createMemoryHistory } from '@tanstack/react-router';
import { render } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { setupServer } from 'msw/node';
import { afterEach, beforeEach, vi } from 'vitest';
import { App } from '@/app/App';
import { createConsoleRouter } from '@/app/router';
import { setPreferences } from '@/lib/preferences';
import { NOW } from '../../mocks/data';
import { createHandlers, type Scenario } from '../../mocks/handlers';

let stop = () => {};

/** The whole console against the mocked service, as an operator opens it. */
export function open(scenario: Scenario, url = '/') {
  const server = setupServer(...createHandlers(scenario, 'http://localhost:3000'));
  server.listen({ onUnhandledFrame: 'error' });
  stop = () => server.close();
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createConsoleRouter(createMemoryHistory({ initialEntries: [url] }));
  render(<App client={client} router={router} />);
  return { user: userEvent.setup(), router, client, server };
}

beforeEach(() => {
  vi.useFakeTimers({ now: NOW, toFake: ['Date'] });
  setPreferences({ operator: 'Francisco', theme: 'light', sidebar: 'auto' });
});

afterEach(() => {
  stop();
  stop = () => {};
  vi.useRealTimers();
});
