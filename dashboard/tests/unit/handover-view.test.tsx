import { screen, waitFor, within } from '@testing-library/react';
import { HttpResponse, http } from 'msw/http';
import { describe, expect, it, vi } from 'vitest';
import { setPreferences } from '@/lib/preferences';
import { NOW } from '../../mocks/data';
import { open } from './openConsole';

const PAGE = '/?handover=8h';
const page = () => within(screen.getByRole('region', { name: 'Shift handover' }));
const written = () => screen.findByLabelText('Notes for the next shift');

describe('the handover', () => {
  it('opens with G H over the alarm, and Escape goes back to it', async () => {
    const { user, router } = open('shift');
    await screen.findByRole('button', { name: /P1_FT03.*New/ });
    await user.keyboard('jgh');
    await written();
    expect(router.state.location.search).toMatchObject({ handover: '8h' });
    expect(screen.getByRole('button', { name: 'Shift handover' })).toHaveAttribute('aria-current', 'page');
    await user.keyboard('{Escape}');
    expect(await screen.findByRole('heading', { name: /HIGH P1_FT03/ })).toBeVisible();
    expect(router.state.location.search).toEqual({ incident: '000000000000000000000069' });
  });

  it('leads to an alarm, and Back returns to the handover', async () => {
    const { user, router } = open('shift', PAGE);
    await written();
    page()
      .getAllByRole('button', { name: /P3_LIT01/ })[0]
      ?.focus();
    await user.keyboard('{Enter}');
    const title = await screen.findByRole('heading', { name: /LOW P3_LIT01/ });
    await waitFor(() => expect(title).toHaveFocus());
    router.history.back();
    await written();
  });

  it('gives way to a tag or a diagram', async () => {
    const { user } = open('shift', PAGE);
    await written();
    await user.keyboard('d');
    expect(await screen.findByRole('region', { name: 'Plant diagram' })).toBeVisible();
    expect(screen.queryByRole('region', { name: 'Shift handover' })).toBeNull();
  });

  it('covers 8 or 12 hours, and Back leaves it', async () => {
    const { user, router } = open('shift');
    await screen.findByRole('button', { name: /P1_FT03.*New/ });
    await user.keyboard('gh');
    await written();
    expect(page().getByText('Resolved, ended in the last 8 hours')).toBeVisible();
    await user.click(screen.getByRole('radio', { name: '12 hours' }));
    expect(await page().findByText('Resolved, ended in the last 12 hours')).toBeVisible();
    router.history.back();
    await waitFor(() => expect(router.state.location.search).toEqual({}));
  });

  it('an address with another number of hours, or with a tag too, is not one', async () => {
    const { router } = open('shift', '/?handover=9h');
    await screen.findByRole('button', { name: /P1_FT03.*New/ });
    expect(screen.queryByRole('region', { name: 'Shift handover' })).toBeNull();
    await router.navigate({ to: '/', search: { handover: '8h', tag: 'hai-01/P1_FT03' } });
    expect(await screen.findByRole('region', { name: 'Tag' })).toBeVisible();
    expect(screen.queryByRole('region', { name: 'Shift handover' })).toBeNull();
  });

  it('does not take an explanation it cannot read for all clear', async () => {
    open('copilot-down', PAGE);
    await written();
    expect(await page().findByText(/explanations? (was|were) not read\./)).toBeVisible();
    expect(page().queryByText('The copilot suspects none.')).toBeNull();
  });

  it('says so when this console hears nothing', async () => {
    open('stale', PAGE);
    await written();
    expect(await page().findByText(/This handover is not updating/)).toBeVisible();
  });

  it('reads again what could not be read', async () => {
    const { user, server } = open('shift');
    await screen.findByRole('button', { name: /P1_FT03.*New/ });
    server.use(
      http.get('*/api/incidents', ({ request }) =>
        new URL(request.url).searchParams.get('status') === 'resolved' ? HttpResponse.error() : undefined,
      ),
    );
    await user.keyboard('gh');
    await written();
    expect(await page().findByText('Could not be read.')).toBeVisible();
    server.resetHandlers();
    await user.click(page().getByRole('button', { name: 'Read again' }));
    await waitFor(() => expect(page().queryByText('Could not be read.')).toBeNull());
  });

  it('lists an alarm resolved a moment ago', async () => {
    const { user } = open('shift', '/?incident=000000000000000000000066');
    await screen.findByRole('heading', { name: /HIGH P1_FT03/ });
    await user.keyboard('r');
    await user.type(await screen.findByLabelText('Log entry'), '{Control>}{Enter}{/Control}');
    await screen.findByText(/^Resolved by Francisco/, { selector: 'p' });
    await user.keyboard('gh');
    await written();
    expect(await page().findByText(/21:54:56, Seoul time.*Resolved by Francisco\.$/)).toBeVisible();
  });

  it('cannot be written without the alarms, and says so', async () => {
    open('incidents-down', PAGE);
    expect(await screen.findByText('The handover could not be written')).toBeVisible();
    expect(screen.queryByText('No alarm is going on.')).toBeNull();
  });
});

