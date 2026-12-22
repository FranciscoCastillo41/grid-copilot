import { screen, waitFor, within } from '@testing-library/react';
import { HttpResponse, http } from 'msw/http';
import { describe, expect, it, vi } from 'vitest';
import { NOW, shift } from '../../mocks/data';
import { open } from './openConsole';

const FIRST = '/?incident=000000000000000000000069';
const BOILER = '/?diagram=hai-01/P1';
const view = () => within(screen.getByRole('region', { name: 'Plant diagram' }));
/** The first one in a file also waits for the code that draws it, which on a busy machine takes over a second. */
const instrument = (name: RegExp) => screen.findByRole('button', { name }, { timeout: 3000 });

describe('opening the diagram', () => {
  it('D opens the process of the alarm; Esc goes back to it', async () => {
    const { user, router } = open('shift', FIRST);
    await screen.findByRole('heading', { name: /HIGH P1_FT03/ });
    await user.keyboard('d');
    const title = await screen.findByRole('heading', { name: 'hai-01 Boiler' });
    await waitFor(() => expect(title).toHaveFocus());
    expect(router.state.location.search).toMatchObject({ diagram: 'hai-01/P1' });
    expect(screen.queryByRole('region', { name: 'Incident' })).toBeNull();
    expect(screen.getByRole('region', { name: 'Alarms' })).toBeVisible();
    await user.keyboard('{Escape}');
    expect(await screen.findByRole('heading', { name: /HIGH P1_FT03/ })).toBeVisible();
    expect(router.state.location.search).not.toHaveProperty('diagram');
  });

  it('an instrument opens its tag, and closing that comes back to the instrument, then to the alarm', async () => {
    const { user } = open('shift', `${FIRST}&diagram=hai-01/P1`);
    const level = await instrument(/^P1_LIT01/);
    await user.click(level);
    await waitFor(async () =>
      expect(await screen.findByRole('heading', { name: /^P1_LIT01/ })).toHaveFocus(),
    );
    await user.keyboard('{Escape}');
    await waitFor(() => expect(level).toHaveFocus());
    expect(level).toBeVisible();
    await user.keyboard('{Escape}');
    expect(await screen.findByRole('heading', { name: /HIGH P1_FT03/ })).toBeVisible();
  });

  it('D from a tag opens the process it is in', async () => {
    const { user, router } = open('shift', '/?tag=hai-02/P2_SIT01');
    await screen.findByRole('heading', { name: /^P2_SIT01/ });
    await user.keyboard('d');
    expect(await screen.findByRole('heading', { name: 'hai-02 Turbine' })).toBeVisible();
    expect(router.state.location.search).toEqual({ diagram: 'hai-02/P2' });
  });

  it('opens from the overview, from the alarm and from the palette', async () => {
    const { user } = open('shift');
    await user.click(await screen.findByRole('button', { name: 'hai-02' }));
    expect(await screen.findByRole('heading', { name: 'hai-02 Boiler' })).toBeVisible();
    await user.keyboard('{Escape}');
    await user.click(await screen.findByRole('button', { name: /LOW|P2_VT01.*6 min ago/ }));
    await user.click(await screen.findByRole('button', { name: 'hai-01 · Turbine' }));
    expect(await screen.findByRole('heading', { name: 'hai-01 Turbine' })).toBeVisible();
    await user.keyboard('{Control>}k{/Control}hai-02 water');
    await user.click(screen.getByRole('option', { name: /hai-02 Water treatment/ }));
    expect(await screen.findByRole('heading', { name: 'hai-02 Water treatment' })).toBeVisible();
  });

  it('nothing can be recorded about the alarm behind it, and J leaves for the next one', async () => {
    const { user } = open('shift', `${FIRST}&diagram=hai-01/P1`);
    await instrument(/^P1_LIT01/);
    await user.keyboard('av');
    expect(screen.queryByText('What was this alarm?')).toBeNull();
    await user.keyboard('j');
    expect(await screen.findByRole('heading', { name: /LOW P2_VT01/ })).toBeVisible();
    expect(screen.queryByRole('region', { name: 'Plant diagram' })).toBeNull();
  });
});

