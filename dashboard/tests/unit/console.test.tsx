import { QueryClient } from '@tanstack/react-query';
import { createMemoryHistory } from '@tanstack/react-router';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { setupServer } from 'msw/node';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from '@/app/App';
import { createConsoleRouter } from '@/app/router';
import { setPreferences } from '@/lib/preferences';
import { NOW } from '../../mocks/data';
import { createHandlers, type Scenario } from '../../mocks/handlers';

let stop = () => {};

function open(scenario: Scenario, url = '/') {
  const server = setupServer(...createHandlers(scenario, 'http://localhost:3000'));
  server.listen({ onUnhandledFrame: 'error' });
  stop = () => server.close();
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const router = createConsoleRouter(createMemoryHistory({ initialEntries: [url] }));
  render(<App client={client} router={router} />);
  return { user: userEvent.setup(), router };
}

const feed = () => screen.findByRole('region', { name: 'Alarms' });
const row = async (name: RegExp) => within(await feed()).findByRole('button', { name });
const FLOW = /P1_FT03.*New/;

beforeEach(() => {
  vi.useFakeTimers({ now: NOW, toFake: ['Date'] });
  setPreferences({ operator: 'Francisco', theme: 'light', sidebar: 'auto' });
});

afterEach(() => {
  stop();
  vi.useRealTimers();
});

describe('the alarm loop from the keyboard', () => {
  it('J selects, A acknowledges, N goes to the next new alarm', async () => {
    const { user } = open('shift');
    await row(FLOW);
    await user.keyboard('j');
    expect(await screen.findByRole('heading', { name: /HIGH P1_FT03/ })).toBeVisible();
    expect(await row(FLOW)).toHaveAttribute('aria-current', 'true');
    await user.keyboard('a');
    expect(await row(/P1_FT03.*Acked/)).toBeVisible();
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

  it('/ filters, and letters typed there are not shortcuts', async () => {
    const { user } = open('shift');
    await row(FLOW);
    await user.keyboard('/');
    await user.keyboard('reservoir jan');
    expect(await screen.findByText('No active alarm matches "reservoir jan".')).toBeVisible();
    expect(screen.getByRole('region', { name: 'Plants' })).toBeVisible();
  });

  it('G then T switches the theme, G then A clears the screen', async () => {
    const { user, router } = open('shift', '/?q=boiler');
    await row(FLOW);
    await user.keyboard('gt');
    expect(document.documentElement).toHaveAttribute('data-theme');
    await user.keyboard('ga');
    await waitFor(() => expect(router.state.location.search).toEqual({}));
  });

  it('⌘K finds an alarm by its tag and opens it', async () => {
    const { user } = open('shift');
    await row(FLOW);
    await user.keyboard('{Control>}k{/Control}');
    await user.keyboard('lt01{Enter}');
    expect(await screen.findByRole('heading', { name: /P3_LT01/ })).toBeVisible();
    expect(screen.queryByRole('dialog')).toBeNull();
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
    await user.click(within(nav()).getByRole('button', { name: /hai-01.*Priority 1 alarm, high.*2/ }));
    await waitFor(() => expect(router.state.location.search).toEqual({ plant: 'hai-01' }));
    await waitFor(() => expect(screen.queryByText(/P3_LT01/)).toBeNull());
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

  it('takes a refused acknowledgement back and keeps the reason until dismissed', async () => {
    const { user } = open('ack-refused');
    await row(FLOW);
    await user.keyboard('ja');
    const notice = await screen.findByText(/this token has scope read; this needs ack/);
    expect(await row(FLOW)).toBeVisible();
    await user.click(screen.getByRole('button', { name: 'Dismiss' }));
    expect(notice).not.toBeInTheDocument();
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
    expect(screen.getAllByText('the incident store is unavailable')).toHaveLength(2);
    expect(screen.getAllByText(/^Request/)).toHaveLength(2);
  });

  it('stale: says alarms stopped arriving and which plant went quiet, and keeps the rows', async () => {
    open('stale');
    expect(await screen.findByText('New alarms are not arriving')).toBeVisible();
    expect(await screen.findByText('STALE, no data arriving for 3 min')).toBeVisible();
    expect(await row(FLOW)).toBeVisible();
  });

  it('burst: groups, and a group opens in place', async () => {
    const { user } = open('flood');
    const group = await row(/Boiler: 10 alarms/);
    expect(screen.getByText('Burst: 14 alarms in 10 min, grouped')).toBeVisible();
    await user.click(group);
    expect(group).toHaveAttribute('aria-expanded', 'true');
    expect(within(await feed()).getAllByRole('button', { name: FLOW }).length).toBeGreaterThan(5);
  });
});
