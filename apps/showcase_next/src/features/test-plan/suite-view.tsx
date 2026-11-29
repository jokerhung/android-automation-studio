'use client';

import Link from 'next/link';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useAppPreferences } from '@/app/providers';
import { Dialog } from '@/components/ui/dialog';
import { DeviceLiveView } from '@/features/device-live/DeviceLiveView';
import { exportUrl, templateUrl, testPlanApi } from './api';
import { CaseDetail, CaseDialog, ImportDialog } from './case-dialogs';
import { boardRows, formatElapsed, formatTime, historyRows, isActive, runBlocker, type Row } from './logic';
import { RunForm, RunProgress, useApkUpload, type RunSettings } from './run-panel';
import { ActiveRuns, ConfirmDelete, ErrorBox, IDLE_POLL_MS, POLL_MS, ResultBadge, useAction, useResource } from './shared';
import type { NewRun, Run, TestCase } from './types';

const INITIAL: RunSettings = {
  device: '', profile: 'flash', video: false, source: 'none', packageName: '', between: 'keep', grant: false,
};

/** While a run is active the form shows what that run was started with. */
const settingsOf = (run: Run): RunSettings => ({
  device: run.device_serial, profile: run.profile, video: run.record_video, source: run.app_source,
  packageName: run.app_package ?? '', between: run.between_cases, grant: false,
});

