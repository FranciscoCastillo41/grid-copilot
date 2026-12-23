import { act, cleanup, screen, waitFor, within } from '@testing-library/react';
import { HttpResponse, http } from 'msw/http';
import { describe, expect, it, vi } from 'vitest';
import { incidentQuery, putActive } from '@/api/incidents';
import { setPreferences } from '@/lib/preferences';
import { NOW, shift } from '../../mocks/data';
import { open } from './openConsole';

const id = (last: string) => last.padStart(24, '0');
const FLOW = `/?incident=${id('69')}`;
const CLEARED = `/?incident=${id('66')}`;
const incident = () => within(screen.getByRole('region', { name: 'Incident' }));
const heading = (name: RegExp) => screen.findByRole('heading', { name });

describe('verdict', () => {
  it('V then 2 calls it a false alarm, and it can be changed', async () => {
    const { user } = open('shift', FLOW);
    await heading(/HIGH P1_FT03/);
    await user.keyboard('v');
    expect(await screen.findByText('What was this alarm?')).toBeVisible();
    await user.keyboard('2');
    expect(await screen.findByText(/False alarm, says Francisco/)).toBeVisible();
    await user.keyboard('v');
    expect(await screen.findByText('Now: False alarm. Change it to:')).toBeVisible();
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: /Real alarm/ }));
    expect(await screen.findByText(/Real alarm, says Francisco/)).toBeVisible();
  });

  it('asks who you are first, then records it', async () => {
    setPreferences({ operator: '' });
    const { user } = open('shift', FLOW);
    await heading(/HIGH P1_FT03/);
    await user.keyboard('v');
    await screen.findByText('What was this alarm?');
    await user.keyboard('1');
    await user.type(await screen.findByLabelText('Your name'), 'Ana{Enter}');
    expect(await screen.findByText(/Real alarm, says Ana/)).toBeVisible();
  });

  it('a browser shortcut or a held key is not an answer', async () => {
    const { user } = open('shift', FLOW);
    await heading(/HIGH P1_FT03/);
    await user.keyboard('v');
    await screen.findByText('What was this alarm?');
    await user.keyboard('{Control>}1{/Control}');
    expect(screen.getByText('What was this alarm?')).toBeVisible();
  });

  it('gives the focus back to the alarm in the feed, so Enter still opens it', async () => {
    const { user } = open('shift');
    const row = await screen.findByRole('button', { name: /P1_FT03.*New/ });
    await user.click(row);
    await user.keyboard('v');
    await screen.findByText('What was this alarm?');
    await user.keyboard('3');
    await waitFor(() => expect(row).toHaveFocus());
  });

  it('takes a refused verdict back and says so', async () => {
    const { user } = open('ack-refused', FLOW);
    await heading(/HIGH P1_FT03/);
    await user.keyboard('v');
    await screen.findByText('What was this alarm?');
    await user.keyboard('1');
    expect(await screen.findByText('P1_FT03: verdict not recorded.')).toBeVisible();
    expect(screen.queryByText(/Real alarm, says/)).toBeNull();
  });
});

