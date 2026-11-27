'use client';

import {
  DeviceClientProvider,
  DeviceScreen,
  displayScreen,
  useDeviceClientSelector,
  useDeviceScreenClient,
  type ConnectionStatus,
  type DeviceScreenClient,
} from '@expo/hub-client';
import { MsePlayer } from 'hub-client-mse-player';
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import type React from 'react';
import { apiRequest } from '@/lib/api/client';
import { DeviceRail } from './DeviceRail';
import { bodyRatio, saveScreenshot } from './frame';
import { createWheelDrag, isBrowserKey, wheelPixels } from './input';
import { liveMessages } from './messages';
import { applyMseKeyframeFix } from './mse-keyframe-fix';
import './device-live.css';

export type DeviceLiveProps = {
  serial: string;
  /** Uses the proxy route that can never send input, and attaches no handlers. */
  viewOnly?: boolean;
  /** Temporarily locks controls (device busy); the proxy enforces this itself. */
  disabled?: boolean;
  /** Whether physical keyboard input goes to the phone. */
  keyboard?: boolean;
  onKeyboardChange?: (enabled: boolean) => void;
  /** Host clipboard text pasted over the device screen. */
  onPasteText?: (text: string) => void;
  onStatusChange?: (status: ConnectionStatus) => void;
  language?: 'en' | 'vi';
};

type HubStatus = {
  backend: string; state: string; error_code?: string | null; detail?: string | null;
  viewers?: number; max_viewers?: number;
};

/** How often a screen still without video asks whether the server is full. */
export const VIEWER_LIMIT_CHECK_MS = 4_000;

/** A hidden tab disconnects after this long, so the phone stops encoding. */
export const HIDDEN_DISCONNECT_MS = 30_000;

applyMseKeyframeFix(MsePlayer);

const FRAME_KEY = 'aas.device.frame';

function useFramePreference(): [boolean, () => void] {
  const [framed, setFramed] = useState(true);
  useEffect(() => {
    try { setFramed(localStorage.getItem(FRAME_KEY) !== 'off'); } catch { /* storage is optional */ }
  }, []);
  const toggle = useCallback(() => setFramed(value => {
    try { localStorage.setItem(FRAME_KEY, value ? 'off' : 'on'); } catch { /* storage is optional */ }
    return !value;
  }), []);
  return [framed, toggle];
}

const noop = () => {};
const refuse = () => false;

function useSuspendWhenHidden(): boolean {
  const [suspended, setSuspended] = useState(false);
  useEffect(() => {
    let timer: number | undefined;
    const update = () => {
      window.clearTimeout(timer);
      if (document.hidden) timer = window.setTimeout(() => setSuspended(true), HIDDEN_DISCONNECT_MS);
      else setSuspended(false);
    };
    document.addEventListener('visibilitychange', update);
    update();
    return () => { window.clearTimeout(timer); document.removeEventListener('visibilitychange', update); };
  }, []);
  return suspended;
}

async function fetchHubStatus(signal?: AbortSignal): Promise<HubStatus | null> {
  try {
    return await apiRequest<HubStatus>('/api/device-hub-status', signal ? { signal } : {});
  } catch {
    return null;
  }
}

