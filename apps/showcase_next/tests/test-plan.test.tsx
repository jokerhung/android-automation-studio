import '@testing-library/jest-dom/vitest';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { boardRows, formatElapsed, historyRows, runBlocker, validPackage, type RunForm } from '@/features/test-plan/logic';
import { ProjectList, ProjectView } from '@/features/test-plan/project-views';
import { POLL_MS } from '@/features/test-plan/shared';
import { SuiteView } from '@/features/test-plan/suite-view';
import type { ActiveRun, Run, RunItem, SuiteDetail, TestCase } from '@/features/test-plan/types';
import { translate } from '@/lib/i18n/translate';

const api = vi.hoisted(() => ({
  projects: vi.fn(), createProject: vi.fn(), deleteProject: vi.fn(), suites: vi.fn(), createSuite: vi.fn(),
  deleteSuite: vi.fn(), suite: vi.fn(), createCase: vi.fn(), updateCase: vi.fn(), deleteCase: vi.fn(),
  devices: vi.fn(), activeRuns: vi.fn(), run: vi.fn(), createRun: vi.fn(), stopRun: vi.fn(), apkConfig: vi.fn(),
  uploadApk: vi.fn(), importCases: vi.fn(),
}));
const router = vi.hoisted(() => ({ push: vi.fn() }));
const viewers = vi.hoisted(() => ({ open: new Set<string>() }));
vi.mock('@/features/test-plan/api', () => ({
  testPlanApi: api,
  templateUrl: '/api/test-plan/excel-template',
  exportUrl: (suite: string, language: string, run: string | null) => `/export/${suite}/${language}/${run ?? 'board'}`,
}));
vi.mock('next/navigation', () => ({ useRouter: () => router }));
vi.mock('@/app/providers', () => {
  const t = (key: Parameters<typeof translate>[1], values?: Record<string, string | number>) => translate('en', key, values);
  const value = { preferences: { language: 'en' }, t };
  return { useAppPreferences: () => value };
});
vi.mock('@/features/device-live/DeviceLiveView', async () => {
  const { useEffect } = await import('react');
  return {
    DeviceLiveView: ({ serial, viewOnly }: { serial: string; viewOnly?: boolean }) => {
      useEffect(() => { viewers.open.add(`${serial}:${viewOnly}`); return () => { viewers.open.delete(`${serial}:${viewOnly}`); }; }, [serial, viewOnly]);
      return <div data-testid="viewer">{serial}</div>;
    },
  };
});

const testCase = (n: number, extra: Partial<TestCase> = {}): TestCase => ({
  id: `c${n}`, code: `TC-00${n}`, step: `step ${n}`, expected: `expected ${n}`, updated_at: 10, ...extra,
});
const item = (n: number, extra: Partial<RunItem> = {}): RunItem => ({
  id: `i${n}`, case_id: `c${n}`, code: `TC-00${n}`, step: `step ${n}`, expected: `expected ${n}`, case_updated_at: 10,
  status: 'done', result: 'ok', reason: `reason ${n}`, verdict_source: 'agent', session_id: `session-${n}`,
  session_exists: true, started_at: 100, finished_at: 165, ...extra,
});
const makeRun = (items: RunItem[], extra: Partial<Run> = {}): Run => ({
  id: 'r1', suite_id: 's1', device_serial: 'dev-1', profile: 'flash', status: 'finished', between_cases: 'keep',
  app_source: 'none', app_package: null, apk_filename: null, app_version_name: null, record_video: false, error: null,
  created_at: 1_000, finished_at: 1_100,
  tally: { ok: items.filter(i => i.result === 'ok').length, ng: items.filter(i => i.result === 'ng').length, unknown: 0, error: 0 },
  done: items.filter(i => !['waiting', 'dispatched'].includes(i.status)).length, total: items.length,
  items, phase: null, server_time: 190, ...extra,
});
const detail = (extra: Partial<SuiteDetail> = {}): SuiteDetail => ({
  suite: { id: 's1', project_id: 'p1', name: 'Login', app_package: null },
  project: { id: 'p1', name: 'Shop' }, cases: [testCase(1), testCase(2)], latest_run: null, runs: [], ...extra,
});
const active = (run: Run, extra: Partial<ActiveRun> = {}): ActiveRun => ({
  ...run, suite_name: 'Login', project_id: 'p1', project_name: 'Shop', ...extra,
});