describe('what the operator adds', () => {
  it('is kept while they look at something else, and can be cleared for the next shift', async () => {
    const { user } = open('shift', PAGE);
    await user.type(await written(), 'Call Ana.');
    await user.click(screen.getByRole('checkbox', { name: /field/ }));
    await user.click(page().getByRole('button', { name: /Close/ }));
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Shift handover' })).toBeNull());
    await user.keyboard('gh');
    expect(await written()).toHaveValue('Call Ana.');
    expect(screen.getByRole('checkbox', { name: /field/ })).toBeChecked();
    await user.click(screen.getByRole('button', { name: 'Clear notes and ticks' }));
    expect(await written()).toHaveValue('');
    expect(screen.getByRole('checkbox', { name: /field/ })).not.toBeChecked();
    await user.click(screen.getByRole('button', { name: 'Undo clear' }));
    expect(await written()).toHaveValue('Call Ana.');
  });

  it('from the shift before says whose it is, and its ticks do not count', async () => {
    const { user } = open('shift', PAGE);
    await user.type(await written(), 'Call Ana.');
    const tick = screen.getByRole('checkbox', { name: /field/ });
    await user.click(tick);
    setPreferences({ operator: 'Dana' });
    await waitFor(() => expect(tick).not.toBeChecked());
    expect(screen.getByText(/^Written by Francisco, 21 Dec 2026, 14:30:00/)).toBeVisible();
    setPreferences({ operator: 'Francisco' });
    await waitFor(() => expect(tick).toBeChecked());
    vi.setSystemTime(NOW + 2 * 3_600_000);
    await waitFor(() => expect(tick).not.toBeChecked(), { timeout: 3000 });
    expect(await written()).toHaveValue('Call Ana.');
  });

  it('is copied with everything on the page', async () => {
    const { user } = open('shift', PAGE);
    await user.type(await written(), 'Call Ana.');
    await user.click(screen.getByRole('button', { name: 'Copy' }));
    expect(await screen.findByText('Copied')).toBeVisible();
    const text = await navigator.clipboard.readText();
    expect(text).toMatch(/^Shift handover\nFrom Francisco, 21 Dec 2026, 14:30:00, GMT/);
    expect(text).toContain('Notes:\nCall Ana.');
    // What was added since is not on the clipboard.
    await user.type(await written(), ' Then Dana.');
    expect(screen.queryByText('Copied')).toBeNull();
  });

  it('can be copied by hand when the browser refuses', async () => {
    const { user } = open('shift', PAGE);
    await written();
    vi.spyOn(navigator.clipboard, 'writeText').mockRejectedValue(new Error('refused'));
    await user.click(screen.getByRole('button', { name: 'Copy' }));
    const field = await screen.findByLabelText(/^The browser refused to copy/);
    expect((field as HTMLTextAreaElement).value).toMatch(/^Shift handover\n/);
    vi.restoreAllMocks();
  });
});
