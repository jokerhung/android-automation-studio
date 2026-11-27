import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { bodyRatio } from '@/features/device-live/frame';
import HubViewer, { HIDDEN_DISCONNECT_MS, VIEWER_LIMIT_CHECK_MS } from '@/features/device-live/HubViewer';
import { createWheelDrag, isBrowserKey, WHEEL_IDLE_MS } from '@/features/device-live/input';

const hub = vi.hoisted(() => ({
  client: {} as Record<string, unknown>,
  screenProps: null as null | Record<string, unknown>,
  providers: [] as Array<{ baseUrl: string; device: string }>,
  open: new Set<string>(),
  keys: [] as string[],
  status: { backend: 'hub', state: 'stopped' } as Record<string, unknown>,
}));

vi.mock('@/lib/api/client', () => ({ apiRequest: vi.fn(async () => hub.status) }));
vi.mock('@expo/hub-client', async () => {
  const { useEffect } = await import('react');
  return {
    DeviceClientProvider: ({ options, children }: { options: { baseUrl: string; device: string }; children: React.ReactNode }) => {
      useEffect(() => {
        const id = `${options.baseUrl}|${options.device}`;
        hub.providers.push(options);
        hub.open.add(id);
        return () => { hub.open.delete(id); };
      }, []); // eslint-disable-line react-hooks/exhaustive-deps
      return <>{children}</>;
    },
    DeviceScreen: ({ client }: { client: Record<string, unknown> }) => {
      hub.screenProps = client;
      return <div data-testid="surface" tabIndex={0} onKeyDown={event => hub.keys.push(event.key)} />;
    },
    displayScreen: (value: unknown) => value,
    useDeviceScreenClient: () => hub.client,
    useDeviceClientSelector: (select: (value: unknown) => unknown) => select(hub.client),
  };
});

const makeClient = (status = 'streaming') => ({
  status,
  error: null,
  screen: { width: 1080, height: 2400 },
  sendTouch: vi.fn(),
  sendMultiTouch: vi.fn(),
  sendKey: vi.fn(() => true),
  pressButton: vi.fn(),
});

const mount = async (ui: React.ReactElement) => {
  const view = render(ui);
  await act(async () => { await Promise.resolve(); });
  return view;
};

beforeEach(() => {
  hub.client = makeClient();
  hub.screenProps = null;
  hub.providers = [];
  hub.open.clear();
  hub.keys = [];
  hub.status = { backend: 'hub', state: 'stopped' };
});
afterEach(() => { vi.useRealTimers(); });

