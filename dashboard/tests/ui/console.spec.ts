import AxeBuilder from '@axe-core/playwright';
import { expect, type Page, test } from '@playwright/test';
import { NOW } from '../../mocks/data';
import { PLANTS_ANSWER, type Scenario } from '../../mocks/handlers';
import { open } from '../open';

type Screen = {
  name: string;
  scenario: Scenario;
  url?: string;
  ready: string;
  act?: (page: Page) => Promise<void>;
};

/**
 * How far it scrolls depends on what is around the trend, so the rest of the incident has to be there first. And it
 * has to have slid in: Playwright answers a hover on something that still moves by scrolling it elsewhere.
 */
async function toTrend(page: Page): Promise<void> {
  await page.locator('table').getByText('Measured flowrate of the return water tank').waitFor();
  await page.getByText('Opened, low').waitFor();
  await page.evaluate(() => Promise.allSettled(document.getAnimations().map(({ finished }) => finished)));
  await page.keyboard.press('l');
}

async function pointAtTrend(page: Page): Promise<void> {
  // One step is about a pixel wide here: well inside one, or rounding decides which reading shows.
  await page.getByRole('img', { name: /^P1_FT03 went from/ }).hover({ position: { x: 180, y: 28 } });
  await page.getByText(/^Readings at /).waitFor();
}

/** The chart is drawn a moment after its frame, and the numbers under it come on their own. */
async function toTag(page: Page): Promise<void> {
  await page
    .getByRole('img', { name: / went from / })
    .locator('canvas')
    .waitFor();
  await page.getByRole('columnheader', { name: 'Off by' }).waitFor();
}

