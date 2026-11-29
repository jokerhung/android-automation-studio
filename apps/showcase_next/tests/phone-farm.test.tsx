import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { renderToString } from 'react-dom/server';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { clampParallel, PAGE_SIZES, pageColumns, parsePageSize, tileDevices } from '@/features/phone-farm/logic';
import { BATCH_POLL_MS, DEVICE_POLL_MS, PhoneFarmPage } from '@/features/phone-farm/phone-farm-page';
import type { FarmBatch, FarmItem } from '@/features/phone-farm/types';
import { translate } from '@/lib/i18n/translate';

const api = vi.hoisted(() => ({ devices: vi.fn(), current: vi.fn(), create: vi.fn(), stop: vi.fn() }));
const viewers = vi.hoisted(() => ({ open: new Set<string>(), viewOnly: [] as boolean[] }));
vi.mock('@/features/phone-farm/api', () => ({ farmApi: api }));
vi.mock('@/app/providers', () => ({
  useAppPreferences: () => ({
    preferences: { language: 'en' },
    t: (key: Parameters<typeof translate>[1], values?: Record<string, string | number>) => translate('en', key, values),
  }),
}));
vi.mock('@/features/device-live/DeviceLiveView', async () => {
  const { useEffect } = await import('react');
  return {
    DeviceLiveView: ({ serial, viewOnly }: { serial: string; viewOnly?: boolean }) => {
      useEffect(() => { viewers.open.add(serial); viewers.viewOnly.push(Boolean(viewOnly)); return () => { viewers.open.delete(serial); }; }, [serial, viewOnly]);
      return <div data-testid="viewer">{serial}</div>;
    },
  };
});

const device = (index: number, extra: Record<string, unknown> = {}) => ({
  serial: `dev-${String(index).padStart(2, '0')}`, model: `Phone ${index}`, state: 'device', is_busy: false, ...extra,
});
const many = (count: number) => Array.from({ length: count }, (_, index) => device(index + 1));
const item = (serial: string, extra: Partial<FarmItem> = {}): FarmItem => ({
  id: serial, device_serial: serial, position: 0, status: 'waiting', session_id: null, error: null,
  verdict: null, verdict_detail: null, started_at: null, ...extra,
});
const batch = (extra: Partial<FarmBatch> = {}): FarmBatch => ({
  id: 'b1', goal: 'open the app', profile: 'flash', max_parallel: 2, record_video: false, status: 'running',
  items: [], counts: {}, verdicts: {}, ...extra,
});

const settle = () => act(async () => { for (let i = 0; i < 5; i += 1) await Promise.resolve(); });
const advance = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
const mount = async () => { const view = render(<PhoneFarmPage />); await settle(); return view; };
const shown = () => [...viewers.open].sort();
const runButton = () => screen.getByRole('button', { name: 'Run task' });
const prompt = () => screen.getByRole('textbox', { name: 'Prompt' });
const checkbox = (index: number) => screen.getByRole('checkbox', { name: new RegExp(`Select Phone ${index} `) });
const click = (name: string | RegExp) => fireEvent.click(screen.getByRole('button', { name }));

beforeEach(() => {
  vi.useFakeTimers();
  localStorage.clear();
  viewers.open.clear();
  viewers.viewOnly = [];
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', ''); };
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open'); };
  api.devices.mockReset().mockResolvedValue({ devices: many(14) });
  api.current.mockReset().mockResolvedValue({ batch: null, server_concurrency_limit: 0 });
  api.create.mockReset().mockResolvedValue(batch());
  api.stop.mockReset().mockResolvedValue(batch({ status: 'stopping' }));
});
afterEach(() => { vi.useRealTimers(); });

