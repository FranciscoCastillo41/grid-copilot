import { type QueryClient, queryOptions } from '@tanstack/react-query';
import { backoffMs, createSseParser } from '@/lib/sse';
import { send } from './client';
import { type ActiveIncidents, activeIncidentsQuery, incidentQuery, putActive } from './incidents';
import { keys } from './keys';
import { alertSchema } from './schemas';

export type StreamState =
  { kind: 'connecting' } | { kind: 'live' } | { kind: 'down'; since: number; retryAt: number };

/** The service sends a keep-alive every 15 s. Two missed ones mean a dead connection that still looks open. */
const SILENCE_MS = 35_000;

/** Whether live events are arriving. Written only by `followStream`. */
export const streamQuery = queryOptions({
  queryKey: keys.stream,
  queryFn: (): StreamState => ({ kind: 'connecting' }),
  staleTime: Number.POSITIVE_INFINITY,
  gcTime: Number.POSITIVE_INFINITY,
});

/**
 * Brings the cache up to the log position of one event by reading that incident again. The service folds events
 * into incidents; repeating that fold here would be a second implementation that could disagree with it.
 */
async function applyEvent(client: QueryClient, id: string, seq: number): Promise<void> {
  const known = client.getQueryData<ActiveIncidents>(keys.active)?.incidents.find((i) => i.id === id);
  if (known && known.last_seq >= seq) return;
  let incident = await client.fetchQuery({ ...incidentQuery(id), staleTime: 0 });
  // A read that was already in flight can predate the event: ask once more.
  if (incident.last_seq < seq) incident = await client.fetchQuery({ ...incidentQuery(id), staleTime: 0 });
  putActive(client, incident);
}

async function readEvents(
  client: QueryClient,
  body: ReadableStream<BufferSource>,
  alive: () => void,
): Promise<void> {
  const parser = createSseParser();
  const reader = body.pipeThrough(new TextDecoderStream()).getReader();
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    alive();
    const latest = new Map<string, number>();
    for (const event of parser.push(value)) {
      const alert = alertSchema.parse(JSON.parse(event.data));
      latest.set(alert.incident_id, Number(event.id));
    }
    // One read per incident, however many of its events came together.
    await Promise.all([...latest].map(([id, seq]) => applyEvent(client, id, seq)));
  }
}

/** Resolves after `ms`, or at once when `signal` aborts. */
const wait = (ms: number, signal: AbortSignal) =>
  new Promise<void>((resolve) => {
    const timer = setTimeout(resolve, ms);
    const stop = () => {
      clearTimeout(timer);
      resolve();
    };
    signal.addEventListener('abort', stop, { once: true });
  });

/**
 * Follows the live event stream until `signal` aborts, reconnecting with backoff. After a drop the list is read
 * again, so what happened meanwhile is never missed.
 */
export async function followStream(client: QueryClient, signal: AbortSignal): Promise<void> {
  let attempt = 0;
  let downSince: number | null = null;
  const set = (state: StreamState) => client.setQueryData<StreamState>(keys.stream, state);

  while (!signal.aborted) {
    const connection = new AbortController();
    const stop = () => connection.abort();
    signal.addEventListener('abort', stop, { once: true });
    let silence = setTimeout(stop, SILENCE_MS);
    const alive = () => {
      clearTimeout(silence);
      silence = setTimeout(stop, SILENCE_MS);
    };
    try {
      const list = await client.fetchQuery({
        ...activeIncidentsQuery,
        staleTime: downSince === null ? 60_000 : 0,
      });
      const { response } = await send(
        `/stream?after=${list.head}`,
        { Accept: 'text/event-stream' },
        { signal: connection.signal },
      );
      set({ kind: 'live' });
      downSince = null;
      attempt = 0;
      if (response.body) await readEvents(client, response.body, alive);
    } catch (error) {
      if (!signal.aborted && !connection.signal.aborted) console.error('alert stream dropped', error);
    } finally {
      clearTimeout(silence);
      connection.abort();
      signal.removeEventListener('abort', stop);
    }
    if (signal.aborted) return;
    downSince ??= Date.now();
    const delay = backoffMs(attempt, Math.random());
    attempt += 1;
    set({ kind: 'down', since: downSince, retryAt: Date.now() + delay });
    await wait(delay, signal);
  }
}
