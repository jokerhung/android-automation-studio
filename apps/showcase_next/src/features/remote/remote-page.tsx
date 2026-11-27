'use client';
import type { ConnectionStatus } from '@expo/hub-client';
import { useCallback, useEffect, useState } from 'react';
import { DeviceLiveView } from '@/features/device-live/DeviceLiveView';
import { ApiError } from '@/lib/api/client';
import { remoteApi } from './api';
import type { DeviceInfo, RemoteState } from './types';

const STORAGE_KEY = 'aas.remote.device';

/** A missing Accessibility Helper is deliberately not reported on this page. */
const isUnicodeInputError = (reason: unknown) =>
  reason instanceof ApiError && (reason.payload as { code?: unknown } | null)?.code === 'unicode_input_unavailable';

const readSavedDevice = () => { try { return localStorage.getItem(STORAGE_KEY) || ''; } catch { return ''; } };

export function RemotePage() {
  const [devices, setDevices] = useState<DeviceInfo[]>([]);
  // Empty on the first render so the prerendered HTML matches; restored below.
  const [serial, setSerial] = useState('');
  const [state, setState] = useState<RemoteState | null>(null);
  const [keyboard, setKeyboard] = useState(false);
  const [stream, setStream] = useState<ConnectionStatus>('idle');
  const [error, setError] = useState('');

  useEffect(() => { setSerial(readSavedDevice()); }, []);

  const refresh = useCallback(async () => {
    try {
      const result = await remoteApi.devices();
      setDevices(result.devices);
      if (serial && !result.devices.some(device => device.serial === serial)) {
        setSerial('');
        localStorage.removeItem(STORAGE_KEY);
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Unable to load devices');
    }
  }, [serial]);

  useEffect(() => {
    void refresh();
    const id = window.setInterval(() => { if (!document.hidden) void refresh(); }, 5000);
    return () => window.clearInterval(id);
  }, [refresh]);

  useEffect(() => {
    setState(null);
    setKeyboard(false);
    setStream('idle');
    setError('');
    if (!serial) return;
    try { localStorage.setItem(STORAGE_KEY, serial); } catch { /* storage is optional */ }
    const controller = new AbortController();
    const poll = async () => {
      try {
        const next = await remoteApi.state(serial, controller.signal);
        if (!controller.signal.aborted) setState(next);
      } catch { /* the next poll retries */ }
    };
    void poll();
    const id = window.setInterval(() => void poll(), 1000);
    return () => { controller.abort(); window.clearInterval(id); };
  }, [serial]);

  const selected = devices.find(device => device.serial === serial);
  const busy = Boolean(selected?.is_busy) || state?.reason === 'busy';
  // Only a display aid: the proxy enforces the same rules on every message.
  const locked = busy || state?.controllable === false;

  const pasteText = useCallback(async (value: string) => {
    try {
      await remoteApi.text({ device_serial: serial, text: value });
      setError('');
    } catch (reason) {
      if (isUnicodeInputError(reason)) return;
      setError(reason instanceof Error ? reason.message : 'Paste failed');
    }
  }, [serial]);

  return (
    <main className="remotePage">
      <header className="remoteHeader">
        <div className="remoteTitle">
          <span className="eyebrow">REMOTE PHONE</span>
          <div className="remoteTitleRow">
            <h1>Remote Phone</h1>
            <select aria-label="Device" value={serial} onChange={event => setSerial(event.target.value)}>
              <option value="">Select device</option>
              {devices.map(device => (
                <option key={device.serial} value={device.serial} disabled={device.state !== 'device' || device.is_busy}>
                  {device.model || device.serial} · {device.serial} · {device.is_busy ? 'busy' : device.state}
                </option>
              ))}
            </select>
          </div>
        </div>
      </header>
      {error && <div role="alert" className="remoteError">{error}</div>}
      {busy && <div className="remoteBusy">Device is busy with ARTEMIS task {selected?.busy_session_id || ''} — view only.</div>}
      <section className="remoteLayout">
        <div className="remoteStage">
          {serial
            ? <DeviceLiveView serial={serial} disabled={locked} keyboard={keyboard && !locked}
                onKeyboardChange={setKeyboard} onPasteText={value => void pasteText(value)} onStatusChange={setStream} />
            : <p>Select a device to view its screen.</p>}
        </div>
        <aside className="remoteStatus">
          <h2>Status</h2>
          <p>{selected?.model || selected?.serial || 'No device selected'}</p>
          <p>{state?.state || selected?.state || 'disconnected'}{serial ? ` · ${stream}` : ''}</p>
          <button type="button" aria-pressed={keyboard} onClick={() => setKeyboard(value => !value)} disabled={!serial || locked}>
            {keyboard && !locked ? 'Keyboard capture on' : 'Enable keyboard capture'}
          </button>
        </aside>
      </section>
      <p className="remoteHint">Click = tap · Press and hold = long press · Drag = swipe · Wheel = scroll · Ctrl/⌘+V = paste (overwrites the phone clipboard)</p>
    </main>
  );
}
