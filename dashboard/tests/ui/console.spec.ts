import AxeBuilder from '@axe-core/playwright';
import { expect, type Page, test } from '@playwright/test';
import type { Scenario } from '../../mocks/handlers';
import { open } from '../open';

type Screen = {
  name: string;
  scenario: Scenario;
  url?: string;
  ready: string;
  act?: (page: Page) => Promise<void>;
};

const FIRST = '/?incident=000000000000000000000069';
const screens: readonly Screen[] = [
  { name: 'incident', scenario: 'shift', url: FIRST, ready: 'Opened, low' },
  { name: 'plants', scenario: 'shift', ready: 'Data ended' },
  { name: 'burst', scenario: 'flood', ready: 'Boiler: 10 alarms' },
  { name: 'one-plant', scenario: 'shift', url: '/?plant=hai-02', ready: 'Show all' },
  { name: 'empty', scenario: 'empty', ready: 'No active alarms.' },
  { name: 'loading', scenario: 'loading', ready: 'Alarms' },
  { name: 'stale', scenario: 'stale', ready: 'STALE' },
  { name: 'error', scenario: 'error', ready: 'Alarms could not be loaded' },
  {
    name: 'ack-refused',
    scenario: 'ack-refused',
    url: FIRST,
    ready: 'Opened, low',
    act: async (page) => {
      await page.keyboard.press('a');
      await page.getByText('is not acknowledged').waitFor();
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
          mask: [page.getByText(/^Since /)],
          maxDiffPixelRatio: 0.002,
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

test.describe('narrow', () => {
  test.use({ viewport: { width: 1280, height: 800 } });
  test('at the smallest supported width the navigation folds and the panes stay side by side', async ({
    page,
  }) => {
    await open(page, 'shift', FIRST);
    await expect(page.getByText('Opened, low')).toBeVisible();
    await expect(page).toHaveScreenshot('incident-1280.png', { maxDiffPixelRatio: 0.002 });
  });
});
