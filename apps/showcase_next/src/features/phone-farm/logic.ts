import type { FarmBatch, FarmDevice, FarmItem } from './types';

/** Every option stays within the server's cap of 12 live screens. */
export const PAGE_SIZES = [1, 2, 4, 6, 8, 10] as const;
export const DEFAULT_PAGE_SIZE = 6;
export const PAGE_SIZE_KEY = 'aas.farm.pageSize';
export const DEFAULT_PARALLEL = 2;
export const MAX_PARALLEL = 20;
/** Above this the page warns: heavier loads have not been measured long enough. */
export const PARALLEL_WARNING_ABOVE = 4;
export const MAX_BATCH_DEVICES = 50;

export const parsePageSize = (value: string | null): number =>
  PAGE_SIZES.find(size => String(size) === value) ?? DEFAULT_PAGE_SIZE;

/** Up to 4 devices share one row; 6, 8 and 10 fill two rows. */
export const pageColumns = (size: number): number => (size > 4 ? Math.ceil(size / 2) : size);

export const pageCount = (total: number, size: number): number => Math.max(1, Math.ceil(total / size));

export const clampParallel = (wanted: number, selected: number): number =>
  Math.min(Math.max(1, Math.trunc(wanted) || 1), Math.max(1, Math.min(MAX_PARALLEL, selected)));

/** A device in the grid; `listed` is false when ADB no longer reports it. */
export type FarmTileDevice = FarmDevice & { listed: boolean };

/**
 * Connected devices plus those of an unfinished or last batch that have left,
 * so each keeps its result. Ordered by serial: tiles never swap places.
 */
export function tileDevices(devices: FarmDevice[], batch: FarmBatch | null): FarmTileDevice[] {
  const known = new Map<string, FarmTileDevice>(devices.map(device => [device.serial, { ...device, listed: true }]));
  for (const item of batch?.items ?? []) {
    if (!known.has(item.device_serial)) {
      known.set(item.device_serial, { serial: item.device_serial, state: 'disconnected', listed: false });
    }
  }
  return [...known.values()].sort((a, b) => a.serial.localeCompare(b.serial, 'en'));
}

export const isSelectable = (device: FarmTileDevice): boolean => device.listed && device.state === 'device';

export const batchIsActive = (batch: FarmBatch | null): boolean =>
  batch?.status === 'running' || batch?.status === 'stopping';

/** The Workspace session to open for a tile: its batch result, else what is running now. */
export function detailSession(device: FarmTileDevice, item: FarmItem | undefined): string | null {
  if (item?.session_id && item.started_at) return item.session_id;
  return device.active_session_id ?? null;
}