describe('the readings', () => {
  it('stand beside their instruments, against normal, with a mark on the one in alarm', async () => {
    open('shift', BOILER);
    const flow = await instrument(/^P1_FT03/);
    expect(flow).toHaveTextContent(/mmH2O$/);
    expect(within(flow).getByRole('img', { name: 'Priority 1 alarm, high' })).toBeVisible();
    expect(within(flow).getByRole('img', { name: 'Normal 212.0 to 348.0 mmH2O' })).toBeVisible();
    expect(await instrument(/^P1_PP01AR RUNNING/)).toBeVisible();
    expect(await instrument(/^P1_PP01BR STOPPED/)).toBeVisible();
    expect(view().getAllByRole('img', { name: /alarm/ })).toHaveLength(1);
    expect(view().getByRole('row', { name: /^P1_B3004 Water level setpoint/ })).toBeVisible();
  });

  it('a process without a piping map is a table, and says so', async () => {
    const { user, router } = open('shift', BOILER);
    await user.click(await screen.findByRole('radio', { name: 'Turbine' }));
    expect(await screen.findByText(/no piping map of this process/)).toBeVisible();
    expect(view().getByRole('row', { name: /^P2_VT01/ })).toHaveTextContent('rad/s');
    expect(router.state.location.search).toEqual({ diagram: 'hai-01/P2' });
  });

  it('an instrument that has gone quiet says so, never its old reading', async () => {
    open('quiet-sensor', BOILER);
    expect(await instrument(/^P1_LIT01 No reading$/)).toBeVisible();
    // This one gets through once in 15 seconds, which is still current.
    expect(await instrument(/^P1_FCV03Z [\d.]+ %/)).toBeVisible();
  });
});

describe('alarms on it', () => {
  it('the worst alarm a tag leads marks it, and a cleared one does not', async () => {
    const { server } = open('shift', BOILER);
    server.use(
      http.get('*/incidents', () => {
        const [high] = shift();
        if (!high) throw new Error('the sample shift has no alarms');
        const cleared = { ...high, id: 'c', status: 'cleared', end_reason: 'below_line', end_ts_ms: NOW };
        const level = high.evidence?.top_tags?.map((t) => ({ ...t, tag: 'P1_LIT01' }));
        return HttpResponse.json({
          incidents: [
            high,
            { ...high, id: 'b', severity: 'low' },
            { ...cleared, evidence: { ...high.evidence, top_tags: level } },
          ],
          next_cursor: null,
        });
      }),
    );
    const flow = await instrument(/^P1_FT03/);
    await waitFor(() =>
      expect(within(flow).getByRole('img', { name: /alarm/ })).toHaveAccessibleName(/Priority 1/),
    );
    expect(view().getAllByRole('img', { name: /alarm/ })).toHaveLength(1);
  });

  it('says so when alarms cannot be read, instead of looking free of them', async () => {
    open('incidents-down', BOILER);
    expect(await screen.findByText('Alarms are not known')).toBeVisible();
    expect(await instrument(/^P1_LIT01/)).toBeVisible();
  });

  it('D waits for the alarm that is selected, and never opens another plant instead', async () => {
    const { user, server, router } = open('shift', FIRST);
    server.use(
      http.get('*/incidents', () => new Promise<never>(() => {})),
      http.get('*/incidents/:id', () => new Promise<never>(() => {})),
    );
    await screen.findByRole('button', { name: 'hai-02' });
    await user.keyboard('d');
    expect(router.state.location.search).not.toHaveProperty('diagram');
  });
});

describe('when there is nothing to show', () => {
  it('says that there is no such plant', async () => {
    open('shift', '/?diagram=nowhere/P1');
    expect(await screen.findByText('The alert service is watching no plant called nowhere.')).toBeVisible();
  });

  it('says that the plant sends nothing from a process', async () => {
    open('shift', '/?diagram=hai-01/P4');
    expect(await screen.findByText('This plant sends nothing from this process.')).toBeVisible();
  });

  it('ignores a process that does not exist', async () => {
    open('shift', '/?diagram=hai-01/P9');
    expect(await screen.findByRole('region', { name: 'Plants' })).toBeVisible();
  });

  it('a plant whose data has ended is never shown as live', async () => {
    open('shift', '/?diagram=replay-03/P1');
    expect(await screen.findByText(/^Data ended\. Last readings at 21 Dec 2026, /)).toBeVisible();
  });

  it('a plant that stopped sending says since when, with its last readings under it', async () => {
    open('stale', '/?diagram=hai-02/P1');
    expect(await screen.findByText('No data from hai-02')).toBeVisible();
    expect(await instrument(/^P1_LIT01 [\d.]+ mm/)).toBeVisible();
  });

  it('shows what failed, and tries again when asked', async () => {
    const { user, server } = open('trend-down', BOILER);
    expect(await screen.findByText('The readings could not be loaded')).toBeVisible();
    server.resetHandlers(...server.listHandlers().slice(1));
    await user.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await instrument(/^P1_LIT01/)).toBeVisible();
  });

  it('says when the instruments could not be read', async () => {
    open('shift', BOILER).server.use(http.get('*/plants/:id/tags', () => HttpResponse.error()));
    expect(await screen.findByText('The instruments could not be loaded')).toBeVisible();
  });

  it('marks readings that stopped updating as stale, and leaves them there', async () => {
    vi.useFakeTimers({ now: NOW, shouldAdvanceTime: true });
    const { server } = open('shift', BOILER);
    await instrument(/^P1_LIT01/);
    server.use(http.get('*/plants/:id/history', () => HttpResponse.error()));
    await vi.advanceTimersByTimeAsync(5_000);
    expect(await screen.findByText('These readings are not updating')).toBeVisible();
    expect(await instrument(/^P1_LIT01/)).toBeVisible();
  });
});
