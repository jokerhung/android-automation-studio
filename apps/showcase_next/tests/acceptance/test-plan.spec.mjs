import { readFileSync } from 'node:fs';
import { expect, test } from '@playwright/test';

// The host runs the real Test Plan API; only the phone and the agent are fake.
test('test plan: create, import, run, export, reload and delete', async ({ page }) => {
  const live = new Set();
  const control = [];
  page.on('websocket', socket => {
    const url = new URL(socket.url());
    if (url.pathname.startsWith('/api/device-hub/')) control.push(url.href);
    if (!url.pathname.startsWith('/api/device-hub-view/')) return;
    const serial = url.searchParams.get('device');
    live.add(serial);
    socket.on('close', () => live.delete(serial));
  });
  const dialog = page.getByRole('dialog');
  const name = `Shop ${Date.now()}`;

  await page.goto('/test-plan/');
  await expect(page.getByRole('link', { name: 'Tester', exact: true })).toHaveAttribute('aria-current', 'page');
  await page.getByRole('button', { name: '+ Add project' }).click();
  await dialog.getByRole('textbox', { name: 'Name' }).fill(name);
  await dialog.getByRole('button', { name: 'Add', exact: true }).click();
  await expect(page.getByRole('heading', { name })).toBeVisible();
  await page.getByRole('button', { name: '+ Add test suite' }).click();
  await dialog.getByRole('textbox', { name: 'Name' }).fill('Login');
  await dialog.getByRole('button', { name: 'Add', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Login' })).toBeVisible();
  const suiteUrl = page.url();
  expect(suiteUrl).toMatch(/project=.+&suite=.+/);

  await page.getByRole('button', { name: '+ Add test case' }).click();
  await dialog.getByRole('textbox', { name: 'Step' }).fill('Open the app and tap Sign in');
  await dialog.getByRole('textbox', { name: 'Expected' }).fill('The sign-in screen is shown');
  await dialog.getByRole('button', { name: 'Save' }).click();
  await expect(page.getByRole('button', { name: 'Open TC-001' })).toBeVisible();

  // The export is the import template: add a row by importing it with a second case.
  const [first] = await Promise.all([
    page.waitForEvent('download'), page.getByRole('link', { name: 'Export Excel' }).click(),
  ]);
  expect(first.suggestedFilename()).toMatch(/_Login_\d{8}-\d{4}\.xlsx$/);
  await page.getByLabel('Excel file to import').setInputFiles({
    name: 'cases.xlsx', mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    buffer: readFileSync(await first.path()),
  });
  await expect(dialog).toContainText('1 unchanged');
  await dialog.getByRole('button', { name: 'Cancel' }).click();
  await page.getByRole('button', { name: '+ Add test case' }).click();
  await dialog.getByRole('textbox', { name: 'Step' }).fill('Tap the broken button');
  await dialog.getByRole('textbox', { name: 'Expected' }).fill('A message appears');
  await dialog.getByRole('button', { name: 'Save' }).click();
  await expect(page.getByRole('button', { name: 'Open TC-002' })).toBeVisible();

  // An uploaded APK is installed, then the cases run one after another.
  await page.getByRole('combobox', { name: 'Phone' }).selectOption('farm-1');
  await page.getByRole('radio', { name: 'APK file' }).check();
  await page.getByLabel('APK file to install').setInputFiles({ name: 'shop.apk', mimeType: 'application/octet-stream', buffer: Buffer.from('PK-apk') });
  await expect(page.getByText('version 2.4.0 (240)', { exact: false })).toBeVisible();
  await page.getByRole('button', { name: /RUN/ }).click();
  await expect(dialog).toContainText('2 case(s), one after another');
  await dialog.getByRole('button', { name: 'Start' }).click();
  await expect(page.getByRole('region', { name: 'Running suites' })).toContainText('Login · farm-1');
  await expect(page.locator('tr[data-running]')).toHaveCount(1);
  await expect.poll(() => [...live]).toEqual(['farm-1']);

  // Closing or reloading the page does not stop the run.
  await page.reload();
  await expect(page.getByText('Finished: 2/2')).toBeVisible({ timeout: 30_000 });
  const rows = page.locator('table.tpCases tbody tr');
  await expect(rows.nth(0)).toContainText('The expected screen was shown.');
  await expect(rows.nth(1)).toContainText('NG');
  await expect(rows.nth(1)).toContainText('The message did not appear.');
  expect(control).toEqual([]); // the live screen never opens a route that could send input

  const [result] = await Promise.all([
    page.waitForEvent('download'), page.getByRole('link', { name: 'Export Excel' }).click(),
  ]);
  expect(readFileSync(await result.path()).subarray(0, 2).toString()).toBe('PK');

  // Narrow screens: the table scrolls in its own box and the page does not.
  for (const width of [1440, 760, 360]) {
    await page.setViewportSize({ width, height: 800 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
    await expect(rows.nth(1)).toContainText('The message did not appear.');
  }
  await page.setViewportSize({ width: 1280, height: 800 });

  await page.getByRole('navigation', { name: 'Breadcrumb' }).getByRole('link', { name }).click();
  await expect(page.getByRole('cell', { name: 'Login', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Delete suite Login' }).click();
  await dialog.getByRole('button', { name: 'Delete' }).click();
  await expect(page.getByText('No test suite yet.')).toBeVisible();
  await page.goBack();
  await expect(page.getByRole('alert').filter({ hasText: 'Test suite not found' })).toBeVisible(); // Next has its own alert region
  await page.goto('/test-plan/');
  await page.getByRole('button', { name: `Delete project ${name}` }).click();
  await dialog.getByRole('button', { name: 'Delete' }).click();
  await expect(page.getByRole('link', { name })).toHaveCount(0);
});
