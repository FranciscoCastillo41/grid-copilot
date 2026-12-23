import { QueryClientProvider, QueryObserver } from '@tanstack/react-query';
import { renderHook } from '@testing-library/react';
import { http } from 'msw/http';
import { setupServer } from 'msw/node';
import { createElement, type ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { type IncidentAction, useIncidentAction, withPending } from '@/api/actions';
import { activeIncidentsQuery, incidentQuery, putActive, resolvedQuery } from '@/api/incidents';
import { keys } from '@/api/keys';
import { createQueryClient } from '@/api/queryClient';
import { followStream, type StreamState } from '@/api/stream';
import type { components } from '@/gen/alerts-api';
import { logged, NOW, shift } from '../../mocks/data';
import { createHandlers } from '../../mocks/handlers';

type Incident = components['schemas']['Incident'];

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

it('stays live when an alarm is left while the history the stream also waits for is loading', async () => {
  const client = createQueryClient();
  const connection = new AbortController();
  const following = followStream(client, connection.signal);
  const state = () => client.getQueryData<StreamState>(keys.stream)?.kind;
  await vi.waitFor(() => expect(state()).toBe('live'));
  let answer = () => {};
  const held = new Promise<void>((resolve) => {
    answer = resolve;
  });
  let asked = 0;
  server.use(
    http.get(`*/incidents/${alarm.id}`, () => {
      asked += 1;
      return held;
    }),
  );
  const leave = new QueryObserver(client, incidentQuery(alarm.id)).subscribe(() => {});
  await vi.waitFor(() => expect(asked).toBe(1));
  const read = vi.spyOn(client, 'fetchQuery');
  await fetch(`/api/incidents/${alarm.id}/ack`, { method: 'POST', body: '{"operator":"Dana"}' });
  await vi.waitFor(() => expect(read).toHaveBeenCalled());
  const states: (string | undefined)[] = [];
  client.getQueryCache().subscribe(() => states.push(state()));
  leave();
  answer();
  await vi.waitFor(() => expect(statusOf(client)).toBe('acknowledged'));
  expect(new Set(states)).toEqual(new Set(['live']));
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

describe('an action against the stream', () => {
  /** The alarm as the operator sees it: what the service said, with what is on its way laid over it. */
  const seen = (client: ReturnType<typeof createQueryClient>) => {
    const pending = client
      .getMutationCache()
      .findAll({ status: 'pending' })
      .map(({ state }) => state.variables as IncidentAction);
    const listed = client
      .getQueryData(activeIncidentsQuery.queryKey)
      ?.incidents.find((i) => i.id === alarm.id);
    return listed && withPending(listed, pending);
  };
  /** Every request about this incident fails when told to, so only what the console decides by itself is left. */
  const start = async () => {
    const client = createQueryClient();
    await client.fetchQuery(activeIncidentsQuery);
    const wrapper = ({ children }: { children: ReactNode }) =>
      createElement(QueryClientProvider, { client }, children);
    const { result } = renderHook(useIncidentAction, { wrapper });
    const real = globalThis.fetch;
    const fail: ((error: Error) => void)[] = [];
    vi.spyOn(globalThis, 'fetch').mockImplementation((url, init) => {
      if (!String(url).includes(alarm.id)) return real(url, init);
      if (init?.method !== 'POST') return Promise.reject(new TypeError('network'));
      return new Promise((_resolve, reject) => fail.push(reject));
    });
    const failNext = async () => {
      const left = client.getMutationCache().findAll({ status: 'pending' }).length;
      fail.shift()?.(new TypeError('network'));
      await vi.waitFor(() =>
        expect(client.getMutationCache().findAll({ status: 'pending' })).toHaveLength(left - 1),
      );
    };
    const ack = () => result.current.mutate({ kind: 'ack', incident: alarm, body: { operator: 'Ana' } });
    return {
      client,
      act: result,
      ack,
      failNext,
      sent: () => vi.waitFor(() => expect(fail).not.toHaveLength(0)),
    };
  };
  afterEach(() => vi.restoreAllMocks());

  it('shows at once and is taken back when it fails', async () => {
    const { client, ack, sent, failNext } = await start();
    ack();
    await sent();
    expect(seen(client)?.status).toBe('acknowledged');
    await failNext();
    expect(seen(client)?.status).toBe('open');
  });

  it('two that overlap and both fail leave nothing behind', async () => {
    const { client, act, ack, sent, failNext } = await start();
    ack();
    act.current.mutate({ kind: 'verdict', incident: alarm, body: { operator: 'Ana', verdict: 'real' } });
    await sent();
    expect(seen(client)).toMatchObject({ status: 'acknowledged', verdict: 'real' });
    await failNext();
    expect(seen(client)).toMatchObject({ status: 'open', verdict: 'real' });
    await failNext();
    expect(seen(client)).toMatchObject({ status: 'open', acknowledged: false });
    expect(seen(client)?.verdict).toBeUndefined();
  });

  it('does not undo a newer reading that arrived before the failure', async () => {
    const { client, ack, sent, failNext } = await start();
    ack();
    await sent();
    putActive(client, { ...alarm, status: 'acknowledged', last_seq: alarm.last_seq + 1 });
    await failNext();
    expect(seen(client)?.status).toBe('acknowledged');
  });

  it('does not bring back an alarm resolved in the meantime', async () => {
    const { client, ack, sent, failNext } = await start();
    ack();
    await sent();
    putActive(client, { ...alarm, status: 'resolved', last_seq: alarm.last_seq + 1 });
    await failNext();
    expect(seen(client)).toBeUndefined();
  });

  it('never makes an alarm that came back look resolved', () => {
    const before: Incident = { ...alarm, status: 'cleared' };
    const resolve: IncidentAction = { kind: 'resolve', incident: before, body: { operator: 'Ana' } };
    expect(withPending(before, [resolve]).status).toBe('resolved');
    expect(withPending({ ...alarm, reopens: 1 }, [resolve]).status).toBe('open');
    expect(withPending({ ...before, reopens: 1 }, [resolve]).status).toBe('cleared');
  });

  it('stays recorded when the service confirms it and then goes quiet', async () => {
    const { client, ack } = await start();
    vi.mocked(globalThis.fetch).mockImplementation((_url, init) =>
      init?.method === 'POST'
        ? Promise.resolve(
            Response.json(logged(alarm, 'acknowledged', 9999, NOW, { operator: 'Ana' }), { status: 201 }),
          )
        : Promise.reject(new TypeError('network')),
    );
    ack();
    await vi.waitFor(() => expect(client.getMutationCache().getAll()[0]?.state.status).toBe('success'));
    expect(seen(client)?.status).toBe('acknowledged');
  });
});

it('a resolve by somebody else refreshes the resolved list', async () => {
  const client = createQueryClient();
  const connection = new AbortController();
  const following = followStream(client, connection.signal);
  await vi.waitFor(() => expect(client.getQueryData<StreamState>(keys.stream)?.kind).toBe('live'));
  const list = resolvedQuery(null);
  await client.fetchQuery(list);
  const over = shift().find((i) => i.status === 'cleared');
  await fetch(`/api/incidents/${over?.id}/resolve`, { method: 'POST', body: '{"operator":"Dana"}' });
  await vi.waitFor(() => expect(client.getQueryState(list.queryKey)?.isInvalidated).toBe(true));
  connection.abort();
  await following;
});