describe('HubViewer', () => {
  it('connects through the control proxy and sends hardware buttons', async () => {
    await mount(<HubViewer serial="abc" />);
    expect(hub.providers[0]).toMatchObject({ device: 'abc', baseUrl: `${window.location.origin}/api/device-hub/vendor/serve-emu` });
    expect(hub.providers[0]).not.toHaveProperty('token');
    fireEvent.click(screen.getByRole('button', { name: 'Home' }));
    expect(hub.client.pressButton).toHaveBeenCalledWith('home');
  });

  it('says why a screen stays empty when the server has no viewer slot left', async () => {
    vi.useFakeTimers();
    hub.client = makeClient('connecting');
    hub.status = { backend: 'hub', state: 'ready', viewers: 12, max_viewers: 12 };
    await mount(<HubViewer serial="abc" viewOnly />);
    expect(screen.queryByText('too_many_viewers')).toBeNull();
    await act(async () => { await vi.advanceTimersByTimeAsync(VIEWER_LIMIT_CHECK_MS); });
    expect(screen.getByText('too_many_viewers')).toBeInTheDocument();
    const attempts = hub.providers.length;
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Retry' })); });
    expect(hub.providers.length).toBeGreaterThan(attempts);
  });

  it('keeps showing "connecting" while viewer slots are free', async () => {
    vi.useFakeTimers();
    hub.client = makeClient('connecting');
    hub.status = { backend: 'hub', state: 'ready', viewers: 3, max_viewers: 12 };
    await mount(<HubViewer serial="abc" viewOnly />);
    await act(async () => { await vi.advanceTimersByTimeAsync(VIEWER_LIMIT_CHECK_MS * 2); });
    expect(screen.queryByText('too_many_viewers')).toBeNull();
    expect(screen.getByRole('status')).toHaveTextContent('Connecting');
  });

  it('view only uses the input-less route and attaches no input handlers', async () => {
    const onPasteText = vi.fn();
    const onKeyboardChange = vi.fn();
    await mount(<HubViewer serial="abc" viewOnly keyboard onPasteText={onPasteText} onKeyboardChange={onKeyboardChange} />);
    expect(hub.providers[0]!.baseUrl).toContain('/api/device-hub-view/');
    expect(screen.queryByRole('toolbar')).toBeNull();
    const client = hub.screenProps as unknown as ReturnType<typeof makeClient>;
    client.sendTouch({});
    expect(client.sendKey()).toBe(false);
    expect(client).not.toHaveProperty('sendMultiTouch');
    expect((hub.client as ReturnType<typeof makeClient>).sendTouch).not.toHaveBeenCalled();
    const group = screen.getByRole('group', { name: 'Remote phone screen' });
    fireEvent.paste(group, { clipboardData: { getData: () => 'x' } });
    fireEvent.pointerDown(group);
    expect(onPasteText).not.toHaveBeenCalled();
    expect(onKeyboardChange).not.toHaveBeenCalled();
  });

  it('locks controls while the device is busy without reconnecting', async () => {
    const view = await mount(<HubViewer serial="abc" />);
    view.rerender(<HubViewer serial="abc" disabled />);
    expect(screen.getByRole('button', { name: 'Back' })).toBeDisabled();
    expect((hub.screenProps as unknown as ReturnType<typeof makeClient>).sendKey()).toBe(false);
    expect(hub.providers).toHaveLength(1);
  });

  it('sends keys only while capture is on and keeps browser shortcuts', async () => {
    const view = await mount(<HubViewer serial="abc" />);
    fireEvent.keyDown(screen.getByTestId('surface'), { key: 'a' });
    expect(hub.keys).toEqual([]);
    view.rerender(<HubViewer serial="abc" keyboard />);
    const surface = screen.getByTestId('surface');
    fireEvent.keyDown(surface, { key: 'a' });
    fireEvent.keyDown(surface, { key: 'v', ctrlKey: true });
    fireEvent.keyDown(surface, { key: 'v', metaKey: true });
    fireEvent.keyDown(surface, { key: 'F5' });
    fireEvent.keyDown(surface, { key: '@', ctrlKey: true, altKey: true });
    expect(hub.keys).toEqual(['a', '@']);
  });

  it('forwards host paste to the caller', async () => {
    const onPasteText = vi.fn();
    await mount(<HubViewer serial="abc" keyboard onPasteText={onPasteText} />);
    fireEvent.paste(screen.getByTestId('surface'), { clipboardData: { getData: () => 'Tiếng Việt' } });
    expect(onPasteText).toHaveBeenCalledWith('Tiếng Việt');
  });

  it.each([
    ['connecting', 'Connecting to the device screen…'],
    ['reconnecting', 'Reconnecting…'],
    ['error', 'The live screen could not be shown.'],
  ])('shows the %s state', async (status, message) => {
    hub.client = makeClient(status);
    await mount(<HubViewer serial="abc" />);
    expect(screen.getByText(message)).toBeInTheDocument();
  });

  it('retries with a fresh connection', async () => {
    hub.client = makeClient('error');
    await mount(<HubViewer serial="abc" />);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Retry' })); });
    expect(hub.providers).toHaveLength(2);
    expect(hub.open.size).toBe(1);
  });

  it('explains why the hub is unavailable instead of connecting', async () => {
    hub.status = { backend: 'hub', state: 'unavailable', error_code: 'node_missing', detail: 'Node.js 20.9.0 or newer is required.' };
    await mount(<HubViewer serial="abc" />);
    expect(screen.getByRole('alert')).toHaveTextContent('Node.js 20.9.0 or newer is required.');
    expect(screen.getByText('node_missing')).toBeInTheDocument();
    expect(hub.providers).toHaveLength(0);
  });

  it('closes the old connection when the device changes and on unmount', async () => {
    const view = await mount(<HubViewer serial="one" />);
    await act(async () => { view.rerender(<HubViewer serial="two" />); });
    expect([...hub.open]).toEqual([expect.stringContaining('|two')]);
    view.unmount();
    expect(hub.open.size).toBe(0);
  });

  it('disconnects a tab that stays hidden and reconnects when shown', async () => {
    vi.useFakeTimers();
    let hidden = false;
    const spy = vi.spyOn(document, 'hidden', 'get').mockImplementation(() => hidden);
    await mount(<HubViewer serial="abc" />);
    expect(hub.open.size).toBe(1);
    hidden = true;
    await act(async () => { document.dispatchEvent(new Event('visibilitychange')); vi.advanceTimersByTime(HIDDEN_DISCONNECT_MS + 1); });
    expect(hub.open.size).toBe(0);
    hidden = false;
    await act(async () => { document.dispatchEvent(new Event('visibilitychange')); });
    expect(hub.open.size).toBe(1);
    spy.mockRestore();
  });
});