const FIRST = '/?incident=000000000000000000000069';
const STALE = '/?incident=000000000000000000000067';
const PENDING = '/?incident=000000000000000000000068';
const CHECKED = '/?incident=00000000000000000000006a';
const CLEARED = '/?incident=000000000000000000000066';
const screens: readonly Screen[] = [
  { name: 'incident', scenario: 'shift', url: FIRST, ready: 'Opened, low' },
  { name: 'failed-check', scenario: 'failed-check', url: CHECKED, ready: 'Opened, low' },
  { name: 'plants', scenario: 'shift', ready: 'Data ended' },
  { name: 'burst', scenario: 'flood', ready: 'Boiler: 10 alarms' },
  { name: 'one-plant', scenario: 'shift', url: '/?plant=hai-02', ready: 'Show all' },
  { name: 'empty', scenario: 'empty', ready: 'No active alarms.' },
  { name: 'loading', scenario: 'loading', ready: 'Alarms' },
  { name: 'stale', scenario: 'stale', ready: 'STALE' },
  { name: 'error', scenario: 'error', ready: 'Plants could not be loaded' },
  { name: 'incidents-down', scenario: 'incidents-down', ready: 'Alarms could not be loaded' },
  {
    name: 'stale-incident',
    scenario: 'stale',
    url: STALE,
    ready: 'Since 21 Dec 2026, 15:26:56, Berlin time.',
  },
  { name: 'cleared', scenario: 'shift', url: CLEARED, ready: 'Escalated to high' },
  {
    name: 'folded',
    scenario: 'stale',
    url: FIRST,
    ready: 'Opened, low',
    act: (page) => page.keyboard.press('['),
  },
  {
    name: 'burst-open',
    scenario: 'flood',
    ready: 'Boiler: 10 alarms',
    act: async (page) => {
      await page.getByRole('button', { name: /Boiler: 10 alarms/ }).click();
      await page.mouse.move(0, 0);
    },
  },
  {
    name: 'operator',
    scenario: 'shift',
    ready: 'Data ended',
    act: (page) => page.getByRole('button', { name: 'Operator: Francisco' }).click(),
  },
  {
    name: 'ack-refused',
    scenario: 'ack-refused',
    url: FIRST,
    ready: 'Opened, low',
    act: async (page) => {
      await page.keyboard.press('a');
      await page.getByText('P1_FT03: not acknowledged.').waitFor();
    },
  },
  {
    name: 'palette',
    scenario: 'shift',
    ready: 'Data ended',
    act: async (page) => {
      await page.keyboard.press('Control+k');
      await page.keyboard.type('boil');
    },
  },
  { name: 'resolved', scenario: 'shift', url: '/?view=resolved', ready: 'lasted 90 s' },
  {
    name: 'cyberattack',
    scenario: 'shift',
    url: STALE,
    ready: 'Read the tank level at the site glass.',
  },
  { name: 'pending', scenario: 'shift', url: PENDING, ready: 'Opened, low' },
  { name: 'unreadable', scenario: 'copilot-down', url: PENDING, ready: 'Opened, low' },
  { name: 'copilot-down', scenario: 'copilot-down', url: FIRST, ready: 'No checked answer' },
  {
    name: 'verdict',
    scenario: 'shift',
    url: FIRST,
    ready: 'Opened, low',
    act: async (page) => {
      await page.keyboard.press('v');
      await page.getByText('What was this alarm?').waitFor();
    },
  },
  {
    name: 'resolve',
    scenario: 'shift',
    url: CLEARED,
    ready: 'Escalated to high',
    act: async (page) => {
      await page.keyboard.press('r');
      await page.getByLabel('Log entry').waitFor();
    },
  },
  {
    name: 'field-message',
    scenario: 'shift',
    url: FIRST,
    ready: 'Look for a matching fall in the P1_LIT01 trend.',
    act: async (page) => {
      await page.keyboard.press('c');
      await page.getByLabel('Field message, not sent').waitFor();
    },
  },
  {
    name: 'security-pack',
    scenario: 'shift',
    url: STALE,
    ready: 'Read the tank level at the site glass.',
    act: async (page) => {
      await page.keyboard.press('s');
      await page.getByLabel('OT security pack, not sent').waitFor();
    },
  },
  {
    name: 'trend',
    scenario: 'shift',
    url: CLEARED,
    ready: 'Readings to 22:01:30.',
    act: toTrend,
  },
  {
    name: 'trend-pointed',
    scenario: 'shift',
    url: FIRST,
    ready: 'Readings to 23:30:00.',
    act: async (page) => {
      await toTrend(page);
      await pointAtTrend(page);
    },
  },
  {
    name: 'trend-loading',
    scenario: 'trend-loading',
    url: FIRST,
    ready: 'Explanation added',
    act: toTrend,
  },
  {
    name: 'trend-stuck',
    scenario: 'trend-stuck',
    url: FIRST,
    ready: 'Readings stop at 23:30:00. Trying again.',
    act: toTrend,
  },
  {
    name: 'trend-quiet-sensor',
    scenario: 'quiet-sensor',
    url: FIRST,
    ready: 'Readings to 23:30:00.',
    act: toTrend,
  },
  {
    name: 'trend-down',
    scenario: 'trend-down',
    url: FIRST,
    ready: 'The trend could not be loaded',
    act: toTrend,
  },
  {
    name: 'trend-restarted',
    scenario: 'restarted',
    url: FIRST,
    ready: 'The service holds no readings for this plant yet. They start again after each restart.',
    act: toTrend,
  },
  {
    name: 'tag',
    scenario: 'shift',
    url: `${FIRST}&tag=hai-01/P1_FT03`,
    ready: '20 Dec 2026, 19:09:56',
    act: toTag,
  },
  {
    name: 'tag-earlier',
    scenario: 'shift',
    url: `/?tag=hai-01/P1_FT03&span=10m&until=${NOW - 90 * 60_000}`,
    ready: '20 Dec 2026, 19:09:56',
    act: toTag,
  },
  {
    name: 'tag-stale',
    scenario: 'stale',
    url: '/?tag=hai-02/P3_LIT01&span=4h',
    ready: 'Since 21 Dec 2026, 15:26:56, Berlin time.',
    act: toTag,
  },
  {
    name: 'tag-loading',
    scenario: 'trend-loading',
    url: '/?tag=hai-01/P1_FT03',
    ready: '20 Dec 2026, 19:09:56',
    act: async (page) => {
      // Skeletons wait before they show.
      await expect(page.getByRole('status', { name: 'Loading readings' })).toBeVisible();
      await expect(page.getByRole('status', { name: 'Loading trend' })).toBeVisible();
    },
  },
  {
    name: 'tag-down',
    scenario: 'trend-down',
    url: '/?tag=hai-01/P1_FT03',
    ready: 'The trend could not be loaded',
    act: (page) => page.getByText('The readings could not be loaded').waitFor(),
  },
  {
    name: 'tag-restarted',
    scenario: 'restarted',
    url: '/?tag=hai-01/P1_FT03',
    ready: 'The service holds no readings for this plant yet. They start again after each restart.',
    act: (page) => page.getByText('No readings are held for this minute.').waitFor(),
  },
  { name: 'diagram', scenario: 'shift', url: `${FIRST}&diagram=hai-01/P1`, ready: 'Return tank' },
  { name: 'diagram-table', scenario: 'shift', url: '/?diagram=hai-01/P2', ready: 'P2_SIT01' },
  {
    name: 'diagram-stale',
    scenario: 'stale',
    url: '/?diagram=hai-02/P1',
    ready: 'Since 21 Dec 2026, 15:26:56, Berlin time.',
    act: (page) => page.getByText('Return tank', { exact: true }).waitFor(),
  },
  {
    name: 'diagram-loading',
    scenario: 'trend-loading',
    url: '/?diagram=hai-01/P1',
    ready: 'hai-01 Boiler',
    act: (page) => expect(page.getByRole('status', { name: 'Loading readings' })).toBeVisible(),
  },
  {
    name: 'diagram-down',
    scenario: 'trend-down',
    url: '/?diagram=hai-01/P1',
    ready: 'The readings could not be loaded',
  },
  {
    name: 'diagram-restarted',
    scenario: 'restarted',
    url: '/?diagram=hai-01/P1',
    ready: 'The service holds no readings for this plant yet. They start again after each restart.',
  },
  { name: 'handover', scenario: 'shift', url: '/?handover=12h', ready: 'Before you leave' },
  {
    name: 'handover-stale',
    scenario: 'stale',
    url: '/?handover=8h',
    ready: 'No data since 21 Dec 2026, 15:26:56, Berlin time.',
  },
  {
    name: 'handover-loading',
    scenario: 'loading',
    url: '/?handover=8h',
    ready: 'Shift handover',
    act: (page) => expect(page.getByRole('status', { name: 'Loading handover' })).toBeVisible(),
  },
  {
    name: 'handover-down',
    scenario: 'error',
    url: '/?handover=8h',
    ready: 'The handover could not be written',
  },
  { name: 'help', scenario: 'shift', ready: 'Data ended', act: (page) => page.keyboard.press('?') },
];