function CaseTable({ rows, run, editable, onDetail, onEdit, onDelete }: {
  rows: Row[]; run: Run | null; editable: boolean;
  onDetail(row: Row): void; onEdit(caseId: string): void; onDelete(caseId: string): void;
}) {
  const { t } = useAppPreferences();
  return (
    <table className="tpCases">
      <colgroup>
        <col className="tpColId" /><col className="tpColStep" /><col className="tpColExpected" /><col className="tpColStatus" />
        <col className="tpColResult" /><col /><col className="tpColActions" />
      </colgroup>
      <thead><tr>
        <th>ID</th><th>Step</th><th>Expected</th><th className="tpStatusCell">{t('tp.status')}</th><th>Result</th><th>Reason</th>
        <th><span className="tpHidden">{t('tp.actions')}</span></th>
      </tr></thead>
      <tbody>
        {rows.map(row => {
          const running = row.status === 'dispatched';
          const status = t(`tp.status.${row.status}`);
          const kind = running ? 'run' : row.status === 'edited' ? 'unknown' : undefined;
          const step = row.item?.latest_step;
          return (
            <tr key={row.key} data-running={running || undefined} onClick={() => onDetail(row)}>
              <td>
                <button type="button" className="tpCode" aria-label={t('tp.openCase', { code: row.code })}
                  onClick={event => { event.stopPropagation(); onDetail(row); }}>{row.code}</button>
              </td>
              <td><div className="tpClamp">{row.step}</div></td>
              <td><div className="tpClamp">{row.expected}</div></td>
              <td className="tpStatusCell">
                <span className="tpBadge" data-kind={kind}>{status}</span>
                {running && run && row.item?.started_at && <small className="tpMuted">{formatElapsed(run.server_time - row.item.started_at)}</small>}
              </td>
              <td>
                {row.item?.result ? <ResultBadge result={row.item.result} /> : (
                  <>
                    <span className="tpMuted tpDash">—</span>
                    {/* Narrow tables have no status column. */}
                    <span className="tpFold"><span className="tpBadge" data-kind={kind}>{status}</span></span>
                  </>
                )}
              </td>
              <td>
                <div className="tpClamp">
                  {running ? <i className="tpMuted">{step ? t('tp.latestStep', { number: step.number, text: step.text }) : t('tp.starting')}</i> : row.item?.reason}
                </div>
              </td>
              <td className="tpRowActions">
                {editable && (
                  <>
                    <button type="button" className="tpQuiet" aria-label={t('tp.editCaseNamed', { code: row.code })}
                      onClick={event => { event.stopPropagation(); onEdit(row.caseId); }}>{t('tp.edit')}</button>
                    <button type="button" className="tpQuiet tpDanger" aria-label={t('tp.deleteCaseNamed', { code: row.code })}
                      onClick={event => { event.stopPropagation(); onDelete(row.caseId); }}>{t('tp.delete')}</button>
                  </>
                )}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

export function SuiteView({ projectId, suiteId }: { projectId: string; suiteId: string }) {
  const { t, preferences } = useAppPreferences();
  const language = preferences.language;
  const readSuite = useCallback(async (signal: AbortSignal) => {
    const [detail, active] = await Promise.all([testPlanApi.suite(suiteId, signal), testPlanApi.activeRuns(signal)]);
    return { ...detail, activeRuns: active.runs, serverLimit: active.server_concurrency_limit };
  }, [suiteId]);
  const { data, error, reload } = useResource(readSuite, POLL_MS);
  const readDevices = useCallback(async (signal: AbortSignal) => (await testPlanApi.devices(signal)).devices, []);
  const devices = useResource(readDevices, IDLE_POLL_MS);

  const [settings, setSettings] = useState<RunSettings>(INITIAL);
  const change = useCallback((patch: Partial<RunSettings>) => setSettings(previous => ({ ...previous, ...patch })), []);
  const upload = useApkUpload();
  // The package used last time is filled in once, then the user's input wins.
  const filled = useRef(false);
  const savedPackage = data?.suite.app_package;
  useEffect(() => {
    if (!data || filled.current) return;
    filled.current = true;
    if (savedPackage) change({ source: 'package', packageName: savedPackage });
  }, [data, savedPackage, change]);

  const [historyId, setHistoryId] = useState<string | null>(null);
  const [historyRun, setHistoryRun] = useState<Run | null>(null);
  const action = useAction();
  useEffect(() => {
    setHistoryRun(null);
    if (!historyId) return undefined;
    const controller = new AbortController();
    testPlanApi.run(historyId, controller.signal).then(setHistoryRun, () => undefined);
    return () => controller.abort();
  }, [historyId, data?.latest_run?.status]);

  const [showScreen, setShowScreen] = useState(true);
  const [detailKey, setDetailKey] = useState<string | null>(null);
  const [editing, setEditing] = useState<TestCase | 'new' | null>(null);
  const [removing, setRemoving] = useState<TestCase | null>(null);
  const [importFile, setImportFile] = useState<File | null>(null);
  const [confirming, setConfirming] = useState<NewRun | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const crumbs = (
    <nav className="tpCrumbs" aria-label={t('tp.breadcrumb')}>
      <Link href="/test-plan/">{t('tp.title')}</Link><span>/</span>
      <Link href={`/test-plan/?project=${encodeURIComponent(data?.project.id ?? projectId)}`}>{data?.project.name ?? '…'}</Link><span>/</span>
      <span aria-current="page">{data?.suite.name ?? '…'}</span>
    </nav>
  );
  if (!data) {
    return <>{crumbs}<ErrorBox text={error} />{!error && <p role="status">{t('tp.loading')}</p>}</>;
  }

  const latest = data.latest_run;
  const running = latest && isActive(latest) ? latest : null;
  const history = historyId && historyId !== latest?.id ? historyId : null;
  const shownRun = history ? historyRun : latest;
  const rows = history ? (historyRun ? historyRows(historyRun) : []) : boardRows(data.cases, latest);
  const shownSettings = running ? settingsOf(running) : settings;
  const deviceList = devices.data ?? [];
  const usedBy = new Map(data.activeRuns.filter(run => run.suite_id !== suiteId).map(run => [run.device_serial, run.suite_name]));
  const blocker = runBlocker({
    device: settings.device, source: settings.source, packageName: settings.packageName,
    hasApk: upload.apk !== null, uploading: upload.progress !== null, between: settings.between,
  }, data.cases.length, suiteId, deviceList, data.activeRuns);
  const detail = rows.find(row => row.key === detailKey) ?? null;
  const findCase = (id: string) => data.cases.find(testCase => testCase.id === id) ?? null;

  const ask = () => {
    if (blocker) return;
    action.setError('');
    setConfirming({
      device_serial: settings.device,
      profile: settings.profile,
      record_video: settings.video,
      between_cases: settings.between,
      app_source: settings.source,
      ...(settings.source === 'package' ? { app_package: settings.packageName } : {}),
      ...(settings.source === 'apk' && upload.apk ? { apk_id: upload.apk.id, grant_permissions: settings.grant } : {}),
    });
  };
  const start = () => {
    const request = confirming;
    setConfirming(null);
    if (!request) return;
    void action.run(async () => {
      await testPlanApi.createRun(suiteId, request);
      setHistoryId(null);
      await reload();
    });
  };

  return (
    <>
      <div className="tpTopBar">
        {crumbs}
        <span className="tpMuted">{t('tp.caseCount', { count: data.cases.length })}</span>
      </div>
      {/* The breadcrumb shows the name; the heading stays for screen readers. */}
      <h1 className="tpHidden">{data.suite.name}</h1>
      <ErrorBox text={error || devices.error} />
      <ActiveRuns runs={data.activeRuns} onChanged={() => void reload()} />

      <section className="tpPanel tpRunPanel" aria-label={t('tp.runPanel')}>
        <RunForm settings={shownSettings} devices={deviceList} usedBy={usedBy} upload={upload} disabled={Boolean(running)} onChange={change} />
        {data.serverLimit > 0 && <p className="tpWarning">{t('tp.serverLimit', { limit: data.serverLimit })}</p>}
        <div className="tpRow">
          {running ? (
            <button type="button" className="tpDanger" disabled={action.busy || running.status === 'stopping'}
              onClick={() => void action.run(async () => { await testPlanApi.stopRun(running.id); await reload(); })}>■ {t('tp.stop')}</button>
          ) : (
            <>
              <button type="button" className="tpPrimary" disabled={Boolean(blocker) || action.busy} onClick={ask}>▶ RUN</button>
              {blocker && <span className="tpWarning">{t(blocker.key, blocker.values)}</span>}
            </>
          )}
        </div>
        <ErrorBox text={action.error} />
        {shownRun && <RunProgress run={shownRun} showScreen={showScreen} onShowScreen={setShowScreen} />}
      </section>

      {history && <p className="tpNote" role="status">{t('tp.historyNote')} <button type="button" onClick={() => setHistoryId(null)}>{t('tp.backToLatest')}</button></p>}
      <div className="tpSplit">
        <div className="tpPanel tpTableBox">
          <div className="tpScroll">
            {rows.length === 0
              ? <p className="tpEmpty">{history ? t('tp.loading') : t('tp.noCases')}</p>
              : <CaseTable rows={rows} run={shownRun} editable={!history} onDetail={row => setDetailKey(row.key)}
                  onEdit={id => setEditing(findCase(id))} onDelete={id => setRemoving(findCase(id))} />}
          </div>
        </div>
        {running?.status === 'running' && !history && showScreen && (
          <aside className="tpPanel tpLive" aria-label={t('tp.liveScreen')}>
            <b>{running.device_serial}</b>
            <div className="tpLiveScreen"><DeviceLiveView serial={running.device_serial} viewOnly language={language} /></div>
          </aside>
        )}
      </div>

      <div className="tpTools">
        <button type="button" className="tpPrimary" onClick={() => setEditing('new')}>+ {t('tp.addCase')}</button>
        <button type="button" onClick={() => fileInput.current?.click()}>{t('tp.importExcel')}</button>
        <input ref={fileInput} type="file" accept=".xlsx" className="tpHidden" aria-label={t('tp.importFile')} tabIndex={-1}
          onChange={event => { setImportFile(event.target.files?.[0] ?? null); event.target.value = ''; }} />
        <a className="tpButton" href={exportUrl(suiteId, language, history)} download>{t('tp.exportExcel')}</a>
        <a className="tpButton" href={templateUrl} download>{t('tp.template')}</a>
        {data.runs.length > 0 && (
          <label className="tpHistory">{t('tp.history')}
            <select value={history ?? ''} onChange={event => setHistoryId(event.target.value || null)}>
              <option value="">{t('tp.latestRun')}</option>
              {data.runs.slice(1).map(run => (
                <option key={run.id} value={run.id}>
                  {formatTime(run.created_at, language)} · {run.profile === 'pro' ? 'Pro' : 'Flash'} · {run.device_serial}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>

      {detail && <CaseDetail row={detail} onClose={() => setDetailKey(null)} />}
      {editing && (
        <CaseDialog editing={editing === 'new' ? null : editing} onCancel={() => setEditing(null)}
          onSave={async input => {
            if (editing === 'new') await testPlanApi.createCase(suiteId, input);
            else await testPlanApi.updateCase(editing.id, input);
            setEditing(null);
            await reload();
          }} />
      )}
      {removing && (
        <ConfirmDelete title={t('tp.deleteCaseNamed', { code: removing.code })} text={t('tp.deleteCaseText')}
          onCancel={() => setRemoving(null)}
          onConfirm={async () => { await testPlanApi.deleteCase(removing.id); setRemoving(null); await reload(); }} />
      )}
      {importFile && (
        <ImportDialog suiteId={suiteId} file={importFile} onCancel={() => setImportFile(null)}
          onDone={() => { setImportFile(null); setHistoryId(null); void reload(); }} />
      )}
      {confirming && (
        <Dialog open title={t('tp.confirm.title')} onClose={() => setConfirming(null)}>
          <div className="tpDialog">
            <dl>
              <dt>{t('tp.suiteName')}</dt><dd>{data.suite.name} · {t('tp.confirm.inOrder', { count: data.cases.length })}</dd>
              <dt>{t('tp.device')}</dt><dd>{confirming.device_serial}</dd>
              <dt>Mode</dt><dd>{confirming.profile === 'pro' ? 'Pro' : 'Flash'} · {t(confirming.profile === 'pro' ? 'tp.source.checker' : 'tp.source.agent')}</dd>
              <dt>{t('tp.app')}</dt>
              <dd>
                {confirming.app_source === 'apk' && upload.apk
                  ? t('tp.confirm.install', { file: upload.apk.filename, package: upload.apk.package, version: `${upload.apk.version_name ?? '?'} (${upload.apk.version_code ?? '?'})` })
                  : confirming.app_source === 'package' ? confirming.app_package : t('tp.app.none')}
                {confirming.grant_permissions ? ` · ${t('tp.apk.grant')}` : ''}
              </dd>
              <dt>{t('tp.between')}</dt><dd>{t(confirming.between_cases === 'kill' ? 'tp.between.kill' : 'tp.confirm.keep')}</dd>
              <dt>Video</dt><dd>{t(confirming.record_video ? 'tp.confirm.video' : 'tp.confirm.noVideo')}</dd>
            </dl>
            <p className="tpNote" data-kind="warning">{t('tp.confirm.cost')}</p>
            <footer>
              <button type="button" onClick={() => setConfirming(null)}>{t('tp.cancel')}</button>
              <button type="button" className="tpPrimary" onClick={start}>{t('tp.confirm.run')}</button>
            </footer>
          </div>
        </Dialog>
      )}
    </>
  );
}