const settle = () => act(async () => { for (let i = 0; i < 8; i += 1) await Promise.resolve(); });
const advance = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
const click = async (name: string | RegExp, scope: Pick<typeof screen, 'getByRole'> = screen) => {
  fireEvent.click(scope.getByRole('button', { name }));
  await settle();
};
const type = (name: string | RegExp, value: string) => fireEvent.change(screen.getByRole('textbox', { name }), { target: { value } });
const select = (name: string, value: string) => fireEvent.change(screen.getByRole('combobox', { name }), { target: { value } });
const radio = (name: string) => screen.getByRole('radio', { name });
const runButton = () => screen.getByRole('button', { name: /RUN/ });
const rowOf = (code: string) => screen.getByRole('button', { name: `Open ${code}` }).closest('tr') as HTMLElement;
const mountSuite = async () => { const view = render(<SuiteView projectId="p1" suiteId="s1" />); await settle(); return view; };

beforeEach(() => {
  vi.useFakeTimers();
  viewers.open.clear();
  router.push.mockReset();
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', ''); };
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open'); };
  for (const mock of Object.values(api)) mock.mockReset().mockResolvedValue({});
  api.activeRuns.mockResolvedValue({ runs: [], server_concurrency_limit: 0 });
  api.apkConfig.mockResolvedValue({ enabled: true, max_bytes: 500 * 1024 * 1024 });
  api.devices.mockResolvedValue({ devices: [
    { serial: 'dev-1', model: 'Phone 1', state: 'device', is_busy: false },
    { serial: 'dev-2', model: 'Phone 2', state: 'device', is_busy: false },
    { serial: 'dev-3', model: 'Phone 3', state: 'unauthorized', is_busy: false },
  ] });
  api.suite.mockResolvedValue(detail());
});
afterEach(() => { vi.useRealTimers(); });

describe('logic', () => {
  const form: RunForm = { device: 'd', source: 'none', packageName: '', hasApk: false, uploading: false, between: 'keep' };
  const ready = [{ serial: 'd', model: null, state: 'device', is_busy: false }];
  const why = (patch: Partial<RunForm>, cases = 1, devices = ready, runs: ActiveRun[] = []) =>
    runBlocker({ ...form, ...patch }, cases, 's1', devices, runs)?.key ?? null;

  it('blocks RUN with the reason a user can act on', () => {
    expect(why({})).toBeNull();
    expect(why({}, 0)).toBe('tp.block.noCases');
    expect(why({ device: '' })).toBe('tp.block.noDevice');
    expect(why({}, 1, [{ ...ready[0]!, state: 'offline' }])).toBe('tp.block.deviceState');
    expect(why({}, 1, ready, [active(makeRun([], { device_serial: 'x' }))])).toBe('tp.block.suiteRunning');
    expect(why({}, 1, ready, [active(makeRun([], { suite_id: 's2', device_serial: 'd' }))])).toBe('tp.block.deviceRunning');
    expect(why({}, 1, ready, [active(makeRun([], { suite_id: 's2', device_serial: 'other' }))])).toBeNull();
    expect(why({ source: 'package', packageName: 'bad name' })).toBe('tp.block.package');
    expect(why({ source: 'apk' })).toBe('tp.block.apk');
    expect(why({ source: 'apk', hasApk: true, uploading: true })).toBe('tp.block.apk');
    expect(why({ between: 'kill' })).toBe('tp.block.killNeedsApp');
  });

  it('shows no old result for an edited or new case', () => {
    const rows = boardRows([testCase(1), testCase(2, { updated_at: 20 }), testCase(3)], makeRun([item(1), item(2)]));
    expect(rows.map(row => [row.status, row.item?.result ?? null])).toEqual([['done', 'ok'], ['edited', null], ['never', null]]);
    expect(historyRows(makeRun([item(2)]))[0]).toMatchObject({ step: 'step 2', status: 'done' });
  });

  it('validates packages and formats time', () => {
    expect(validPackage('com.example.app')).toBe(true);
    for (const bad of ['app', 'com.example;reboot', '1com.x', 'com..x']) expect(validPackage(bad)).toBe(false);
    expect(formatElapsed(75.9)).toBe('01:15');
  });
});

