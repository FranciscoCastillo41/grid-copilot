import { screen } from '@testing-library/react';
import { HttpResponse, http } from 'msw/http';
import { describe, expect, it, vi } from 'vitest';
import { NOW, plant } from '../../mocks/data';
import { historyOf } from '../../mocks/history';
import { memoryOf } from '../../mocks/readings';
import { open } from './openConsole';

const BOILER = '/?diagram=hai-01/P1';
/** The first one in a file also waits for the code that draws it, which on a busy machine takes over a second. */
const instrument = (name: RegExp) => screen.findByRole('button', { name }, { timeout: 3000 });

describe('the readings on the plant diagram', () => {
  /** The service with a plant list that is `lag` ms behind its history. */
  const behind = (lag: number, state = 'running') =>
    http.get('*/plants', async () =>
      HttpResponse.json({ plants: [plant('hai-01', { state, last_frame_ts_ms: NOW - lag })] }),
    );

  it.each([500_000, 1_500_000])('a clock %i ms behind never makes an old reading current', async (lag) => {
    open('quiet-sensor', BOILER).server.use(behind(lag));
    expect(await instrument(/^P1_LIT01 No reading$/)).toBeVisible();
    expect(await instrument(/^P1_FT01 [\d.]+ mmH2O/)).toBeVisible();
  });

  it('asks for no more tags at once than the service reads, and shows them all', async () => {
    const asked: number[] = [];
    const { server } = open('shift', BOILER);
    server.events.on('request:start', ({ request }) => {
      const names = new URL(request.url).searchParams.get('tags');
      if (names) asked.push(names.split(',').length);
    });
    await instrument(/^P1_LIT01/);
    expect(asked.length).toBeGreaterThan(1);
    expect(Math.max(...asked)).toBeLessThanOrEqual(16);
    expect(screen.queryByText('No reading')).toBeNull();
  });

  it('when a plant ends, it asks until it has the last readings, then stops', async () => {
    vi.useFakeTimers({ now: NOW, shouldAdvanceTime: true });
    let asked = 0;
    const { server } = open('shift', BOILER);
    server.use(
      behind(0, 'done'),
      // The first answers stop five seconds short of the end.
      http.get('*/plants/:id/history', ({ request }) => {
        asked += 1;
        const url = new URL(request.url);
        if (asked > 2) return undefined;
        const memory = memoryOf([], 'hai-01', NOW - 5_000, 2.953);
        return HttpResponse.json(historyOf('hai-01', memory, url.searchParams));
      }),
    );
    expect(await screen.findByText(/^Data ended\. Last readings at .*:29:55/)).toBeVisible();
    await vi.advanceTimersByTimeAsync(3_000);
    expect(await screen.findByText(/^Data ended\. Last readings at .*:30:00/)).toBeVisible();
    const complete = asked;
    await vi.advanceTimersByTimeAsync(10_000);
    expect(asked).toBe(complete);
  });
});
