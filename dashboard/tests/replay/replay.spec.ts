import AxeBuilder from '@axe-core/playwright';
import { expect, type Locator, type Page, test } from '@playwright/test';

/** Lets whatever the console put off with a timer happen. The replay itself is paused. */
const settle = (page: Page) => page.clock.runFor(1_000);

/** Lets time pass until something is there. For what is downloaded, which takes as long as it takes. */
async function settleUntil(page: Page, wanted: Locator): Promise<void> {
  await expect(async () => {
    await settle(page);
    await expect(wanted).toBeVisible({ timeout: 100 });
  }).toPass({ timeout: 15_000 });
}

/** Opens the replay with time in the test's hands, and plays to just after the first alarm. */
async function openAtFirstAlarm(page: Page): Promise<void> {
  await page.clock.install({ time: new Date('2026-12-21T12:00:00Z') });
  await page.clock.pauseAt(new Date('2026-12-21T12:00:01Z'));
  await page.goto('./');
  await playToFirstAlarm(page);
}

async function playToFirstAlarm(page: Page): Promise<void> {
  await expect(page.getByText('attack 1 of 12')).toBeVisible();
  await page.clock.runFor(9_000);
  await page.getByRole('button', { name: 'Pause' }).click();
  await settle(page);
}

test('a visitor watches an attack, opens the alarm and acknowledges it, with nothing but static files', async ({
  page,
}) => {
  const asked: string[] = [];
  page.on('request', (request) => asked.push(new URL(request.url()).pathname));
  await openAtFirstAlarm(page);
  await expect(page.getByText('The detector was built with them in view.')).toBeVisible();
  await expect(page.getByText('Alarm 19 s after it began.')).toBeVisible();

  await page.getByRole('button', { name: /P1_PCV01D/ }).click();
  await settleUntil(page, page.getByRole('img', { name: /^P1_PCV01D went from .* at/ }));
  // The canvas is drawn a moment after its frame.
  await settle(page);
  await expect(page.getByText(/example text, no model/)).toBeVisible();
  await expect(page).toHaveScreenshot('alarm.png');

  await page.keyboard.press('l');
  await settle(page);
  await expect(page).toHaveScreenshot('trend.png');

  await page.keyboard.press('a');
  await page.getByLabel('Your name').fill('Ana');
  await page.keyboard.press('Enter');
  await settle(page);
  await expect(page.getByText('Acknowledged by Ana').first()).toBeVisible();
  expect(asked.filter((path) => !path.startsWith('/grid-copilot/'))).toEqual([]);
});

test('says what is coming before the recording is there', async ({ page }) => {
  let send = () => {};
  const held = new Promise<void>((resolve) => {
    send = resolve;
  });
  await page.route(/recording-.*\.json$/, (route) => held.then(() => route.continue()));
  await page.goto('./', { waitUntil: 'commit' });
  await expect(page.getByRole('heading', { name: 'Grid copilot: recorded attacks, replayed' })).toBeVisible();
  await expect(page.getByRole('status')).toHaveText('Loading the recording…');
  const { violations } = await new AxeBuilder({ page }).analyze();
  expect(violations).toEqual([]);
  send();
  await expect(page.getByText('attack 1 of 12')).toBeVisible();
  await expect(page.getByRole('region', { name: 'Alarms', exact: true })).toBeVisible();
  await expect(page.getByText('Loading the recording…')).toHaveCount(0);
});

test('a recording that cannot be downloaded says so, and Retry brings it', async ({ page }) => {
  let missing = true;
  await page.route(/recording-.*\.json$/, (route) =>
    missing ? route.fulfill({ status: 404 }) : route.continue(),
  );
  await page.goto('./');
  await expect(page.getByRole('alert')).toContainText('The replay could not be loaded');
  await expect(page.getByRole('alert')).toContainText('The server answered 404');
  missing = false;
  await page.getByRole('button', { name: 'Retry' }).click();
  await expect(page.getByText('attack 1 of 12')).toBeVisible();
});

test('a console that cannot be downloaded says so before anything plays, and Retry brings it', async ({
  page,
}) => {
  let blocked = true;
  await page.route(/main-.*\.js$/, (route) => (blocked ? route.abort() : route.continue()));
  await page.goto('./');
  await expect(page.getByRole('alert')).toContainText('The console could not be downloaded');
  await expect(page.getByRole('region', { name: 'Replay' })).toHaveCount(0);
  blocked = false;
  await page.getByRole('button', { name: 'Retry' }).click();
  await expect(page.getByText('attack 1 of 12')).toBeVisible();
});

