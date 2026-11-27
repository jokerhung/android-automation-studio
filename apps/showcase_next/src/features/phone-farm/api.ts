import { apiPath, apiRequest } from '@/lib/api/client';
import type { CurrentBatch, FarmBatch, FarmDevice, NewBatch } from './types';

const options = (signal?: AbortSignal) => (signal ? { signal } : {});

export const farmApi = {
  devices: (signal?: AbortSignal) => apiRequest<{ devices: FarmDevice[] }>('/api/devices', options(signal)),
  current: (signal?: AbortSignal) => apiRequest<CurrentBatch>('/api/farm/batches/current', options(signal)),
  create: (body: NewBatch) => apiRequest<FarmBatch, NewBatch>('/api/farm/batches', { method: 'POST', body }),
  stop: (id: string) => apiRequest<FarmBatch>(`${apiPath('/api/farm/batches', id)}/stop`, { method: 'POST' }),
};
