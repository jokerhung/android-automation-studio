/**
 * Fix for the MSE fallback of @expo/hub-client 1.14.1 (used when WebCodecs is
 * missing, i.e. over plain HTTP on the LAN).
 *
 * Its player trims video older than 30 s with `SourceBuffer.remove(start, t)`.
 * That also drops every later frame that depends on a removed keyframe. It
 * assumes periodic keyframes, but an Android scrcpy stream may send one only
 * when the viewer opens it: the whole buffer goes, all following delta frames
 * are discarded and the picture stays frozen. So: trim only up to a newer
 * keyframe, and ask for one when there is none.
 */

const TIMESCALE = 90_000; // the clock of the player's fMP4 muxer
const BACK_BUFFER_SECONDS = 30;
const FULL_BUFFER_KEEP_SECONDS = 3;
const MIN_TRIM_SECONDS = 0.1;
/** Stay clear of the kept keyframe despite the browser's rounding of times. */
const CUT_MARGIN_SECONDS = 0.001;

type Player = {
  muxer: { baseMediaDecodeTime: number };
  video: { currentTime: number };
  sourceBuffer: {
    updating: boolean;
    buffered: { length: number; start(index: number): number };
    remove(start: number, end: number): void;
  } | null;
  callbacks: { requestKeyframe?: () => void };
  keyframeTimes?: number[];
};

type PlayerPrototype = {
  feed(this: Player, unit: Uint8Array, isKey: boolean, ptsUs: number | null): void;
  pruneBackBuffer(this: Player, force?: boolean): boolean;
  keyframeFixApplied?: boolean;
};

export function applyMseKeyframeFix(player: { prototype: unknown }): void {
  const prototype = player.prototype as PlayerPrototype;
  if (prototype.keyframeFixApplied) return;
  // A library update that renames these must not silently bring the freeze back.
  if (typeof prototype.feed !== 'function' || typeof prototype.pruneBackBuffer !== 'function') {
    throw new Error('Unsupported @expo/hub-client MSE player');
  }
  prototype.keyframeFixApplied = true;

  const feed = prototype.feed;
  prototype.feed = function (unit, isKey, ptsUs) {
    const startsAt = this.muxer.baseMediaDecodeTime;
    feed.call(this, unit, isKey, ptsUs);
    // The clock only advances when the unit became a media segment.
    if (isKey && this.muxer.baseMediaDecodeTime > startsAt) {
      (this.keyframeTimes ??= []).push(startsAt / TIMESCALE);
    }
  };

  prototype.pruneBackBuffer = function (force = false) {
    const buffer = this.sourceBuffer;
    if (!buffer || buffer.updating || buffer.buffered.length === 0) return false;
    const start = buffer.buffered.start(0);
    const keepFrom = this.video.currentTime - (force ? FULL_BUFFER_KEEP_SECONDS : BACK_BUFFER_SECONDS);
    if (keepFrom <= start + MIN_TRIM_SECONDS) return false;
    const newer = (this.keyframeTimes ?? []).filter(time => time > start + MIN_TRIM_SECONDS);
    this.keyframeTimes = newer;
    if (newer.length === 0) {
      this.callbacks.requestKeyframe?.(); // rate limited by the caller
      return false;
    }
    const cut = newer.filter(time => time <= keepFrom).pop();
    if (cut === undefined) return false; // that keyframe is still too recent
    try {
      buffer.remove(start, cut - CUT_MARGIN_SECONDS);
      return true;
    } catch {
      return false;
    }
  };
}