test('a visitor opens a sensor from the alarm and looks at it on its own', async ({ page }) => {
  await openAtFirstAlarm(page);
  await page.getByRole('button', { name: /P1_PCV01D/ }).click();
  await settle(page);
  await page.keyboard.press('t');
  await settleUntil(page, page.getByRole('img', { name: /^P1_PCV01D went from/ }));
  await settleUntil(page, page.getByRole('columnheader', { name: 'Off by' }));
  await settle(page);
  await expect(page).toHaveScreenshot('tag.png');
});

test('a visitor finds the sensor in alarm on the plant diagram, every instrument reading', async ({
  page,
}) => {
  await openAtFirstAlarm(page);
  await page.getByRole('button', { name: /P1_PCV01D/ }).click();
  await settle(page);
  await page.keyboard.press('d');
  await settleUntil(page, page.getByRole('row', { name: /^P1_PCV01D Priority 1 alarm/ }));
  await settleUntil(page, page.getByRole('button', { name: /^P1_LIT01/ }));
  await settle(page);
  await expect(page.getByText('No reading')).toHaveCount(0);
  await expect(page).toHaveScreenshot('diagram.png');
});

test('a chart that cannot be downloaded leaves the alarm working, and a new page brings it', async ({
  page,
}) => {
  let blocked = true;
  await page.route(/TrendStrips-.*\.js$/, (route) => (blocked ? route.abort() : route.continue()));
  await openAtFirstAlarm(page);
  await page.getByRole('button', { name: /P1_PCV01D/ }).click();
  const reload = page.getByRole('button', { name: 'Reload the page' });
  await settleUntil(page, reload);
  await expect(page.getByRole('button', { name: 'Acknowledge A' })).toBeEnabled();
  blocked = false;
  await Promise.all([page.waitForEvent('load'), reload.click()]);
  // The replay starts over; the alarm that was open is in the address and opens by itself.
  await playToFirstAlarm(page);
  await settleUntil(page, page.getByRole('img', { name: /^P1_PCV01D went from/ }));
});

test('says what is real and what is not, without accessibility problems', async ({ page }) => {
  await openAtFirstAlarm(page);
  await page.getByRole('button', { name: 'About' }).click();
  await expect(page.getByRole('dialog', { name: 'About this replay' })).toContainText('CC BY-SA 4.0');
  await expect(page).toHaveScreenshot('about.png');
  // axe waits on timers of its own.
  await page.clock.resume();
  const { violations } = await new AxeBuilder({ page }).analyze();
  expect(violations).toEqual([]);
});

test('fits a phone, and keeps saying it is a recording', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 });
  await openAtFirstAlarm(page);
  await expect(page.getByRole('button', { name: /P1_PCV01D/ })).toBeInViewport();
  await page.getByRole('button', { name: /P1_PCV01D/ }).click();
  await settle(page);
  await expect(page.getByRole('button', { name: 'Acknowledge A' })).toBeInViewport();
  await expect(page).toHaveScreenshot('phone.png');
  // Everything that could scroll sideways: the page, the panes' bodies and the row of buttons under the copilot.
  const tooWide = () =>
    page.evaluate(() =>
      [...document.querySelectorAll('html, main *')]
        .filter((e) => e.matches('html, footer') || getComputedStyle(e).overflowX === 'auto')
        .filter((e) => e.scrollWidth > e.clientWidth)
        .map((e) => e.className || e.tagName),
    );
  expect(await tooWide()).toEqual([]);

  await page.mouse.wheel(0, 5_000);
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  await expect(page.getByText('not a live one')).toBeInViewport();
  await page.getByRole('button', { name: 'About' }).click();
  await settle(page);
  const about = await page.getByRole('dialog', { name: 'About this replay' }).boundingBox();
  expect((about?.x ?? 0) + (about?.width ?? 999)).toBeLessThanOrEqual(360);
});

test('reaches the end and offers to start over', async ({ page }) => {
  await openAtFirstAlarm(page);
  for (let i = 0; i < 12; i += 1) await page.getByRole('button', { name: 'Next attack' }).click();
  await expect(
    page.getByText('It caught 12 of 12. On attacks it had not seen it caught 34 of 52.'),
  ).toBeVisible();
  await page.getByRole('button', { name: 'Start over' }).click();
  await expect(page.getByText('attack 1 of 12')).toBeVisible();
});
