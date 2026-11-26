import { apiRequest } from '@/lib/api/client';
import type { DeviceInfo, RemoteState } from './types';
export const remoteApi = {
  devices: (signal?: AbortSignal) => apiRequest<{ devices: DeviceInfo[] }>('/api/remote/devices', signal ? { signal } : {}),
  state: (serial: string, signal?: AbortSignal) => apiRequest<RemoteState>('/api/remote/state', { query: { device_serial: serial }, ...(signal ? { signal } : {}) }),
  // Pasting only: taps, keys and typing travel over the device hub stream.
  text: (body: { device_serial: string; text: string }) =>
    apiRequest<{ ok: boolean; mode: 'clipboard' | 'ascii' }, Record<string, unknown>>('/api/remote/input/text', { method: 'POST', body }),
};
