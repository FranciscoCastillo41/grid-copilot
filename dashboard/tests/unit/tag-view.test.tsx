import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { HttpResponse, http } from 'msw/http';
import { describe, expect, it, vi } from 'vitest';
import { NOW } from '../../mocks/data';
import { open } from './openConsole';

const FIRST = '/?incident=000000000000000000000069';
const TAG = '/?tag=hai-01/P1_FT03';
const view = () => within(screen.getByRole('region', { name: 'Tag' }));
const title = (name: RegExp = /^P1_FT03 Measured flowrate/) =>
  screen.findByRole('heading', { name, level: 2 });
const trend = () => screen.findByRole('img', { name: /^P1_FT03 went from/ });

describe('opening a tag', () => {
  it('T opens the tag furthest from normal; Esc goes back to the alarm', async () => {
    const { user, router } = open('shift', FIRST);
    await screen.findByRole('heading', { name: /HIGH P1_FT03/ });
    await user.keyboard('t');
    await waitFor(async () => expect(await title()).toHaveFocus());
    expect(router.state.location.search).toMatchObject({
      tag: 'hai-01/P1_FT03',
      incident: expect.any(String),
    });
    expect(screen.queryByRole('region', { name: 'Incident' })).toBeNull();
    // The feed never goes away.
    expect(screen.getByRole('region', { name: 'Alarms' })).toBeVisible();
    await user.keyboard('{Escape}');
    expect(await screen.findByRole('heading', { name: /HIGH P1_FT03/ })).toBeVisible();
    expect(router.state.location.search).not.toHaveProperty('tag');
  });

  it('a tag in the alarm opens its own view, and gives the focus back when it closes', async () => {
    const { user } = open('shift', FIRST);
    const link = await screen.findByRole('button', { name: 'P1_LIT01' });
    await user.click(link);
    expect(await title(/^P1_LIT01/)).toBeVisible();
    await user.click(view().getByRole('button', { name: /Back to the alarm/ }));
    await waitFor(() => expect(link).toHaveFocus());
  });

  it('the palette finds any tag of any plant', async () => {
    const { user } = open('shift');
    await screen.findByRole('button', { name: /P1_FT03.*2 min ago/ });
    await user.keyboard('{Control>}k{/Control}sit01 hai-02');
    await user.keyboard('{Enter}');
    expect(await title(/^P2_SIT01/)).toBeVisible();
    expect(view().getByText('hai-02 · Turbine')).toBeVisible();
  });

  it('nothing can be recorded about an alarm that is out of sight', async () => {
    const { user } = open('shift', `${FIRST}&tag=hai-01/P1_FT03`);
    await trend();
    await user.keyboard('av');
    expect(screen.queryByText('What was this alarm?')).toBeNull();
    await user.keyboard('{Escape}');
    expect(await screen.findByRole('button', { name: /^Acknowledge ?A$/ })).toBeEnabled();
  });

  it('K on the first alarm brings back the one behind the tag', async () => {
    const { user } = open('shift', `${FIRST}&tag=hai-01/P1_FT03`);
    await trend();
    await user.keyboard('k');
    expect(await screen.findByRole('heading', { name: /HIGH P1_FT03/ })).toBeVisible();
  });

  it('J leaves the tag for the next alarm', async () => {
    const { user } = open('shift', `${FIRST}&tag=hai-01/P1_FT03`);
    await trend();
    await user.keyboard('j');
    expect(await screen.findByRole('heading', { name: /LOW P2_VT01/ })).toBeVisible();
    expect(screen.queryByRole('region', { name: 'Tag' })).toBeNull();
  });
});

