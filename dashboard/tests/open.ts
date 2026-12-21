import type { Page } from '@playwright/test';
import { NOW } from '../mocks/data';
import type { Scenario } from '../mocks/handlers';

/** Opens the mocked console in one scenario, with the clock pinned to the mock's "now". */
export async function open(page: Page, scenario: Scenario, url = '/'): Promise<void> {
  await page.addInitScript((name) => {
    sessionStorage.scenario = name;
    localStorage['grid-console'] ??= JSON.stringify({ theme: 'system', operator: 'Francisco' });
  }, scenario);
  await page.clock.setFixedTime(NOW);
  await page.goto(url);
}
