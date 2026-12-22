import { HttpResponse, http } from 'msw/http';
import type { components } from '@/gen/alerts-api';
import { historyOf, type Memory } from './history';

type Schemas = components['schemas'];
type Incident = Schemas['Incident'];
type Alert = Schemas['Alert'];
type StoredEvent = Schemas['StoredEvent'];

type Options = {
  incidents: readonly Incident[];
  plants: () => Schemas['Plant'][];
  tags: readonly Schemas['Tag'][];
  now: () => number;
  /** What it remembers of a plant's readings; null for a plant it does not know. */
  memory: (plant: string) => Memory | null;
  /** Where the console thinks the service is, when that is not its own origin. */
  origin?: string;
};

const KEEP_ALIVE_MS = 15_000;

export const problem = (status: number, code: Schemas['Problem']['code'], detail: string) =>
  HttpResponse.json(
    { type: `urn:grid-copilot:alerts:problem:${code}`, title: 'Error', status, detail, code, instance: '/' },
    { status, headers: { 'Content-Type': 'application/problem+json' } },
  );

const statusOf = ({ resolved, end_ts_ms, acknowledged }: Omit<Incident, 'status'>): Incident['status'] => {
  if (resolved) return 'resolved';
  if (end_ts_ms !== undefined) return 'cleared';
  return acknowledged ? 'acknowledged' : 'open';
};

/** What one more event makes of an incident: the service's own fold (serve/alerts/internal/store, `Fold`). */
export function fold(before: Incident | undefined, stored: StoredEvent): Incident {
  const { event, seq } = stored;
  const start: Incident = before ?? {
    id: event.incident_id,
    plant: event.plant,
    status: 'open',
    acknowledged: false,
    severity: event.severity,
    start_ts_ms: event.start_ts_ms,
    opened_ts_ms: event.ts_ms,
    last_event_ts_ms: event.ts_ms,
    reopens: 0,
    peak_score: event.peak_score,
    line: event.line,
    model: event.model,
    last_seq: seq,
    resolved: false,
    explanations: 0,
    ...(event.trace_id ? { trace_id: event.trace_id } : {}),
  };
  const next: Omit<Incident, 'status'> = {
    ...start,
    last_seq: seq,
    events: [...(start.events ?? []), stored],
  };
  const operator = event.operator ?? '';
  const acknowledge = () => {
    if (next.acknowledged) return;
    next.acknowledged = true;
    next.acknowledged_by = operator;
  };
  switch (event.kind) {
    case 'acknowledged':
      acknowledge();
      break;
    case 'resolved':
      acknowledge();
      next.resolved = true;
      next.resolved_by = operator;
      break;
    case 'explained':
      next.explanations += 1;
      break;
    case 'verdict':
      break;
    case 'reopened':
      next.reopens += 1;
      next.acknowledged = false;
      next.resolved = false;
      delete next.end_ts_ms;
      delete next.end_reason;
      delete next.acknowledged_by;
      delete next.resolved_by;
      delete next.verdict;
      delete next.verdict_by;
      break;
    case 'cleared':
      if (event.end_ts_ms !== undefined) next.end_ts_ms = event.end_ts_ms;
      if (event.reason) next.end_reason = event.reason;
      break;
    default:
      break;
  }
  if (event.operator === undefined && event.kind !== 'explained') {
    next.last_event_ts_ms = Math.max(next.last_event_ts_ms, event.ts_ms);
    next.peak_score = Math.max(next.peak_score, event.peak_score);
    if (event.severity === 'high') next.severity = 'high';
    if (event.evidence && event.kind !== 'cleared') next.evidence = event.evidence;
  }
  if (event.verdict) {
    next.verdict = event.verdict;
    next.verdict_by = operator;
  }
  return { ...next, status: statusOf(next) };
}

const ACTIONS: Record<string, Alert['kind']> = {
  ack: 'acknowledged',
  verdict: 'verdict',
  resolve: 'resolved',
};