for (const theme of ['light', 'dark'] as const) {
  test.describe(theme, () => {
    test.use({ colorScheme: theme });
    for (const { name, scenario, url, ready, act } of screens) {
      test(`${name} looks right and has no accessibility violations`, async ({ page }) => {
        await open(page, scenario, url);
        // Queries retry with backoff before a panel gives up, so the error screen takes a few seconds.
        await expect(page.getByText(ready, { exact: true }).first()).toBeVisible({ timeout: 15_000 });
        await act?.(page);
        await page.evaluate(() => document.fonts.ready);
        await expect(page).toHaveScreenshot(`${name}-${theme}.png`, {
          // The retry countdown is real time.
          mask: [page.getByText(/^Since .*Retrying/)],
          maxDiffPixels: 20,
        });
        const { violations } = await new AxeBuilder({ page })
          .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice'])
          .analyze();
        expect(violations.map(({ id, nodes }) => `${id}: ${nodes.map((n) => n.html).join('\n')}`)).toEqual(
          [],
        );
      });
    }
  });
}

test('the line at the second pointed at is over a chart that is drawn later', async ({ page }) => {
  // The pinned clock brings its own idle callback: it has to be there before this one.
  await page.clock.setFixedTime(NOW);
  await page.addInitScript(() => {
    // The history is read when idle too: only the drawing, once the strips are there, is held back.
    const drawing: IdleRequestCallback[] = [];
    window.requestIdleCallback = (work) =>
      document.querySelector('[role="img"][aria-label*=" went from "]')
        ? drawing.push(work)
        : window.setTimeout(work);
    window.addEventListener('draw-charts', () => {
      for (const work of drawing) work({ didTimeout: true, timeRemaining: () => 0 });
    });
  });
  await open(page, 'shift', FIRST);
  await toTrend(page);
  await pointAtTrend(page);
  await expect(page.locator('canvas')).toHaveCount(0);
  await page.evaluate(() => window.dispatchEvent(new Event('draw-charts')));
  await expect(page).toHaveScreenshot('trend-pointed-light.png', { maxDiffPixels: 20 });
});

