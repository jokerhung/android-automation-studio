import { ApiError, apiPath, apiRequest } from '@/lib/api/client';
import type {
  ActiveRun, Apk, CaseInput, Device, ImportMode, ImportResult, NewRun, Project, Run, Suite, SuiteDetail, SuiteRow,
  TestCase,
} from './types';

const BASE = '/api/test-plan';
const options = (signal?: AbortSignal) => (signal ? { signal } : {});
const at = (...segments: string[]) => apiPath(BASE, ...segments);

export const templateUrl = `${BASE}/excel-template`;
export const exportUrl = (suiteId: string, language: 'en' | 'vi', runId: string | null) => {
  const query = new URLSearchParams({ lang: language });
  if (runId) query.set('run_id', runId);
  return `${at('suites', suiteId, 'export')}?${query.toString()}`;
};

/** XMLHttpRequest, because fetch cannot report how much has been sent. */
function uploadApk(file: File, onProgress: (percent: number) => void, signal: AbortSignal): Promise<Apk> {
  return new Promise((resolve, reject) => {
    const url = `${BASE}/apks?filename=${encodeURIComponent(file.name)}`;
    const request = new XMLHttpRequest();
    request.open('POST', url);
    request.setRequestHeader('content-type', 'application/octet-stream');
    request.upload.onprogress = event => {
      if (event.lengthComputable) onProgress(Math.round((event.loaded / event.total) * 100));
    };
    request.onload = () => {
      let payload: unknown;
      try { payload = JSON.parse(request.responseText); } catch { payload = request.responseText; }
      if (request.status >= 200 && request.status < 300) { resolve(payload as Apk); return; }
      const detail = (payload as { detail?: unknown } | null)?.detail;
      reject(new ApiError(request.status, typeof detail === 'string' ? detail : `Request failed (${request.status})`, payload, url));
    };
    request.onerror = () => reject(new Error('The upload failed: the connection was lost.'));
    request.onabort = () => reject(new DOMException('Upload cancelled', 'AbortError'));
    signal.addEventListener('abort', () => request.abort(), { once: true });
    request.send(file);
  });
}

export const testPlanApi = {
  projects: (signal?: AbortSignal) => apiRequest<{ projects: Project[] }>(`${BASE}/projects`, options(signal)),
  createProject: (name: string, description: string) =>
    apiRequest<Project, { name: string; description: string }>(`${BASE}/projects`, { method: 'POST', body: { name, description } }),
  deleteProject: (id: string) => apiRequest<void>(at('projects', id), { method: 'DELETE' }),
  suites: (projectId: string, signal?: AbortSignal) =>
    apiRequest<{ project: Project; suites: SuiteRow[] }>(at('projects', projectId, 'suites'), options(signal)),
  createSuite: (projectId: string, name: string) =>
    apiRequest<Suite, { name: string }>(at('projects', projectId, 'suites'), { method: 'POST', body: { name } }),
  deleteSuite: (id: string) => apiRequest<void>(at('suites', id), { method: 'DELETE' }),
  suite: (id: string, signal?: AbortSignal) => apiRequest<SuiteDetail>(at('suites', id), options(signal)),
  createCase: (suiteId: string, body: CaseInput) =>
    apiRequest<TestCase, CaseInput>(at('suites', suiteId, 'cases'), { method: 'POST', body }),
  updateCase: (id: string, body: CaseInput) => apiRequest<TestCase, CaseInput>(at('cases', id), { method: 'PUT', body }),
  deleteCase: (id: string) => apiRequest<void>(at('cases', id), { method: 'DELETE' }),
  devices: (signal?: AbortSignal) => apiRequest<{ devices: Device[] }>('/api/devices', options(signal)),
  activeRuns: (signal?: AbortSignal) =>
    apiRequest<{ runs: ActiveRun[]; server_concurrency_limit: number }>(`${BASE}/runs/active`, options(signal)),
  run: (id: string, signal?: AbortSignal) => apiRequest<Run>(at('runs', id), options(signal)),
  createRun: (suiteId: string, body: NewRun) =>
    apiRequest<Run, NewRun>(at('suites', suiteId, 'runs'), { method: 'POST', body }),
  stopRun: (id: string) => apiRequest<Run>(`${at('runs', id)}/stop`, { method: 'POST' }),
  apkConfig: (signal?: AbortSignal) => apiRequest<{ enabled: boolean; max_bytes: number }>(`${BASE}/apks/config`, options(signal)),
  uploadApk,
  importCases: (suiteId: string, file: Blob, mode: ImportMode, revision: number | null) =>
    apiRequest<ImportResult>(at('suites', suiteId, 'import'), {
      method: 'POST',
      query: { mode, dry_run: revision === null, revision },
      file,
    }),
};
