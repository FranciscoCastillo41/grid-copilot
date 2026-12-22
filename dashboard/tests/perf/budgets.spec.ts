import { expect, type Page, test } from '@playwright/test';
import { open } from '../open';

// Budgets from docs/standards/07-dashboard.md.
const LCP_MS = 1500;
const INTERACTION_MS = 100;
const LONG_TASK_MS = 50;
/** 60 frames a second leave the main thread this long for each. */
const FRAME_MS = 1000 / 60;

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
  // Before the alarms are there, J has nothing to select.
  await expect(page.locator('[data-key]').first()).toBeVisible();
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

/** The longest main-thread task while `act` runs. */
async function longestTask(page: Page, act: () => Promise<void>): Promise<number> {
  await page.evaluate(() => {
    performance.clearMeasures('longest');
    new PerformanceObserver((list) => {
      for (const { startTime, duration } of list.getEntries()) {
        performance.measure('longest', { start: startTime, duration });
      }
    }).observe({ type: 'longtask' });
  });
  await act();
  const longest = await page.evaluate(() =>
    Math.max(0, ...performance.getEntriesByName('longest').map(({ duration }) => duration)),
  );
  test.info().annotations.push({ type: 'longest task', description: `${Math.round(longest)} ms` });
  return longest;
}

test('5,000 alarms scroll without a long task', async ({ page }) => {
  await open(page, 'many');
  await expect(page.getByText('5000', { exact: true }).first()).toBeVisible();
  const longest = await longestTask(page, () =>
    page.evaluate(async () => {
      const scroller = document.querySelector('[data-key]')?.closest('ul')?.parentElement;
      if (!scroller) throw new Error('no feed');
      for (let frame = 0; frame < 120; frame += 1) {
        scroller.scrollTop += 600;
        await new Promise(requestAnimationFrame);
      }
    }),
  );
  expect(longest).toBeLessThanOrEqual(LONG_TASK_MS);
});

test('the trend of an open alarm refreshes and is pointed at without a long task', async ({ page }) => {
  await open(page, 'shift', '/?incident=000000000000000000000069');
  await page.keyboard.press('l');
  const chart = await page.getByRole('img', { name: /^P1_FT03 went from/ }).boundingBox();
  if (!chart) throw new Error('no chart');
  const longest = await longestTask(page, async () => {
    let refreshes = 0;
    page.on('response', (response) => {
      if (response.url().includes('/history?')) refreshes += 1;
    });
    await expect
      .poll(
        async () => {
          await page.mouse.move(chart.x + 60, chart.y + 20);
          await page.mouse.move(chart.x + chart.width - 10, chart.y + 20, { steps: 60 });
          return refreshes;
        },
        { timeout: 15_000 },
      )
      .toBeGreaterThanOrEqual(2);
  });
  expect(longest).toBeLessThanOrEqual(LONG_TASK_MS);
});

test('an hour of one tag is dragged within the time of a frame, without a long task', async ({ page }) => {
  await open(page, 'shift', '/?tag=hai-01/P1_FT03');
  await expect(page.getByRole('columnheader', { name: 'Off by' })).toBeVisible();
  const chart = await page.getByRole('img', { name: /^P1_FT03 went from/ }).boundingBox();
  if (!chart) throw new Error('no chart');
  // The work itself, not the gaps between frames: without a graphics card the browser paints late on its own.
  const session = await page.context().newCDPSession(page);
  await session.send('Performance.enable');
  const busyMs = async () => {
    const { metrics } = await session.send('Performance.getMetrics');
    return 1000 * (metrics.find(({ name }) => name === 'TaskDuration')?.value ?? Number.POSITIVE_INFINITY);
  };
  const steps = 90;
  await page.mouse.move(chart.x + 100, chart.y + 60);
  await page.mouse.down();
  let perStep = 0;
  const longest = await longestTask(page, async () => {
    const before = await busyMs();
    await page.mouse.move(chart.x + 500, chart.y + 60, { steps });
    perStep = ((await busyMs()) - before) / steps;
  });
  test.info().annotations.push({ type: 'work per step', description: `${perStep.toFixed(1)} ms` });
  expect(longest).toBeLessThanOrEqual(LONG_TASK_MS);
  expect(perStep).toBeLessThanOrEqual(FRAME_MS);
  // It did move: the hour on screen no longer ends now.
  await expect(page.getByText(/^Looking back\./)).toBeVisible();
  await page.mouse.up();
});
