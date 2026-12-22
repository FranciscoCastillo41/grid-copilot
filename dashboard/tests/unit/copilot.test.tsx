import { screen, waitFor, within } from '@testing-library/react';
import { HttpResponse, http } from 'msw/http';
import { describe, expect, it, vi } from 'vitest';
import { incidentQuery } from '@/api/incidents';
import { setPreferences } from '@/lib/preferences';
import { open } from './openConsole';

const at = (last: string) => `/?incident=${last.padStart(24, '0')}`;
const copilot = async () => within(await screen.findByRole('region', { name: 'Copilot' }));

describe('the explanation', () => {
  it('gives cause, confidence, evidence with its sources, checks and what would rule it out', async () => {
    open('shift', at('69'));
    const pane = await copilot();
    expect(await pane.findByRole('heading', { name: 'Sensor fault, medium confidence' })).toBeVisible();
    expect(pane.getByText(/An earlier alarm on P1_FT03/)).toHaveTextContent('earlier alarms');
    expect(pane.getByRole('checkbox', { name: /local flow gauge/ })).not.toBeChecked();
    expect(pane.getByRole('heading', { name: 'What would rule it out' })).toBeVisible();
    expect(pane.getByText(/^Advisory/)).toBeVisible();
  });

  it('E moves the focus there', async () => {
    const { user } = open('shift', at('69'));
    await (await copilot()).findByText(/Sensor fault/);
    await user.keyboard('e');
    expect(screen.getByRole('heading', { name: 'Copilot' })).toHaveFocus();
  });

  it('a possible cyberattack says who decides', async () => {
    open('shift', at('67'));
    const pane = await copilot();
    expect(await pane.findByText('Escalate to OT security. They decide what is reported.')).toBeVisible();
  });

  it('is pending while the alarm is new, and says so when none was ever written', async () => {
    const { user } = open('shift', at('68'));
    expect(await (await copilot()).findByText(/^Explanation pending/)).toBeVisible();
    await user.click(await screen.findByRole('button', { name: /P1_FT03.*lasted/ }));
    expect(await (await copilot()).findByText('No explanation was written.')).toBeVisible();
  });

  it('failing to load says so, and similar alarms still show', async () => {
    const { server, user } = open('shift');
    await screen.findByRole('button', { name: /P1_FT03.*New/ });
    server.use(
      http.get('http://localhost:3000/api/incidents/:id', () => new HttpResponse(null, { status: 503 })),
    );
    await user.keyboard('j');
    const pane = await copilot();
    expect(await pane.findByText('The explanation could not be loaded')).toBeVisible();
    expect(await pane.findByRole('button', { name: /False alarm/ })).toBeVisible();
  });

  it('is not called pending while this console hears nothing', async () => {
    open('stale', at('68'));
    expect(
      await (await copilot()).findByText('Not known: this console is not receiving updates.'),
    ).toBeVisible();
  });

  it('a fallback is not dressed up as an answer', async () => {
    open('copilot-down', at('69'));
    const pane = await copilot();
    expect(await pane.findByRole('heading', { name: 'No checked answer' })).toBeVisible();
    expect(pane.queryByText(/confidence/)).toBeNull();
  });

  it('an answer from a newer copilot is named, not guessed at', async () => {
    open('copilot-down', at('68'));
    expect(await (await copilot()).findByText(/cannot read \(explanation\.v2\)/)).toBeVisible();
  });
});

describe('seen before', () => {
  it('lists earlier alarms on the same tags with their verdict, and opens one', async () => {
    const { user, router } = open('shift', at('69'));
    const pane = await copilot();
    expect(await pane.findByRole('button', { name: /No verdict.*lasted 94 s/ })).toBeVisible();
    await user.click(pane.getByRole('button', { name: /False alarm/ }));
    await waitFor(() => expect(router.state.location.search).toEqual({ incident: '64'.padStart(24, '0') }));
    expect(await screen.findByText(/^Resolved by Dana/)).toBeVisible();
  });

  it('says when there is none', async () => {
    open('shift', at('67'));
    expect(await screen.findByText('No earlier alarm on hai-02 involves these tags.')).toBeVisible();
  });

  it('failing does not take the explanation with it', async () => {
    open('incidents-down', at('69'));
    expect(await screen.findByText('Earlier alarms could not be loaded')).toBeVisible();
    expect(await screen.findByRole('heading', { name: /Sensor fault/ })).toBeVisible();
  });
});

describe('messages', () => {
  it('C writes the field message, editable, and copies what is on screen', async () => {
    const { user } = open('shift', at('69'));
    await (await copilot()).findByText(/Sensor fault/);
    await user.keyboard('c');
    const text = await screen.findByLabelText<HTMLTextAreaElement>('Field message, not sent');
    expect(text.value).toContain('P1_FT03 (Measured flowrate of the return water tank): 558.8 mmH2O');
    expect(text.value).toContain('Report back to Francisco.');
    await user.type(text, ' Take a radio.');
    await user.click(screen.getByRole('button', { name: 'Copy' }));
    expect(await screen.findByText('Copied')).toBeVisible();
    expect(await navigator.clipboard.readText()).toMatch(/Report back to Francisco\. Take a radio\.$/);
  });

  it('both messages say what does not add up when the detector names it', async () => {
    const { user } = open('failed-check', at('6a'));
    await screen.findByText(/Readings at|Reading at/);
    for (const [key, label, heading] of [
      ['c', 'Field message, not sent', 'What did not add up at 23:29:00:'],
      ['s', 'OT security pack, not sent', 'What did not add up at 2026-12-21T14:29:00.000Z:'],
    ] as const) {
      await user.keyboard(key);
      const text = await screen.findByLabelText<HTMLTextAreaElement>(label);
      expect(text.value).toContain(heading);
      expect(text.value).toContain(
        '- The outflow valve command does not follow from the flow setpoint and reading: P1_FCV03D read 62.2 %, expected 51.0 %',
      );
      await user.keyboard('{Escape}');
    }
  });

  it('a message follows new facts until it is edited, then it is left alone', async () => {
    const { user, client } = open('shift', at('69'));
    await (await copilot()).findByText(/Sensor fault/);
    await user.keyboard('c');
    const text = await screen.findByLabelText<HTMLTextAreaElement>('Field message, not sent');
    const { queryKey } = incidentQuery('69'.padStart(24, '0'));
    const forget = () => client.setQueryData(queryKey, (now) => now && { ...now, events: [] });
    forget();
    await waitFor(() => expect(text.value).toContain('1. Compare P1_FT03 with its local gauge.'));
    await user.clear(text);
    await user.type(text, 'Mine');
    setPreferences({ operator: 'Ana' });
    await waitFor(() => expect(screen.getByRole('button', { name: /Ana/ })).toBeVisible());
    expect(text).toHaveValue('Mine');
  });

  it('S writes the OT security pack; a browser that refuses to copy leaves the text selected', async () => {
    const { user } = open('shift', at('67'));
    await (await copilot()).findByText(/Possible cyberattack/);
    await user.keyboard('s');
    const text = await screen.findByLabelText<HTMLTextAreaElement>('OT security pack, not sent');
    expect(text.value).toContain('2026-12-21T14:15:56.000Z');
    expect(text.value).toContain(`Incident id: ${'67'.padStart(24, '0')}`);
    vi.spyOn(navigator.clipboard, 'writeText').mockRejectedValue(new Error('denied'));
    await user.click(screen.getByRole('button', { name: 'Copy' }));
    expect(await screen.findByText(/The browser refused/)).toBeVisible();
    expect(text.selectionEnd).toBe(text.value.length);
  });
});
