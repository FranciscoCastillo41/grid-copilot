import { readFileSync } from 'node:fs';
import { expect, test } from '@playwright/test';

test('a detected attack appears by itself, is acknowledged from the keyboard, and the service has it on record', async ({
  page,
  request,
}) => {
  await page.goto('/');
  // Nothing polls the feed: a row is either there when the page opens or comes from the live stream.
  const alarm = page.getByRole('region', { name: 'Alarms' }).getByRole('button', { name: /New$/ }).first();
  await expect(alarm).toBeVisible({ timeout: 60_000 });

  await page.keyboard.press('j');
  await expect(page.getByRole('heading', { name: 'What happened' })).toBeVisible();
  // Each reading is set against its normal band. A control check can fail with every reading inside it (ADR 0030).
  await expect(page.getByText(/^(Normal |In its normal band)/).first()).toBeVisible();
  await expect(page.getByRole('img', { name: /^Score went from .* Alarm line/ })).toBeVisible();

  await page.keyboard.press('a');
  await page.getByLabel('Your name').fill('e2e operator');
  await page.keyboard.press('Enter');
  await expect(page.getByText('Acknowledged by e2e operator').last()).toBeVisible();

  const id = new URL(page.url()).searchParams.get('incident');
  const stored = await request.get(`/api/incidents/${id}`);
  expect(await stored.json()).toMatchObject({ acknowledged: true, acknowledged_by: 'e2e operator' });
});

test('the copilot’s explanation joins an open alarm by itself, and a verdict is one more key', async ({
  page,
  request,
}) => {
  await page.goto('/');
  const alarm = page.getByRole('region', { name: 'Alarms' }).locator('[data-key]').first();
  await expect(alarm).toBeVisible({ timeout: 60_000 });
  await page.keyboard.press('j');
  await expect(page.getByRole('heading', { name: 'Seen before' })).toBeVisible();

  const id = new URL(page.url()).searchParams.get('incident') ?? '';
  const golden = readFileSync('../contracts/fixtures/explanation/llm.json', 'utf8');
  const sent = await request.post(`/api/incidents/${id}/explanations`, {
    data: { explanation: { ...JSON.parse(golden), incident_id: id } },
  });
  expect(sent.status()).toBe(201);
  await expect(page.getByRole('heading', { name: 'What would rule it out' })).toBeVisible();

  await page.keyboard.press('v');
  await page.keyboard.press('2');
  await page.getByLabel('Your name').fill('e2e operator');
  await page.keyboard.press('Enter');
  await expect(page.getByText(/False alarm, says e2e operator/)).toBeVisible();
  const stored = await request.get(`/api/incidents/${id}`);
  expect(await stored.json()).toMatchObject({ verdict: 'false_alarm', explanations: 1 });
});

test('an alarm is on screen within a second of the service recording it', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByText('Live', { exact: true })).toBeVisible();
  const delay = await page.evaluate(async () => {
    const rows = () =>
      new Set([...document.querySelectorAll('[data-key]')].map((row) => row.getAttribute('data-key')));
    const before = rows();
    for (;;) {
      const fresh = [...rows()].find((key) => key && /^[0-9a-f]{24}$/.test(key) && !before.has(key));
      if (fresh) {
        const seen = Date.now();
        const incident = await (await fetch(`/api/incidents/${fresh}`)).json();
        return seen - incident.events[0].recorded_at_ms;
      }
      await new Promise(requestAnimationFrame);
    }
  });
  test.info().annotations.push({ type: 'alarm to screen', description: `${delay} ms` });
  expect(delay).toBeLessThan(1000);
});
