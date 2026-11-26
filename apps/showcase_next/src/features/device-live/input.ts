import type { DeviceClient } from '@expo/hub-client';

type KeyLike = { key: string; ctrlKey: boolean; metaKey: boolean; altKey: boolean };

/**
 * Keys that must stay in the browser. hub-client turns Ctrl+V into the letter
 * "v" and cancels the event, so the browser would never fire `paste`.
 * AltGr (reported as Ctrl+Alt) still types characters on the device.
 */
export function isBrowserKey(event: KeyLike): boolean {
  if (event.key === 'F5' || event.key === 'F11' || event.key === 'F12') return true;
  return (event.ctrlKey || event.metaKey) && !event.altKey;
}

type SendTouch = DeviceClient['sendTouch'];
type Wheel = { x: number; y: number; dx: number; dy: number };
type Timers = {
  frame: (run: () => void) => number;
  cancelFrame: (id: number) => void;
  later: (run: () => void, ms: number) => number;
  cancelLater: (id: number) => void;
};

/** Pause after the last wheel event before lifting; resting first avoids a fling. */
export const WHEEL_IDLE_MS = 120;
const EDGE = 0.03;

const browserTimers: Timers = {
  frame: run => window.requestAnimationFrame(run),
  cancelFrame: id => window.cancelAnimationFrame(id),
  later: (run, ms) => window.setTimeout(run, ms),
  cancelLater: id => window.clearTimeout(id),
};

const clamp = (value: number) => Math.min(1 - EDGE, Math.max(EDGE, value));

/**
 * Android's hub client has no scroll message, so the wheel becomes a drag: one
 * gesture at a time, at most one move per animation frame, lifted when the wheel
 * rests or the finger nears an edge. All values are fractions of the screen.
 */
export function createWheelDrag(sendTouch: SendTouch, timers: Timers = browserTimers) {
  let finger: { x: number; y: number } | null = null;
  let target: { x: number; y: number } | null = null;
  let frame: number | null = null;
  let idle: number | null = null;

  const flush = () => {
    frame = null;
    if (!finger || !target) return;
    const next = target;
    target = null;
    finger = next;
    sendTouch({ phase: 'move', ...next });
  };

  const finish = () => {
    if (frame !== null) timers.cancelFrame(frame);
    if (idle !== null) timers.cancelLater(idle);
    flush();
    idle = null;
    if (!finger) return;
    sendTouch({ phase: 'end', ...finger });
    finger = null;
  };

  const scroll = ({ x, y, dx, dy }: Wheel) => {
    let from = target ?? finger;
    // Content follows the finger, so the finger moves against the wheel delta.
    let next = from && { x: from.x - dx, y: from.y - dy };
    if (next && (next.x < EDGE || next.x > 1 - EDGE || next.y < EDGE || next.y > 1 - EDGE)) {
      finish();
      from = null;
      next = null;
    }
    if (!from || !next) {
      finger = { x: clamp(x), y: clamp(y) };
      sendTouch({ phase: 'begin', ...finger });
      next = { x: finger.x - dx, y: finger.y - dy };
    }
    target = { x: clamp(next.x), y: clamp(next.y) };
    if (frame === null) frame = timers.frame(flush);
    if (idle !== null) timers.cancelLater(idle);
    idle = timers.later(finish, WHEEL_IDLE_MS);
  };

  return { scroll, finish };
}

/** Wheel delta as pixels; `size` is the rendered length of that axis. */
export function wheelPixels(delta: number, mode: number, size: number): number {
  if (mode === 1) return delta * 16;
  if (mode === 2) return delta * size;
  return delta;
}