/** An alert service in the page's memory that follows alerts_api.v1: what the console reads, does and streams. */
export function createService({ incidents: initial, plants, tags, now, memory, origin = '' }: Options) {
  const api = `${origin}/api`;
  const incidents = new Map(initial.map((i) => [i.id, i]));
  let head = Math.max(0, ...initial.map((i) => i.last_seq));
  const log: StoredEvent[] = [];
  const listeners = new Set<(text: string) => void>();

  const asText = ({ seq, event }: StoredEvent) =>
    `id: ${seq}\nevent: ${event.kind}\ndata: ${JSON.stringify(event)}\n\n`;

  /** Writes one event to the log, updates its incident and tells everyone who listens. */
  function append(event: Alert): StoredEvent {
    head += 1;
    const stored = { seq: head, recorded_at_ms: now(), event };
    log.push(stored);
    incidents.set(event.incident_id, fold(incidents.get(event.incident_id), stored));
    for (const send of listeners) send(asText(stored));
    return stored;
  }

  const handlers = [
    http.get(`${api}/incidents`, ({ request }) => {
      const search = new URL(request.url).searchParams;
      const [status, plant, until] = ['status', 'plant', 'opened_until_ms'].map((name) => search.get(name));
      const found = [...incidents.values()]
        .filter((i) => !status || i.status === status)
        .filter((i) => !plant || i.plant === plant)
        .filter((i) => !until || i.opened_ts_ms < Number(until))
        .sort((a, b) => b.opened_ts_ms - a.opened_ts_ms)
        .map(({ events: _, ...row }) => row);
      return HttpResponse.json({ incidents: found, next_cursor: null } satisfies Schemas['IncidentPage']);
    }),
    http.get<{ id: string }>(`${api}/incidents/:id`, ({ params }) => {
      const incident = incidents.get(params.id);
      return incident
        ? HttpResponse.json(incident)
        : problem(404, 'incident_not_found', 'no incident has this id');
    }),
    http.post<{ id: string; action: string }, Schemas['AckRequest']>(
      `${api}/incidents/:id/:action`,
      async ({ params, request }) => {
        const incident = incidents.get(params.id);
        const kind = ACTIONS[params.action];
        if (!incident || !kind) return problem(404, 'incident_not_found', 'no incident has this id');
        if (kind === 'resolved' && incident.end_ts_ms === undefined) {
          return problem(409, 'incident_active', 'the incident is still in alarm');
        }
        const stored = append({
          schema: 'alert.v1',
          incident_id: incident.id,
          kind,
          plant: incident.plant,
          ts_ms: now(),
          start_ts_ms: incident.start_ts_ms,
          severity: incident.severity,
          score: null,
          peak_score: incident.peak_score,
          line: incident.line,
          model: incident.model,
          ...(await request.json()),
        });
        return HttpResponse.json(stored, { status: 201 });
      },
    ),
    http.get(`${api}/plants`, () => HttpResponse.json({ plants: plants() } satisfies Schemas['PlantList'])),
    http.get<{ id: string }>(`${api}/plants/:id/tags`, ({ params }) =>
      HttpResponse.json({ plant: params.id, tags: [...tags] } satisfies Schemas['TagList']),
    ),
    http.get<{ id: string }>(`${api}/plants/:id/history`, ({ params, request }) => {
      const held = memory(params.id);
      if (!held) return problem(404, 'plant_not_found', 'no plant has this id; see GET /plants');
      return HttpResponse.json(historyOf(params.id, held, new URL(request.url).searchParams));
    }),
    http.get(`${api}/stream`, ({ request }) => {
      const after = Number(new URL(request.url).searchParams.get('after') ?? head);
      let stop = () => {};
      const body = new ReadableStream<Uint8Array>({
        start(controller) {
          const encoder = new TextEncoder();
          const send = (text: string) => controller.enqueue(encoder.encode(text));
          const keepAlive = setInterval(() => send(': keep-alive\n\n'), KEEP_ALIVE_MS);
          stop = () => {
            clearInterval(keepAlive);
            listeners.delete(send);
          };
          listeners.add(send);
          send(': connected\n\n');
          for (const stored of log) if (stored.seq > after) send(asText(stored));
          request.signal.addEventListener('abort', () => {
            stop();
            controller.error(request.signal.reason);
          });
        },
        cancel: () => stop(),
      });
      return new HttpResponse(body, { headers: { 'Content-Type': 'text/event-stream' } });
    }),
  ];

  return { handlers, append };
}
