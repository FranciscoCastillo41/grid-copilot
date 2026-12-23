import { act, screen, waitFor, within } from '@testing-library/react';
import { HttpResponse, http } from 'msw/http';
import { describe, expect, it } from 'vitest';
import { putActive } from '@/api/incidents';
import { plant, shift } from '../../mocks/data';
import { PLANTS_ANSWER } from '../../mocks/handlers';
import { open } from './openConsole';

const at = (last: string) => `/?incident=${last.padStart(24, '0')}`;
const [FLOW, CLEARED] = [at('69'), at('66')];
const plantsAnswer = () => act(async () => void window.dispatchEvent(new Event(PLANTS_ANSWER)));

describe('whose time is on screen', () => {
  it('a lost connection is in this console’s time, also under an alarm in its plant’s', async () => {
    open('stale', FLOW);
    await screen.findByRole('heading', { name: /HIGH P1_FT03/ });
    const incident = within(screen.getByRole('region', { name: 'Incident' }));
    expect(await incident.findByText(/since/)).toHaveTextContent('23:27:56, Seoul time');
    expect(await incident.findByText(/^Since 14:30:00, this console’s time\.$/)).toBeVisible();
    const feed = within(screen.getByRole('region', { name: 'Alarms' }));
    expect(feed.getByText(/^Since 14:30:00, this console’s time\. Retrying/)).toBeVisible();
  });

  it('a row with a time instead of an age says whose, one with an age does not', async () => {
    const { server } = open('shift');
    const silent = plant('hai-02', { last_frame_age_s: 184 });
    // The stream goes on: only the plant that sends nothing has no ages.
    server.use(http.get('*/plants', () => HttpResponse.json({ plants: [plant('hai-01'), silent] })));
    expect(await screen.findByRole('button', { name: /P2_VT01.*hai-02.*Berlin time/ })).toBeVisible();
    expect(await screen.findByRole('button', { name: /P1_FT03.*New/ })).not.toHaveTextContent('Seoul time');
  });

  it('a new alarm is announced in its own plant’s time', async () => {
    const { client } = open('shift');
    await screen.findByRole('button', { name: /P1_FT03.*New/ });
    await screen.findByRole('row', { name: /hai-02.*Berlin time/ });
    const [first] = shift();
    if (!first) throw new Error('no alarm');
    const low = { ...first, last_seq: 1, severity: 'low' as const };
    const said = () => document.querySelector('[aria-live="polite"]')?.textContent;
    putActive(client, { ...low, id: 'e'.repeat(24), plant: 'hai-02' });
    await waitFor(() => expect(said()).toMatch(/hai-02, 15:28:00, Berlin time\.$/));
    putActive(client, { ...low, id: 'f'.repeat(24) });
    await waitFor(() => expect(said()).toMatch(/hai-01, 23:28:00, Seoul time\.$/));
  });

  it('a plant that gives no zone is in this console’s time, and says so', async () => {
    open('shift', '/?diagram=replay-03/P1');
    expect(await screen.findByText(/21 Dec 2026, 14:30:00, this console’s time/)).toBeVisible();
  });
});

describe('a zone that arrives after the alarm', () => {
  it('moves the times on screen, and a log entry nobody has edited', async () => {
    const { user } = open('plants-late', CLEARED);
    await screen.findByRole('heading', { name: /HIGH P1_FT03/ });
    await user.keyboard('r');
    const note = await screen.findByLabelText('Log entry');
    expect(note).toHaveDisplayValue(/from 12:54:56 to 12:56:30 \(94 s\), GMT(\+00:00)?,/);
    await plantsAnswer();
    await waitFor(() => expect(note).toHaveDisplayValue(/from 21:54:56 to 21:56:30 \(94 s\), Seoul time,/));
  });

  it('leaves an edited log entry alone', async () => {
    const { user } = open('plants-late', CLEARED);
    await screen.findByRole('heading', { name: /HIGH P1_FT03/ });
    await user.keyboard('r');
    const note = await screen.findByLabelText('Log entry');
    await user.clear(note);
    await user.type(note, 'Pump swapped.');
    await plantsAnswer();
    await screen.findByText(/Seoul time/, { selector: 'p' });
    expect(note).toHaveValue('Pump swapped.');
  });
});