describe('resolve', () => {
  it('⌘Enter saves from the verdict too, right after choosing it', async () => {
    const { user } = open('shift', CLEARED);
    await heading(/HIGH P1_FT03/);
    await user.keyboard('r');
    await user.click(await screen.findByRole('radio', { name: 'Real alarm' }));
    await user.keyboard('{Control>}{Enter}{/Control}');
    expect(await screen.findByText(/^Resolved by Francisco/, { selector: 'p' })).toBeVisible();
  });

  it('R opens a log entry that is already written; ⌘Enter saves it and the alarm leaves the feed', async () => {
    const { user, client } = open('shift', CLEARED);
    await heading(/HIGH P1_FT03/);
    await user.keyboard('r');
    const note = await screen.findByLabelText('Log entry');
    expect(note).toHaveValue(
      'P1_FT03 in alarm from 21:54:56 to 21:56:30 (94 s), Seoul time, peak 2.4 times the alarm line.',
    );
    await user.click(screen.getByRole('radio', { name: 'Real alarm' }));
    await user.type(note, ' Pump swapped.{Control>}{Enter}{/Control}');
    expect(await screen.findByText(/^Resolved by Francisco/, { selector: 'p' })).toBeVisible();
    await waitFor(() => {
      const saved = client.getQueryData(incidentQuery(id('66')).queryKey);
      expect(saved?.events?.at(-1)?.event).toMatchObject({
        kind: 'resolved',
        operator: 'Francisco',
        verdict: 'real',
        note: expect.stringMatching(/Pump swapped\.$/),
      });
    });
    const feed = within(screen.getByRole('region', { name: 'Alarms' }));
    expect(feed.getAllByRole('button', { name: /P1_FT03/ })).toHaveLength(1);
  });

  it('is not offered while the alarm is still going', async () => {
    const { user } = open('shift', FLOW);
    await heading(/HIGH P1_FT03/);
    expect(incident().queryByRole('button', { name: /Resolve/ })).toBeNull();
    await user.keyboard('r');
    expect(screen.queryByLabelText('Log entry')).toBeNull();
  });

  it('asks who you are first, and the edited log entry still goes with it', async () => {
    setPreferences({ operator: '' });
    const { user, client } = open('shift', CLEARED);
    await heading(/HIGH P1_FT03/);
    await user.keyboard('r');
    await user.type(await screen.findByLabelText('Log entry'), ' Mine.{Control>}{Enter}{/Control}');
    await user.type(await screen.findByLabelText('Your name'), 'Ana{Enter}');
    await screen.findByText(/^Resolved by Ana/, { selector: 'p' });
    const last = () => client.getQueryData(incidentQuery(id('66')).queryKey)?.events?.at(-1)?.event;
    await waitFor(() => expect(last()?.note).toMatch(/Mine\.$/));
  });

  it('keeps an edited log entry when the popup is closed by accident', async () => {
    const { user } = open('shift', CLEARED);
    await heading(/HIGH P1_FT03/);
    await user.keyboard('r');
    await user.type(await screen.findByLabelText('Log entry'), ' Mine.');
    await user.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByLabelText('Log entry')).toBeNull());
    await user.keyboard('r');
    expect(await screen.findByLabelText<HTMLTextAreaElement>('Log entry')).toHaveProperty(
      'value',
      expect.stringMatching(/Mine\.$/),
    );
  });

  it('refused because the alarm came back: says so, and shows it going again', async () => {
    const { user, server, client } = open('shift', CLEARED);
    await heading(/HIGH P1_FT03/);
    const { queryKey } = incidentQuery(id('66'));
    const cleared = client.getQueryData(queryKey);
    if (!cleared) throw new Error('not read');
    const { end_ts_ms: _, end_reason: __, ...going } = cleared;
    const back = { ...going, status: 'open', acknowledged: false, reopens: 1, last_seq: 5000 };
    server.use(
      http.get(`http://localhost:3000/api/incidents/${id('66')}`, () => HttpResponse.json(back)),
      http.post('http://localhost:3000/api/incidents/:id/resolve', () =>
        HttpResponse.json(
          {
            title: 'Conflict',
            status: 409,
            detail: 'the incident is still in alarm',
            code: 'incident_active',
          },
          { status: 409, headers: { 'Content-Type': 'application/problem+json' } },
        ),
      ),
    );
    await user.keyboard('r');
    await screen.findByLabelText('Log entry');
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: /Resolve/ }));
    expect(await screen.findByText('P1_FT03: not resolved.')).toBeVisible();
    expect(await screen.findByText('Not acknowledged')).toBeVisible();
    expect(incident().queryByRole('button', { name: /Resolve/ })).toBeNull();
    // The popup must not come back by itself when this or another alarm clears.
    expect(screen.queryByLabelText('Log entry')).toBeNull();
  });
});

