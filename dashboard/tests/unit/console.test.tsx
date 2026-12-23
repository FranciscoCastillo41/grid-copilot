import { act, screen, waitFor, within } from '@testing-library/react';
import { HttpResponse, http } from 'msw/http';
import { describe, expect, it } from 'vitest';
import { putActive } from '@/api/incidents';
import { keys } from '@/api/keys';
import { setPreferences } from '@/lib/preferences';
import { NOW, plant, shift } from '../../mocks/data';
import { open } from './openConsole';

const feed = () => screen.findByRole('region', { name: 'Alarms' });
const row = async (name: RegExp) => within(await feed()).findByRole('button', { name });
const FLOW = /P1_FT03.*New/;

describe('the alarm loop from the keyboard', () => {
  it('J selects, A acknowledges, N goes to the next new alarm', async () => {
    const { user } = open('shift');
    await row(FLOW);
    await user.keyboard('j');
    expect(await screen.findByRole('heading', { name: /HIGH P1_FT03/ })).toBeVisible();
    expect(await row(FLOW)).toHaveAttribute('aria-current', 'true');
    await user.keyboard('a');
    expect(await row(/P1_FT03.*Acknowledged/)).toBeVisible();
    expect(await screen.findByText('Acknowledged by Francisco', { selector: 'p' })).toBeVisible();
    await user.keyboard('n');
    expect(await screen.findByRole('heading', { name: /LOW P2_VT01/ })).toBeVisible();
  });

  it('K goes back, Escape closes the detail, and the URL follows', async () => {
    const { user, router } = open('shift');
    await row(FLOW);
    await user.keyboard('jjk');
    await waitFor(() =>
      expect(router.state.location.search).toEqual({ incident: '000000000000000000000069' }),
    );
    await user.keyboard('{Escape}');
    expect(await screen.findByRole('region', { name: 'Plants' })).toBeVisible();
    expect(router.state.location.search).toEqual({});
  });

  it('Enter moves focus into the incident', async () => {
    const { user } = open('shift');
    await row(FLOW);
    await user.keyboard('j');
    const heading = await screen.findByRole('heading', { name: /HIGH P1_FT03/ });
    await user.keyboard('{Enter}');
    expect(heading).toHaveFocus();
  });

  it('J after a click moves the focus too, so Enter opens the alarm it moved to', async () => {
    const { user } = open('shift');
    await user.click(await row(FLOW));
    await user.keyboard('j');
    const second = await row(/P2_VT01.*New/);
    await waitFor(() => expect(second).toHaveFocus());
    await user.keyboard('{Enter}');
    expect(await screen.findByRole('heading', { name: /LOW P2_VT01/ })).toHaveFocus();
  });

  it('typing in the middle of the filter keeps the caret there', async () => {
    const { user } = open('shift');
    await row(FLOW);
    await user.keyboard('/boler{ArrowLeft}{ArrowLeft}{ArrowLeft}i');
    const field = screen.getByRole('searchbox');
    expect(field).toHaveValue('boiler');
    expect(field).toHaveProperty('selectionStart', 3);
    expect(await row(FLOW)).toBeVisible();
  });

  it('/ filters, and letters typed there are not shortcuts', async () => {
    const { user } = open('shift');
    await row(FLOW);
    await user.keyboard('/');
    await user.keyboard('reservoir jan');
    expect(await screen.findByText('No alarm here matches "reservoir jan".')).toBeVisible();
    expect(screen.getByRole('region', { name: 'Plants' })).toBeVisible();
  });

  it('G then T switches the theme, G then A clears the screen', async () => {
    const { user, router } = open('shift', '/?q=boiler');
    await row(FLOW);
    await user.keyboard('gt');
    expect(document.documentElement).toHaveAttribute('data-theme', 'dark');
    await user.keyboard('ga');
    await waitFor(() => expect(router.state.location.search).toEqual({}));
  });

  it('⌘K finds an alarm by its tag and opens it', async () => {
    const { user } = open('shift');
    await row(FLOW);
    await user.keyboard('{Control>}k{/Control}');
    await user.keyboard('lit01{Enter}');
    expect(await screen.findByRole('heading', { name: /P3_LIT01/ })).toBeVisible();
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('the palette lists only what matches', async () => {
    const { user } = open('shift');
    await row(FLOW);
    await user.keyboard('{Control>}k{/Control}boil');
    const options = within(screen.getByRole('listbox')).getAllByRole('option');
    expect(options).toHaveLength(17);
    for (const option of options) expect(option).toHaveTextContent('Boiler');
  });

  it('a palette command that moves the focus keeps it after the palette closes', async () => {
    const { user } = open('shift');
    await row(FLOW);
    await user.keyboard('j{Control>}k{/Control}');
    await user.keyboard('open the sel{Enter}');
    await waitFor(() => expect(screen.getByRole('heading', { name: /HIGH P1_FT03/ })).toHaveFocus());
    await user.keyboard('{Control>}k{/Control}');
    await user.keyboard('filter the{Enter}');
    await waitFor(() => expect(screen.getByRole('searchbox')).toHaveFocus());
  });

  it('Escape gives the focus back to where it was before the palette', async () => {
    const { user } = open('shift');
    await row(FLOW);
    await user.keyboard('j');
    const first = await row(FLOW);
    await waitFor(() => expect(first).toHaveFocus());
    await user.keyboard('{Control>}k{/Control}{Escape}');
    await waitFor(() => expect(first).toHaveFocus());
  });

  it('? lists every shortcut', async () => {
    const { user } = open('shift');
    await row(FLOW);
    await user.keyboard('?');
    expect(within(await screen.findByRole('dialog')).getByText('Next new alarm')).toBeVisible();
  });
});

describe('the sidebar', () => {
  const nav = () => screen.getByRole('navigation', { name: 'Console' });

  it('counts each view and narrows the feed, saying which new alarms that hides', async () => {
    const { user } = open('shift');
    await row(FLOW);
    expect(within(nav()).getByRole('button', { name: 'New 2' })).toBeVisible();
    await user.click(within(nav()).getByRole('button', { name: 'Cleared 2' }));
    expect(await screen.findByRole('region', { name: 'Cleared alarms' })).toBeVisible();
    expect(screen.getByText('2 new alarms are outside this view.')).toBeVisible();
    await user.click(screen.getByRole('button', { name: 'Show all' }));
    expect(await row(FLOW)).toBeVisible();
  });

  it('marks each plant with its worst alarm and narrows to one plant', async () => {
    const { user, router } = open('shift');
    await row(FLOW);
    await user.click(within(nav()).getByRole('button', { name: /Priority 1 alarm, high.*hai-01.*2/ }));
    await waitFor(() => expect(router.state.location.search).toEqual({ plant: 'hai-01' }));
    await waitFor(() => expect(screen.queryByText(/P3_LIT01/)).toBeNull());
  });

  it('[ folds and unfolds it', async () => {
    const { user } = open('shift');
    await row(FLOW);
    await user.keyboard('[[');
    expect(await screen.findByRole('button', { name: 'Unfold sidebar' })).toBeVisible();
    await user.keyboard('[[');
    expect(await screen.findByRole('button', { name: 'Fold sidebar' })).toBeVisible();
  });
});

describe('acknowledging', () => {
  it('asks who you are first, then acknowledges with that name', async () => {
    setPreferences({ operator: '' });
    const { user } = open('shift');
    await row(FLOW);
    await user.keyboard('ja');
    await user.type(await screen.findByLabelText('Your name'), 'Ana{Enter}');
    expect(await screen.findByText('Acknowledged by Ana', { selector: 'p' })).toBeVisible();
  });

  it('forgets the alarm when nobody gives a name, so a name set later acknowledges nothing', async () => {
    setPreferences({ operator: '' });
    const { user } = open('shift');
    await row(FLOW);
    await user.keyboard('ja');
    await screen.findByLabelText('Your name');
    await user.keyboard('{Escape}');
    await user.click(screen.getByRole('button', { name: /Set your name/ }));
    await user.type(await screen.findByLabelText('Your name'), 'Ana{Enter}');
    expect(await screen.findByRole('button', { name: /Ana/ })).toBeVisible();
    expect(await row(FLOW)).toBeVisible();
  });

  it('takes a refused acknowledgement back and keeps the reason until dismissed', async () => {
    const { user } = open('ack-refused');
    await row(FLOW);
    await user.keyboard('ja');
    const notice = await screen.findByText(/This console is not allowed to do that\. Request [0-9a-f]{12}/);
    expect(await row(FLOW)).toBeVisible();
    await user.click(screen.getByRole('button', { name: 'Dismiss' }));
    expect(notice).not.toBeInTheDocument();
  });
});

describe('what a screen reader hears', () => {
  const said = () => [...document.querySelectorAll('[aria-live]')].map((region) => region.textContent);
  const [first] = shift();
  if (!first) throw new Error('no alarm');

  it('counts first, then tells of an alarm that comes back or gets worse, and not of an acknowledgement', async () => {
    const { user, client } = open('shift');
    await row(FLOW);
    expect(said()).toEqual(['', '3 alarms going on.']);
    await user.keyboard('ja');
    await screen.findByText('Acknowledged by Francisco', { selector: 'p' });
    expect(said()).toEqual(['', '3 alarms going on.']);
    putActive(client, { ...first, last_seq: first.last_seq + 9, reopens: 1 });
    await waitFor(() =>
      expect(said()[0]).toBe('high alarm, back again (1): Boiler, P1_FT03, hai-01, 23:28:00, Seoul time.'),
    );
    putActive(client, { ...first, last_seq: 1, id: 'f'.repeat(24), severity: 'low' });
    await waitFor(() => expect(said()[1]).toBe('low alarm: Boiler, P1_FT03, hai-01, 23:28:00, Seoul time.'));
  });
});

describe('panel states', () => {
  it('loading', async () => {
    open('loading');
    expect(await screen.findByRole('status', { name: 'Loading alarms' })).toBeVisible();
    expect(screen.getByRole('status', { name: 'Loading plants' })).toBeVisible();
  });

  it('empty', async () => {
    open('empty');
    expect(await screen.findByText('No active alarms.')).toBeVisible();
  });

  it('error, with the service’s reason and a request id', async () => {
    open('error');
    expect(await screen.findByText('Alarms could not be loaded')).toBeVisible();
    expect(await screen.findByText('Plants could not be loaded')).toBeVisible();
    expect(screen.getAllByText('the incident store is unavailable')).toHaveLength(2);
    expect(screen.getAllByText(/^Request/)).toHaveLength(2);
  });

  it('alarms unknown: never counted as zero anywhere', async () => {
    open('incidents-down');
    expect(await screen.findByText('Alarms could not be loaded')).toBeVisible();
    expect(await screen.findAllByRole('cell', { name: 'Unknown' })).toHaveLength(3);
    expect(screen.queryByText('None')).toBeNull();
    expect(screen.getByRole('button', { name: 'New' })).toBeVisible();
    expect(document.title).toBe('Alarms: not loaded');
  });

  it('stale plant: its alarms show when they opened, not an age that has stopped counting', async () => {
    const { user } = open('stale');
    const quiet = await row(/P3_LIT01.*Stale data.*hai-02/);
    expect(quiet).not.toHaveTextContent('ago');
    await user.click(quiet);
    expect(await screen.findByText('No data from hai-02')).toBeVisible();
    expect(screen.queryByText(/is still in alarm/)).toBeNull();
  });

  it('a link to an incident that is no longer active opens it', async () => {
    open('shift', '/?incident=000000000000000000000064');
    expect(await screen.findByText(/^Resolved by Dana/)).toBeVisible();
    const incident = within(screen.getByRole('region', { name: 'Incident' }));
    expect(incident.queryByRole('button', { name: /Acknowledge/ })).toBeNull();
  });

  it('an alarm opened from a link can be acknowledged while the list is down', async () => {
    const { user } = open('incidents-down', '/?incident=000000000000000000000069');
    await screen.findByRole('heading', { name: /HIGH P1_FT03/ });
    await user.keyboard('a');
    expect(await screen.findByText('Acknowledged by Francisco', { selector: 'p' })).toBeVisible();
  });

  it('a refusal shows even while the list is down', async () => {
    const { user, client } = open('ack-refused', '/?incident=000000000000000000000069');
    await row(FLOW);
    client.removeQueries({ queryKey: ['incidents', 'active'] });
    await user.keyboard('a');
    expect(await screen.findByText('P1_FT03: not acknowledged.')).toBeVisible();
  });

  it('a link to an incident that does not exist says so', async () => {
    open('shift', '/?incident=000000000000000000000001');
    expect(await screen.findByText('This incident could not be loaded')).toBeVisible();
  });

  it('stale: says alarms stopped arriving and which plant went quiet, and keeps the rows', async () => {
    open('stale');
    expect(await screen.findByText('New alarms are not arriving')).toBeVisible();
    expect(await screen.findByText('STALE, no data arriving for 3 min')).toBeVisible();
    expect(await row(FLOW)).toBeVisible();
  });

  it('stream down: no alarm is counted as if live, though its plant still sends, and the tab says so', async () => {
    open('stale');
    await screen.findByText('New alarms are not arriving');
    const sending = await row(/P1_FT03.*Stale data.*hai-01.*New/);
    // Its plant still tells the time, so the day goes without saying; a plant that has stopped does not.
    expect(sending).toHaveTextContent(/tank23:28:00/);
    expect(await row(/P3_LIT01.*Stale data.*hai-02/)).toHaveTextContent('21 Dec 2026, 15:16:00');
    expect(within(await feed()).queryByText(/ ago$/)).toBeNull();
    expect(document.title).toBe('STALE (2) Alarms');
  });

  it('an alarm from control checks: what does not add up comes first, and normal readings say why they are listed', async () => {
    open('failed-check', '/?incident=00000000000000000000006a');
    const [flow, outflow] = await screen.findAllByText(/, expected /);
    expect(flow).toHaveTextContent('At 23:29:00, P1_FCV03D read 62.2 %, expected 51.0 %.');
    expect(outflow).toHaveTextContent('At 23:29:00, P1_FT03 read 174.6 mmH2O, expected 296.4 mmH2O.');
    const meaning = screen.getByText(/^The outflow valve command does not follow/);
    const score = screen.getByText(/^The anomaly score/);
    expect(meaning.compareDocumentPosition(score)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(screen.getByText('In its normal band, but not as expected')).toBeVisible();
    expect(screen.getByText('In its normal band, used by a failed check')).toBeVisible();
  });

  it('an alarm from a detector without checks lists none', async () => {
    open('shift', '/?incident=000000000000000000000069');
    expect(
      await screen.findAllByText('In its normal band, but out of step with the other sensors'),
    ).toHaveLength(2);
    expect(screen.queryByText(/, expected /)).toBeNull();
  });

  it('burst: groups, and a group opens in place', async () => {
    const { user } = open('flood');
    const group = await row(/Boiler: 10 alarms/);
    expect(screen.getByText('Burst: 14 alarms in 10 min, grouped')).toBeVisible();
    await user.click(group);
    expect(group).toHaveAttribute('aria-expanded', 'true');
    expect(within(await feed()).getAllByRole('button', { name: FLOW }).length).toBeGreaterThan(5);
    await user.keyboard('jjj');
    await user.click(await row(/Boiler: 10 alarms.*Hide/));
    expect(await row(/Boiler: 10 alarms.*Show/)).toHaveAttribute('aria-current', 'true');
  });

  it('burst while the stream is down: not counted from a list that stands still, but still grouped', async () => {
    const { client, server } = open('flood');
    await row(/Boiler: 10 alarms/);
    const later = { last_frame_ts_ms: NOW + 15 * 60_000 };
    server.use(
      http.get('*/plants', () =>
        HttpResponse.json({ plants: [plant('hai-01', later), plant('hai-02', later)] }),
      ),
    );
    act(() => {
      client.setQueryData(keys.stream, { kind: 'down', since: NOW, retryAt: NOW + 30_000 });
    });
    expect(await screen.findByText('New alarms are not arriving')).toBeVisible();
    expect(screen.queryByText(/Burst/)).toBeNull();
    // The plants' clocks go on, past the ten minutes that make a burst.
    await act(() => client.refetchQueries({ queryKey: keys.plants, exact: true }));
    expect(await row(/Boiler: 10 alarms/)).toBeVisible();
    act(() => void client.setQueryData(keys.stream, { kind: 'live' }));
    await waitFor(() => expect(screen.queryByRole('button', { name: /Boiler: 10 alarms/ })).toBeNull());
  });
});
