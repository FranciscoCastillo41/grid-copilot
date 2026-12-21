import { HttpResponse, http } from 'msw/http';
import type { components } from '@/gen/alerts-api';
import { copilotDown, flood, many, NOW, plant, resolved, shift, tags } from './data';
import { createService, problem } from './service';

type Incident = components['schemas']['Incident'];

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

const incidentsOf = (scenario: Scenario): Incident[] => {
  if (scenario === 'flood') return flood();
  if (scenario === 'many') return many(5000);
  if (scenario === 'copilot-down') return copilotDown();
  return scenario === 'empty' ? [] : [...shift(), ...resolved()];
};

const never = () => new Promise<never>(() => {});
const storeDown = () => problem(500, 'store_error', 'the incident store is unavailable');

/** What is broken in a scenario. These answer first; everything else reaches the working service. */
function faults(scenario: Scenario, api: string) {
  const [incidents, plants] = [`${api}/incidents`, `${api}/plants`];
  switch (scenario) {
    case 'loading':
      return [http.get(incidents, never), http.get(plants, never)];
    case 'error':
      return [http.get(incidents, storeDown), http.get(plants, storeDown)];
    case 'incidents-down':
      return [http.get(incidents, storeDown)];
    case 'stale':
      return [http.get(`${api}/stream`, () => HttpResponse.error())];
    case 'ack-refused':
      return [
        http.post(`${api}/incidents/:id/:action`, () =>
          problem(403, 'forbidden', 'this token has scope read; this needs ack'),
        ),
      ];
    default:
      return [];
  }
}

/** The mocked alert service in one scenario, with every clock stopped at the mock's "now". */
export function createHandlers(scenario: Scenario, origin = '') {
  const stale = scenario === 'stale' ? { last_frame_age_s: 184, last_frame_ts_ms: NOW - 184_000 } : {};
  const service = createService({
    incidents: incidentsOf(scenario),
    plants: () => [plant('hai-01'), plant('hai-02', stale), plant('replay-03', { state: 'done' })],
    tags,
    now: () => NOW,
    origin,
  });
  return [...faults(scenario, `${origin}/api`), ...service.handlers];
}
