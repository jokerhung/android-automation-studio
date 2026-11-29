import type { TranslationKey } from '@/lib/i18n/catalogs';
import type { ActiveRun, AppSource, BetweenCases, Device, ItemStatus, Result, Run, RunItem, RunStatus, TestCase } from './types';

export const MAX_NAME = 80;
export const MAX_DESCRIPTION = 200;
export const MAX_TEXT = 4000;
export const MAX_CODE = 40;
export const RESULTS: Result[] = ['ok', 'ng', 'unknown', 'error'];
const ACTIVE: RunStatus[] = ['preparing', 'running', 'stopping'];
const PACKAGE_NAME = /^[A-Za-z]\w*(\.\w+)+$/;

export const isActive = (run: { status: RunStatus } | null | undefined) => Boolean(run && ACTIVE.includes(run.status));
export const validPackage = (value: string) => value.length <= 255 && PACKAGE_NAME.test(value);

/** One table row. `status` also says why a case shows no result. */
export type Row = {
  key: string;
  caseId: string;
  code: string;
  step: string;
  expected: string;
  status: ItemStatus | 'never' | 'edited';
  item: RunItem | null;
};

/** The cases as they are now, with the results of the latest run that still apply. */
export function boardRows(cases: TestCase[], run: Run | null): Row[] {
  const items = new Map((run?.items ?? []).map(item => [item.case_id, item]));
  return cases.map(testCase => {
    const item = items.get(testCase.id) ?? null;
    // A case edited after it ran must not show the old result as its own.
    const edited = item !== null && item.case_updated_at !== testCase.updated_at;
    return {
      key: testCase.id,
      caseId: testCase.id,
      code: testCase.code,
      step: testCase.step,
      expected: testCase.expected,
      status: item === null ? 'never' : edited ? 'edited' : item.status,
      item: edited ? null : item,
    };
  });
}

/** An earlier run, exactly as it ran. */
export const historyRows = (run: Run): Row[] => run.items.map(item => ({
  key: item.id,
  caseId: item.case_id,
  code: item.code,
  step: item.step,
  expected: item.expected,
  status: item.status,
  item,
}));

export type RunForm = {
  device: string;
  source: AppSource;
  packageName: string;
  hasApk: boolean;
  uploading: boolean;
  between: BetweenCases;
};

export type Blocker = { key: TranslationKey; values?: Record<string, string> } | null;

/** Why RUN is disabled, in the order a user would fix it. */
export function runBlocker(
  form: RunForm, caseCount: number, suiteId: string, devices: Device[], active: ActiveRun[],
): Blocker {
  if (caseCount === 0) return { key: 'tp.block.noCases' };
  const own = active.find(run => run.suite_id === suiteId);
  if (own) return { key: 'tp.block.suiteRunning', values: { device: own.device_serial } };
  const device = devices.find(item => item.serial === form.device);
  if (!device) return { key: 'tp.block.noDevice' };
  if (device.state !== 'device') return { key: 'tp.block.deviceState', values: { state: device.state } };
  const other = active.find(run => run.device_serial === form.device);
  if (other) return { key: 'tp.block.deviceRunning', values: { suite: other.suite_name } };
  if (form.source === 'package' && !validPackage(form.packageName)) return { key: 'tp.block.package' };
  if (form.source === 'apk' && (form.uploading || !form.hasApk)) return { key: 'tp.block.apk' };
  if (form.between === 'kill' && form.source === 'none') return { key: 'tp.block.killNeedsApp' };
  return null;
}

export const formatSize = (bytes: number) =>
  bytes >= 1024 * 1024 ? `${(bytes / (1024 * 1024)).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;

export function formatElapsed(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds));
  return `${String(Math.floor(whole / 60)).padStart(2, '0')}:${String(whole % 60).padStart(2, '0')}`;
}

export const formatTime = (seconds: number, language: 'en' | 'vi') =>
  new Date(seconds * 1000).toLocaleString(language === 'vi' ? 'vi-VN' : 'en-GB', {
    day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit',
  });