describe('phone view', () => {
  it('lays the controls out as a vertical rail beside the phone', async () => {
    await mount(<HubViewer serial="abc" />);
    const rail = screen.getByRole('toolbar', { name: 'Phone buttons' });
    expect(rail).toHaveAttribute('aria-orientation', 'vertical');
    expect([...rail.querySelectorAll('button')].map(button => button.getAttribute('aria-label'))).toEqual([
      'Home', 'Back', 'Recents', 'Power', 'Save screenshot', 'Phone frame', 'Full screen',
    ]);
  });

  it('keeps the viewing buttons usable while the device is locked', async () => {
    await mount(<HubViewer serial="abc" disabled />);
    for (const name of ['Home', 'Back', 'Recents', 'Power']) expect(screen.getByRole('button', { name })).toBeDisabled();
    for (const name of ['Save screenshot', 'Phone frame', 'Full screen']) expect(screen.getByRole('button', { name })).toBeEnabled();
  });

  it('remembers whether the phone frame is shown', async () => {
    localStorage.removeItem('aas.device.frame');
    const view = await mount(<HubViewer serial="abc" />);
    const button = screen.getByRole('button', { name: 'Phone frame' });
    expect(button).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(button);
    expect(view.container.querySelector('.deviceLive')).toHaveAttribute('data-framed', 'false');
    expect(localStorage.getItem('aas.device.frame')).toBe('off');
    view.unmount();
    await mount(<HubViewer serial="abc" />);
    expect(screen.getByRole('button', { name: 'Phone frame' })).toHaveAttribute('aria-pressed', 'false');
    localStorage.removeItem('aas.device.frame');
  });

  it('keeps an even bezel in portrait and landscape', () => {
    expect(bodyRatio(0.5)).toBeCloseTo(1.09 / 2.09);
    expect(bodyRatio(2)).toBeCloseTo(2.09 / 1.09);
  });
});

describe('isBrowserKey', () => {
  const key = (value: string, extra = {}) => ({ key: value, ctrlKey: false, metaKey: false, altKey: false, ...extra });
  it('keeps shortcuts but lets AltGr characters through', () => {
    expect(isBrowserKey(key('r', { ctrlKey: true }))).toBe(true);
    expect(isBrowserKey(key('a'))).toBe(false);
    expect(isBrowserKey(key('Backspace'))).toBe(false);
    expect(isBrowserKey(key('€', { ctrlKey: true, altKey: true }))).toBe(false);
  });
});

describe('wheel drag', () => {
  function harness() {
    const sent: Array<{ phase: string; x: number; y: number }> = [];
    let frames: Array<() => void> = [];
    let idle: (() => void) | null = null;
    let idleMs = 0;
    const drag = createWheelDrag(sample => sent.push(sample as never), {
      frame: run => { frames.push(run); return frames.length; },
      cancelFrame: () => { frames = []; },
      later: (run, ms) => { idle = run; idleMs = ms; return 1; },
      cancelLater: () => { idle = null; },
    });
    return {
      drag, sent,
      paint: () => { const queued = frames; frames = []; queued.forEach(run => run()); },
      rest: () => idle?.(),
      idleMs: () => idleMs,
    };
  }

  it('drags against the wheel, coalesced per frame, and lifts when it rests', () => {
    const { drag, sent, paint, rest, idleMs } = harness();
    drag.scroll({ x: 0.5, y: 0.5, dx: 0, dy: 0.05 });
    drag.scroll({ x: 0.5, y: 0.5, dx: 0, dy: 0.05 });
    paint();
    rest();
    expect(idleMs()).toBe(WHEEL_IDLE_MS);
    expect(sent.map(sample => sample.phase)).toEqual(['begin', 'move', 'end']);
    expect(sent[1]!.y).toBeCloseTo(0.4);
    expect(sent[2]!.y).toBeCloseTo(0.4);
  });

  it('starts a new gesture at the edge instead of leaving the screen', () => {
    const { drag, sent, paint } = harness();
    for (let i = 0; i < 12; i += 1) { drag.scroll({ x: 0.5, y: 0.5, dx: 0, dy: 0.1 }); paint(); }
    drag.finish();
    const phases = sent.map(sample => sample.phase);
    expect(phases.filter(phase => phase === 'begin').length).toBeGreaterThan(1);
    expect(phases.filter(phase => phase === 'begin')).toHaveLength(phases.filter(phase => phase === 'end').length);
    expect(sent.every(sample => sample.y >= 0 && sample.y <= 1)).toBe(true);
    let down = false;
    for (const sample of sent) {
      if (sample.phase === 'begin') { expect(down).toBe(false); down = true; }
      else { expect(down).toBe(true); if (sample.phase === 'end') down = false; }
    }
  });

  it('does nothing when finished without a gesture', () => {
    const { drag, sent } = harness();
    drag.finish();
    expect(sent).toEqual([]);
  });
});