describe('one tag', () => {
  it('shows its reading against normal, its trend, its alarms and every second of the last minute', async () => {
    const { user, router } = open('shift', TAG);
    expect(await trend()).toBeVisible();
    expect(view().getByRole('img', { name: /mmH2O; Normal 212\.0 to 348\.0 mmH2O$/ })).toBeVisible();
    expect(await view().findAllByRole('row')).toHaveLength(61);
    const alarms = within(view().getByRole('list')).getAllByRole('button');
    expect(alarms).toHaveLength(4);
    expect(alarms[0]).toHaveTextContent('Still in alarm');
    await user.click(alarms[1] as HTMLElement);
    expect(await screen.findByRole('region', { name: 'Incident' })).toBeVisible();
    expect(router.state.location.search).toEqual({ incident: expect.any(String) });
  });

  it('keeps the time shown in the address, and Latest follows again', async () => {
    const { user, router } = open('shift', TAG);
    await trend();
    await user.click(screen.getByRole('radio', { name: '10 min' }));
    await waitFor(() => expect(router.state.location.search).toMatchObject({ span: '10m' }));
    await user.click(screen.getByRole('button', { name: /^Earlier/ }));
    await waitFor(() => expect(router.state.location.search).toMatchObject({ until: NOW - 300_000 }));
    expect(await screen.findByText(/^Looking back\. \d\d:15:00 to \d\d:25:00\./)).toBeVisible();
    await user.click(screen.getByRole('button', { name: /^Latest/ }));
    await waitFor(() => expect(router.state.location.search).not.toHaveProperty('until'));
    expect(screen.getByRole('button', { name: /^Later/ })).toBeDisabled();
  });

  it('moves with the pointer, and asks only once it is let go', async () => {
    const { router } = open('shift', TAG);
    const chart = await trend();
    const plot = chart.parentElement as HTMLElement;
    // 48 px of scale, then ten pixels a minute.
    vi.spyOn(plot, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 0, 648, 200));
    plot.setPointerCapture = () => {};
    fireEvent.pointerDown(plot, { clientX: 100, button: 0 });
    fireEvent.pointerMove(plot, { clientX: 400 });
    expect(screen.getByText(/^Looking back\. \d\d:00:00 to \d\d:00:00\./)).toBeVisible();
    expect(router.state.location.search).not.toHaveProperty('until');
    fireEvent.pointerUp(plot, { clientX: 400 });
    await waitFor(() => expect(router.state.location.search).toMatchObject({ until: NOW - 1_800_000 }));
  });

  it('a click, or a hand that trembles, does not move it', async () => {
    const { router } = open('shift', `${TAG}&span=4h&until=${NOW - 60_000}`);
    const plot = (await trend()).parentElement as HTMLElement;
    vi.spyOn(plot, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 0, 648, 200));
    plot.setPointerCapture = () => {};
    fireEvent.pointerDown(plot, { clientX: 100, button: 0 });
    fireEvent.pointerMove(plot, { clientX: 101 });
    fireEvent.pointerUp(plot, { clientX: 101 });
    expect(router.state.location.search).toMatchObject({ until: NOW - 60_000 });
  });

  it('moves from the keyboard, and choosing a time leaves the other shortcuts working', async () => {
    const { user, router } = open('shift', TAG);
    await trend();
    await user.click(screen.getByRole('radio', { name: '10 min' }));
    await user.keyboard(',');
    await waitFor(() => expect(router.state.location.search).toMatchObject({ until: NOW - 300_000 }));
    await user.keyboard('.');
    await waitFor(() => expect(router.state.location.search).not.toHaveProperty('until'));
    await user.keyboard(',3');
    await waitFor(() =>
      expect(router.state.location.search).toMatchObject({ span: '4h', until: NOW - 300_000 }),
    );
    await user.keyboard('0');
    await waitFor(() => expect(router.state.location.search).not.toHaveProperty('until'));
    await user.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Tag' })).toBeNull());
  });

  it('keeps the last answer up, never as the time asked for, while another is on its way', async () => {
    const { user, server } = open('shift', `${TAG}&span=10m&until=${NOW - 3 * 3_600_000}`);
    await screen.findByText(/^Looking back\./);
    server.use(http.get('*/plants/:id/history', () => new Promise<never>(() => {})));
    await user.click(screen.getByRole('button', { name: /^Latest/ }));
    expect(await screen.findByText(/^Loading readings\. \d\d:20:00 to \d\d:30:00\./)).toBeVisible();
    expect(screen.queryByText('No reading')).toBeNull();
  });

  it('says when a sensor that has gone quiet was last read', async () => {
    open('quiet-sensor', '/?tag=hai-01/P1_LIT01');
    expect(await screen.findByText(/^at \d\d:22:00$/)).toBeVisible();
    expect(await screen.findAllByText('No reading')).toHaveLength(60);
  });
});

describe('when there is nothing to show', () => {
  it('says that the plant has no such tag', async () => {
    open('shift', '/?tag=hai-01/P9_XX01');
    expect(await screen.findByText('hai-01 sends no tag called P9_XX01.')).toBeVisible();
  });

  it('says that there is no such plant', async () => {
    open('shift', '/?tag=nowhere/P1_FT03');
    expect(await screen.findByText('The alert service is watching no plant called nowhere.')).toBeVisible();
  });

  it('a plant whose data has ended is never shown as live', async () => {
    open('shift', '/?tag=replay-03/P1_FT03');
    expect(await screen.findByText(/^The last readings\./)).toBeVisible();
    expect(view().getByText(/data ended 21 Dec 2026, /)).toBeVisible();
  });

  it('says when it does not know what the tag measures', async () => {
    open('shift', TAG).server.use(http.get('*/plants/:id/tags', () => HttpResponse.error()));
    expect(await screen.findByText('What this tag measures could not be loaded')).toBeVisible();
    expect(await trend()).toBeVisible();
    expect(screen.queryByText('No normal range is known for it')).toBeNull();
  });

  it('says that the time is older than the readings kept, and leads back to now', async () => {
    const { user } = open('shift', `${TAG}&until=${NOW - 24 * 3_600_000}`);
    expect(await screen.findByText(/^No readings are kept from this time\. They run from/)).toBeVisible();
    await user.click(screen.getByRole('button', { name: /^Latest/ }));
    expect(await trend()).toBeVisible();
  });

  it('shows what failed, and tries again when asked', async () => {
    const { user, server } = open('trend-down', TAG);
    expect(await screen.findByText('The trend could not be loaded')).toBeVisible();
    server.resetHandlers(...server.listHandlers().slice(1));
    await user.click(screen.getAllByRole('button', { name: 'Retry' })[0] as HTMLElement);
    expect(await trend()).toBeVisible();
  });

  it('marks readings that stopped updating as stale, and leaves them there', async () => {
    vi.useFakeTimers({ now: NOW, shouldAdvanceTime: true });
    const { server } = open('shift', TAG);
    await trend();
    server.use(http.get('*/plants/:id/history', () => HttpResponse.error()));
    await vi.advanceTimersByTimeAsync(5_000);
    expect(await screen.findByText('The trend is not updating')).toBeVisible();
    expect(await trend()).toBeVisible();
  });

  it('a plant that stopped sending says since when', async () => {
    open('stale', '/?tag=hai-02/P3_LIT01');
    expect(await screen.findByText('No data from hai-02')).toBeVisible();
    expect(await view().findByText('No end recorded')).toBeVisible();
    expect(await screen.findByText(/^The last readings\./)).toBeVisible();
  });
});
