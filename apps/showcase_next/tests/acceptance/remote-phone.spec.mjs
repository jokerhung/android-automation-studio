import { expect, test } from '@playwright/test';

const sent = async request => (await (await request.get('/__hub_messages')).json()).messages
  .filter(item => item.device === 'acceptance-device')
  .map(item => item.message);

test('remote phone streams through the proxy and sends input over its socket', async ({ page, request }) => {
  const sockets = [];
  const requests = [];
  page.on('websocket', socket => sockets.push(socket.url()));
  page.on('request', item => requests.push(item.url()));
  await page.goto('/remote/');
  await expect(page.getByRole('heading', { name: 'Remote Phone' })).toBeVisible();
  await page.getByRole('combobox', { name: 'Device' }).selectOption('acceptance-device');
  await expect.poll(() => sockets.filter(url => url.includes('/api/device-hub/vendor/serve-emu/ws')).length).toBeGreaterThan(0);
  const socket = new URL(sockets.find(url => url.includes('/api/device-hub/')));
  expect(socket.searchParams.get('device')).toBe('acceptance-device');
  expect(socket.searchParams.has('token')).toBe(false);

  await expect.poll(async () => {
    await page.getByRole('button', { name: 'Home' }).click();
    return (await sent(request)).some(message => message.type === 'home');
  }).toBe(true);

  // The fixture sends no video: a screen without a frame must not accept touches.
  await expect(page.getByRole('group', { name: 'Remote phone screen' }).getByRole('status')).toContainText('Connecting');
  expect((await sent(request)).filter(message => message.type === 'touch')).toEqual([]);
  expect(requests.filter(url => /\/api\/remote\/(stream|input\/(tap|swipe|key))/.test(url))).toEqual([]);
});
