import { act, fireEvent, render, screen } from '@testing-library/react';
import { renderToString } from 'react-dom/server';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { RemotePage } from '@/features/remote/remote-page';
import { ApiError } from '@/lib/api/client';

const api = vi.hoisted(() => ({ devices: vi.fn(), state: vi.fn(), text: vi.fn() }));
vi.mock('@/features/remote/api', () => ({ remoteApi: api }));
vi.mock('@/features/device-live/DeviceLiveView', () => ({
  DeviceLiveView: ({ serial, disabled, keyboard, onPasteText }: { serial: string; disabled?: boolean; keyboard?: boolean; onPasteText?: (value: string) => void }) => (
    <button type="button" data-testid="live" data-serial={serial} data-disabled={String(Boolean(disabled))} data-keyboard={String(Boolean(keyboard))} onClick={() => onPasteText?.('dán')}>live</button>
  ),
}));

const device = { serial: 'abc', model: 'Pixel', state: 'device', is_busy: false, controllable: true };
const settle = () => act(async () => { await Promise.resolve(); await Promise.resolve(); });

beforeEach(() => {
  localStorage.clear();
  api.devices.mockReset().mockResolvedValue({ devices: [device] });
  api.state.mockReset().mockResolvedValue({ serial: 'abc', state: 'device', controllable: true, reason: null });
  api.text.mockReset().mockResolvedValue({ ok: true, mode: 'clipboard' });
});

describe('Remote Phone page', () => {
  it('prerenders without the saved device so hydration matches', () => {
    localStorage.setItem('aas.remote.device', 'abc');
    expect(renderToString(<RemotePage />)).toContain('Select a device to view its screen.');
  });

  it('restores the saved device and keeps it saved', async () => {
    localStorage.setItem('aas.remote.device', 'abc');
    render(<RemotePage />);
    await settle();
    expect(screen.getByTestId('live')).toHaveAttribute('data-serial', 'abc');
    expect(localStorage.getItem('aas.remote.device')).toBe('abc');
  });

  it('sends pasted text to the paste endpoint and shows its failure', async () => {
    render(<RemotePage />);
    await settle();
    fireEvent.change(screen.getByRole('combobox', { name: 'Device' }), { target: { value: 'abc' } });
    await settle();
    fireEvent.click(screen.getByTestId('live'));
    expect(api.text).toHaveBeenCalledWith({ device_serial: 'abc', text: 'dán' });
    api.text.mockRejectedValueOnce(new Error('helper missing'));
    fireEvent.click(screen.getByTestId('live'));
    await settle();
    expect(screen.getByRole('alert')).toHaveTextContent('helper missing');
  });

  it('locks the viewer while the device is busy', async () => {
    api.state.mockResolvedValue({ serial: 'abc', state: 'device', controllable: false, reason: 'busy' });
    localStorage.setItem('aas.remote.device', 'abc');
    render(<RemotePage />);
    await settle();
    expect(screen.getByTestId('live')).toHaveAttribute('data-disabled', 'true');
    expect(screen.getByText(/view only/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Enable keyboard capture' })).toBeDisabled();
  });

  it('shows no notice when the Unicode helper is missing', async () => {
    api.state.mockResolvedValue({ serial: 'abc', state: 'device', controllable: true, text_input_error: 'unicode_input_unavailable' });
    api.text.mockRejectedValue(new ApiError(503, 'Accessibility Helper missing', { code: 'unicode_input_unavailable' }, '/api/remote/text'));
    localStorage.setItem('aas.remote.device', 'abc');
    render(<RemotePage />);
    await settle();
    fireEvent.click(screen.getByTestId('live'));
    await settle();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
