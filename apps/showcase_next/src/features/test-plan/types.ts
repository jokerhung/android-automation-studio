export type Profile = 'flash' | 'pro';
export type Result = 'ok' | 'ng' | 'unknown' | 'error';
export type ItemStatus = 'waiting' | 'dispatched' | 'done' | 'cancelled' | 'interrupted';
export type RunStatus = 'preparing' | 'running' | 'stopping' | 'finished' | 'failed' | 'cancelled' | 'interrupted';
export type BetweenCases = 'keep' | 'kill';
export type AppSource = 'none' | 'package' | 'apk';
export type ImportMode = 'merge' | 'replace';

export type Project = {
  id: string;
  name: string;
  description: string;
  suite_count: number;
  case_count: number;
  running_count: number;
};

export type Suite = { id: string; project_id: string; name: string; app_package: string | null };

export type SuiteRow = Suite & {
  case_count: number;
  active_run: RunSummary | null;
  last_run: RunSummary | null;
};

export type TestCase = { id: string; code: string; step: string; expected: string; updated_at: number };

export type RunItem = {
  id: string;
  case_id: string;
  code: string;
  step: string;
  expected: string;
  case_updated_at: number;
  status: ItemStatus;
  result: Result | null;
  reason: string | null;
  verdict_source: 'agent' | 'checker' | null;
  session_id: string | null;
  session_exists?: boolean;
  started_at: number | null;
  finished_at: number | null;
  latest_step?: { number: number; text: string } | null;
};

export type RunSummary = {
  id: string;
  suite_id: string;
  device_serial: string;
  profile: Profile;
  status: RunStatus;
  between_cases: BetweenCases;
  app_source: AppSource;
  app_package: string | null;
  apk_filename: string | null;
  app_version_name: string | null;
  record_video: boolean;
  error: string | null;
  created_at: number;
  finished_at: number | null;
  tally: Record<Result, number>;
  done: number;
  total: number;
};

export type Run = RunSummary & {
  items: RunItem[];
  phase: 'installing' | 'waiting_device' | null;
  server_time: number;
};

export type ActiveRun = Run & { suite_name: string; project_id: string; project_name: string };

export type SuiteDetail = {
  suite: Suite;
  project: { id: string; name: string };
  cases: TestCase[];
  latest_run: Run | null;
  runs: RunSummary[];
};

export type Device = { serial: string; model: string | null; state: string; is_busy: boolean };

export type Apk = {
  id: string;
  filename: string;
  size: number;
  package: string;
  label: string | null;
  version_name: string | null;
  version_code: string | null;
};

export type NewRun = {
  device_serial: string;
  profile: Profile;
  record_video: boolean;
  between_cases: BetweenCases;
  app_source: AppSource;
  app_package?: string;
  apk_id?: string;
  grant_permissions?: boolean;
};

export type CaseInput = { code: string; step: string; expected: string };

export type ImportResult = {
  errors: { line: number; message: string }[];
  counts: { added: number; updated: number; unchanged: number; removed: number } | null;
  removed_codes?: string[];
  revision: number | null;
  applied: boolean;
};
