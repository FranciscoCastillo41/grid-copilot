import type { Page } from '@playwright/test';
import { NOW } from '../mocks/data';
import type { Scenario } from '../mocks/handlers';

/** Opens the mocked console in one scenario, with the clock pinned to the mock's "now". */
export async function open(page: Page, scenario: Scenario, url = '/'): Promise<void> {
  await page.addInitScript((name) => {
    // Request ids are on screen in error states: make them the same every time.
    crypto.getRandomValues = (bytes) => (bytes instanceof Uint8Array ? bytes.fill(0xa7) : bytes);
    sessionStorage.scenario = name;
    localStorage['grid-console'] ??= JSON.stringify({ theme: 'system', operator: 'Francisco' });
  }, scenario);
  await page.clock.setFixedTime(NOW);
  await page.goto(url);
}
