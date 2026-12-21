import { expect, type Page, test } from '@playwright/test';
import { open } from '../open';

// Budgets from docs/standards/07-dashboard.md.
const LCP_MS = 1500;
const INTERACTION_MS = 100;
const LONG_TASK_MS = 50;

/** Time from a key press to the frame that shows its result. */
const keyToFrame = (page: Page, key: string, selector: string) =>
  page.evaluate(
    ([press, wanted]) =>
      new Promise<number>((resolve) => {
        const start = performance.now();
        const look = () =>
          document.querySelector(wanted) ? resolve(performance.now() - start) : requestAnimationFrame(look);
        document.body.dispatchEvent(
          new KeyboardEvent('keydown', { key: press, bubbles: true, ctrlKey: press === 'k' }),
        );
        requestAnimationFrame(look);
      }),
    [key, selector] as const,
  );

test('largest contentful paint on a laptop four times slower than this machine', async ({ page }) => {
  const session = await page.context().newCDPSession(page);
  await session.send('Emulation.setCPUThrottlingRate', { rate: 4 });
  await open(page, 'shift');
  await expect(page.getByText('Data ended')).toBeVisible();
  // Mock start-up (the service worker) is not part of the product: count from when the app's own code runs.
  const lcp = await page.evaluate(
    () =>
      new Promise<number>((resolve) => {
        new PerformanceObserver((list) => {
          const appStart = performance.getEntriesByName('mocks-ready')[0]?.startTime ?? 0;
          resolve((list.getEntries().at(-1)?.startTime ?? Number.POSITIVE_INFINITY) - appStart);
        }).observe({ type: 'largest-contentful-paint', buffered: true });
      }),
  );
  test.info().annotations.push({ type: 'LCP', description: `${Math.round(lcp)} ms` });
  expect(lcp).toBeLessThan(LCP_MS);
});

test('selecting, acknowledging and opening the palette each answer within 100 ms', async ({ page }) => {
  await open(page, 'shift');
  await expect(page.getByText('Data ended')).toBeVisible();
  const times = {
    select: await keyToFrame(page, 'j', '[aria-current="true"]'),
    // Acknowledge goes and leaves Verdict alone in the header.
    acknowledge: await keyToFrame(
      page,
      'a',
      'section[aria-label="Incident"] header:not(:has(button + button))',
    ),
    palette: await keyToFrame(page, 'k', '[role="combobox"]'),
  };
  for (const [name, ms] of Object.entries(times)) {
    test.info().annotations.push({ type: name, description: `${Math.round(ms)} ms` });
    expect(ms, name).toBeLessThan(INTERACTION_MS);
  }
});

test('5,000 alarms scroll without a long task', async ({ page }) => {
  await open(page, 'many');
  await expect(page.getByText('5000', { exact: true }).first()).toBeVisible();
  const longest = await page.evaluate(async () => {
    let worst = 0;
    const observer = new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) worst = Math.max(worst, entry.duration);
    });
    observer.observe({ type: 'longtask' });
    const scroller = document.querySelector('[data-key]')?.closest('ul')?.parentElement;
    if (!scroller) throw new Error('no feed');
    for (let frame = 0; frame < 120; frame += 1) {
      scroller.scrollTop += 600;
      await new Promise(requestAnimationFrame);
    }
    observer.disconnect();
    return worst;
  });
  test.info().annotations.push({ type: 'longest task', description: `${Math.round(longest)} ms` });
  expect(longest).toBeLessThanOrEqual(LONG_TASK_MS);
});
