import { HttpResponse, http } from 'msw/http';
import type { components } from '@/gen/alerts-api';
import { copilotDown, flood, logged, many, NOW, plant, resolved, shift, tags } from './data';

type Schemas = components['schemas'];
type Incident = Schemas['Incident'];

export const scenarios = [
  'shift',
  'flood',
  'empty',
  'loading',
  'error',
  'incidents-down',
  'stale',
  'ack-refused',
  'copilot-down',
  'many',
] as const;
export type Scenario = (typeof scenarios)[number];

const problem = (status: number, code: Schemas['Problem']['code'], detail: string) =>
  HttpResponse.json(
    { type: `urn:grid-copilot:alerts:problem:${code}`, title: 'Error', status, detail, code, instance: '/' },
    { status, headers: { 'Content-Type': 'application/problem+json' } },
  );

const incidentsOf = (scenario: Scenario): Incident[] => {
  if (scenario === 'flood') return flood();
  if (scenario === 'many') return many(5000);
  if (scenario === 'copilot-down') return copilotDown();
  return scenario === 'empty' ? [] : [...shift(), ...resolved()];
};

/** A small in-memory alert service that follows alerts_api.v1: enough to act on alarms and watch the stream. */
export function createHandlers(scenario: Scenario, origin = '') {
  const api = `${origin}/api`;
  const incidents = new Map(incidentsOf(scenario).map((i) => [i.id, i]));
  let seq = Math.max(0, ...[...incidents.values()].map((i) => i.last_seq));
  const listeners = new Set<ReadableStreamDefaultController<Uint8Array>>();
  const encoder = new TextEncoder();

  function append(incident: Incident, stored: Schemas['StoredEvent'], change: Partial<Incident>): void {
    incidents.set(incident.id, {
      ...incident,
      ...change,
      last_seq: stored.seq,
      events: [...(incident.events ?? []), stored],
    });
    const text = `id: ${stored.seq}\nevent: ${stored.event.kind}\ndata: ${JSON.stringify(stored.event)}\n\n`;
    for (const listener of listeners) listener.enqueue(encoder.encode(text));
  }

  return [
    http.get(`${api}/incidents`, async ({ request }) => {
      if (scenario === 'loading') await new Promise(() => {});
      if (scenario === 'error' || scenario === 'incidents-down') {
        return problem(500, 'store_error', 'the incident store is unavailable');
      }
      const search = new URL(request.url).searchParams;
      const [status, plantId, until] = ['status', 'plant', 'opened_until_ms'].map((name) => search.get(name));
      const found = [...incidents.values()]
        .filter((i) => !status || i.status === status)
        .filter((i) => !plantId || i.plant === plantId)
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
        if (scenario === 'ack-refused')
          return problem(403, 'forbidden', 'this token has scope read; this needs ack');
        const incident = incidents.get(params.id);
        if (!incident) return problem(404, 'incident_not_found', 'no incident has this id');
        const body = await request.json();
        const { operator, verdict } = body;
        if (params.action === 'resolve' && incident.end_ts_ms === undefined) {
          return problem(409, 'incident_active', 'the incident is still in alarm');
        }
        seq += 1;
        const judged = verdict ? { verdict, verdict_by: operator } : {};
        const acknowledged = { acknowledged: true, acknowledged_by: incident.acknowledged_by ?? operator };
        const [kind, change] = (
          {
            ack: ['acknowledged', { ...judged, ...acknowledged, status: 'acknowledged' }],
            verdict: ['verdict', judged],
            resolve: [
              'resolved',
              { ...judged, ...acknowledged, status: 'resolved', resolved: true, resolved_by: operator },
            ],
          } satisfies Record<string, [Schemas['Alert']['kind'], Partial<Incident>]>
        )[params.action as 'ack' | 'verdict' | 'resolve'];
        const stored = logged(incident, kind, seq, NOW, body);
        append(incident, stored, change);
        return HttpResponse.json(stored, { status: 201 });
      },
    ),
    http.get(`${api}/plants`, async () => {
      if (scenario === 'loading') await new Promise(() => {});
      if (scenario === 'error') return problem(500, 'store_error', 'the incident store is unavailable');
      const stale = scenario === 'stale' ? { last_frame_age_s: 184, last_frame_ts_ms: NOW - 184_000 } : {};
      const plants = [plant('hai-01'), plant('hai-02', stale), plant('replay-03', { state: 'done' })];
      return HttpResponse.json({ plants } satisfies Schemas['PlantList']);
    }),
    http.get<{ id: string }>(`${api}/plants/:id/tags`, ({ params }) =>
      HttpResponse.json({ plant: params.id, tags: [...tags] } satisfies Schemas['TagList']),
    ),
    http.get(`${api}/stream`, () => {
      if (scenario === 'stale') return HttpResponse.error();
      let own: ReadableStreamDefaultController<Uint8Array> | undefined;
      const body = new ReadableStream<Uint8Array>({
        start(controller) {
          own = controller;
          listeners.add(controller);
          controller.enqueue(encoder.encode(': connected\n\n'));
        },
        cancel() {
          if (own) listeners.delete(own);
        },
      });
      return new HttpResponse(body, { headers: { 'Content-Type': 'text/event-stream' } });
    }),
  ];
}