test.describe('narrow', () => {
  test.use({ viewport: { width: 1280, height: 800 } });
  test('at the smallest supported width the navigation folds and the panes stay side by side', async ({
    page,
  }) => {
    await open(page, 'shift', FIRST);
    await expect(page.getByText('Opened, low')).toBeVisible();
    await expect(page).toHaveScreenshot('incident-1280.png', { maxDiffPixels: 20 });
  });
  test('the whole plant diagram fits there', async ({ page }) => {
    await open(page, 'shift', '/?diagram=hai-01/P1');
    await expect(page.getByText('Return tank', { exact: true })).toBeVisible();
    await expect(page).toHaveScreenshot('diagram-1280.png', { maxDiffPixels: 20 });
  });
});

test.describe('below the supported width', () => {
  test.use({ viewport: { width: 1024, height: 800 } });
  test('the panes stack and nothing is hidden', async ({ page }) => {
    await open(page, 'shift', FIRST);
    await expect(page.getByText('Opened, low')).toBeVisible();
    await expect(page).toHaveScreenshot('incident-1024.png', { maxDiffPixels: 20, fullPage: true });
  });
});

test('a trend drawn before its plant’s zone is known writes the right times once it is', async ({ page }) => {
  const incident = page.getByRole('region', { name: 'Incident' });
  const strips = incident.locator('canvas');
  const since = incident.getByText(/ · since/);
  const lowest = async () => {
    await page.keyboard.press('l');
    await expect(strips).toHaveCount(4);
    return strips.last();
  };
  await open(page, 'plants-late', CLEARED);
  await page.getByText('Escalated to high').waitFor();
  await expect(since).toContainText('this console’s time');
  const early = await (await lowest()).screenshot();
  await page.evaluate((name) => dispatchEvent(new Event(name)), PLANTS_ANSWER);
  await expect(since).toContainText('Seoul time');
  await expect.poll(async () => (await strips.last().screenshot()).equals(early)).toBe(false);
  const late = await strips.last().screenshot();

  await open(page, 'shift', CLEARED);
  await expect(since).toContainText('Seoul time');
  await expect.poll(async () => (await (await lowest()).screenshot()).equals(late)).toBe(true);
});

test('the handover prints on white, whole, without the feed and the sidebar', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'dark' });
  await open(page, 'shift', '/?handover=8h');
  const notes = page.getByLabel('Notes for the next shift');
  await notes.fill('FT03 is swapped at 07:00.\n'.repeat(12));
  await page.setViewportSize({ width: 794, height: 1123 });
  await page.emulateMedia({ media: 'print', colorScheme: 'dark' });
  await page.evaluate(() => dispatchEvent(new Event('beforeprint')));
  await expect(page.getByRole('navigation')).toBeHidden();
  await expect(page.getByRole('region', { name: 'Alarms' })).toBeHidden();
  await expect(page.getByText('From Francisco, 21 Dec 2026, 14:30:00')).toBeVisible();
  await expect(page).toHaveScreenshot('handover-print.png', { fullPage: true });
  await page.evaluate(() => dispatchEvent(new Event('afterprint')));
  expect(await page.evaluate(() => document.documentElement.dataset.theme)).toBeUndefined();
});

test.describe('the focus', () => {
  const FEED = { name: /P1_FT03.*2 min ago/ };
  const heading = (page: Page, name: RegExp) => page.getByRole('heading', { name, level: 2 });

  test('goes into the diagram, into a tag, and back the same way', async ({ page }) => {
    await open(page, 'shift');
    await page.getByRole('button', FEED).click();
    await page.getByRole('button', { name: 'hai-01 · Boiler', exact: true }).click();
    await expect(heading(page, /^hai-01 Boiler/)).toBeFocused();
    await page.getByRole('button', { name: /^P1_LIT01/ }).click();
    await expect(heading(page, /^P1_LIT01/)).toBeFocused();
    await page.keyboard.press('Escape');
    await expect(page.getByRole('button', { name: /^P1_LIT01/ })).toBeFocused();
    await page.keyboard.press('Escape');
    await expect(page.getByRole('button', { name: 'hai-01 · Boiler', exact: true })).toBeFocused();
  });

  test('is never lost when what had it is gone', async ({ page }) => {
    await open(page, 'shift');
    await page.getByRole('button', FEED).click();
    await page.getByRole('button', { name: 'P1_LIT01', exact: true }).click();
    await expect(heading(page, /^P1_LIT01/)).toBeFocused();
    await page.keyboard.press('d');
    await expect(heading(page, /^hai-01 Boiler/)).toBeFocused();
    await page.keyboard.press('Escape');
    await expect(heading(page, /HIGH P1_FT03/)).toBeFocused();
  });
});
