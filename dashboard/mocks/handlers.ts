import { HttpResponse, http } from 'msw/http';
import type { components } from '@/gen/alerts-api';
import { copilotDown, failedCheck, flood, many, NOW, plant, resolved, shift, tags } from './data';
import type { Memory } from './history';
import { memoryOf } from './readings';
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
  'failed-check',
  'trend-down',
  'trend-loading',
  'trend-stuck',
  'quiet-sensor',
  'restarted',
  'many',
  'plants-late',
] as const;
export type Scenario = (typeof scenarios)[number];

const incidentsOf = (scenario: Scenario): Incident[] => {
  if (scenario === 'flood') return flood();
  if (scenario === 'many') return many(5000);
  if (scenario === 'copilot-down') return copilotDown();
  if (scenario === 'failed-check') return failedCheck();
  return scenario === 'empty' ? [] : [...shift(), ...resolved()];
};

/** The service started a moment ago: nothing to draw yet. */
const NOTHING_HELD: components['schemas']['PlantHistory'] = {
  plant: 'hai-01',
  oldest_ts_ms: null,
  newest_ts_ms: null,
  start_ts_ms: null,
  step_s: 1,
  line: 2.953,
  score: { min: [], max: [] },
  tags: [],
};

/** One tag stopped reporting eight minutes ago; another gets through once in 15 seconds. */
const quiet = (memory: Memory): Memory => ({
  ...memory,
  read(tag, ts) {
    if (tag === 'P1_LIT01' && ts > NOW - 480_000) return null;
    return tag === 'P1_FCV03Z' && ts % 15_000 !== 0 ? null : memory.read(tag, ts);
  },
});

/** The event on the window that lets the plants answer in `plants-late`. */
export const PLANTS_ANSWER = 'plants-answer';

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
    case 'plants-late': {
      const answer = new Promise((resolve) => addEventListener(PLANTS_ANSWER, resolve, { once: true }));
      return [http.get(plants, () => answer.then(() => undefined))];
    }
    case 'incidents-down':
      return [http.get(incidents, storeDown)];
    case 'trend-down':
      return [http.get(`${plants}/:id/history`, storeDown)];
    case 'trend-loading':
      return [http.get(`${plants}/:id/history`, never)];
    case 'trend-stuck': {
      let asked = 0;
      return [
        // The first request finds the working service, every later one does not.
        http.get(`${plants}/:id/history`, () => {
          asked += 1;
          return asked === 1 ? undefined : storeDown();
        }),
      ];
    }
    case 'restarted':
      return [http.get(`${plants}/:id/history`, () => HttpResponse.json(NOTHING_HELD))];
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
  const incidents = incidentsOf(scenario);
  const plants = [plant('hai-01'), plant('hai-02', stale), plant('replay-03', { state: 'done' })];
  const service = createService({
    incidents,
    plants: () => plants,
    memory: (id) => {
      const known = plants.find((p) => p.id === id);
      if (!known) return null;
      const memory = memoryOf(incidents, id, known.last_frame_ts_ms, known.line);
      return scenario === 'quiet-sensor' ? quiet(memory) : memory;
    },
    tags,
    now: () => NOW,
    origin,
  });
  return [...faults(scenario, `${origin}/api`), ...service.handlers];
}