describe('projects and suites', () => {
  it('shows project cards and every running suite', async () => {
    api.projects.mockResolvedValue({ projects: [
      { id: 'p1', name: 'Shop', description: 'orders', suite_count: 2, case_count: 7, running_count: 2 },
    ] });
    api.activeRuns.mockResolvedValue({ server_concurrency_limit: 0, runs: [
      active(makeRun([item(1), item(2, { status: 'waiting', result: null })], { status: 'running' })),
      active(makeRun([], { id: 'r2', suite_id: 's2', device_serial: 'dev-2', status: 'running' }), { suite_name: 'Cart' }),
    ] });
    render(<ProjectList />);
    await settle();
    expect(screen.getByRole('link', { name: 'Shop' })).toHaveAttribute('href', expect.stringMatching(/^\/test-plan\/?\?project=p1$/));
    expect(screen.getByText('7 test case(s)')).toBeInTheDocument();
    const strip = screen.getByRole('region', { name: 'Running suites' });
    expect(within(strip).getAllByRole('listitem')).toHaveLength(2);
    expect(strip).toHaveTextContent('Login · dev-1 · 1/2');
    await click('Stop Cart', within(strip));
    expect(api.stopRun).toHaveBeenCalledWith('r2');
  });

  it('adds a project, keeps the server refusal in the dialog, and confirms a delete', async () => {
    api.projects.mockResolvedValue({ projects: [
      { id: 'p1', name: 'Shop', description: '', suite_count: 3, case_count: 9, running_count: 0 },
    ] });
    api.createProject.mockRejectedValueOnce(new Error('A project with this name already exists'))
      .mockResolvedValue({ id: 'p9' });
    render(<ProjectList />);
    await settle();
    await click('+ Add project');
    type('Name', ' Shop ');
    await click('Add', within(screen.getByRole('dialog')));
    expect(screen.getByRole('alert')).toHaveTextContent('already exists');
    await click('Add', within(screen.getByRole('dialog')));
    expect(api.createProject).toHaveBeenLastCalledWith('Shop', '');
    expect(router.push).toHaveBeenCalledWith('/test-plan/?project=p9');

    await click('Delete project Shop');
    expect(screen.getByRole('dialog')).toHaveTextContent('3 suite(s) and 9 test case(s)');
    expect(api.deleteProject).not.toHaveBeenCalled();
    await click('Delete', within(screen.getByRole('dialog')));
    expect(api.deleteProject).toHaveBeenCalledWith('p1');
  });

  it('lists suites in a table and locks deleting a running one', async () => {
    const run = makeRun([item(1), item(2, { result: 'ng' })]);
    api.suites.mockResolvedValue({ project: { id: 'p1', name: 'Shop', description: '' }, suites: [
      { id: 's1', name: 'Login', case_count: 2, active_run: null, last_run: run },
      { id: 's2', name: 'Cart', case_count: 1, active_run: { ...run, status: 'running', done: 0, total: 1 }, last_run: null },
    ] });
    render(<ProjectView projectId="p1" />);
    await settle();
    const login = screen.getByRole('link', { name: 'Login' }).closest('tr') as HTMLElement;
    expect(login).toHaveTextContent('1 OK1 NG');
    expect(screen.getByRole('button', { name: 'Delete suite Cart' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Delete suite Login' })).toBeEnabled();
  });

  it('reports a project that does not exist and links back', async () => {
    api.suites.mockRejectedValue(new Error('Project not found'));
    render(<ProjectView projectId="nope" />);
    await settle();
    expect(screen.getByRole('alert')).toHaveTextContent('Project not found');
    expect(screen.getByRole('link', { name: 'List Project' })).toHaveAttribute('href', expect.stringMatching(/^\/test-plan\/?$/));
  });
});

describe('suite', () => {
  it('locks RUN until the form is complete and sends what was chosen', async () => {
    await mountSuite();
    expect(runButton()).toBeDisabled();
    expect(screen.getByText('Choose a phone.')).toBeInTheDocument();
    select('Phone', 'dev-3');
    expect(screen.getByText('The phone is not ready (unauthorized).')).toBeInTheDocument();
    select('Phone', 'dev-1');
    expect(runButton()).toBeEnabled();
    expect(radio('Force-stop the app')).toBeDisabled();

    fireEvent.click(radio('Package'));
    type('Package', 'bad name');
    expect(runButton()).toBeDisabled();
    type('Package', 'com.example.shop');
    fireEvent.click(radio('Force-stop the app'));
    select('Mode', 'pro');
    await click(/RUN/);
    const dialog = screen.getByRole('dialog');
    expect(dialog).toHaveTextContent('2 case(s), one after another');
    expect(dialog).toHaveTextContent('Pro · Checker verification');
    expect(dialog).toHaveTextContent('com.example.shop');
    expect(api.createRun).not.toHaveBeenCalled();
    await click('Start', within(dialog));
    expect(api.createRun).toHaveBeenCalledWith('s1', {
      device_serial: 'dev-1', profile: 'pro', record_video: false, between_cases: 'kill', app_source: 'package', app_package: 'com.example.shop',
    });
  });

  it('fills in the package of the last run and drops "kill" with no app', async () => {
    api.suite.mockResolvedValue(detail({ suite: { id: 's1', project_id: 'p1', name: 'Login', app_package: 'com.saved.app' } }));
    await mountSuite();
    expect(screen.getByRole('textbox', { name: 'Package' })).toHaveValue('com.saved.app');
    fireEvent.click(radio('Force-stop the app'));
    fireEvent.click(radio('Not specified'));
    expect(radio('Leave as is')).toBeChecked();
    await advance(POLL_MS);
    expect(radio('Not specified')).toBeChecked();
  });

  it('uploads an APK and runs with it', async () => {
    let finish: (value: unknown) => void = () => undefined;
    api.uploadApk.mockImplementation((_file: File, progress: (percent: number) => void) => {
      progress(40);
      return new Promise(resolve => { finish = resolve; });
    });
    await mountSuite();
    select('Phone', 'dev-1');
    fireEvent.click(radio('APK file'));
    const input = screen.getByLabelText('APK file to install');
    fireEvent.change(input, { target: { files: [new File(['x'], 'shop.aab')] } });
    await settle();
    expect(screen.getByRole('alert')).toHaveTextContent('.apk');
    expect(api.uploadApk).not.toHaveBeenCalled();
    fireEvent.change(input, { target: { files: [new File(['x'], 'shop.apk')] } });
    await settle();
    expect(screen.getByText('40%')).toBeInTheDocument();
    expect(runButton()).toBeDisabled();
    await act(async () => { finish({ id: 'a1', filename: 'shop.apk', size: 2_000_000, package: 'com.example.shop', label: 'Shop', version_name: '2.4.0', version_code: '240' }); });
    await settle();
    expect(screen.getByText(/version 2\.4\.0 \(240\)/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('checkbox', { name: 'Grant permissions when installing' }));
    await click(/RUN/);
    expect(screen.getByRole('dialog')).toHaveTextContent('Install shop.apk · com.example.shop · 2.4.0 (240)');
    await click('Start', within(screen.getByRole('dialog')));
    expect(api.createRun).toHaveBeenCalledWith('s1', expect.objectContaining({ app_source: 'apk', apk_id: 'a1', grant_permissions: true }));
  });

  it('shows progress, the running case and a view-only screen, then the results', async () => {
    const running = makeRun([item(1, { result: 'ng' }), item(2, {
      status: 'dispatched', result: null, reason: null, finished_at: null, started_at: 150, latest_step: { number: 4, text: 'tap' },
    })], { status: 'running' });
    api.suite.mockResolvedValue(detail({ latest_run: running, runs: [running] }));
    api.activeRuns.mockResolvedValue({ runs: [active(running)], server_concurrency_limit: 0 });
    await mountSuite();
    expect(screen.getByText('Running: 1/2')).toBeInTheDocument();
    expect(rowOf('TC-001')).toHaveTextContent('NG');
    expect(rowOf('TC-002')).toHaveAttribute('data-running', 'true');
    expect(rowOf('TC-002')).toHaveTextContent('00:40');
    expect(rowOf('TC-002')).toHaveTextContent('Step 4: tap');
    expect([...viewers.open]).toEqual(['dev-1:true']);
    expect(screen.getByRole('combobox', { name: 'Phone' })).toBeDisabled();
    expect(screen.queryByRole('button', { name: /RUN/ })).toBeNull();
    fireEvent.click(screen.getByRole('checkbox', { name: 'Show screen' }));
    expect(viewers.open.size).toBe(0);

    await click('■ Stop');
    expect(api.stopRun).toHaveBeenCalledWith('r1');

    const done = makeRun([item(1, { result: 'ng' }), item(2)]);
    api.suite.mockResolvedValue(detail({ latest_run: done, runs: [done] }));
    api.activeRuns.mockResolvedValue({ runs: [], server_concurrency_limit: 0 });
    await advance(POLL_MS);
    expect(screen.getByText('Finished: 2/2')).toBeInTheDocument();
    expect(rowOf('TC-002')).toHaveTextContent('reason 2');
  });

  it('says why an installation or a run waits or failed', async () => {
    const waiting = makeRun([item(1, { status: 'waiting', result: null })], { status: 'preparing', phase: 'installing', apk_filename: 'shop.apk' });
    api.suite.mockResolvedValue(detail({ latest_run: waiting }));
    await mountSuite();
    expect(screen.getByText('Installing shop.apk on dev-1…')).toBeInTheDocument();
    await advance(20_000);
    expect(screen.getByText(/asks you to confirm/)).toBeInTheDocument();
    api.suite.mockResolvedValue(detail({ latest_run: { ...waiting, phase: 'waiting_device' } }));
    await advance(POLL_MS);
    expect(screen.getByText('Waiting: the phone is busy with another task.')).toBeInTheDocument();
    api.suite.mockResolvedValue(detail({ latest_run: makeRun([item(1, { result: 'error' })], { status: 'failed', error: 'INSTALL_FAILED_X' }) }));
    await advance(POLL_MS);
    expect(screen.getByRole('alert')).toHaveTextContent('INSTALL_FAILED_X');
  });

  it('opens a case with its reason, judge and session', async () => {
    const run = makeRun([item(1), item(2, { session_exists: false })]);
    api.suite.mockResolvedValue(detail({ latest_run: run, runs: [run] }));
    await mountSuite();
    fireEvent.click(rowOf('TC-001'));
    let dialog = screen.getByRole('dialog');
    expect(dialog).toHaveTextContent('Agent self-assessment');
    expect(dialog).toHaveTextContent('01:05');
    expect(within(dialog).getByRole('link', { name: /Workspace/ })).toHaveAttribute('href', expect.stringMatching(/^\/workspace\/?\?session=session-1$/));
    await click('Close', within(dialog));
    await click('Open TC-002');
    dialog = screen.getByRole('dialog');
    expect(dialog).toHaveTextContent('The session was deleted');
    expect(within(dialog).queryByRole('link')).toBeNull();
  });

  it('adds, edits and deletes cases without opening the detail', async () => {
    await mountSuite();
    await click('+ Add test case');
    const save = () => within(screen.getByRole('dialog')).getByRole('button', { name: 'Save' });
    expect(save()).toBeDisabled();
    type('Step', 'new step');
    type('Expected', 'new expected');
    await click('Save');
    expect(api.createCase).toHaveBeenCalledWith('s1', { code: '', step: 'new step', expected: 'new expected' });
    await click('Edit TC-001');
    expect(screen.getAllByRole('dialog')).toHaveLength(1);
    expect(screen.getByRole('textbox', { name: 'ID' })).toHaveValue('TC-001');
    type('Expected', 'changed');
    await click('Save');
    expect(api.updateCase).toHaveBeenCalledWith('c1', { code: 'TC-001', step: 'step 1', expected: 'changed' });
    await click('Delete TC-002');
    await click('Delete', within(screen.getByRole('dialog')));
    expect(api.deleteCase).toHaveBeenCalledWith('c2');
  });

  it('shows an earlier run read-only and exports it', async () => {
    const latest = makeRun([item(1)], { id: 'r2' });
    const old = makeRun([item(1, { step: 'old step', result: 'ng' })], { id: 'r1' });
    api.suite.mockResolvedValue(detail({ latest_run: latest, runs: [latest, old] }));
    api.run.mockResolvedValue(old);
    await mountSuite();
    expect(screen.getByRole('link', { name: 'Export Excel' })).toHaveAttribute('href', '/export/s1/en/board');
    select('History', 'r1');
    await settle();
    expect(rowOf('TC-001')).toHaveTextContent('old step');
    expect(screen.queryByRole('button', { name: 'Edit TC-001' })).toBeNull();
    expect(screen.getByRole('link', { name: 'Export Excel' })).toHaveAttribute('href', '/export/s1/en/r1');
    await click('Back to the latest');
    expect(screen.getByRole('button', { name: 'Edit TC-001' })).toBeInTheDocument();
  });

  it('previews an import, refuses a bad file and applies exactly the preview', async () => {
    const counts = { added: 2, updated: 1, unchanged: 0, removed: 0 };
    api.importCases.mockImplementation((_suite: string, _file: File, mode: string, revision: number | null) => Promise.resolve(
      mode === 'replace'
        ? { errors: [{ line: 5, message: 'Expected is empty' }], counts: null, revision: null, applied: false }
        : { errors: [], counts, revision: revision ?? 7, applied: revision !== null }));
    await mountSuite();
    const file = new File(['x'], 'cases.xlsx');
    fireEvent.change(screen.getByLabelText('Excel file to import'), { target: { files: [file] } });
    await settle();
    expect(screen.getByRole('dialog')).toHaveTextContent('2 added');
    fireEvent.click(radio('Replace all'));
    await settle();
    expect(screen.getByRole('alert')).toHaveTextContent('Row 5: Expected is empty');
    expect(screen.getByRole('button', { name: 'Import' })).toBeDisabled();
    fireEvent.click(radio('Merge (keep cases not in the file)'));
    await settle();
    await click('Import');
    expect(api.importCases).toHaveBeenLastCalledWith('s1', file, 'merge', 7);
    expect(screen.queryByRole('dialog')).toBeNull();
  });
});