describe('Phone Farm logic', () => {
  it('accepts only the offered page sizes', () => {
    // 9 and 12 were offered before: a browser that saved one gets the default.
    expect([null, '', '5', '9', '12', 'abc'].map(parsePageSize)).toEqual([6, 6, 6, 6, 6, 6]);
    expect(parsePageSize('10')).toBe(10);
  });
  it('puts up to four devices in one row and six or more in two rows', () => {
    expect([...PAGE_SIZES]).toEqual([1, 2, 4, 6, 8, 10]);
    expect(PAGE_SIZES.map(pageColumns)).toEqual([1, 2, 4, 3, 4, 5]);
  });
  it('keeps the parallel count between 1, the selection and 20', () => {
    expect([clampParallel(0, 5), clampParallel(9, 5), clampParallel(99, 40), clampParallel(NaN, 3), clampParallel(2.7, 5)])
      .toEqual([1, 5, 20, 1, 2]);
  });
  it('orders by serial and keeps devices of the batch that left', () => {
    const tiles = tileDevices([device(3), device(1)], batch({ items: [item('dev-02'), item('dev-01')] }));
    expect(tiles.map(tile => [tile.serial, tile.listed])).toEqual([['dev-01', true], ['dev-02', false], ['dev-03', true]]);
  });
});

