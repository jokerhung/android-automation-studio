import { MsePlayer } from 'hub-client-mse-player';
import { describe, expect, it, vi } from 'vitest';
import { applyMseKeyframeFix } from '@/features/device-live/mse-keyframe-fix';

applyMseKeyframeFix(MsePlayer);

const proto = MsePlayer.prototype as {
  feed(unit: Uint8Array, isKey: boolean, ptsUs: number): void;
  pruneBackBuffer(force?: boolean): boolean;
};

/** The parts of a player that the two patched methods and the library's feed touch. */
function player(currentTime: number, bufferedFrom = 0) {
  const muxer = {
    ready: true,
    baseMediaDecodeTime: 0,
    append: () => { muxer.baseMediaDecodeTime += 90_000; return { segment: new Uint8Array(1) }; },
  };
  return {
    muxer,
    destroyed: false,
    queue: [] as Uint8Array[],
    pump: () => {},
    setupSourceBuffer: () => {},
    video: { currentTime },
    sourceBuffer: { updating: false, buffered: { length: 1, start: () => bufferedFrom }, remove: vi.fn() },
    callbacks: { requestKeyframe: vi.fn() },
  };
}

/** Feeds one-second units; those listed in `keys` are keyframes (unit n starts at second n). */
function feed(target: ReturnType<typeof player>, seconds: number, keys: number[]) {
  for (let second = 0; second < seconds; second += 1) {
    proto.feed.call(target, new Uint8Array(1), keys.includes(second), second * 1e6);
  }
}

describe('MSE back-buffer trimming', () => {
  it('keeps the only keyframe and asks for a new one', () => {
    const target = player(40);
    feed(target, 40, [0]);
    expect(proto.pruneBackBuffer.call(target)).toBe(false);
    expect(target.sourceBuffer.remove).not.toHaveBeenCalled();
    expect(target.callbacks.requestKeyframe).toHaveBeenCalled();
  });

  it('waits, without asking again, while the newer keyframe is still recent', () => {
    const target = player(40);
    feed(target, 40, [0, 35]);
    expect(proto.pruneBackBuffer.call(target)).toBe(false);
    expect(target.sourceBuffer.remove).not.toHaveBeenCalled();
    expect(target.callbacks.requestKeyframe).not.toHaveBeenCalled();
  });

  it('trims only up to the latest keyframe older than the kept window', () => {
    const target = player(70);
    feed(target, 70, [0, 20, 35, 55]);
    expect(proto.pruneBackBuffer.call(target)).toBe(true);
    const [from, to] = target.sourceBuffer.remove.mock.calls[0] as [number, number];
    expect(from).toBe(0);
    expect(to).toBeLessThan(35);
    expect(to).toBeGreaterThan(34.99);
  });

  it('leaves a short buffer alone', () => {
    const target = player(20);
    feed(target, 20, [0]);
    expect(proto.pruneBackBuffer.call(target)).toBe(false);
    expect(target.callbacks.requestKeyframe).not.toHaveBeenCalled();
  });

  it('refuses a player whose internals changed', () => {
    expect(() => applyMseKeyframeFix({ prototype: {} })).toThrow('Unsupported');
  });
});
