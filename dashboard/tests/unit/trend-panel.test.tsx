import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http } from 'msw';
import { describe, expect, it, vi } from 'vitest';
import { historyQuery } from '@/api/plants';
import { TrendStrips } from '@/features/incident/TrendStrips';
import { NOW, shift } from '../../mocks/data';
import { open } from './openConsole';

const FIRST = '/?incident=000000000000000000000069';
const heading = () => screen.findByRole('heading', { name: 'Trend' });

describe('the trend of an alarm', () => {
  it('draws the score and each top tag, and says in words what they did', async () => {
    open('shift', FIRST);
    expect(
      await screen.findByRole('img', { name: /^Score went from .* Alarm line 2\.95\. In alarm since / }),
    ).toBeVisible();
    for (const tag of ['P1_FT03', 'P1_FCV03Z', 'P1_LIT01']) {
      expect(screen.getByRole('img', { name: new RegExp(`^${tag} went from .* Normal`) })).toBeVisible();
    }
    expect(screen.getByText(/^Readings to /)).toBeVisible();
  });

  it('L goes to it', async () => {
    const { user } = open('shift', FIRST);
    const trend = await heading();
    await user.keyboard('l');
    expect(trend).toHaveFocus();
  });

  it('shows what failed, and tries again when asked', async () => {
    const { user, server } = open('trend-down', FIRST);
    expect(await screen.findByText('The trend could not be loaded')).toBeVisible();
    expect(screen.getByText('the incident store is unavailable')).toBeVisible();
    server.resetHandlers(...server.listHandlers().slice(1));
    await user.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByRole('img', { name: /^Score went from/ })).toBeVisible();
  });

  it('says so when the service has just started', async () => {
    open('restarted', FIRST);
    expect(await screen.findByText(/holds no readings for this plant yet/)).toBeVisible();
  });

  it('says so when the alarm is older than the readings kept', async () => {
    open('shift', '/?incident=000000000000000000000064');
    expect(
      await screen.findByText(/older than the readings the service keeps, which start at/),
    ).toBeVisible();
  });

  it('keeps the reason and Retry on screen instead of asking again by itself', async () => {
    vi.useFakeTimers({ now: NOW, shouldAdvanceTime: true });
    open('trend-down', FIRST);
    const retry = await screen.findByRole('button', { name: 'Retry' });
    await vi.advanceTimersByTimeAsync(5_000);
    expect(retry).toBeVisible();
  });

  it('marks readings that stopped updating as stale, and leaves them there', async () => {
    vi.useFakeTimers({ now: NOW, shouldAdvanceTime: true });
    open('trend-stuck', FIRST);
    expect(await screen.findByRole('img', { name: /^Score went from/ })).toBeVisible();
    await vi.advanceTimersByTimeAsync(3_000);
    expect(await screen.findByText('The trend is not updating')).toBeVisible();
    expect(screen.getByRole('img', { name: /^Score went from/ })).toBeVisible();
  });

  it('says when a sensor that has gone quiet was last read', async () => {
    open('quiet-sensor', FIRST);
    expect(await screen.findByText(/^\d+\.\d mm at \d\d:22:00$/)).toBeVisible();
    expect(screen.getAllByText(/ (mmH2O|%|mm) at \d\d:\d\d:\d\d$/)).toHaveLength(1);
  });

  it('reads any second from the keyboard', async () => {
    const { user, router } = open('shift', FIRST);
    const pointer = await screen.findByRole('slider', { name: 'Second to read' });
    pointer.focus();
    await user.keyboard('{ArrowLeft}');
    expect(pointer).toHaveTextContent(/^Readings at \d\d:29:5\d\.$/);
    expect(pointer).toHaveAttribute(
      'aria-valuetext',
      expect.stringMatching(/:29:5\d, Score .*, P1_FT03 .* mmH2O/),
    );
    await user.keyboard('{Shift>}{ArrowLeft}{/Shift}');
    expect(pointer).toHaveTextContent(/^Readings at \d\d:28:5\d\.$/);
    await user.keyboard('{Home}');
    expect(pointer).toHaveTextContent(/^Readings at \d\d:17:5\d\.$/);
    await user.keyboard('{Escape}');
    expect(pointer).toHaveTextContent(/^Readings to /);
    expect(router.state.location.search).toMatchObject({ incident: expect.any(String) });
  });

  it('holds the room while it loads', async () => {
    const { server, user } = open('shift');
    let answer = () => {};
    const held = new Promise<void>((resolve) => {
      answer = resolve;
    });
    // Answers nothing itself, so the sample service still does, once let go.
    server.use(http.get('*/plants/:id/history', () => held));
    await user.click(await screen.findByRole('button', { name: /P1_FT03.*2 min ago/ }));
    expect(await screen.findByRole('status', { name: 'Loading trend' })).toBeInTheDocument();
    answer();
    expect(await screen.findByRole('img', { name: /^Score went from/ })).toBeVisible();
    expect(screen.queryByRole('status', { name: 'Loading trend' })).toBeNull();
  });
});

describe('an alarm that goes on', () => {
  const [alarm] = shift();
  if (!alarm) throw new Error('no sample alarm');

  it('keeps the chosen second when the answer grows and its steps get longer', async () => {
    const answer = (seconds: number, step_s: number) => {
      const values = Array.from({ length: seconds / step_s }, (_, i) => i * step_s);
      const newest_ts_ms = NOW + seconds * 1000;
      const line = { min: values, max: values };
      return {
        plant: 'hai-01',
        oldest_ts_ms: NOW,
        newest_ts_ms,
        start_ts_ms: NOW,
        step_s,
        line: 2,
        score: line,
        tags: [],
      };
    };
    const strips = (history: ReturnType<typeof answer>) => (
      <TrendStrips history={history} start={NOW} incident={alarm} tags={undefined} outdated={false} />
    );
    const user = userEvent.setup();
    const { rerender } = render(strips(answer(400, 1)));
    screen.getByRole('slider').focus();
    await user.keyboard('{Home}{Shift>}{ArrowRight}{/Shift}');
    const chosen = screen.getByText(/^Readings at \d\d:31:00\.$/);
    rerender(strips(answer(800, 2)));
    expect(chosen).toHaveTextContent(/:31:00\.$/);
    expect(screen.getByText('60.0')).toBeVisible();
  });

  it('asks as one question before and after it clears, so a failure then cannot blank it', () => {
    const cleared = { ...alarm, end_ts_ms: NOW };
    expect(historyQuery(cleared, null).queryKey).toEqual(historyQuery(alarm, null).queryKey);
  });
});
