import { QueryClientProvider } from '@tanstack/react-query';
import { renderHook } from '@testing-library/react';
import { setupServer } from 'msw/node';
import { createElement, type ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useAcknowledge } from '@/api/actions';
import { activeIncidentsQuery, incidentQuery, putActive } from '@/api/incidents';
import { keys } from '@/api/keys';
import { createQueryClient } from '@/api/queryClient';
import { followStream, type StreamState } from '@/api/stream';
import { shift } from '../../mocks/data';
import { createHandlers } from '../../mocks/handlers';

const server = setupServer();
const [alarm] = shift();
if (!alarm) throw new Error('no alarm');

beforeEach(() => {
  // A fresh service each time: these tests change it.
  server.resetHandlers(...createHandlers('shift', 'http://localhost:3000'));
  server.listen({ onUnhandledFrame: 'error' });
});
afterEach(() => server.close());

const statusOf = (client: ReturnType<typeof createQueryClient>) =>
  client.getQueryData(activeIncidentsQuery.queryKey)?.incidents.find(({ id }) => id === alarm.id)?.status;

it('brings in what somebody else does to an incident', async () => {
  const client = createQueryClient();
  const connection = new AbortController();
  const following = followStream(client, connection.signal);
  await vi.waitFor(() => expect(client.getQueryData<StreamState>(keys.stream)?.kind).toBe('live'));
  await fetch(`/api/incidents/${alarm.id}/ack`, { method: 'POST', body: '{"operator":"Dana"}' });
  await vi.waitFor(() => expect(statusOf(client)).toBe('acknowledged'));
  connection.abort();
  await following;
});

it('ignores a reading older than the one it has, whichever answer comes last', async () => {
  const client = createQueryClient();
  await client.fetchQuery(activeIncidentsQuery);
  putActive(client, { ...alarm, status: 'acknowledged', last_seq: alarm.last_seq + 1 });
  putActive(client, alarm);
  expect(statusOf(client)).toBe('acknowledged');
});

it('reads open histories again after a drop, because the stream does not replay what they missed', async () => {
  const client = createQueryClient();
  let connections = 0;
  const real = globalThis.fetch;
  vi.spyOn(globalThis, 'fetch').mockImplementation((url, init) => {
    if (!String(url).includes('/stream')) return real(url, init);
    connections += 1;
    // The first connection ends at once.
    return connections === 1 ? Promise.resolve(new Response('')) : real(url, init);
  });
  vi.spyOn(Math, 'random').mockReturnValue(0);
  await client.fetchQuery(incidentQuery(alarm.id));
  const connection = new AbortController();
  const following = followStream(client, connection.signal);
  await vi.waitFor(
    () => expect(client.getQueryState(incidentQuery(alarm.id).queryKey)?.isInvalidated).toBe(true),
    { timeout: 5000 },
  );
  expect(connections).toBe(2);
  connection.abort();
  await following;
  vi.restoreAllMocks();
});

describe('acknowledging against the stream', () => {
  const ackWith = async (client: ReturnType<typeof createQueryClient>, meanwhile: () => void) => {
    await client.fetchQuery(activeIncidentsQuery);
    const wrapper = ({ children }: { children: ReactNode }) =>
      createElement(QueryClientProvider, { client }, children);
    const { result } = renderHook(useAcknowledge, { wrapper });
    const real = globalThis.fetch;
    // Every request about this incident fails, so only what the console decides by itself is left.
    vi.spyOn(globalThis, 'fetch').mockImplementation((url, init) => {
      if (!String(url).includes(alarm.id)) return real(url, init);
      if (init?.method === 'POST') meanwhile();
      return Promise.reject(new TypeError('network'));
    });
    result.current.mutate({ incident: alarm, operator: 'Ana' });
    await vi.waitFor(() => expect(client.getMutationCache().getAll()[0]?.state.status).toBe('error'));
    vi.restoreAllMocks();
  };

  it('is taken back when it fails', async () => {
    const client = createQueryClient();
    await ackWith(client, () => {});
    expect(statusOf(client)).toBe('open');
  });

  it('does not undo a newer reading that arrived before the failure', async () => {
    const client = createQueryClient();
    await ackWith(client, () =>
      putActive(client, { ...alarm, status: 'acknowledged', last_seq: alarm.last_seq + 1 }),
    );
    expect(statusOf(client)).toBe('acknowledged');
  });

  it('does not bring back an alarm resolved in the meantime', async () => {
    const client = createQueryClient();
    await ackWith(client, () =>
      putActive(client, { ...alarm, status: 'resolved', last_seq: alarm.last_seq + 1 }),
    );
    expect(statusOf(client)).toBeUndefined();
  });
});
