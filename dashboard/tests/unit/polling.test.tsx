import { screen } from '@testing-library/react';
import { HttpResponse, http } from 'msw/http';
import { describe, expect, it, vi } from 'vitest';
import { untilComplete } from '@/api/plants';
import { NOW, plant } from '../../mocks/data';
import { open } from './openConsole';

describe('how soon readings are asked for again', () => {
  it.each([
    { what: 'live', to: null, endedAt: null, newest: NOW, step_s: 1, next: 2_000 },
    { what: 'live, in steps of 4 s', to: null, endedAt: null, newest: NOW, step_s: 4, next: 4_000 },
    { what: 'live, in long steps', to: null, endedAt: null, newest: NOW, step_s: 15, next: 5_000 },
    { what: 'a time that is over', to: NOW, endedAt: null, newest: NOW, step_s: 1, next: false },
    { what: 'its last second missing', to: NOW, endedAt: null, newest: NOW - 1, step_s: 1, next: 2_000 },
    { what: 'the plant ended first', to: NOW + 9, endedAt: NOW, newest: NOW, step_s: 1, next: false },
    { what: 'the plant ended', to: null, endedAt: NOW, newest: NOW, step_s: 1, next: false },
    { what: 'its last frame missing', to: null, endedAt: NOW, newest: NOW - 1, step_s: 1, next: 2_000 },
  ])('$what: $next', ({ to, endedAt, newest, step_s, next }) => {
    const nothing = { min: [], max: [] };
    const held = { plant: 'hai-01', oldest_ts_ms: 0, start_ts_ms: 0, line: 1, score: nothing, tags: [] };
    const data = { ...held, newest_ts_ms: newest, step_s };
    expect(untilComplete(to, endedAt)({ state: { data, error: null } })).toBe(next);
  });

  it('not at all with nothing drawn: the reason and its Retry stay', () => {
    const state = { data: undefined, error: new Error('down') };
    expect(untilComplete(null, null)({ state })).toBe(false);
  });
});

it.each([
  { what: 'an alarm', url: '/?incident=000000000000000000000069', from: [-724_000] },
  { what: 'a tag, the last minute on its own', url: '/?tag=hai-01/P1_FT03', from: [-7_200_000, -59_000] },
])('asks once for $what when its plant has ended', async ({ url, from }) => {
  vi.useFakeTimers({ now: NOW, shouldAdvanceTime: true });
  const { server } = open('shift', url);
  server.use(http.get('*/plants', () => HttpResponse.json({ plants: [plant('hai-01', { state: 'done' })] })));
  const asked: number[] = [];
  server.events.on('request:start', ({ request }) => {
    const { pathname, searchParams } = new URL(request.url);
    if (pathname.endsWith('/history')) asked.push(Number(searchParams.get('from_ts_ms')) - NOW);
  });
  await screen.findByRole('img', { name: /^P1_FT03 went from/ });
  await vi.advanceTimersByTimeAsync(5_000);
  expect(asked.sort((a, b) => a - b)).toEqual(from);
});
