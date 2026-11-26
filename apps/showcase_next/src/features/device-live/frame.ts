/** Bezel plus metal rim, as a fraction of the screen's short side. */
export const BEZEL = 0.045;

/**
 * Width / height of the whole phone body around a screen of `screenRatio`.
 * The bezel is the same thickness on all sides, so the body is not simply the
 * screen's ratio scaled up.
 */
export function bodyRatio(screenRatio: number): number {
  const width = Math.max(screenRatio, 1);
  const height = Math.max(1 / screenRatio, 1);
  return (width + 2 * BEZEL) / (height + 2 * BEZEL);
}

/** Save what the viewer currently shows, at the stream's resolution. */
export async function saveScreenshot(media: HTMLCanvasElement | HTMLVideoElement | HTMLImageElement, name: string): Promise<boolean> {
  const [width, height] = media instanceof HTMLVideoElement
    ? [media.videoWidth, media.videoHeight]
    : media instanceof HTMLImageElement
      ? [media.naturalWidth, media.naturalHeight]
      : [media.width, media.height];
  if (!width || !height) return false;
  const copy = document.createElement('canvas');
  copy.width = width;
  copy.height = height;
  const context = copy.getContext('2d');
  if (!context) return false;
  context.drawImage(media, 0, 0, width, height);
  const blob = await new Promise<Blob | null>(resolve => copy.toBlob(resolve, 'image/png'));
  if (!blob) return false;
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
  return true;
}