describe('Phone Farm page', () => {
  it('prerenders without reading the saved page size', () => {
    localStorage.setItem('aas.farm.pageSize', '10');
    expect(renderToString(<PhoneFarmPage />)).toContain('No Android device is connected.');
  });

  it('shows six devices by default and streams only the current page, view only', async () => {
    await mount();
    expect(shown()).toEqual(['dev-01', 'dev-02', 'dev-03', 'dev-04', 'dev-05', 'dev-06']);
    expect(viewers.viewOnly.every(Boolean)).toBe(true);
    expect(screen.getByText('Page 1/3')).toBeInTheDocument();
    click(/Next/);
    expect(shown()).toEqual(['dev-07', 'dev-08', 'dev-09', 'dev-10', 'dev-11', 'dev-12']);
  });

  it('changes the page size, remembers it and pulls a page past the end back', async () => {
    const first = await mount();
    click(/Next/);
    click(/Next/);
    fireEvent.change(screen.getByRole('combobox', { name: 'Devices per page' }), { target: { value: '10' } });
    expect(localStorage.getItem('aas.farm.pageSize')).toBe('10');
    expect(screen.getByText('Page 2/2')).toBeInTheDocument();
    expect(shown()).toEqual(['dev-11', 'dev-12', 'dev-13', 'dev-14']);
    expect(document.querySelector<HTMLElement>('.farmGrid')!.style.getPropertyValue('--farm-columns')).toBe('5');
    first.unmount();
    await mount();
    expect(shown()).toHaveLength(10);
  });

  it('pulls the page back when devices are unplugged', async () => {
    await mount();
    click(/Next/);
    click(/Next/);
    api.devices.mockResolvedValue({ devices: many(4) });
    await advance(DEVICE_POLL_MS);
    expect(screen.getByText('Page 1/1')).toBeInTheDocument();
    expect(shown()).toHaveLength(4);
  });

  it('keeps the selection across pages and selects all pages at once', async () => {
    await mount();
    fireEvent.click(checkbox(1));
    click(/Next/);
    fireEvent.click(checkbox(7));
    click(/Previous/);
    expect(checkbox(1)).toBeChecked();
    expect(screen.getByText('Selected 2/14')).toBeInTheDocument();
    click('Select page');
    expect(screen.getByText('Selected 7/14')).toBeInTheDocument();
    click('Select all');
    expect(screen.getByText('Selected 14/14')).toBeInTheDocument();
    click('Clear');
    expect(screen.getByText('Selected 0/14')).toBeInTheDocument();
  });

  it('hides screens one by one or all at once without touching the selection', async () => {
    await mount();
    const tile = screen.getByText('Phone 1').closest('li')!;
    fireEvent.click(within(tile).getByRole('checkbox', { name: 'Show screen' }));
    expect(shown()).not.toContain('dev-01');
    expect(shown()).toHaveLength(5);
    fireEvent.click(screen.getByRole('checkbox', { name: 'Show all screens' }));
    expect(shown()).toEqual([]);
  });

  it('shows offline devices with a reason and does not let them be selected', async () => {
    api.devices.mockResolvedValue({ devices: [device(1), device(2, { state: 'offline' }), device(3, { state: 'unauthorized' })] });
    await mount();
    expect(checkbox(2)).toBeDisabled();
    expect(screen.getAllByText(/Offline: check the connection/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/Unauthorized: allow USB debugging/).length).toBeGreaterThan(0);
    click('Select all');
    expect(screen.getByText('Selected 1/1')).toBeInTheDocument();
    expect(shown()).toEqual(['dev-01']);
  });

  it('locks RUN until there is a prompt and a device', async () => {
    await mount();
    expect(runButton()).toBeDisabled();
    fireEvent.change(prompt(), { target: { value: '   ' } });
    fireEvent.click(checkbox(1));
    expect(runButton()).toBeDisabled();
    fireEvent.change(prompt(), { target: { value: 'test it' } });
    expect(runButton()).toBeEnabled();
    fireEvent.click(checkbox(1));
    expect(runButton()).toBeDisabled();
  });

  it('confirms before sending exactly what was chosen', async () => {
    await mount();
    fireEvent.change(prompt(), { target: { value: '  test it  ' } });
    click('Select page');
    fireEvent.change(screen.getByRole('spinbutton', { name: 'In parallel' }), { target: { value: '5' } });
    expect(screen.getByText(/More than 4 at once/)).toBeInTheDocument();
    click('Pro');
    fireEvent.change(screen.getByRole('combobox', { name: 'Checking' }), { target: { value: 'strict' } });
    fireEvent.click(runButton());
    expect(screen.getByRole('dialog')).toHaveTextContent('6 device(s), 5 in parallel, profile Pro.');
    expect(screen.getByRole('dialog')).toHaveTextContent('cost grows');
    expect(api.create).not.toHaveBeenCalled();
    click('Cancel');
    expect(api.create).not.toHaveBeenCalled();
    fireEvent.click(runButton());
    click('Run');
    await settle();
    expect(api.create).toHaveBeenCalledTimes(1);
    expect(api.create).toHaveBeenCalledWith({
      goal: 'test it', device_serials: ['dev-01', 'dev-02', 'dev-03', 'dev-04', 'dev-05', 'dev-06'],
      max_parallel: 5, profile: 'pro', record_video: false, verification_level: 'strict',
    });
    // The batch it started is running: Run has become Stop.
    expect(screen.queryByRole('button', { name: 'Run task' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Stop batch' })).toBeEnabled();
  });

  it('lets the parallel number go up before devices are selected, and keeps it', async () => {
    await mount();
    const parallel = screen.getByRole('spinbutton', { name: 'In parallel' });
    expect(parallel).toHaveAttribute('max', '20');
    fireEvent.click(checkbox(1));
    fireEvent.change(parallel, { target: { value: '5' } });
    fireEvent.blur(parallel);
    expect(parallel).toHaveValue(5);
    fireEvent.change(parallel, { target: { value: '99' } });
    fireEvent.blur(parallel);
    expect(parallel).toHaveValue(20);
    fireEvent.change(parallel, { target: { value: '' } });
    fireEvent.blur(parallel);
    expect(parallel).toHaveValue(1);
  });

  it('defaults to two in parallel and never asks for more than the selection', async () => {
    await mount();
    fireEvent.change(prompt(), { target: { value: 'go' } });
    fireEvent.click(checkbox(1));
    fireEvent.click(runButton());
    click('Run');
    await settle();
    expect(api.create).toHaveBeenCalledWith({ goal: 'go', device_serials: ['dev-01'], max_parallel: 1, profile: 'flash', record_video: false });
  });

  it('shows a running batch after a reload, with per-device results and links', async () => {
    api.current.mockResolvedValue({
      batch: batch({
        items: [
          item('dev-01', { status: 'completed', session_id: 's-1', started_at: 1, verdict: 'failed', verdict_detail: 'version is 99' }),
          item('dev-02', { status: 'dispatched', session_id: 's-2', started_at: 2 }),
          item('dev-03', { status: 'rejected', session_id: 's-3', error: 'Device is locked.', verdict: 'unverified' }),
          item('dev-99', { status: 'waiting' }),
        ],
        counts: { completed: 1, dispatched: 1, rejected: 1, waiting: 1 }, verdicts: { failed: 1, unverified: 1 },
      }),
      server_concurrency_limit: 1,
    });
    await mount();
    fireEvent.change(prompt(), { target: { value: 'another' } });
    fireEvent.click(checkbox(4));
    // While a batch runs, Stop takes the place of Run, and Ctrl+Enter asks for nothing.
    expect(screen.queryByRole('button', { name: 'Run task' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Stop batch' })).toBeEnabled();
    fireEvent.keyDown(prompt(), { key: 'Enter', ctrlKey: true });
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(screen.getByRole('region', { name: 'Current batch' })).not.toHaveTextContent('open the app');
    // The checkbox already says it: a batch without video adds no words.
    expect(screen.getByRole('region', { name: 'Current batch' })).not.toHaveTextContent(/video/i);
    expect(screen.getByText(/^Selected \d+\/\d+$/).closest('.farmToolbar')).not.toBeNull();
    // The pager follows "Devices per page" in the toolbar.
    const pager = screen.getByRole('navigation', { name: /pages/i });
    expect(pager.closest('.farmToolbar')).not.toBeNull();
    expect(pager.previousElementSibling).toContainElement(screen.getByRole('combobox', { name: 'Devices per page' }));
    expect(screen.getByRole('status')).toHaveTextContent('1 done · 1 not started · 1 running · 1 waiting — 1 not passed · 1 unverified');
    expect(screen.getByText(/at most 1 task/)).toBeInTheDocument();
    const done = screen.getByText('Phone 1').closest('li')!;
    expect(done).toHaveTextContent('Done');
    expect(done).toHaveTextContent('Not passed');
    expect(done).toHaveTextContent('version is 99');
    expect(done).not.toHaveTextContent(/\bPassed\b/);
    expect(within(done).getByRole('link', { name: 'Details' })).toHaveAttribute('href', expect.stringContaining('session=s-1'));
    const rejected = screen.getByText('Phone 3').closest('li')!;
    expect(rejected).toHaveTextContent('Device is locked.');
    expect(within(rejected).queryByRole('link', { name: 'Details' })).toBeNull();
    // A device of the batch that is no longer connected keeps its tile and result.
    click(/Next/);
    click(/Next/);
    expect(screen.getAllByText('dev-99')[0]).toBeInTheDocument();
  });

  it('stops the batch and follows its progress', async () => {
    api.current.mockResolvedValue({ batch: batch({ counts: { dispatched: 2 } }), server_concurrency_limit: 0 });
    await mount();
    fireEvent.change(prompt(), { target: { value: 'next one' } });
    fireEvent.click(checkbox(1));
    click('Stop batch');
    await settle();
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(api.create).not.toHaveBeenCalled();
    expect(api.stop).toHaveBeenCalledWith('b1');
    expect(screen.getByRole('button', { name: 'Stop batch' })).toBeDisabled();
    api.current.mockResolvedValue({ batch: batch({ status: 'cancelled', counts: { cancelled: 2 } }), server_concurrency_limit: 0 });
    await advance(BATCH_POLL_MS);
    expect(screen.getByText('Last batch stopped')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Stop batch' })).toBeNull();
    expect(runButton()).toBeEnabled();
  });

  it('saves video only when the option is ticked, and says so before running', async () => {
    const first = await mount();
    const option = () => screen.getByRole('checkbox', { name: 'Save video' });
    expect(option()).not.toBeChecked();
    fireEvent.change(prompt(), { target: { value: 'go' } });
    fireEvent.click(checkbox(1));
    fireEvent.click(runButton());
    expect(screen.getByRole('dialog')).toHaveTextContent('No screen video is saved');
    click('Cancel');
    fireEvent.click(option());
    fireEvent.click(runButton());
    expect(screen.getByRole('dialog')).toHaveTextContent('A screen video of each device is saved');
    api.create.mockResolvedValue(batch({ record_video: true }));
    click('Run');
    await settle();
    expect(api.create).toHaveBeenCalledWith(expect.objectContaining({ record_video: true }));
    expect(screen.getByRole('region', { name: 'Current batch' })).toHaveTextContent('Saving video');
    // The choice is not remembered: a new visit starts without video.
    first.unmount();
    await mount();
    expect(option()).not.toBeChecked();
  });

  it('shows why a batch could not be created', async () => {
    api.create.mockRejectedValue(new Error('A Phone Farm batch is already running'));
    await mount();
    fireEvent.change(prompt(), { target: { value: 'go' } });
    fireEvent.click(checkbox(1));
    fireEvent.click(runButton());
    click('Run');
    await settle();
    expect(screen.getByRole('alert')).toHaveTextContent('already running');
  });
});
