import { expect, test } from '@playwright/test';

// One shared fixture batch: these steps run in order, in one test.
test('phone farm: pages, selection, run, progress and stop', async ({ page, request }) => {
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

  await page.goto('/phone-farm/');
  await expect(page.getByRole('heading', { name: 'Phone Farm' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Farm', exact: true })).toHaveAttribute('aria-current', 'page');
  await expect(page.getByText('Page 1/2')).toBeVisible();
  // Six by default, and only the visible page has live screens.
  await expect.poll(() => [...live].sort()).toEqual(['farm-1', 'farm-2', 'farm-3', 'farm-4', 'farm-5', 'farm-6']);

  await page.getByRole('button', { name: /Next/ }).click();
  await expect.poll(() => [...live].sort()).toEqual(['farm-7', 'farm-8']);

  await page.getByRole('combobox', { name: 'Devices per page' }).selectOption('2');
  await page.reload();
  await expect(page.getByRole('combobox', { name: 'Devices per page' })).toHaveValue('2');
  await expect(page.getByText('Page 1/4')).toBeVisible();

  await page.getByRole('button', { name: 'Select all' }).click();
  await expect(page.getByText('Selected 8/8')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Run task' })).toBeDisabled();
  await page.getByRole('textbox', { name: 'Prompt' }).fill('Open the app and check the home screen');
  await page.getByRole('spinbutton', { name: 'In parallel' }).fill('3');
  await page.getByRole('button', { name: 'Run task' }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toContainText('8 device(s), 3 in parallel, profile Flash.');
  await dialog.getByRole('button', { name: 'Run', exact: true }).click();

  await expect(page.getByRole('region', { name: 'Current batch' })).toContainText('3 running · 5 waiting');
  const sent = (await (await request.get('/__farm_requests')).json()).requests.at(-1);
  expect(sent).toMatchObject({ max_parallel: 3, profile: 'flash', record_video: false, goal: 'Open the app and check the home screen' });
  expect(sent.device_serials).toHaveLength(8);

  // The batch lives on the server: a reload still shows it.
  await page.reload();
  await expect(page.getByRole('region', { name: 'Current batch' })).toContainText('Batch running');
  await expect(page.getByRole('link', { name: 'Details' }).first()).toHaveAttribute('href', /session=session-0/);

  await expect(page.getByRole('button', { name: 'Run task' })).toHaveCount(0);
  await page.getByRole('button', { name: 'Stop batch' }).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(page.getByRole('region', { name: 'Current batch' })).toContainText('Last batch stopped');
  await expect(page.getByRole('button', { name: 'Stop batch' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Run task' })).toBeVisible();
  expect(control).toEqual([]); // tiles never open a route that could send input

  await page.setViewportSize({ width: 360, height: 740 });
  for (const size of ['6', '10']) {
    await page.getByRole('combobox', { name: 'Devices per page' }).selectOption(size);
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
  }
});
