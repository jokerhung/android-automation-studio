export type FarmDevice = {
  serial: string;
  state: string;
  model?: string | null;
  is_busy?: boolean;
  active_session_id?: string | null;
};

export type ItemStatus = 'waiting' | 'dispatched' | 'completed' | 'failed' | 'cancelled' | 'rejected' | 'interrupted';
export type Verdict = 'passed' | 'failed' | 'unverified';

export type FarmItem = {
  id: string;
  device_serial: string;
  position: number;
  status: ItemStatus;
  session_id: string | null;
  error: string | null;
  verdict: Verdict | null;
  verdict_detail: string | null;
  started_at: number | null;
};

export type BatchStatus = 'running' | 'stopping' | 'finished' | 'cancelled' | 'interrupted';

export type FarmBatch = {
  id: string;
  goal: string;
  profile: 'flash' | 'pro';
  max_parallel: number;
  record_video: boolean;
  status: BatchStatus;
  items: FarmItem[];
  counts: Partial<Record<ItemStatus, number>>;
  verdicts: Partial<Record<Verdict, number>>;
};

export type CurrentBatch = { batch: FarmBatch | null; server_concurrency_limit: number };

export type VerificationLevel = 'off' | 'final' | 'checkpoints' | 'strict';

export type NewBatch = {
  goal: string;
  device_serials: string[];
  max_parallel: number;
  profile: 'flash' | 'pro';
  record_video: boolean;
  verification_level?: VerificationLevel;
};