it('a failure that was made good stays gone once the alarm itself is forgotten', async () => {
  vi.useFakeTimers({ now: NOW, shouldAdvanceTime: true });
  const { user, server, client } = open('ack-refused', CLEARED);
  await heading(/HIGH P1_FT03/);
  const resolve = async () => {
    await user.keyboard('r');
    await user.type(await screen.findByLabelText('Log entry'), '{Control>}{Enter}{/Control}');
  };
  await resolve();
  expect(await screen.findByText('P1_FT03: not resolved.')).toBeVisible();
  server.resetHandlers(...server.listHandlers().slice(1));
  await resolve();
  await waitFor(() => expect(screen.queryByText('P1_FT03: not resolved.')).toBeNull());
  await user.keyboard('{Escape}');
  await vi.advanceTimersByTimeAsync(6 * 60_000);
  expect(client.getQueryData(incidentQuery(id('66')).queryKey)).toBeUndefined();
  expect(screen.queryByText('P1_FT03: not resolved.')).toBeNull();
});

it('a failure is not shown when the alarm turns out to be acknowledged after all', async () => {
  const { user, server, client } = open('shift', FLOW);
  await heading(/HIGH P1_FT03/);
  const seen = client.getQueryData(incidentQuery(id('69')).queryKey);
  const recorded = { ...seen, status: 'acknowledged', acknowledged: true, acknowledged_by: 'Dana' };
  server.use(
    http.get('*/api/incidents/:id', () => HttpResponse.json(recorded)),
    http.post('*/api/incidents/:id/ack', () => HttpResponse.error()),
  );
  const failures = client.getMutationCache();
  const left: number[] = [];
  failures.subscribe(({ mutation }) => {
    if (mutation?.state.status === 'error') left.push(failures.findAll({ status: 'error' }).length);
  });
  await user.keyboard('a');
  expect(await screen.findByText('Acknowledged by Dana', { selector: 'p' })).toBeVisible();
  await waitFor(() => expect(left).not.toHaveLength(0));
  expect(new Set(left)).toEqual(new Set([0]));
  expect(screen.queryByText('P1_FT03: not acknowledged.')).toBeNull();
});

it('a failure goes away when somebody else acknowledges the alarm', async () => {
  const { user, client } = open('ack-refused', FLOW);
  await heading(/HIGH P1_FT03/);
  await user.keyboard('a');
  expect(await screen.findByText('P1_FT03: not acknowledged.')).toBeVisible();
  const [alarm] = shift();
  if (!alarm) throw new Error('no alarm');
  act(() => {
    putActive(client, { ...alarm, last_seq: alarm.last_seq + 1, acknowledged: true });
    // At once, not when something else happens to an action.
    expect(client.getMutationCache().findAll({ status: 'error' })).toEqual([]);
  });
  await waitFor(() => expect(screen.queryByText('P1_FT03: not acknowledged.')).toBeNull());
});

describe('the resolved view', () => {
  it('lists what is over, newest first, and has no count', async () => {
    const { user } = open('shift');
    await user.click(await screen.findByRole('button', { name: 'Resolved' }));
    const feed = within(await screen.findByRole('region', { name: 'Resolved alarms' }));
    await waitFor(() => expect(feed.getAllByRole('button', { name: /P1_FT03/ })).toHaveLength(2));
    const [newest, oldest] = feed.getAllByRole('button', { name: /P1_FT03/ });
    expect(newest).toHaveTextContent('1 d ago');
    expect(oldest).toHaveTextContent('6 d ago');
  });

  it('loading, empty and failed', async () => {
    open('loading', '/?view=resolved');
    expect(await screen.findByRole('status', { name: 'Loading alarms' })).toBeVisible();
    cleanup();
    open('empty', '/?view=resolved');
    expect(await screen.findByText('No resolved alarms.')).toBeVisible();
    cleanup();
    open('incidents-down', '/?view=resolved');
    expect(await screen.findByText('Alarms could not be loaded')).toBeVisible();
  });
});