function Surface({ props, onRetry }: { props: DeviceLiveProps; onRetry: () => void }) {
  const { viewOnly = false, disabled = false, keyboard = false, language = 'en' } = props;
  const { onKeyboardChange, onPasteText, onStatusChange } = props;
  const text = liveMessages[language];
  const client = useDeviceScreenClient();
  const pressButton = useDeviceClientSelector(value => value.pressButton);
  const locked = viewOnly || disabled;
  const frameRef = useRef<HTMLDivElement>(null);
  const pointerDown = useRef(false);
  const wheelDrag = useRef<ReturnType<typeof createWheelDrag> | null>(null);
  const { sendTouch, status } = client;
  const [hubError, setHubError] = useState<string | null>(null);

  useEffect(() => { onStatusChange?.(status); }, [status, onStatusChange]);

  useEffect(() => {
    if (status !== 'error') { setHubError(null); return; }
    const controller = new AbortController();
    void fetchHubStatus(controller.signal).then(value => {
      if (!controller.signal.aborted) setHubError(value?.detail ?? null);
    });
    return () => controller.abort();
  }, [status]);

  // The device client retries a refused socket silently, so ask why nothing arrives.
  const [full, setFull] = useState(false);
  useEffect(() => {
    if (status === 'streaming') { setFull(false); return; }
    const controller = new AbortController();
    const timer = window.setInterval(() => {
      void fetchHubStatus(controller.signal).then(value => {
        if (!controller.signal.aborted) setFull((value?.viewers ?? 0) >= (value?.max_viewers ?? Infinity));
      });
    }, VIEWER_LIMIT_CHECK_MS);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [status]);

  const [framed, toggleFrame] = useFramePreference();
  const rootRef = useRef<HTMLDivElement>(null);
  const [fullscreen, setFullscreen] = useState(false);
  useEffect(() => {
    const update = () => setFullscreen(document.fullscreenElement === rootRef.current);
    document.addEventListener('fullscreenchange', update);
    return () => document.removeEventListener('fullscreenchange', update);
  }, []);
  const toggleFullscreen = () => {
    const request = fullscreen ? document.exitFullscreen?.() : rootRef.current?.requestFullscreen?.();
    request?.catch(() => {}); // the browser may refuse; the viewer stays as it is
  };
  const screenshot = () => {
    const media = frameRef.current?.querySelector<HTMLCanvasElement | HTMLVideoElement | HTMLImageElement>(
      '.deviceLiveScreen canvas, .deviceLiveScreen video, .deviceLiveScreen img',
    );
    const stamp = new Date().toISOString().replace(/[:.]/g, '-');
    if (media) void saveScreenshot(media, `${props.serial}-${stamp}.png`);
  };

  // The client may hand out a new sendTouch on re-render; keep one gesture going.
  const sendTouchRef = useRef(sendTouch);
  sendTouchRef.current = sendTouch;

  useEffect(() => {
    const element = frameRef.current;
    if (!element || locked) return;
    const drag = createWheelDrag(sample => sendTouchRef.current(sample));
    wheelDrag.current = drag;
    // Not React's onWheel: it is passive and cannot stop the page from scrolling.
    const onWheel = (event: WheelEvent) => {
      if (event.ctrlKey) return; // browser zoom
      event.preventDefault();
      const box = element.getBoundingClientRect();
      if (pointerDown.current || !box.width || !box.height) return;
      drag.scroll({
        x: (event.clientX - box.left) / box.width,
        y: (event.clientY - box.top) / box.height,
        dx: wheelPixels(event.deltaX, event.deltaMode, box.width) / box.width,
        dy: wheelPixels(event.deltaY, event.deltaMode, box.height) / box.height,
      });
    };
    const release = () => { pointerDown.current = false; };
    element.addEventListener('wheel', onWheel, { passive: false });
    window.addEventListener('pointerup', release);
    window.addEventListener('pointercancel', release);
    return () => {
      element.removeEventListener('wheel', onWheel);
      window.removeEventListener('pointerup', release);
      window.removeEventListener('pointercancel', release);
      drag.finish();
      wheelDrag.current = null;
      pointerDown.current = false;
    };
  }, [locked]);

  const screenClient = useMemo<DeviceScreenClient>(() => {
    if (!locked) return client;
    const readOnly: DeviceScreenClient = { ...client, sendTouch: noop, sendKey: refuse };
    // Optional gestures are removed, not just replaced.
    delete readOnly.sendMultiTouch;
    delete readOnly.sendScroll;
    return readOnly;
  }, [client, locked]);

  // Capture phase: decide before DeviceScreen's own handlers see the key.
  const filterKey = (event: React.KeyboardEvent) => {
    if (!keyboard || isBrowserKey(event)) event.stopPropagation();
  };
  const paste = (event: React.ClipboardEvent) => {
    if (locked || !keyboard) return;
    const value = event.clipboardData.getData('text/plain');
    if (!value) return;
    event.preventDefault();
    onPasteText?.(value);
  };

  const size = displayScreen(client.screen);
  const ratio = size && size.width > 0 && size.height > 0 ? size.width / size.height : 9 / 19.5;
  const loading = status === 'connecting' || status === 'idle';

  return (
    <div ref={rootRef} className="deviceLive" data-status={status} data-framed={framed}>
      <div className="deviceLiveStage" data-rail={!viewOnly}>
        <div
          className="deviceLiveBody"
          data-landscape={ratio > 1}
          style={{ '--body-ratio': framed ? bodyRatio(ratio) : ratio } as CSSProperties}
        >
          <div className="deviceLiveShell" aria-hidden>
            <span className="deviceLiveKey deviceLiveKeyPower" />
            <span className="deviceLiveKey deviceLiveKeyVolume" />
          </div>
          {/* Exactly the screen: touch and wheel positions are fractions of this box. */}
          <div
            ref={frameRef}
            className="deviceLiveFrame"
            role="group"
            aria-label={text.screen}
            onKeyDownCapture={filterKey}
            onKeyUpCapture={filterKey}
            onPaste={paste}
            onPointerDownCapture={() => {
              if (locked) return;
              wheelDrag.current?.finish();
              pointerDown.current = true;
              onKeyboardChange?.(true);
            }}
          >
            <div className="deviceLiveScreen" inert={locked}>
              <DeviceScreen client={screenClient} />
            </div>
            {loading && !full && <p className="deviceLiveOverlay" role="status">{text.connecting}</p>}
            {full && status !== 'streaming' && (
              <div className="deviceLiveOverlay" role="alert">
                <p>{text.tooMany}</p>
                <code>too_many_viewers</code>
                <button type="button" onClick={onRetry}>{text.retry}</button>
              </div>
            )}
            {status === 'reconnecting' && <p className="deviceLiveBadge" role="status">{text.reconnecting}</p>}
            {status === 'error' && !full && (
              <div className="deviceLiveOverlay" role="alert">
                <p>{hubError ?? client.error ?? text.failed}</p>
                <button type="button" onClick={onRetry}>{text.retry}</button>
              </div>
            )}
          </div>
        </div>
        {!viewOnly && (
          <DeviceRail
            language={language}
            inputDisabled={disabled}
            streaming={status === 'streaming'}
            framed={framed}
            fullscreen={fullscreen}
            onPress={pressButton}
            onScreenshot={screenshot}
            onToggleFrame={toggleFrame}
            onToggleFullscreen={toggleFullscreen}
          />
        )}
      </div>
    </div>
  );
}

export default function HubViewer(props: DeviceLiveProps) {
  const { serial, viewOnly = false, language = 'en' } = props;
  const text = liveMessages[language];
  const suspended = useSuspendWhenHidden();
  const [attempt, setAttempt] = useState(0);
  const [unavailable, setUnavailable] = useState<HubStatus | null>(null);
  // Which attempt the hub status was read for; a retry waits for its own check.
  const [checkedAttempt, setCheckedAttempt] = useState(-1);

  useEffect(() => {
    const controller = new AbortController();
    void fetchHubStatus(controller.signal).then(value => {
      if (controller.signal.aborted) return;
      setUnavailable(value?.state === 'unavailable' ? value : null);
      setCheckedAttempt(attempt);
    });
    return () => controller.abort();
  }, [attempt]);

  const retry = useCallback(() => setAttempt(value => value + 1), []);
  const prefix = viewOnly ? '/api/device-hub-view' : '/api/device-hub';

  if (unavailable) {
    return (
      <div className="deviceLive">
        <div className="deviceLiveMessage" role="alert">
          <p>{unavailable.detail ?? text.failed}</p>
          {unavailable.error_code && <code>{unavailable.error_code}</code>}
          <button type="button" onClick={retry}>{text.retry}</button>
        </div>
      </div>
    );
  }
  if (checkedAttempt !== attempt || suspended) {
    return (
      <div className="deviceLive">
        <p className="deviceLiveMessage" role="status">{suspended ? text.paused : text.connecting}</p>
      </div>
    );
  }
  return (
    // A new key closes the old connection before the next one opens.
    <DeviceClientProvider
      key={`${prefix}:${serial}:${attempt}`}
      platform="android"
      options={{
        baseUrl: `${window.location.origin}${prefix}/vendor/serve-emu`,
        device: serial,
        streamMode: 'h264',
      }}
    >
      <Surface props={props} onRetry={retry} />
    </DeviceClientProvider>
  );
}
